"""Reproducible training script for the final seasonal-vaccine model.

    python -m ml.train                         # refit with the tuned parameters on record
    python -m ml.train --tune                  # rerun the hyper-parameter search first
    python -m ml.train --refresh-explanations  # keep the saved model; recompute the
                                               # explanation metadata and the model card

Writes to ``ml/artifacts/``: ``model.joblib`` (preprocessing + LightGBM as one
pipeline), ``model_metadata.json``, ``tuning_results.json`` (only with
``--tune``) and ``MODEL_CARD.md``. The notebook calls the same functions, so
the notebook and this script produce the same model.
"""

from __future__ import annotations

import argparse
import json
import platform
from datetime import UTC, datetime
from pathlib import Path

import joblib
import lightgbm
import numpy as np
import pandas as pd
import sklearn
from sklearn.pipeline import Pipeline

from ml import explain
from ml import modeling as M
from ml.barriers import load_barrier_config
from ml.data import PROCESSED_DIR, load_split
from ml.features import KEY_QUESTIONS, ONLINE_FEATURES, OTHER_LABEL, TARGET, engineered_for
from ml.inference import LOW_COMPLETENESS_BELOW
from ml.missingness import RandomBlanker, blank_effect, per_question_blank_effects
from ml.personas import PERSONA_FEATURES
from ml.schema import feature_spec

ARTIFACT_DIR = Path(__file__).resolve().parent / "artifacts"
MODEL_PATH = ARTIFACT_DIR / "model.joblib"
METADATA_PATH = ARTIFACT_DIR / "model_metadata.json"
TUNING_PATH = ARTIFACT_DIR / "tuning_results.json"
MODEL_CARD_PATH = ARTIFACT_DIR / "MODEL_CARD.md"

MODEL_VERSION = "seasonal-lgbm-1.1.0"
FEATURES = list(ONLINE_FEATURES)
N_SEARCH_ITER = 60

# Blank answers (see docs/design-decisions.md). In the survey a blank means
# "skipped", and skippers were vaccinated less often; in the application it means
# "not asked". While fitting, half of the answers to the two key questions are
# blanked at random, so the model learns "blank = unknown" instead of
# "blank = skipped". Prediction is unchanged: the step does nothing at scoring time.
# Chosen on cross-validation over rates 0.15-0.5 (notebook section 10.2).
BLANK_RATE = 0.5
BLANK_HANDLING = {
    "method": "random blanking while fitting (ml.missingness.RandomBlanker)",
    "questions": list(KEY_QUESTIONS),
    "rate": BLANK_RATE,
    "reason": (
        "a blank in the application means 'not asked', not 'skipped in the 2009 survey'; "
        "training with random blanks keeps a blank from lowering the estimate by itself"
    ),
    "hyperparameters_tuned_without_blanking": True,
}

# Decision rule (see docs/design-decisions.md and the notebook, section 11.2).
# The model is well calibrated, so thresholds are read as probabilities.
# * threshold: a resident is flagged "unlikely_to_vaccinate" when p < 0.60.
#   Missing an unvaccinated resident is taken to cost 1.5x an unnecessary
#   contact, which gives the cost-optimal cut-off 1.5 / (1 + 1.5) = 0.60.
# * tiers: p < 0.30 high priority, 0.30-0.60 medium, >= 0.60 low.
DECISION = {
    "threshold": 0.60,
    "tiers": {"high_below": 0.30, "low_from": 0.60},
    "labels": {"below_threshold": "unlikely_to_vaccinate", "at_or_above": "likely_to_vaccinate"},
    "cost_ratio_missed_vs_unneeded_contact": 1.5,
}


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8", newline="\n")


# --- tuning -------------------------------------------------------------------


