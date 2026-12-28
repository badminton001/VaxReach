"""Prediction service: a thin layer over ``ml.inference.Predictor``.

Scoring, explanations, barrier assignment and personas all live in the ``ml``
package, which the notebook and the training script use as well. This module
only adds what belongs to serving: loading at start-up, refusing questionnaires
that are too sparse to score, user-facing warnings, and the model-info payload.
"""

from __future__ import annotations

import importlib.metadata
import json
import logging
import platform
import threading
from pathlib import Path
from typing import Any

from app.core.errors import AppError
from ml import explain
from ml.barriers import load_barrier_config, question_to_barrier
from ml.features import KEY_QUESTIONS, ONLINE_FEATURES
from ml.inference import ARTIFACT_DIR, LOW_COMPLETENESS_BELOW, PERSONA_MIN_OPINIONS, Predictor
from ml.schema import feature_spec

logger = logging.getLogger("vaxreach.prediction")

# ``LOW_COMPLETENESS_BELOW`` and its evidence live in ``ml.inference``, next to the
# model, so the model card states the same number.
WARNING_MESSAGES = {
    "low_completeness": (
        f"Fewer than {LOW_COMPLETENESS_BELOW} of the 26 questions were answered, so the "
        "estimate rests on less evidence. Filled in from the top of the form, such "
        "questionnaires give a probability of vaccinating that is on average up to about "
        "4 points too high; with only one to three answers it can be much too low."
    ),
    "key_question_unanswered": (
        "The doctor-recommendation or health-insurance question was left blank. These two "
        "questions move the estimate most; a blank is treated as unknown, so the estimate is "
        "less certain. Ask them if you can."
    ),
    "persona_unavailable": (
        "No persona is given: fewer than two of the three opinion questions about the "
        "seasonal flu vaccine were answered."
    ),
    "not_saved": "The prediction was computed but could not be saved: the database is unavailable.",
}

DISCLAIMER = (
    "Decision support for outreach planning only. Not a diagnosis and not medical advice; "
    "it must not be used to deny anyone a service."
)
LIMITATIONS = [
    "Trained on the 2009-2010 US National H1N1 Flu Survey; attitudes, vaccines and access "
    "have changed since. The model demonstrates the method and should be retrained on "
    "current local data before real use.",
    "2009-10 was a pandemic season, and the file has no survey weights: rates are sample "
    "rates, not population estimates.",
    "Answers and vaccination status are self-reported, and were recorded after the season "
    "in the same interview; part of the link between opinions and vaccination is a result "
    "of being vaccinated, so accuracy before people decide is likely lower than reported.",
    "Contributions describe associations in the data, not causes.",
    "Ranking quality is lower for adults aged 18-34 and for non-White respondents than overall.",
    "Partial questionnaires (4-21 answered items) drift slightly high (+1 to +4 percentage "
    "points on average), whereas very sparse inputs (1-3 answered items) underestimate "
    "vaccination probability by up to 12.7 percentage points.",
]

_PACKAGES = ("scikit-learn", "lightgbm", "numpy", "pandas", "joblib")


def library_mismatches(recorded: dict[str, str]) -> list[dict[str, str]]:
    """Differences between the library versions the model was trained with and
    the ones installed here. The model file is a pickle, so they must agree."""
    out = []
    for package in _PACKAGES:
        expected = recorded.get(package)
        try:
            installed = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            installed = "not installed"
        if expected and installed != expected:
            out.append({"package": package, "trained_with": expected, "installed": installed})
    expected_py = recorded.get("python", "")
    running_py = platform.python_version()
    if expected_py and expected_py.split(".")[:2] != running_py.split(".")[:2]:
        out.append({"package": "python", "trained_with": expected_py, "installed": running_py})
    return out


