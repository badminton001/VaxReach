"""Model explanations: SHAP contributions folded back to questionnaire questions.

The model sees ~50 transformed columns (one-hot levels, composite features,
missingness flags). A user thinks in questions. This module computes exact
TreeSHAP contributions with LightGBM and sums them per *question*, so that
"which answers pushed this prediction down" is well defined.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.pipeline import Pipeline

from ml.features import (
    BEHAVIOR_FEATURES,
    ENGINEERED_SOURCES,
    MISSING_INDICATORS,
    NOMINAL_CATEGORIES,
    RAW_FEATURES,
)

# The seven protective-behaviour items are reported as one group: individually
# they are too small to be useful. ``n_missing`` (how many questions were left
# blank) has no single question of its own and is reported as another group.
BEHAVIOR_GROUP = "protective_behaviors"
UNANSWERED_GROUP = "unanswered_questions"
# The column that counts blanks across the whole questionnaire.
COUNT_OF_BLANKS = "n_missing"


def _question_of(raw_feature: str) -> str:
    return BEHAVIOR_GROUP if raw_feature in BEHAVIOR_FEATURES else raw_feature


def column_sources(columns: list[str]) -> dict[str, dict[str, float]]:
    """Map every transformed column to the question(s) it comes from, with weights.

    * raw numeric / ordinal column -> its own question (weight 1)
    * one-hot column ``race_White`` -> ``race``
    * composite feature -> split equally between its source questions
      (e.g. ``seas_risk_x_effective`` -> 1/2 risk, 1/2 effectiveness)
    * a per-question missingness flag -> its own question
      (``doctor_recc_missing`` -> ``doctor_recc_seasonal``)
    * ``n_missing`` -> ``unanswered_questions``

    A per-question flag belongs to its question because the question's own
    column only sees the imputed value: a blank doctor question is imputed as
    "no recommendation", and the flag is what tells the model it was blank.
    Only together do they give the net effect of answering the question this
    way, or leaving it blank (see docs/design-decisions.md).
    """
    nominal = sorted(NOMINAL_CATEGORIES, key=len, reverse=True)
    mapping: dict[str, dict[str, float]] = {}
    for col in columns:
        if col == COUNT_OF_BLANKS:
            mapping[col] = {UNANSWERED_GROUP: 1.0}
        elif col in MISSING_INDICATORS:
            (question,) = ENGINEERED_SOURCES[col]
            mapping[col] = {_question_of(question): 1.0}
        elif col in ENGINEERED_SOURCES:
            weights: dict[str, float] = {}
            src = ENGINEERED_SOURCES[col]
            for s in src:
                q = _question_of(s)
                weights[q] = weights.get(q, 0.0) + 1.0 / len(src)
            mapping[col] = weights
        elif col in RAW_FEATURES:
            mapping[col] = {_question_of(col): 1.0}
        else:
            parent = next((n for n in nominal if col.startswith(n + "_")), None)
            if parent is None:
                raise ValueError(f"cannot map transformed column {col!r} to a question")
            mapping[col] = {parent: 1.0}
    return mapping


def question_list(features: list[str]) -> list[str]:
    """Questions (display groups) for a raw-feature selection, in canonical order."""
    out: list[str] = []
    for f in features:
        q = _question_of(f)
        if q not in out:
            out.append(q)
    return [*out, UNANSWERED_GROUP]


def column_contributions(pipeline: Pipeline, X: pd.DataFrame) -> tuple[pd.DataFrame, float]:
    """Exact TreeSHAP values per transformed column, in log-odds units.

    Returns the contribution frame and the base value (the model's average
    log-odds). ``base + row sum == logit(predicted probability)``.
    """
    prep = pipeline.named_steps["prep"]
    model = pipeline.named_steps["model"]
    Xt = prep.transform(X)  # noqa: N806
    raw = model.booster_.predict(np.asarray(Xt), pred_contrib=True)
    contrib = pd.DataFrame(raw[:, :-1], columns=list(Xt.columns), index=X.index)
    return contrib, float(raw[0, -1])


def to_questions(contrib: pd.DataFrame) -> pd.DataFrame:
    """Sum column contributions into per-question contributions."""
    sources = column_sources(list(contrib.columns))
    out: dict[str, np.ndarray] = {}
    for col, weights in sources.items():
        values = contrib[col].to_numpy()
        for q, w in weights.items():
            out[q] = out.get(q, 0.0) + w * values
    return pd.DataFrame(out, index=contrib.index)


def question_contributions(pipeline: Pipeline, X: pd.DataFrame) -> tuple[pd.DataFrame, float]:
    """Per-question SHAP contributions (log-odds) and the base value."""
    contrib, base = column_contributions(pipeline, X)
    return to_questions(contrib), base


def global_importance(question_contrib: pd.DataFrame) -> pd.Series:
    """Mean absolute contribution per question, largest first."""
    return question_contrib.abs().mean().sort_values(ascending=False)


def form_order(features: list[str], ranked_questions: list[str]) -> list[str]:
    """The model's input fields in the order the form lists them.

    ``ranked_questions`` are explanation groups, most important first (the
    metadata's ``question_importance``). The seven behaviour items share one
    group and stay together, in their original order, at the group's place.
    """
    rank = {q: i for i, q in enumerate(ranked_questions)}
    return sorted(features, key=lambda f: (rank[_question_of(f)], features.index(f)))