def run_tuning(train: pd.DataFrame, n_iter: int = N_SEARCH_ITER, *, save: bool = True) -> dict:
    """Random search on the training split; the full trace is saved for traceability.

    With ``save=False`` nothing is written (the notebook compares the result with the
    search on record instead)."""
    y = train[TARGET].to_numpy()
    search = M.tune_lightgbm(train, y, FEATURES, n_iter=n_iter)
    trials = M.search_results(search)
    result = {
        "algorithm": "LightGBM (LGBMClassifier)",
        "method": "RandomizedSearchCV, stratified 5-fold, scored by ROC-AUC",
        "n_iter": n_iter,
        "seed": M.SEED,
        "search_space": M.SEARCH_SPACE_DESCRIPTION,
        "best_params": M.best_params(search),
        "best_cv_roc_auc": round(float(trials.loc[0, "cv_roc_auc"]), 5),
        "trials": json.loads(trials.round(6).to_json(orient="records")),
    }
    if save:
        _write_json(TUNING_PATH, result)
    return result


def load_tuned_params() -> dict:
    """Best parameters from the search on record."""
    return json.loads(TUNING_PATH.read_text(encoding="utf-8"))["best_params"]


# --- fitting and evaluation ---------------------------------------------------


def final_pipeline(params: dict) -> Pipeline:
    """The (unfitted) final pipeline: random blanking while fitting, online-feature
    preprocessing and the tuned LightGBM."""
    return M.build_model_pipeline(
        M.default_lgbm(**params),
        FEATURES,
        blanker=RandomBlanker(KEY_QUESTIONS, rate=BLANK_RATE, random_state=M.SEED),
    )


def outreach_metrics(y: np.ndarray, p: np.ndarray, threshold: float) -> dict[str, float]:
    """Metrics for the flagged class (predicted unlikely to vaccinate, p < threshold)."""
    flagged = p < threshold
    unvacc = y == 0
    return {
        "flagged_share": float(flagged.mean()),
        "precision_unvaccinated": float(unvacc[flagged].mean()),
        "recall_unvaccinated": float(flagged[unvacc].mean()),
        "false_flag_rate": float(flagged[~unvacc].mean()),
    }


def tier_table(y: np.ndarray, p: np.ndarray) -> pd.DataFrame:
    """Size and observed vaccination rate of each priority tier."""
    tiers = M.assign_tier(p, **DECISION["tiers"])
    out = (
        pd.DataFrame({"tier": tiers, "y": y, "p": p})
        .groupby("tier")
        .agg(n=("y", "size"), observed_vaccination_rate=("y", "mean"), mean_predicted=("p", "mean"))
        .reindex(["high_priority", "medium_priority", "low_priority"])
    )
    out.insert(1, "share", out["n"] / len(y))
    return out


def evaluate(y: np.ndarray, p: np.ndarray) -> dict:
    """All reported metrics for one set of predictions."""
    thr = DECISION["threshold"]
    return {
        **M.probability_metrics(y, p),
        "at_threshold": {**M.threshold_metrics(y, p, thr), **outreach_metrics(y, p, thr)},
        "at_0.5": M.threshold_metrics(y, p, 0.5),
        "tiers": json.loads(tier_table(y, p).round(4).to_json(orient="index")),
    }


def blank_effects(pipeline: Pipeline, frame: pd.DataFrame) -> dict:
    """What leaving each question blank does to residents who answered it (test split)."""
    tiers = DECISION["tiers"]
    table = per_question_blank_effects(pipeline, frame, FEATURES, tiers)
    out = {
        q: {
            "n": int(r["n"]),
            "mean_answered": float(r["mean_answered"]),
            "mean_blank": float(r["mean_blank"]),
            "mean_change_pts": float(r["mean_change_pts"]),
            "tier_change_share": float(r["tier_change_share"]),
        }
        for q, r in table.iterrows()
    }
    both = blank_effect(pipeline, frame, KEY_QUESTIONS, tiers)
    out["+".join(KEY_QUESTIONS)] = {
        "n": both["n"],
        "mean_answered": both["mean_answered"],
        "mean_blank": both["mean_blank"],
        "mean_change_pts": 100 * both["mean_change"],
        "tier_change_share": both["tier_change_share"],
    }
    return out


EXPLANATIONS = {
    "method": "exact TreeSHAP (LightGBM pred_contrib), summed per questionnaire question",
    "unit": "log-odds; positive raises the probability of vaccinating",
    "blank_flags": (
        "a question's missingness flag counts with that question, so a blank question "
        "shows its net effect; only the count of blank answers is the "
        "'unanswered_questions' group"
    ),
}


