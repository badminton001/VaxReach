"""Model candidates, cross-validation, tuning and evaluation helpers.

Everything here is shared by the notebook and the training script
(``python -m ml.train``) so both produce the same numbers.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from lightgbm import LGBMClassifier
from scipy import stats
from sklearn.base import BaseEstimator, clone
from sklearn.calibration import CalibratedClassifierCV
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    confusion_matrix,
    f1_score,
    log_loss,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.model_selection import RandomizedSearchCV, StratifiedKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import FunctionTransformer

from ml.features import build_preprocessor

SEED = 42
N_SPLITS = 5


def make_cv(seed: int = SEED) -> StratifiedKFold:
    """The stratified 5-fold splitter used for every comparison."""
    return StratifiedKFold(n_splits=N_SPLITS, shuffle=True, random_state=seed)


def default_lgbm(**overrides: object) -> LGBMClassifier:
    """LightGBM with fixed seeds and a single thread, so fits are reproducible."""
    params: dict[str, object] = {
        "n_estimators": 400,
        "learning_rate": 0.03,
        "num_leaves": 15,
        "subsample": 0.8,
        "subsample_freq": 1,
        "colsample_bytree": 0.6,
        "random_state": SEED,
        "n_jobs": 1,
        "deterministic": True,
        "force_row_wise": True,
        "verbose": -1,
    }
    params.update(overrides)
    return LGBMClassifier(**params)


def candidate_models() -> dict[str, tuple[bool, BaseEstimator]]:
    """Candidate algorithms as ``name -> (needs_scaling, estimator)``."""
    return {
        "Logistic regression": (True, LogisticRegression(C=1.0, max_iter=2000)),
        "Random forest": (
            False,
            RandomForestClassifier(
                n_estimators=400, min_samples_leaf=5, n_jobs=-1, random_state=SEED
            ),
        ),
        "HistGradientBoosting": (False, HistGradientBoostingClassifier(random_state=SEED)),
        "LightGBM": (False, default_lgbm()),
    }


def build_model_pipeline(
    estimator: BaseEstimator,
    features: list[str] | None = None,
    scale: bool = False,
    engineered: bool = True,
    exclude_engineered: tuple[str, ...] = (),
    blanker: BaseEstimator | None = None,
) -> Pipeline:
    """Preprocessing + estimator as one pipeline (refitted inside every CV fold).

    The ``array`` step hands the model a plain ndarray: LightGBM rejects the
    commas that some one-hot column names contain. Column names stay available
    from ``pipeline["prep"].get_feature_names_out()``.

    ``blanker`` (for example ``ml.missingness.RandomBlanker``) becomes the first
    step: it changes the training rows during ``fit`` only.
    """
    steps: list[tuple[str, object]] = []
    if blanker is not None:
        steps.append(("blank", blanker))
    steps += [
        (
            "prep",
            build_preprocessor(
                features, scale=scale, engineered=engineered, exclude_engineered=exclude_engineered
            ),
        ),
        ("array", FunctionTransformer(np.asarray)),
        ("model", estimator),
    ]
    return Pipeline(steps)


def oof_predictions(
    pipeline: Pipeline, X: pd.DataFrame, y: np.ndarray, cv: StratifiedKFold | None = None
) -> np.ndarray:
    """Out-of-fold positive-class probabilities (each row scored by a model that never saw it)."""
    cv = cv or make_cv()
    oof = np.zeros(len(X))
    for tr, va in cv.split(X, y):
        model = clone(pipeline).fit(X.iloc[tr], y[tr])
        oof[va] = model.predict_proba(X.iloc[va])[:, 1]
    return oof


def expected_calibration_error(y: np.ndarray, p: np.ndarray, n_bins: int = 10) -> float:
    """ECE with equal-width bins: mean |observed rate - mean prediction|, weighted by bin size."""
    bins = np.clip((p * n_bins).astype(int), 0, n_bins - 1)
    ece = 0.0
    for b in range(n_bins):
        m = bins == b
        if m.any():
            ece += m.mean() * abs(y[m].mean() - p[m].mean())
    return float(ece)


def probability_metrics(y: np.ndarray, p: np.ndarray) -> dict[str, float]:
    """Threshold-free metrics."""
    return {
        "roc_auc": float(roc_auc_score(y, p)),
        "pr_auc": float(average_precision_score(y, p)),
        "brier": float(brier_score_loss(y, p)),
        "log_loss": float(log_loss(y, p)),
        "ece": expected_calibration_error(y, p),
    }


def threshold_metrics(y: np.ndarray, p: np.ndarray, threshold: float = 0.5) -> dict[str, float]:
    """Metrics for the positive class (vaccinated) at a decision threshold."""
    pred = (p >= threshold).astype(int)
    tn, fp, fn, tp = confusion_matrix(y, pred, labels=[0, 1]).ravel()
    return {
        "threshold": float(threshold),
        "accuracy": float((tp + tn) / len(y)),
        "precision": float(precision_score(y, pred, zero_division=0)),
        "recall": float(recall_score(y, pred, zero_division=0)),
        "f1": float(f1_score(y, pred, zero_division=0)),
        "specificity": float(tn / (tn + fp)) if tn + fp else float("nan"),
        "tn": int(tn),
        "fp": int(fp),
        "fn": int(fn),
        "tp": int(tp),
    }


def cv_report(
    pipeline: Pipeline, X: pd.DataFrame, y: np.ndarray, cv: StratifiedKFold | None = None
) -> tuple[dict[str, float], np.ndarray]:
    """Cross-validated metrics (mean and SD of fold ROC-AUC, pooled OOF for the rest)."""
    cv = cv or make_cv()
    oof = oof_predictions(pipeline, X, y, cv)
    fold_auc = [roc_auc_score(y[va], oof[va]) for _, va in cv.split(X, y)]
    report = {
        "roc_auc": float(np.mean(fold_auc)),
        "roc_auc_sd": float(np.std(fold_auc)),
        **{k: v for k, v in probability_metrics(y, oof).items() if k != "roc_auc"},
        **{
            k: v
            for k, v in threshold_metrics(y, oof, 0.5).items()
            if k in ("accuracy", "precision", "recall", "f1")
        },
    }
    return report, oof


# --- Hyper-parameter search ---------------------------------------------------

LGBM_SEARCH_SPACE: dict[str, object] = {
    "model__n_estimators": stats.randint(150, 901),
    "model__learning_rate": stats.loguniform(0.01, 0.15),
    "model__num_leaves": stats.randint(4, 48),
    "model__min_child_samples": stats.randint(10, 151),
    "model__subsample": stats.uniform(0.5, 0.5),
    "model__colsample_bytree": stats.uniform(0.3, 0.7),
    "model__reg_alpha": stats.loguniform(1e-3, 10),
    "model__reg_lambda": stats.loguniform(1e-3, 30),
}
SEARCH_SPACE_DESCRIPTION: dict[str, str] = {
    "n_estimators": "integer, uniform 150-900",
    "learning_rate": "log-uniform 0.01-0.15",
    "num_leaves": "integer, uniform 4-47",
    "min_child_samples": "integer, uniform 10-150",
    "subsample": "uniform 0.5-1.0 (row sampling every iteration)",
    "colsample_bytree": "uniform 0.3-1.0",
    "reg_alpha": "log-uniform 0.001-10",
    "reg_lambda": "log-uniform 0.001-30",
}


def tune_lightgbm(
    X: pd.DataFrame,
    y: np.ndarray,
    features: list[str] | None,
    n_iter: int = 60,
    seed: int = SEED,
    n_jobs: int = -1,
) -> RandomizedSearchCV:
    """Random search over LightGBM hyper-parameters, scored by 5-fold ROC-AUC.

    The preprocessing is inside the pipeline, so it is refitted in every fold.
    Candidates are drawn from a seeded generator and each fit is single-threaded
    and deterministic, so the search is repeatable.
    """
    search = RandomizedSearchCV(
        build_model_pipeline(default_lgbm(), features),
        LGBM_SEARCH_SPACE,
        n_iter=n_iter,
        scoring={"roc_auc": "roc_auc", "neg_log_loss": "neg_log_loss"},
        refit=False,
        cv=make_cv(seed),
        random_state=seed,
        n_jobs=n_jobs,
    )
    return search.fit(X, y)


def search_results(search: RandomizedSearchCV) -> pd.DataFrame:
    """Tidy table of every trial, best first."""
    res = pd.DataFrame(search.cv_results_)
    cols = {c: c.replace("param_model__", "") for c in res if c.startswith("param_model__")}
    out = res.rename(columns=cols)[
        [*cols.values(), "mean_test_roc_auc", "std_test_roc_auc", "mean_test_neg_log_loss"]
    ].rename(
        columns={
            "mean_test_roc_auc": "cv_roc_auc",
            "std_test_roc_auc": "cv_roc_auc_sd",
            "mean_test_neg_log_loss": "cv_log_loss",
        }
    )
    out["cv_log_loss"] = -out["cv_log_loss"]
    out.insert(0, "trial", np.arange(len(out)))
    return out.sort_values("cv_roc_auc", ascending=False).reset_index(drop=True)


def best_params(search: RandomizedSearchCV) -> dict[str, float | int]:
    """Best trial's parameters as plain Python numbers (JSON-serialisable)."""
    best = search_results(search).iloc[0]
    out: dict[str, float | int] = {}
    for name in SEARCH_SPACE_DESCRIPTION:
        v = best[name]
        out[name] = (
            int(v)
            if name in ("n_estimators", "num_leaves", "min_child_samples")
            else (round(float(v), 6))
        )
    return out