class PredictionService:
    def __init__(self, predictor: Predictor | None, load_error: str | None = None) -> None:
        self.predictor = predictor
        self.load_error = load_error
        self.mismatches = (
            library_mismatches(predictor.metadata["library_versions"]) if predictor else []
        )
        # LightGBM prediction and the pandas preprocessing are fast (about 50 ms)
        # but not documented as thread-safe; requests are scored one at a time.
        self._lock = threading.Lock()
        self.actionable_questions: list[str] = list(question_to_barrier())

    @classmethod
    def load(cls, artifact_dir: Path | None = None) -> PredictionService:
        """Load the model; a failure is recorded and reported by ``/health``
        instead of stopping the service."""
        try:
            service = cls(Predictor.load(artifact_dir or ARTIFACT_DIR))
        except Exception as exc:  # noqa: BLE001 - any load failure must be reported, not raised
            logger.exception("could not load the prediction model")
            return cls(None, f"{type(exc).__name__}: {exc}")
        if service.mismatches:
            logger.warning("library versions differ from training: %s", service.mismatches)
        service.warm_up()
        return service

    def warm_up(self) -> None:
        """First call pays one-off set-up costs; do it before the first request."""
        if self.predictor is not None:
            self.predictor.predict_one({"opinion_seas_risk": 3})

    # -- description -----------------------------------------------------------

    @property
    def ready(self) -> bool:
        return self.predictor is not None

    @property
    def feature_specs(self) -> list[dict[str, Any]]:
        """Request fields. Taken from the model's metadata; if the model could not
        be loaded, the same specification is rebuilt from the ``ml`` code so the
        API schema is still complete."""
        if self.predictor is not None:
            return self.predictor.metadata["feature_specs"]
        return [feature_spec(f) for f in ONLINE_FEATURES]

    def status(self) -> dict[str, Any]:
        if self.predictor is None:
            return {"status": "unavailable", "detail": self.load_error}
        meta = self.predictor.metadata
        out: dict[str, Any] = {
            "status": "ok",
            "model_version": meta["model_version"],
            "trained_at": meta["trained_at"],
            "library_versions_match": not self.mismatches,
        }
        if self.mismatches:
            out["status"] = "degraded"
            out["library_mismatches"] = self.mismatches
            out["detail"] = (
                "Installed library versions differ from those the model was trained with; "
                "predictions may differ or fail."
            )
        return out

    def _require(self) -> Predictor:
        if self.predictor is None:
            raise AppError(
                503,
                "model_unavailable",
                "The prediction model is not loaded. See GET /health for the reason.",
            )
        return self.predictor

    # -- prediction ------------------------------------------------------------

    def check_answers(self, answers: dict[str, Any]) -> None:
        """Refuse questionnaires that cannot support a meaningful prediction.

        With nothing answered the model still returns a number (0.316, "medium
        priority"), which would be misleading. At least one of the questions that
        outreach can act on must be answered.
        """
        self._require()
        if not answers:
            raise AppError(
                422,
                "empty_questionnaire",
                "No questions were answered. Answer at least one of: "
                + ", ".join(self.actionable_questions)
                + ".",
            )
        if not any(q in answers for q in self.actionable_questions):
            raise AppError(
                422,
                "questionnaire_too_sparse",
                "A prediction needs at least one answer about the resident's views or "
                "access to care. Answer at least one of: "
                + ", ".join(self.actionable_questions)
                + ".",
                [
                    {"field": q, "message": "At least one of these fields is required."}
                    for q in self.actionable_questions
                ],
            )

    def predict(self, answers: dict[str, Any]) -> dict[str, Any]:
        """Score one questionnaire. Synchronous and CPU-bound: call it from a
        worker thread, not from the event loop."""
        predictor = self._require()
        self.check_answers(answers)
        with self._lock:
            result = predictor.predict_one(answers)
        warnings = []
        if len(answers) < LOW_COMPLETENESS_BELOW:
            warnings.append("low_completeness")
        if any(answers.get(q) is None for q in KEY_QUESTIONS):
            warnings.append("key_question_unanswered")
        if result["persona"] is None:
            warnings.append("persona_unavailable")
        result["warnings"] = warnings
        return result

    # -- model info ------------------------------------------------------------

    def model_info(self) -> dict[str, Any]:
        predictor = self._require()
        meta = predictor.metadata
        barriers = load_barrier_config()
        by_question = question_to_barrier()
        importance = {
            r["question"]: r["mean_abs_contribution"] for r in meta["question_importance"]
        }

        def group_of(feature: str) -> str:
            return feature if feature in importance else explain.BEHAVIOR_GROUP

        # Most important question first; the seven behaviour items share one
        # explanation group and stay together in their original order.
        order = explain.form_order(meta["features"], list(importance))
        specs = {s["name"]: s for s in meta["feature_specs"]}
        ordered = [specs[name] for name in order]
        features = []
        for rank, spec in enumerate(ordered, start=1):
            group = group_of(spec["name"])
            barrier = by_question.get(spec["name"])
            features.append(
                {
                    **spec,
                    "rank": rank,
                    "importance": importance[group],
                    "explanation_group": group,
                    "actionable": barrier is not None,
                    "barrier_code": barrier["code"] if barrier else None,
                }
            )

        def headline(m: dict[str, Any]) -> dict[str, Any]:
            keys = ("roc_auc", "roc_auc_sd", "pr_auc", "brier", "ece")
            return {
                **{k: m[k] for k in keys if k in m},
                "at_threshold": m["at_threshold"],
                "tiers": m["tiers"],
            }

        return {
            "model_version": meta["model_version"],
            "trained_at": meta["trained_at"],
            "algorithm": meta["algorithm"],
            "target": meta["target"],
            "positive_class": meta["positive_class"],
            "training_data": meta["training_data"],
            "metrics": {k: headline(v) for k, v in meta["metrics"].items()},
            "decision": meta["decision"],
            "explanations": meta["explanations"],
            "input_rules": {
                "n_questions": len(meta["features"]),
                "all_fields_optional": True,
                "requires_one_of": self.actionable_questions,
                "low_completeness_below": LOW_COMPLETENESS_BELOW,
                "key_questions": list(KEY_QUESTIONS),
                "persona_min_opinion_answers": PERSONA_MIN_OPINIONS,
            },
            "features": features,
            "barrier_codes": [
                {
                    "code": b["code"],
                    "label": b["label"],
                    "description": b["description"],
                    "question": b["question"],
                    "barrier_when": b["barrier_when"],
                    "kb_categories": b["kb_categories"],
                    "is_fallback": b["code"] == barriers["fallback_code"],
                }
                for b in barriers["barriers"]
            ],
            "personas": [
                {
                    k: p[k]
                    for k in (
                        "id",
                        "name",
                        "description",
                        "outreach_tone",
                        "primary_barrier",
                        "train_share",
                        "train_seasonal_vaccine_rate",
                    )
                }
                for p in predictor.persona_meta["personas"]
            ],
            "warnings": WARNING_MESSAGES,
            "library_versions": meta["library_versions"],
            "limitations": LIMITATIONS,
            "disclaimer": DISCLAIMER,
        }


def example_answers() -> dict[str, Any]:
    """The worked example used in the API documentation and the notebook."""
    return json.loads(json.dumps(EXAMPLE_ANSWERS))


EXAMPLE_ANSWERS: dict[str, Any] = {
    "age_group": "35 - 44 Years",
    "sex": "Female",
    "education": "Some College",
    "employment_status": "Employed",
    "health_insurance": 0,
    "doctor_recc_seasonal": 0,
    "chronic_med_condition": 0,
    "health_worker": 0,
    "opinion_seas_vacc_effective": 4,
    "opinion_seas_risk": 2,
    "opinion_seas_sick_from_vacc": 4,
    "behavioral_wash_hands": 1,
    "behavioral_touch_face": 1,
    "household_children": 2,
}