def question_importance(pipeline: Pipeline, train: pd.DataFrame) -> list[dict]:
    """Mean |contribution| per question on the TRAINING split; the API lists
    questions in this order."""
    importance = explain.global_importance(explain.question_contributions(pipeline, train)[0])
    return [
        {"question": q, "mean_abs_contribution": round(float(v), 4)} for q, v in importance.items()
    ]


def refresh_explanations() -> dict:
    """Recompute the explanation metadata of the saved model, without refitting.

    For a change in how contributions are grouped into questions (see
    docs/design-decisions.md): the model file, its metrics and ``trained_at`` stay as they
    are; ``question_importance``, ``explanations`` and the model card are rewritten.
    """
    pipeline = joblib.load(MODEL_PATH)
    metadata = json.loads(METADATA_PATH.read_text(encoding="utf-8"))
    if metadata["model_version"] != MODEL_VERSION:
        raise RuntimeError(
            f"saved model is {metadata['model_version']}, this script is {MODEL_VERSION}"
        )
    train, _ = load_split()
    metadata["question_importance"] = question_importance(pipeline, train)
    metadata["explanations"] = EXPLANATIONS
    _write_json(METADATA_PATH, metadata)
    MODEL_CARD_PATH.write_text(render_model_card(metadata), encoding="utf-8", newline="\n")
    return metadata


def _round(obj: object, nd: int = 4) -> object:
    if isinstance(obj, dict):
        return {k: _round(v, nd) for k, v in obj.items()}
    if isinstance(obj, float):
        return round(obj, nd)
    return obj


def build_metadata(
    pipeline: Pipeline,
    params: dict,
    train: pd.DataFrame,
    cv_metrics: dict,
    test_metrics: dict,
    fairness: dict,
    blanks: dict,
) -> dict:
    split_info = json.loads((PROCESSED_DIR / "split_info.json").read_text(encoding="utf-8"))
    columns = list(pipeline.named_steps["prep"].get_feature_names_out())
    return {
        "model_version": MODEL_VERSION,
        "trained_at": datetime.now(UTC).strftime("%Y-%m-%d"),
        "target": TARGET,
        "positive_class": "received the seasonal flu vaccine",
        "algorithm": "LightGBM gradient-boosted trees (LGBMClassifier)",
        "hyperparameters": params,
        "calibration": "none (the raw model is already well calibrated; see metrics.cv.ece)",
        "blank_handling": BLANK_HANDLING,
        "features": FEATURES,
        "feature_specs": [feature_spec(f) for f in FEATURES],
        "engineered_features": engineered_for(FEATURES),
        "question_importance": question_importance(pipeline, train),
        "n_model_columns": len(columns),
        "model_columns": columns,
        "excluded_columns": {
            "other_label": OTHER_LABEL,
            "reason": "h1n1_vaccine is the survey's other label and is never a feature",
        },
        "training_data": {
            "source": "data/processed/train.csv",
            "rows": len(train),
            "positive_rate": round(float(train[TARGET].mean()), 4),
            "sha256": split_info["train"]["sha256"],
        },
        "metrics": {"cv": _round(cv_metrics), "test": _round(test_metrics)},
        "fairness_test": _round(fairness),
        "blank_effects_test": _round(blanks),
        "decision": DECISION,
        "explanations": EXPLANATIONS,
        "barrier_codes_version": load_barrier_config()["version"],
        "persona_features": PERSONA_FEATURES,
        "seed": M.SEED,
        "library_versions": {
            "python": platform.python_version(),
            "scikit-learn": sklearn.__version__,
            "lightgbm": lightgbm.__version__,
            "numpy": np.__version__,
            "pandas": pd.__version__,
            "joblib": joblib.__version__,
        },
    }