# --- Tuning the runner-up algorithms ------------------------------------------

LR_SEARCH_SPACE: dict[str, object] = {"model__C": stats.loguniform(1e-3, 10)}
LR_SEARCH_DESCRIPTION: dict[str, str] = {"C": "log-uniform 0.001-10 (inverse L2 strength)"}
HGB_SEARCH_SPACE: dict[str, object] = {
    "model__learning_rate": stats.loguniform(0.02, 0.3),
    "model__max_leaf_nodes": stats.randint(8, 65),
    "model__l2_regularization": stats.loguniform(1e-3, 10),
}
HGB_SEARCH_DESCRIPTION: dict[str, str] = {
    "learning_rate": "log-uniform 0.02-0.3",
    "max_leaf_nodes": "integer, uniform 8-64",
    "l2_regularization": "log-uniform 0.001-10",
}
INTEGER_PARAMS = {"n_estimators", "num_leaves", "min_child_samples", "max_leaf_nodes"}


def tune_model(
    estimator: BaseEstimator,
    space: dict[str, object],
    X: pd.DataFrame,  # noqa: N803
    y: np.ndarray,
    features: list[str] | None,
    scale: bool = False,
    n_iter: int = 20,
    seed: int = SEED,
    n_jobs: int = -1,
) -> RandomizedSearchCV:
    """Seeded random search for any candidate, on the same folds and criterion as LightGBM."""
    search = RandomizedSearchCV(
        build_model_pipeline(estimator, features, scale=scale),
        space,
        n_iter=n_iter,
        scoring={"roc_auc": "roc_auc", "neg_log_loss": "neg_log_loss"},
        refit=False,
        cv=make_cv(seed),
        random_state=seed,
        n_jobs=n_jobs,
    )
    return search.fit(X, y)


