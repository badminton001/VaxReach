"""Load the saved model and score one resident.

This is the single entry point the backend needs::

    predictor = Predictor.load()
    result = predictor.predict_one({"age_group": "18 - 34 Years", "opinion_seas_risk": 2})

The result follows the ``/api/v1/predict`` response contract
except for ``prediction_id`` and ``warnings``, which the API layer adds.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.pipeline import Pipeline

from ml import explain
from ml.barriers import barrier_for, is_actionable, load_barrier_config
from ml.features import BEHAVIOR_FEATURES, OPINION_FEATURES
from ml.modeling import assign_tier
from ml.personas import PersonaModel, load_persona_meta
from ml.schema import question_label

ARTIFACT_DIR = Path(__file__).resolve().parent / "artifacts"
MODEL_PATH = ARTIFACT_DIR / "model.joblib"
METADATA_PATH = ARTIFACT_DIR / "model_metadata.json"

# A persona is only reported when at least this many of the seasonal-vaccine
# opinion questions were answered. The persona model median-imputes blanks, so
# with fewer answers everyone drifts to the same cluster: on the training split
# the persona still matches the fully answered one for 73-85 % of residents with
# one opinion blank, but only 52-64 % with two blank and 38 % with all three
# blank (see docs/design-decisions.md).
PERSONA_MIN_OPINIONS = 2

# Below this many answered questions the API adds a ``low_completeness`` warning.
# It is the fewest answers from which the mean probability stays within 2 points
# of the fully answered form, when the form is filled from the top (notebook
# section 16.2). With 1-3 answers the mean is 1-13 points too LOW, with 4-21
# answers up to about 4 points too high.
LOW_COMPLETENESS_BELOW = 22


def _is_missing(v: object) -> bool:
    return v is None or (isinstance(v, float) and math.isnan(v)) or v == ""


class Predictor:
    """Fitted pipeline + metadata + persona model + barrier vocabulary."""

    def __init__(
        self, pipeline: Pipeline, metadata: dict, personas: PersonaModel, persona_meta: dict
    ) -> None:
        self.pipeline = pipeline
        self.metadata = metadata
        self.personas = personas
        self.persona_meta = persona_meta
        self.features: list[str] = metadata["features"]
        self.threshold: float = metadata["decision"]["threshold"]
        self.tiers: dict = metadata["decision"]["tiers"]
        cfg = load_barrier_config()
        self.fallback_barrier: str = cfg["fallback_code"]
        self.barrier_labels: dict[str, str] = {b["code"]: b["label"] for b in cfg["barriers"]}
        self.persona_opinions: list[str] = [f for f in OPINION_FEATURES if f in self.features]

    @classmethod
    def load(cls, artifact_dir: Path = ARTIFACT_DIR) -> Predictor:
        artifact_dir = Path(artifact_dir)
        return cls(
            joblib.load(artifact_dir / "model.joblib"),
            json.loads((artifact_dir / "model_metadata.json").read_text(encoding="utf-8")),
            PersonaModel.load(artifact_dir / "persona_model.joblib"),
            load_persona_meta(artifact_dir / "personas.json"),
        )

    # -- batch scoring ---------------------------------------------------------

    def predict_proba(self, df: pd.DataFrame) -> np.ndarray:
        """Probability of getting the seasonal flu vaccine for each row."""
        return self.pipeline.predict_proba(df)[:, 1]

    # -- single resident -------------------------------------------------------

    def _display_value(self, question: str, answers: dict) -> object:
        if question == explain.BEHAVIOR_GROUP:
            given = [answers.get(b) for b in BEHAVIOR_FEATURES if not _is_missing(answers.get(b))]
            return int(sum(float(v) for v in given)) if given else None
        if question == explain.UNANSWERED_GROUP:
            return sum(_is_missing(answers.get(f)) for f in self.features)
        v = answers.get(question)
        if _is_missing(v):
            return None
        if isinstance(v, np.generic):
            v = v.item()
        return int(v) if isinstance(v, float) and v.is_integer() else v

    def predict_one(self, answers: dict, top_n: int = 5) -> dict:
        """Score one questionnaire (any subset of the model's features may be absent)."""
        answers = {k: v for k, v in answers.items() if k in self.features}
        row = pd.DataFrame([answers]).reindex(columns=self.features)
        # Round first and derive label and tier from the rounded value, so that the
        # probability shown to the user can never contradict them at a cut-off.
        probability = round(float(self.predict_proba(row)[0]), 4)
        contrib, base = explain.question_contributions(self.pipeline, row)
        contrib_row = contrib.iloc[0]

        factors = []
        for question, c in contrib_row.items():
            value = self._display_value(question, answers)
            factors.append(
                {
                    "feature": question,
                    "label": question_label(question),
                    "value": value,
                    "contribution": round(float(c), 4),
                    "direction": "increases" if c >= 0 else "decreases",
                    "actionable": is_actionable(question),
                    "barrier_code": barrier_for(question, value, float(c)),
                }
            )
        factors.sort(key=lambda f: abs(f["contribution"]), reverse=True)
        # Barriers, largest negative contribution first, each with the answer behind it.
        # top_factors is cut to top_n, so the details are taken from the full list.
        barrier_details = [
            {
                "code": f["barrier_code"],
                "label": self.barrier_labels[f["barrier_code"]],
                "question": f["feature"],
                "value": f["value"],
                "contribution": f["contribution"],
            }
            for f in sorted(factors, key=lambda f: f["contribution"])
            if f["barrier_code"]
        ]
        barriers = [d["code"] for d in barrier_details]
        if not barrier_details:
            barrier_details = [
                {
                    "code": self.fallback_barrier,
                    "label": self.barrier_labels[self.fallback_barrier],
                    "question": None,
                    "value": None,
                    "contribution": None,
                }
            ]
        answered = sum(not _is_missing(answers.get(f)) for f in self.features)
        opinions = sum(not _is_missing(answers.get(f)) for f in self.persona_opinions)
        persona = None
        if opinions >= PERSONA_MIN_OPINIONS:
            persona_id = int(self.personas.predict(row)[0])
            meta = self.persona_meta["personas"][persona_id]
            persona = {
                "id": persona_id,
                "name": meta["name"],
                "description": meta["description"],
                "outreach_tone": meta["outreach_tone"],
                "primary_barrier": meta["primary_barrier"],
            }

        return {
            "probability": probability,
            "label": "likely_to_vaccinate"
            if probability >= self.threshold
            else "unlikely_to_vaccinate",
            "risk_tier": str(
                assign_tier(probability, self.tiers["high_below"], self.tiers["low_from"])
            ),
            "threshold": self.threshold,
            "top_factors": factors[:top_n],
            "barriers": barriers or [self.fallback_barrier],
            "barrier_details": barrier_details,
            "persona": persona,
            "input_completeness": round(answered / len(self.features), 4),
            "base_value": round(base, 4),
            "model_version": self.metadata["model_version"],
        }