def fairness_report(y: np.ndarray, p: np.ndarray, frame: pd.DataFrame) -> dict:
    """Per-group metrics on the given predictions for four attributes."""
    out = {}
    for col in ("age_group", "race", "income_poverty", "sex"):
        table = M.group_metrics(y, p, frame[col], DECISION["threshold"])
        out[col] = json.loads(table.to_json(orient="index"))
    return out


def train_final(
    params: dict | None = None,
) -> tuple[Pipeline, dict, dict[str, np.ndarray]]:
    """Fit the final model on the training split and evaluate it.

    Returns the fitted pipeline, its metadata, and the predictions
    (``oof`` for the training split, ``test`` for the hold-out split).
    """
    train, test = load_split()
    y_train, y_test = train[TARGET].to_numpy(), test[TARGET].to_numpy()
    params = params or load_tuned_params()
    pipeline = final_pipeline(params)

    cv_summary, oof = M.cv_report(pipeline, train, y_train)
    cv_metrics = {**evaluate(y_train, oof), **cv_summary}
    pipeline.fit(train, y_train)
    p_test = pipeline.predict_proba(test)[:, 1]
    test_metrics = evaluate(y_test, p_test)
    ci = M.bootstrap_roc_auc(y_test, p_test)
    test_metrics["roc_auc_ci95"] = [ci["ci_low"], ci["ci_high"]]
    metadata = build_metadata(
        pipeline,
        params,
        train,
        cv_metrics,
        test_metrics,
        fairness_report(y_test, p_test, test),
        blank_effects(pipeline, test),
    )
    return pipeline, metadata, {"oof": oof, "test": p_test}


def save_artifacts(pipeline: Pipeline, metadata: dict) -> None:
    """Write the model, its metadata and the model card."""
    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump(pipeline, MODEL_PATH, compress=3)
    _write_json(METADATA_PATH, metadata)
    MODEL_CARD_PATH.write_text(render_model_card(metadata), encoding="utf-8", newline="\n")


# --- model card ---------------------------------------------------------------