def search_best_params(search: RandomizedSearchCV) -> dict[str, float | int]:
    """Best trial's parameters of any search (integers kept as integers)."""
    best = search_results(search).iloc[0]
    names = [k.replace("model__", "") for k in search.param_distributions]
    return {n: int(best[n]) if n in INTEGER_PARAMS else round(float(best[n]), 6) for n in names}


# --- Uncertainty of ROC-AUC ---------------------------------------------------


def fold_roc_auc(
    y: np.ndarray,
    oof: np.ndarray,
    X: pd.DataFrame,
    cv: StratifiedKFold | None = None,  # noqa: N803
) -> np.ndarray:
    """ROC-AUC of out-of-fold predictions in each validation fold."""
    cv = cv or make_cv()
    return np.array([roc_auc_score(y[va], oof[va]) for _, va in cv.split(X, y)])


def bootstrap_roc_auc(
    y: np.ndarray,
    p: np.ndarray,
    p_ref: np.ndarray | None = None,
    n_boot: int = 1000,
    seed: int = SEED,
) -> dict[str, float]:
    """Bootstrap 95 % interval for ROC-AUC, or for a paired difference ``AUC(p) - AUC(p_ref)``.

    Rows are resampled with replacement; with ``p_ref`` both predictions are
    scored on the same resample, so the interval is for the paired difference.
    """
    rng = np.random.default_rng(seed)
    n = len(y)

    def stat(idx: np.ndarray) -> float:
        a = roc_auc_score(y[idx], p[idx])
        return a - roc_auc_score(y[idx], p_ref[idx]) if p_ref is not None else a

    point = stat(np.arange(n))
    draws = []
    for _ in range(n_boot):
        idx = rng.integers(0, n, n)
        if len(np.unique(y[idx])) == 2:
            draws.append(stat(idx))
    lo, hi = np.percentile(draws, [2.5, 97.5])
    return {"estimate": float(point), "ci_low": float(lo), "ci_high": float(hi), "n_boot": n_boot}


