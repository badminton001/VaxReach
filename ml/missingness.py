"""What a blank answer means to the model, and training that makes "blank" mean "not asked".

In the 2009 survey a blank means the respondent skipped or declined a question,
and people who skipped some questions were vaccinated less often. The model
learns that pattern through the missingness indicators. In the application a
blank means the outreach worker did not ask, so a learned "skipped = less
likely" effect would push residents towards higher priority for no reason
(see docs/design-decisions.md).

This module measures that effect and provides the training-time remedy:

* ``RandomBlanker`` blanks a random share of the answers to chosen questions,
  **only while the pipeline is being fitted**. The model then sees "blank" for
  people who did answer, so the missingness flag stops meaning "skipped".
  At prediction time it does nothing.
* ``blank_effect`` / ``cv_blank_comparison`` measure how much the predicted
  probability moves, and how many residents change priority tier, when a
  question is left blank for residents who did answer it.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, TransformerMixin, clone
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import StratifiedKFold
from sklearn.pipeline import Pipeline

from ml.features import KEY_QUESTIONS
from ml.modeling import assign_tier, make_cv

# Questions blanked at random while fitting (the two key questions).
BLANKING_QUESTIONS = KEY_QUESTIONS


class RandomBlanker(BaseEstimator, TransformerMixin):
    """Blank a random share of the answers to ``columns`` while fitting; identity otherwise.

    ``Pipeline.fit`` calls ``fit_transform`` on every step before the model, and
    ``predict`` / ``predict_proba`` call ``transform``. Only ``fit_transform``
    blanks, so the fitted pipeline scores every questionnaire exactly as given.
    Each column is blanked independently with probability ``rate``; answers
    that are already blank stay blank. The generator is seeded, so a fit is
    repeatable.
    """

    def __init__(
        self, columns: Sequence[str] = BLANKING_QUESTIONS, rate: float = 0.2, random_state: int = 0
    ) -> None:
        self.columns = columns
        self.rate = rate
        self.random_state = random_state

    def fit(self, X: pd.DataFrame, y: object = None) -> RandomBlanker:  # noqa: N803
        self.is_fitted_ = True
        return self

    def transform(self, X: pd.DataFrame) -> pd.DataFrame:  # noqa: N803
        return X

    def fit_transform(  # noqa: D102
        self,
        X: pd.DataFrame,  # noqa: N803
        y: object = None,
        **fit_params: object,
    ) -> pd.DataFrame:
        self.fit(X, y)
        if not isinstance(X, pd.DataFrame):
            raise TypeError("RandomBlanker expects a pandas DataFrame")
        rng = np.random.default_rng(self.random_state)
        out = X.copy()
        for col in self.columns:
            if col not in out:
                continue
            mask = rng.random(len(out)) < self.rate
            out.loc[mask, col] = np.nan
        return out


def blank_effect(
    model: Pipeline,
    X: pd.DataFrame,  # noqa: N803
    questions: Sequence[str],
    tiers: dict[str, float],
) -> dict[str, float]:
    """Effect of blanking ``questions`` for the rows of ``X`` that answered all of them.

    Returns the number of rows, the mean probability with the answers and with
    them blanked, the mean change (blank minus answered, in probability units)
    and the share of rows whose priority tier changes.
    """
    answered = X[list(questions)].notna().all(axis=1)
    rows = X.loc[answered]
    if rows.empty:
        return {"n": 0, "mean_answered": np.nan, "mean_blank": np.nan, "mean_change": np.nan,
                "tier_change_share": np.nan}  # fmt: skip
    blank = rows.copy()
    blank[list(questions)] = np.nan
    p_ans = model.predict_proba(rows)[:, 1]
    p_blank = model.predict_proba(blank)[:, 1]
    tier_ans = assign_tier(p_ans, tiers["high_below"], tiers["low_from"])
    tier_blank = assign_tier(p_blank, tiers["high_below"], tiers["low_from"])
    return {
        "n": int(len(rows)),
        "mean_answered": float(p_ans.mean()),
        "mean_blank": float(p_blank.mean()),
        "mean_change": float((p_blank - p_ans).mean()),
        "mean_abs_change": float(np.abs(p_blank - p_ans).mean()),
        "tier_change_share": float((tier_ans != tier_blank).mean()),
    }


def _pool(parts: list[dict[str, float]]) -> dict[str, float]:
    """Pool per-fold blank effects, weighting by the number of rows."""
    n = np.array([p["n"] for p in parts], dtype=float)
    out: dict[str, float] = {"n": int(n.sum())}
    for key in ("mean_answered", "mean_blank", "mean_change", "mean_abs_change",
                "tier_change_share"):  # fmt: skip
        out[key] = float(np.average([p[key] for p in parts], weights=n))
    return out


def cv_blank_comparison(
    variants: dict[str, Pipeline],
    X: pd.DataFrame,  # noqa: N803
    y: np.ndarray,
    tiers: dict[str, float],
    questions: Sequence[str] = BLANKING_QUESTIONS,
    cv: StratifiedKFold | None = None,
) -> tuple[pd.DataFrame, dict[str, np.ndarray]]:
    """Compare pipelines on the same folds: ranking quality and the effect of blanks.

    For every fold each variant is fitted on the training part and evaluated on
    the validation part: ROC-AUC on the answers as recorded, and the blank
    effect for each question in ``questions`` and for all of them together
    (rows that answered, then the answers removed). Effects are pooled over the
    validation folds.

    Returns one row per variant and the out-of-fold predictions.
    """
    cv = cv or make_cv()
    groups: list[tuple[str, tuple[str, ...]]] = [(q, (q,)) for q in questions]
    if len(questions) > 1:
        groups.append(("both", tuple(questions)))
    rows, oofs = [], {}
    for name, pipeline in variants.items():
        oof = np.zeros(len(X))
        fold_auc: list[float] = []
        effects: dict[str, list[dict[str, float]]] = {g: [] for g, _ in groups}
        for tr, va in cv.split(X, y):
            model = clone(pipeline).fit(X.iloc[tr], y[tr])
            X_va = X.iloc[va]  # noqa: N806
            oof[va] = model.predict_proba(X_va)[:, 1]
            fold_auc.append(roc_auc_score(y[va], oof[va]))
            for g, qs in groups:
                effects[g].append(blank_effect(model, X_va, qs, tiers))
        oofs[name] = oof
        row: dict[str, object] = {
            "variant": name,
            "cv_roc_auc": float(np.mean(fold_auc)),
            "cv_roc_auc_sd": float(np.std(fold_auc)),
        }
        for g, _ in groups:
            pooled = _pool(effects[g])
            row[f"{g}_change_pts"] = 100 * pooled["mean_change"]
            row[f"{g}_tier_change"] = pooled["tier_change_share"]
        rows.append(row)
    return pd.DataFrame(rows).set_index("variant"), oofs


def per_question_blank_effects(
    model: Pipeline,
    X: pd.DataFrame,  # noqa: N803
    questions: Sequence[str],
    tiers: dict[str, float],
) -> pd.DataFrame:
    """Blank effect of each question on its own (for the model card and the notebook)."""
    rows = []
    for q in questions:
        e = blank_effect(model, X, (q,), tiers)
        rows.append({"question": q, **e})
    out = pd.DataFrame(rows).set_index("question")
    out["mean_change_pts"] = 100 * out["mean_change"]
    return out.sort_values("mean_change_pts", key=np.abs, ascending=False)


def answered_in_order_bias(
    fold_models: Sequence[tuple[np.ndarray, Pipeline]],
    X: pd.DataFrame,  # noqa: N803
    order: Sequence[str],
    counts: Sequence[int] | None = None,
) -> pd.DataFrame:
    """Mean prediction when only the first ``k`` fields of ``order`` are answered.

    ``fold_models`` are ``(validation row positions, model fitted on the other
    folds)``. For each ``k`` every validation row keeps its answers to
    ``order[:k]`` (its own survey blanks stay blank) and loses the rest. The
    mean predicted probability, pooled over the validation folds, is compared
    with the same rows scored with every answer: ``bias_pts`` is the difference
    in percentage points. This is the "a hurried worker answers the form from the
    top" case behind the API's ``low_completeness`` warning.
    """
    order = list(order)
    counts = list(counts) if counts is not None else list(range(1, len(order) + 1))
    sums = {k: 0.0 for k in counts}
    full_sum, n = 0.0, 0
    for va, model in fold_models:
        rows = X.iloc[va]
        full_sum += float(model.predict_proba(rows)[:, 1].sum())
        n += len(rows)
        for k in counts:
            short = rows.copy()
            short[order[k:]] = np.nan
            sums[k] += float(model.predict_proba(short)[:, 1].sum())
    full = full_sum / n
    out = pd.DataFrame(
        {
            "answered": counts,
            "last_answered": [order[k - 1] for k in counts],
            "mean_prediction": [sums[k] / n for k in counts],
        }
    ).set_index("answered")
    out["bias_pts"] = 100 * (out["mean_prediction"] - full)
    out.attrs["mean_prediction_all_answered"] = full
    return out


def completeness_threshold(bias: pd.DataFrame, tolerance_pts: float = 2.0) -> int:
    """Fewest answers from which the bias stays within ``tolerance_pts`` for every
    larger count (``bias`` from ``answered_in_order_bias`` over all counts)."""
    ok = (bias["bias_pts"].abs() <= tolerance_pts).to_numpy()
    counts = bias.index.to_numpy()
    for i in range(len(counts)):
        if ok[i:].all():
            return int(counts[i])
    return int(counts[-1])


def cv_never_asked_reference(
    full: Pipeline,
    reduced: dict[str, tuple[Sequence[str], Pipeline]],
    X: pd.DataFrame,  # noqa: N803
    y: np.ndarray,
    tiers: dict[str, float],
    cv: StratifiedKFold | None = None,
) -> pd.DataFrame:
    """The best a blank can do: a model that never sees the questions at all.

    For each entry of ``reduced`` (name -> questions, pipeline trained without
    them), the validation rows that answered the questions are scored by the
    full model with the answers and by the reduced model. The reduced model
    knows nothing about those questions, so its estimate is the "not
    asked" value; the tier changes it causes are the information lost by not
    asking, which no treatment of blanks can avoid.
    """
    cv = cv or make_cv()
    rows = []
    for name, (questions, pipeline) in reduced.items():
        changes, shares, sizes = [], [], []
        for tr, va in cv.split(X, y):
            f = clone(full).fit(X.iloc[tr], y[tr])
            r = clone(pipeline).fit(X.iloc[tr], y[tr])
            X_va = X.iloc[va]  # noqa: N806
            X_va = X_va[X_va[list(questions)].notna().all(axis=1)]  # noqa: N806
            p_full = f.predict_proba(X_va)[:, 1]
            p_red = r.predict_proba(X_va)[:, 1]
            t_full = assign_tier(p_full, tiers["high_below"], tiers["low_from"])
            t_red = assign_tier(p_red, tiers["high_below"], tiers["low_from"])
            changes.append(float((p_red - p_full).mean()))
            shares.append(float((t_full != t_red).mean()))
            sizes.append(len(X_va))
        rows.append(
            {
                "reference": name,
                "change_pts": 100 * float(np.average(changes, weights=sizes)),
                "tier_change": float(np.average(shares, weights=sizes)),
            }
        )
    return pd.DataFrame(rows).set_index("reference")
