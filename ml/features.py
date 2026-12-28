"""Feature definitions and the shared preprocessing pipeline.

The NHFS survey features are almost all ordinal or categorical. This module
declares each feature's type and legal values once, and builds a scikit-learn
pipeline that is fitted on the training split only and saved together with the
model, so the backend applies identical transformations at prediction time.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, TransformerMixin
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, OrdinalEncoder, StandardScaler

ID_COL = "respondent_id"
TARGET = "seasonal_vaccine"
# The other survey label. It must never be used as a feature for TARGET.
OTHER_LABEL = "h1n1_vaccine"
LABEL_COLS = [OTHER_LABEL, TARGET]

BEHAVIOR_FEATURES = [
    "behavioral_antiviral_meds",
    "behavioral_avoidance",
    "behavioral_face_mask",
    "behavioral_wash_hands",
    "behavioral_large_gatherings",
    "behavioral_outside_home",
    "behavioral_touch_face",
]

BINARY_FEATURES = [
    *BEHAVIOR_FEATURES,
    "doctor_recc_h1n1",
    "doctor_recc_seasonal",
    "chronic_med_condition",
    "child_under_6_months",
    "health_worker",
    "health_insurance",
]

# Integer-coded ordinal features with their legal (min, max) range.
ORDINAL_NUMERIC_RANGES: dict[str, tuple[int, int]] = {
    "h1n1_concern": (0, 3),
    "h1n1_knowledge": (0, 2),
    "opinion_h1n1_vacc_effective": (1, 5),
    "opinion_h1n1_risk": (1, 5),
    "opinion_h1n1_sick_from_vacc": (1, 5),
    "opinion_seas_vacc_effective": (1, 5),
    "opinion_seas_risk": (1, 5),
    "opinion_seas_sick_from_vacc": (1, 5),
    "household_adults": (0, 3),
    "household_children": (0, 3),
}
ORDINAL_NUMERIC_FEATURES = list(ORDINAL_NUMERIC_RANGES)

OPINION_FEATURES = [f for f in ORDINAL_NUMERIC_FEATURES if f.startswith("opinion_")]

# String-coded ordinal features, categories listed from lowest to highest.
ORDINAL_CATEGORIES: dict[str, list[str]] = {
    "age_group": [
        "18 - 34 Years",
        "35 - 44 Years",
        "45 - 54 Years",
        "55 - 64 Years",
        "65+ Years",
    ],
    "education": ["< 12 Years", "12 Years", "Some College", "College Graduate"],
    "income_poverty": ["Below Poverty", "<= $75,000, Above Poverty", "> $75,000"],
}
ORDINAL_CATEGORICAL_FEATURES = list(ORDINAL_CATEGORIES)

# Nominal features with their known categories (region / industry / occupation
# are anonymised random strings in the public file).
NOMINAL_CATEGORIES: dict[str, list[str] | None] = {
    "race": ["White", "Black", "Hispanic", "Other or Multiple"],
    "sex": ["Female", "Male"],
    "marital_status": ["Married", "Not Married"],
    "rent_or_own": ["Own", "Rent"],
    "employment_status": ["Employed", "Not in Labor Force", "Unemployed"],
    "census_msa": ["MSA, Not Principle  City", "MSA, Principle City", "Non-MSA"],
    "hhs_geo_region": None,
    "employment_industry": None,
    "employment_occupation": None,
}
NOMINAL_FEATURES = list(NOMINAL_CATEGORIES)

RAW_NUMERIC_FEATURES = [*BINARY_FEATURES, *ORDINAL_NUMERIC_FEATURES]
RAW_CATEGORICAL_FEATURES = [*ORDINAL_CATEGORICAL_FEATURES, *NOMINAL_FEATURES]
RAW_FEATURES = [*RAW_NUMERIC_FEATURES, *RAW_CATEGORICAL_FEATURES]

# --- Feature sets -----------------------------------------------------------
# Anonymised codes: random strings in the public file, impossible to collect on a form.
ANONYMISED_FEATURES = ["hhs_geo_region", "employment_industry", "employment_occupation"]
# Questions specific to the 2009 H1N1 pandemic: meaningless to ask a resident today.
H1N1_ERA_FEATURES = [
    "h1n1_concern",
    "h1n1_knowledge",
    "opinion_h1n1_vacc_effective",
    "opinion_h1n1_risk",
    "opinion_h1n1_sick_from_vacc",
    "doctor_recc_h1n1",
]
# The "online" feature set: what an outreach worker can actually ask (26 questions).
ONLINE_FEATURES = [f for f in RAW_FEATURES if f not in {*ANONYMISED_FEATURES, *H1N1_ERA_FEATURES}]
SENSITIVE_FEATURES = ["race", "sex", "income_poverty"]
# The two questions a worker should always ask (see docs/design-decisions.md): the
# form marks them as important and the API warns when they are blank.
KEY_QUESTIONS = ("doctor_recc_seasonal", "health_insurance")

# Engineered feature -> raw questions it is computed from. An engineered feature
# is only produced when all of its source questions are in the selected set
# (``n_missing`` is always available: it counts blanks within the selected set).
ENGINEERED_SOURCES: dict[str, list[str]] = {
    "behavior_count": BEHAVIOR_FEATURES,
    "seas_attitude_score": [
        "opinion_seas_vacc_effective",
        "opinion_seas_risk",
        "opinion_seas_sick_from_vacc",
    ],
    "h1n1_attitude_score": [
        "opinion_h1n1_vacc_effective",
        "opinion_h1n1_risk",
        "opinion_h1n1_sick_from_vacc",
    ],
    "seas_risk_x_effective": ["opinion_seas_risk", "opinion_seas_vacc_effective"],
    "doctor_recc_any": ["doctor_recc_seasonal", "doctor_recc_h1n1"],
    "doctor_recc_seas_x_effective": ["doctor_recc_seasonal", "opinion_seas_vacc_effective"],
    "household_size": ["household_adults", "household_children"],
    "health_insurance_missing": ["health_insurance"],
    "doctor_recc_missing": ["doctor_recc_seasonal"],
    "income_poverty_missing": ["income_poverty"],
    "n_missing": [],
}
ENGINEERED_FEATURES = list(ENGINEERED_SOURCES)
MISSING_INDICATORS = [
    "health_insurance_missing",
    "doctor_recc_missing",
    "income_poverty_missing",
    "n_missing",
]


def resolve_features(features: list[str] | None) -> list[str]:
    """Validate a raw-feature selection and return it in canonical order."""
    if features is None:
        return list(RAW_FEATURES)
    unknown = sorted(set(features) - set(RAW_FEATURES))
    if unknown:
        raise ValueError(f"unknown raw features: {unknown}")
    chosen = set(features)
    return [f for f in RAW_FEATURES if f in chosen]


def engineered_for(
    features: list[str] | None,
    engineered: bool = True,
    exclude: tuple[str, ...] | list[str] = (),
) -> list[str]:
    """Engineered features that can be computed from the selected raw features.

    ``exclude`` drops named engineered features (used to compare a model
    without some missingness indicators).
    """
    if not engineered:
        return []
    unknown = sorted(set(exclude) - set(ENGINEERED_SOURCES))
    if unknown:
        raise ValueError(f"unknown engineered features: {unknown}")
    chosen = set(resolve_features(features))
    return [
        name
        for name, src in ENGINEERED_SOURCES.items()
        if set(src) <= chosen and name not in exclude
    ]


MISSING_TOKEN = "Missing"


class FeatureEngineer(BaseEstimator, TransformerMixin):
    """Stateless row-wise feature engineering.

    * Keeps only the selected raw features (``features=None`` means all 35) and
      guarantees each of them exists (absent columns become NaN), so partially
      filled questionnaires can be scored. Any other column is dropped.
    * Adds domain-motivated composite features and missingness indicators
      (``engineered=True``); each one is produced only if its source questions
      are selected, and ``n_missing`` counts blanks within the selected set.

    Nothing is learned from data here, so it cannot leak test information.
    """

    def __init__(
        self,
        features: list[str] | None = None,
        engineered: bool = True,
        exclude: tuple[str, ...] = (),
    ) -> None:
        self.features = features
        self.engineered = engineered
        self.exclude = exclude

    def _raw(self) -> list[str]:
        return resolve_features(self.features)

    def _engineered(self) -> list[str]:
        return engineered_for(self.features, self.engineered, getattr(self, "exclude", ()))

    def fit(self, X: pd.DataFrame, y: object = None) -> FeatureEngineer:  # noqa: N803
        self.is_fitted_ = True
        return self

    def transform(self, X: pd.DataFrame) -> pd.DataFrame:  # noqa: N803
        if not isinstance(X, pd.DataFrame):
            raise TypeError("FeatureEngineer expects a pandas DataFrame")
        raw = self._raw()
        df = X.reindex(columns=raw).copy()
        for col in raw:
            if col in RAW_NUMERIC_FEATURES:
                df[col] = pd.to_numeric(df[col], errors="coerce").astype("float64")
            else:
                s = df[col].astype("object")
                df[col] = s.where(s.notna(), np.nan)
        raw_missing = df[raw].isna()

        for name in self._engineered():
            if name == "behavior_count":
                # Number of protective behaviours reported (NaN only if all 7 unanswered).
                df[name] = df[BEHAVIOR_FEATURES].sum(axis=1, min_count=1)
            elif name in ("seas_attitude_score", "h1n1_attitude_score"):
                # "Net attitude": perceived effectiveness + perceived risk - fear of side effects.
                eff, risk, sick = ENGINEERED_SOURCES[name]
                df[name] = df[eff] + df[risk] - df[sick]
            elif name == "seas_risk_x_effective":
                # Health Belief Model: motivation is high only when both threat and benefit are.
                df[name] = df["opinion_seas_risk"] * df["opinion_seas_vacc_effective"]
            elif name == "doctor_recc_any":
                df[name] = df[["doctor_recc_seasonal", "doctor_recc_h1n1"]].max(axis=1)
            elif name == "doctor_recc_seas_x_effective":
                # A doctor's recommendation matters more for people who believe the vaccine works.
                df[name] = df["doctor_recc_seasonal"] * df["opinion_seas_vacc_effective"]
            elif name == "household_size":
                df[name] = 1 + df["household_adults"] + df["household_children"]
            elif name == "health_insurance_missing":
                df[name] = raw_missing["health_insurance"].astype("float64")
            elif name == "doctor_recc_missing":
                df[name] = raw_missing["doctor_recc_seasonal"].astype("float64")
            elif name == "income_poverty_missing":
                df[name] = raw_missing["income_poverty"].astype("float64")
            elif name == "n_missing":
                df[name] = raw_missing.sum(axis=1).astype("float64")
        return df[[*raw, *self._engineered()]]

    def get_feature_names_out(self, input_features: object = None) -> np.ndarray:
        return np.asarray([*self._raw(), *self._engineered()], dtype=object)


def build_preprocessor(
    features: list[str] | None = None,
    scale: bool = True,
    min_frequency: int = 50,
    engineered: bool = True,
    exclude_engineered: tuple[str, ...] = (),
) -> Pipeline:
    """Build the (unfitted) preprocessing pipeline.

    Args:
        features: raw questionnaire features to use; ``None`` means all 35.
            Pass ``ONLINE_FEATURES`` for the deployable feature set.
        scale: standardise numeric outputs. Needed for linear / distance-based
            models; harmless but unnecessary for tree ensembles.
        min_frequency: nominal categories rarer than this in the training split
            are pooled into one "infrequent" column.
        engineered: add the composite features and missingness indicators that
            can be computed from ``features``.
        exclude_engineered: engineered features to leave out.

    Returns:
        ``Pipeline([engineer, columns])`` that maps a raw questionnaire
        DataFrame to a numeric feature DataFrame.
    """
    raw = resolve_features(features)
    numeric_cols = [
        *[f for f in raw if f in RAW_NUMERIC_FEATURES],
        *engineered_for(raw, engineered, exclude_engineered),
    ]
    ordinal_cols = [f for f in raw if f in ORDINAL_CATEGORIES]
    nominal_cols = [f for f in raw if f in NOMINAL_CATEGORIES]

    numeric_steps: list[tuple[str, object]] = [("impute", SimpleImputer(strategy="median"))]
    ordinal_steps: list[tuple[str, object]] = [
        (
            "encode",
            OrdinalEncoder(
                categories=[ORDINAL_CATEGORIES[c] for c in ordinal_cols],
                handle_unknown="use_encoded_value",
                unknown_value=np.nan,
                encoded_missing_value=np.nan,
            ),
        ),
        ("impute", SimpleImputer(strategy="median")),
    ]
    if scale:
        numeric_steps.append(("scale", StandardScaler()))
        ordinal_steps.append(("scale", StandardScaler()))

    nominal = Pipeline(
        [
            ("impute", SimpleImputer(strategy="constant", fill_value=MISSING_TOKEN)),
            (
                "onehot",
                OneHotEncoder(
                    handle_unknown="infrequent_if_exist",
                    min_frequency=min_frequency,
                    sparse_output=False,
                ),
            ),
        ]
    )
    transformers: list[tuple[str, object, list[str]]] = []
    if numeric_cols:
        transformers.append(("num", Pipeline(numeric_steps), numeric_cols))
    if ordinal_cols:
        transformers.append(("ord", Pipeline(ordinal_steps), ordinal_cols))
    if nominal_cols:
        transformers.append(("nom", nominal, nominal_cols))
    columns = ColumnTransformer(transformers, remainder="drop", verbose_feature_names_out=False)
    pipe = Pipeline(
        [
            (
                "engineer",
                FeatureEngineer(
                    features=features, engineered=engineered, exclude=tuple(exclude_engineered)
                ),
            ),
            ("columns", columns),
        ]
    )
    pipe.set_output(transform="pandas")
    return pipe


def validate_values(df: pd.DataFrame) -> pd.DataFrame:
    """Report values outside each feature's legal domain.

    Returns one row per feature with the number of illegal (non-missing) values.
    """
    rows = []
    for col in BINARY_FEATURES:
        if col in df:
            s = df[col].dropna()
            rows.append((col, "binary {0,1}", int((~s.isin([0, 1])).sum())))
    for col, (lo, hi) in ORDINAL_NUMERIC_RANGES.items():
        if col in df:
            s = df[col].dropna()
            bad = ~(s.between(lo, hi) & (s == s.round()))
            rows.append((col, f"integer {lo}..{hi}", int(bad.sum())))
    for col, cats in {**ORDINAL_CATEGORIES, **NOMINAL_CATEGORIES}.items():
        if col in df and cats is not None:
            s = df[col].dropna()
            rows.append((col, f"{len(cats)} known categories", int((~s.isin(cats)).sum())))
    return pd.DataFrame(rows, columns=["feature", "legal_domain", "n_illegal"])