# --- Calibration --------------------------------------------------------------


def calibration_comparison(
    pipeline: Pipeline, X: pd.DataFrame, y: np.ndarray, cv: StratifiedKFold | None = None
) -> tuple[pd.DataFrame, dict[str, np.ndarray]]:
    """Out-of-fold calibration quality: raw model vs sigmoid vs isotonic recalibration.

    Calibrators are fitted inside each training fold (inner 5-fold).
    """
    cv = cv or make_cv()
    variants: dict[str, object] = {
        "uncalibrated": pipeline,
        "sigmoid (Platt)": CalibratedClassifierCV(clone(pipeline), method="sigmoid", cv=5),
        "isotonic": CalibratedClassifierCV(clone(pipeline), method="isotonic", cv=5),
    }
    rows, oofs = [], {}
    for name, est in variants.items():
        oof = np.zeros(len(X))
        for tr, va in cv.split(X, y):
            oof[va] = clone(est).fit(X.iloc[tr], y[tr]).predict_proba(X.iloc[va])[:, 1]
        oofs[name] = oof
        rows.append({"variant": name, **probability_metrics(y, oof), "mean_pred": oof.mean()})
    return pd.DataFrame(rows).set_index("variant"), oofs


# --- Thresholds and outreach capacity -----------------------------------------


def capacity_table(
    y: np.ndarray, p: np.ndarray, shares: tuple[float, ...] = (0.1, 0.2, 0.3, 0.4, 0.5, 0.6)
) -> pd.DataFrame:
    """What happens if outreach contacts the X% of residents least likely to vaccinate.

    ``precision_unvaccinated``: share of contacted people who really are unvaccinated.
    ``recall_unvaccinated``: share of all unvaccinated people that the contacts reach.
    """
    unvacc = 1 - y
    rows = []
    for share in shares:
        cut = float(np.quantile(p, share))
        sel = p <= cut
        rows.append(
            {
                "contact_share": share,
                "probability_cutoff": cut,
                "n_contacted": int(sel.sum()),
                "precision_unvaccinated": float(unvacc[sel].mean()),
                "recall_unvaccinated": float(unvacc[sel].sum() / unvacc.sum()),
                "lift": float(unvacc[sel].mean() / unvacc.mean()),
            }
        )
    return pd.DataFrame(rows)


def best_f1_threshold(y: np.ndarray, p: np.ndarray) -> float:
    """Threshold (2-decimal grid) that maximises F1 for the *unvaccinated* class."""
    grid = np.round(np.arange(0.20, 0.81, 0.01), 2)
    scores = [f1_score(1 - y, (p < t).astype(int)) for t in grid]
    return float(grid[int(np.argmax(scores))])


def assign_tier(p: np.ndarray | float, high_below: float, low_from: float) -> np.ndarray:
    """Outreach priority from the predicted probability of vaccinating."""
    p = np.asarray(p, dtype=float)
    return np.where(
        p < high_below, "high_priority", np.where(p < low_from, "medium_priority", "low_priority")
    )


def group_metrics(
    y: np.ndarray, p: np.ndarray, groups: pd.Series, threshold: float, min_n: int = 100
) -> pd.DataFrame:
    """Per-group performance and calibration (groups smaller than ``min_n`` are skipped)."""
    g = groups.fillna("Missing").astype(str).to_numpy()
    rows = []
    for level in pd.unique(g):
        m = g == level
        if m.sum() < min_n or len(np.unique(y[m])) < 2:
            continue
        flagged = p[m] < threshold  # flagged = predicted unlikely to vaccinate
        unvacc = y[m] == 0
        rows.append(
            {
                "group": level,
                "n": int(m.sum()),
                "observed_rate": float(y[m].mean()),
                "mean_predicted": float(p[m].mean()),
                "calibration_gap": float(p[m].mean() - y[m].mean()),
                "roc_auc": float(roc_auc_score(y[m], p[m])),
                "flagged_share": float(flagged.mean()),
                "recall_unvaccinated": float(flagged[unvacc].mean()),
                "false_flag_rate": float(flagged[~unvacc].mean()),
            }
        )
    return pd.DataFrame(rows).set_index("group")