def render_model_card(meta: dict) -> str:
    cv, test = meta["metrics"]["cv"], meta["metrics"]["test"]
    at = test["at_threshold"]
    tiers = test["tiers"]
    lib = meta["library_versions"]

    def group_rows(attr: str) -> str:
        rows = []
        for level, m in meta["fairness_test"][attr].items():
            rows.append(
                f"| {attr} | {level} | {m['n']} | {m['observed_rate']:.3f} | "
                f"{m['mean_predicted']:.3f} | {m['roc_auc']:.3f} | "
                f"{m['recall_unvaccinated']:.3f} | {m['false_flag_rate']:.3f} |"
            )
        return "\n".join(rows)

    params = "\n".join(f"| `{k}` | {v} |" for k, v in meta["hyperparameters"].items())
    tier_rows = "\n".join(
        f"| {name} | {t['share']:.1%} | {t['observed_vaccination_rate']:.1%} |"
        for name, t in tiers.items()
    )
    ci_low, ci_high = test["roc_auc_ci95"]
    blanks = meta["blank_effects_test"]
    blank_rows = "\n".join(
        f"| `{q}` | {b['n']:,} | {b['mean_answered']:.3f} | {b['mean_blank']:.3f} | "
        f"{b['mean_change_pts']:+.1f} | {b['tier_change_share']:.1%} |"
        for q, b in blanks.items()
    )
    bh = meta["blank_handling"]
    few = LOW_COMPLETENESS_BELOW
    test_auc = f"{test['roc_auc']:.4f} (95 % CI {ci_low:.3f}-{ci_high:.3f})"
    return f"""# Model card: VaxReach seasonal flu vaccination model

Generated by `python -m ml.train`. Do not edit by hand.

| | |
| --- | --- |
| Version | `{meta["model_version"]}` |
| Algorithm | {meta["algorithm"]} |
| Target | `{meta["target"]}`: {meta["positive_class"]} |
| Inputs | {len(meta["features"])} questionnaire items (the "online feature set"), all optional |
| Output | Probability of vaccinating, priority tier, per-question contributions, barrier codes |

## Intended use

Decision support for community health workers, clinic nurses and public-health
outreach staff: rank residents for seasonal-flu vaccination outreach and suggest
which concerns to address. It supports a professional's judgement; it is not a
diagnosis, not medical advice, and must not be used to deny anyone a service.

## Training data

CDC National 2009 H1N1 Flu Survey (NHFS), as curated by DrivenData.
{meta["training_data"]["rows"]:,} training rows (stratified 80 % split, seed {meta["seed"]}),
{meta["training_data"]["positive_rate"]:.1%} vaccinated. The hold-out test split was used once,
for the figures below.

Nine of the 35 survey features are deliberately **not** used: three anonymised
codes (region, industry, occupation) that cannot be collected on a form, and six
questions specific to the 2009 H1N1 pandemic. The other survey label
(`{meta["excluded_columns"]["other_label"]}`) is never a feature.

## Performance

| Metric | 5-fold CV (train) | Hold-out test |
| --- | --- | --- |
| ROC-AUC | {cv["roc_auc"]:.4f} (SD {cv["roc_auc_sd"]:.4f}) | {test_auc} |
| PR-AUC | {cv["pr_auc"]:.4f} | {test["pr_auc"]:.4f} |
| Brier score | {cv["brier"]:.4f} | {test["brier"]:.4f} |
| Expected calibration error | {cv["ece"]:.4f} | {test["ece"]:.4f} |

Decision rule: flag a resident as `unlikely_to_vaccinate` when the probability is
below {meta["decision"]["threshold"]:.2f}. On the test split this flags {at["flagged_share"]:.1%}
of residents; {at["precision_unvaccinated"]:.1%} of those flagged are truly unvaccinated and
{at["recall_unvaccinated"]:.1%} of all unvaccinated residents are reached.

| Priority tier (test) | Share of residents | Observed vaccination rate |
| --- | --- | --- |
{tier_rows}

Tiers: high priority below {meta["decision"]["tiers"]["high_below"]:.2f}, low priority from
{meta["decision"]["tiers"]["low_from"]:.2f}, medium in between.

## Hyper-parameters

Chosen by a seeded random search ({N_SEARCH_ITER} candidates, stratified 5-fold CV);
the full trace is in `tuning_results.json`. The search ran on the pipeline without
random blanking (next section); the tuning gain was only 0.0005 ROC-AUC, so the
parameters were kept.

| Parameter | Value |
| --- | --- |
{params}

## Blank answers

In the 2009 survey a blank means the respondent skipped a question, and people
who skipped were vaccinated less often; in the application a blank means the
worker did not ask. A model that learns "skipped = less likely" would push
residents towards higher priority whenever a question is left blank. While
fitting, {bh["rate"]:.0%} of the answers to {", ".join(f"`{q}`" for q in bh["questions"])}
are therefore blanked at random, so a blank comes to mean "unknown". On
cross-validation this cost 0.002 ROC-AUC and shrank the average drop caused by
blanking the doctor-recommendation question from about 9 to about 2 points
(notebook, section 10.2). Scoring is unchanged: the step does nothing at
prediction time. The form marks these two questions as important and the API
warns when either is blank.

Effect of leaving one question blank for the test residents who answered it
(probability of vaccinating; "tier change" = residents who move to another
priority tier). Some movement is unavoidable: without the answer the model knows
less, so individual estimates move towards the average. Even a model trained
without the doctor-recommendation question at all moves about 18 % of residents
to another tier.

| Question left blank | n | Mean, answered | Mean, blank | Change (points) | Tier change |
| --- | --- | --- | --- | --- | --- |
{blank_rows}

## Performance by group (test split)

`recall` = share of unvaccinated residents in the group who are flagged;
`false flag` = share of vaccinated residents in the group who are flagged.

| Attribute | Group | n | Observed rate | Mean predicted | ROC-AUC | Recall | False flag |
| --- | --- | --- | --- | --- | --- | --- | --- |
{group_rows("age_group")}
{group_rows("race")}
{group_rows("income_poverty")}
{group_rows("sex")}

Race, sex and income are kept as inputs. Removing them barely changes accuracy
but makes the model over-estimate vaccination among Black and low-income
respondents, which would direct less outreach to the groups that are already
under-vaccinated (see the notebook, section 15).

## Explanations and barrier codes

Per-prediction explanations are exact TreeSHAP values in log-odds, summed per
questionnaire question. A question's missingness flag is summed with the
question, so a blank question shows its net effect, which is small for the two
key questions (table above); only the count of blank answers is reported as
"unanswered questions". Only actionable questions (beliefs, doctor
recommendation, insurance) can become a barrier code, and only when answered;
demographics and the count of blanks are shown as background. The vocabulary
is defined in `barrier_codes.json`.

## Limitations

- **Old data.** The survey is from 2009-2010 in the United States. Attitudes,
  vaccine products and access have changed; the model shows the method and
  should be retrained on current local data before real use.
- **An unusual season and an unweighted sample.** 2009-10 was a pandemic season
  with unusual public attention to flu vaccination. The file has no survey
  weights, so every rate here is a sample rate, not a U.S. population estimate;
  adults aged 65+ make up about a quarter of the sample.
- **Answers recorded after the season.** Opinions, the doctor's recommendation
  and vaccination status come from the same interview, after the vaccination
  season. Someone may say the vaccine works, or remember a recommendation,
  *because* they were vaccinated, so part of these associations is a result of
  vaccination rather than a cause. Accuracy for the application's use (asking
  unvaccinated residents before they decide) is therefore likely lower than the
  hold-out figure; it should be validated on answers collected before vaccination.
- **Self-reported answers and labels**, including vaccination status.
- **Associations, not causes.** A contribution says how an answer moves the
  prediction, not that changing the answer would change behaviour.
- **Uneven accuracy.** Ranking quality is lower for the youngest age group and
  for non-White respondents than overall, and vaccinated people in low-uptake
  groups are flagged more often (table above).
- **Incomplete questionnaires** are accepted, but predictions rest on less
  evidence. Answered from the top of the form, with the rest left blank, the mean
  probability is up to about 4 points too high with 4-{few - 1} answers and can be
  much too low with only 1-3; from {few} answers it is within 2 points of the fully
  answered value (notebook, section 16.2). The API reports `input_completeness`
  and warns below {few} answers. Blanks in the two key questions still move
  individual estimates (table above).

## Reproducibility

`python -m ml.train` refits this model from `data/processed/train.csv`.
Python {lib["python"]}, scikit-learn {lib["scikit-learn"]}, LightGBM {lib["lightgbm"]},
NumPy {lib["numpy"]}, pandas {lib["pandas"]}; versions are pinned in `uv.lock`.
The model file is a pickle: load it with the same library versions and with the
`ml` package importable.
"""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tune", action="store_true", help="rerun the hyper-parameter search")
    parser.add_argument("--n-iter", type=int, default=N_SEARCH_ITER)
    parser.add_argument(
        "--refresh-explanations",
        action="store_true",
        help="keep the saved model; recompute question importance and the model card",
    )
    args = parser.parse_args()

    if args.refresh_explanations:
        metadata = refresh_explanations()
        order = ", ".join(r["question"] for r in metadata["question_importance"][:8])
        print(f"explanations of {MODEL_VERSION} refreshed; most important: {order}")
        return
    if args.tune or not TUNING_PATH.exists():
        train, _ = load_split()
        tuned = run_tuning(train, args.n_iter)
        print("search done, best CV ROC-AUC:", tuned["best_cv_roc_auc"])
    pipeline, metadata, _ = train_final()
    save_artifacts(pipeline, metadata)
    cv, test = metadata["metrics"]["cv"], metadata["metrics"]["test"]
    print(f"model {MODEL_VERSION} saved to {MODEL_PATH}")
    print(f"CV   ROC-AUC {cv['roc_auc']:.4f}  PR-AUC {cv['pr_auc']:.4f}  Brier {cv['brier']:.4f}")
    print(
        f"test ROC-AUC {test['roc_auc']:.4f}  PR-AUC {test['pr_auc']:.4f}  "
        f"Brier {test['brier']:.4f}"
    )


if __name__ == "__main__":
    main()
