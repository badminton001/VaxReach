"""Vaccination-attitude personas: K-Means over attitude and behaviour features.

The persona model is fitted on the training split only, saved to
``ml/artifacts/`` and reused by the backend to tag each new resident with a
persona that sets the tone of the outreach message.

Run ``python -m ml.personas`` to refit and save the artifacts.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.cluster import KMeans
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from ml.barriers import barrier_codes
from ml.features import BEHAVIOR_FEATURES, ONLINE_FEATURES, TARGET

ARTIFACT_DIR = Path(__file__).resolve().parent / "artifacts"
PERSONA_MODEL_PATH = ARTIFACT_DIR / "persona_model.joblib"
PERSONA_META_PATH = ARTIFACT_DIR / "personas.json"

SEED = 42
N_PERSONAS = 4

# Seasonal-vaccine attitudes and the number of protective behaviours. No
# demographics and no labels: a persona describes how someone thinks and acts,
# not who they are. Every feature is in the online feature set, so the
# 2009-specific ``h1n1_concern`` is not used (see docs/design-decisions.md).
PERSONA_FEATURES = [
    "opinion_seas_vacc_effective",
    "opinion_seas_risk",
    "opinion_seas_sick_from_vacc",
    "behavior_count",
]

# Persona ids are assigned by sorting the clusters by ascending
# seasonal-vaccination rate in the training split (0 = least vaccinated), so
# the ids below stay valid across refits with the same data and seed.
PERSONA_DEFINITIONS: dict[int, dict[str, str]] = {
    0: {
        "name": "Vaccine Skeptic",
        "description": (
            "Doubts that the seasonal flu vaccine works and sees little personal risk "
            "from flu. The least vaccinated group."
        ),
        "outreach_tone": (
            "Lead with evidence on vaccine effectiveness from a trusted clinician; "
            "listen first, avoid pressure, correct misconceptions respectfully."
        ),
        "primary_barrier": "doubts_effectiveness",
    },
    1: {
        "name": "Complacent Believer",
        "description": (
            "Accepts that the vaccine works and is not afraid of it, but feels flu is "
            "not a real threat to them. The largest group."
        ),
        "outreach_tone": (
            "Make the risk personal and concrete (who gets seriously ill, protecting "
            "family); make getting vaccinated as convenient as possible."
        ),
        "primary_barrier": "low_perceived_risk",
    },
    2: {
        "name": "Worried but Wary",
        "description": (
            "Feels at risk from flu, takes precautions and believes the vaccine works, "
            "but is worried about getting sick from the vaccine itself."
        ),
        "outreach_tone": (
            "Acknowledge the concern; explain that the flu shot cannot cause flu and "
            "what the common mild side effects are; reassure with safety data."
        ),
        "primary_barrier": "fears_side_effects",
    },
    3: {
        "name": "Confident and Engaged",
        "description": (
            "Feels at risk, trusts the vaccine and is not worried about side effects. "
            "The most vaccinated group; those not yet vaccinated mostly need a prompt."
        ),
        "outreach_tone": (
            "A short reminder with a specific time and place is usually enough; "
            "a direct recommendation from a clinician closes the gap."
        ),
        "primary_barrier": "needs_reminder",
    },
}


def check_definitions() -> None:
    """Personas must use online features only and valid barrier codes."""
    valid = set(barrier_codes())
    bad = {d["primary_barrier"] for d in PERSONA_DEFINITIONS.values()} - valid
    if bad:
        raise ValueError(f"persona primary_barrier not in barrier_codes.json: {sorted(bad)}")
    raw = {*[f for f in PERSONA_FEATURES if f != "behavior_count"], *BEHAVIOR_FEATURES}
    if not raw <= set(ONLINE_FEATURES):
        raise ValueError("persona features must all be in the online feature set")


def persona_frame(df: pd.DataFrame) -> pd.DataFrame:
    """Build the numeric persona-feature frame from raw questionnaire columns."""
    raw_cols = [c for c in PERSONA_FEATURES if c != "behavior_count"]
    X = df.reindex(columns=[*raw_cols, *BEHAVIOR_FEATURES]).apply(  # noqa: N806
        pd.to_numeric, errors="coerce"
    )
    X["behavior_count"] = X[BEHAVIOR_FEATURES].sum(axis=1, min_count=1)
    return X[PERSONA_FEATURES].astype("float64")


def build_persona_pipeline(n_clusters: int = N_PERSONAS, seed: int = SEED) -> Pipeline:
    """Median-impute, standardise, then K-Means."""
    return Pipeline(
        [
            ("impute", SimpleImputer(strategy="median")),
            ("scale", StandardScaler()),
            ("kmeans", KMeans(n_clusters=n_clusters, n_init=20, random_state=seed)),
        ]
    )


class PersonaModel:
    """Fitted clustering pipeline plus a stable relabelling of its clusters."""

    def __init__(self, pipeline: Pipeline, order: list[int]) -> None:
        self.pipeline = pipeline
        # order[i] = raw k-means label that becomes persona id i
        self.order = [int(i) for i in order]
        self._lookup = np.empty(len(self.order), dtype=int)
        self._lookup[self.order] = np.arange(len(self.order))

    @classmethod
    def fit(cls, train: pd.DataFrame, n_clusters: int = N_PERSONAS) -> PersonaModel:
        X = persona_frame(train)  # noqa: N806
        pipeline = build_persona_pipeline(n_clusters).fit(X)
        raw = pipeline.predict(X)
        rates = pd.Series(train[TARGET].to_numpy()).groupby(raw).mean()
        return cls(pipeline, rates.sort_values().index.tolist())

    def predict(self, df: pd.DataFrame) -> np.ndarray:
        """Persona id for each row; missing columns or values are imputed."""
        return self._lookup[self.pipeline.predict(persona_frame(df))]

    def save(self, path: Path = PERSONA_MODEL_PATH) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump({"pipeline": self.pipeline, "order": self.order}, path)

    @classmethod
    def load(cls, path: Path = PERSONA_MODEL_PATH) -> PersonaModel:
        obj = joblib.load(path)
        return cls(obj["pipeline"], obj["order"])


def profile_personas(df: pd.DataFrame, persona: np.ndarray) -> pd.DataFrame:
    """Size, vaccination rate and mean of each persona feature, per persona."""
    frame = persona_frame(df).assign(persona=persona, target=df[TARGET].to_numpy())
    g = frame.groupby("persona")
    out = g[PERSONA_FEATURES].mean()
    out.insert(0, "seasonal_vaccine_rate", g["target"].mean())
    out.insert(0, "share", g.size() / len(frame))
    out.insert(0, "n", g.size())
    return out


def build_persona_meta(model: PersonaModel, train: pd.DataFrame) -> dict:
    """Metadata saved next to the model: definitions plus training-set profile."""
    profile = profile_personas(train, model.predict(train))
    personas = []
    for pid, row in profile.iterrows():
        personas.append(
            {
                "id": int(pid),
                **PERSONA_DEFINITIONS[int(pid)],
                "train_share": round(float(row["share"]), 4),
                "train_seasonal_vaccine_rate": round(float(row["seasonal_vaccine_rate"]), 4),
                "feature_means": {f: round(float(row[f]), 3) for f in PERSONA_FEATURES},
            }
        )
    return {
        "method": "KMeans on median-imputed, standardised features",
        "n_personas": len(personas),
        "features": PERSONA_FEATURES,
        "seed": SEED,
        "fitted_on": "data/processed/train.csv",
        "fitted_at": datetime.now(UTC).strftime("%Y-%m-%d"),
        "sklearn_version": sklearn.__version__,
        "personas": personas,
    }


def fit_and_save(train: pd.DataFrame) -> tuple[PersonaModel, dict]:
    """Fit on the training split and write both artifacts."""
    check_definitions()
    model = PersonaModel.fit(train)
    meta = build_persona_meta(model, train)
    model.save()
    PERSONA_META_PATH.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8", newline="\n")
    return model, meta


def load_persona_meta(path: Path = PERSONA_META_PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    from ml.data import load_split

    _, meta = fit_and_save(load_split()[0])
    for p in meta["personas"]:
        print(p["id"], p["name"], p["train_share"], p["train_seasonal_vaccine_rate"])
