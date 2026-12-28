"""Barrier codes: the fixed vocabulary that links predictions to retrieval.

The vocabulary lives in ``ml/artifacts/barrier_codes.json`` (hand-maintained
configuration, not a generated file). This module loads it and applies the
assignment rule to one resident's answers and SHAP contributions.
"""

from __future__ import annotations

import json
import operator
from functools import lru_cache
from pathlib import Path

BARRIER_CONFIG_PATH = Path(__file__).resolve().parent / "artifacts" / "barrier_codes.json"

_OPS = {"<=": operator.le, ">=": operator.ge, "==": operator.eq}


@lru_cache(maxsize=4)
def load_barrier_config(path: Path = BARRIER_CONFIG_PATH) -> dict:
    """Load and sanity-check the barrier configuration."""
    cfg = json.loads(Path(path).read_text(encoding="utf-8"))
    codes = [b["code"] for b in cfg["barriers"]]
    if len(codes) != len(set(codes)):
        raise ValueError("duplicate barrier codes")
    if cfg["fallback_code"] not in codes:
        raise ValueError("fallback_code is not a defined barrier")
    return cfg


def barrier_codes(path: Path = BARRIER_CONFIG_PATH) -> list[str]:
    """All valid barrier codes, in configuration order."""
    return [b["code"] for b in load_barrier_config(path)["barriers"]]


def question_to_barrier(path: Path = BARRIER_CONFIG_PATH) -> dict[str, dict]:
    """Actionable question -> its barrier definition."""
    return {b["question"]: b for b in load_barrier_config(path)["barriers"] if b["question"]}


def is_actionable(question: str, path: Path = BARRIER_CONFIG_PATH) -> bool:
    """True if outreach can do something about this question's answer."""
    return question in question_to_barrier(path)


def barrier_for(
    question: str, value: object, contribution: float, path: Path = BARRIER_CONFIG_PATH
) -> str | None:
    """Barrier code for one question, or ``None``.

    A barrier is assigned only if all three hold: the question is actionable,
    it was answered with a value that satisfies ``barrier_when``, and its
    contribution lowers the predicted probability of vaccinating.
    """
    definition = question_to_barrier(path).get(question)
    if definition is None or value is None or contribution >= 0:
        return None
    try:
        answer = float(value)
    except (TypeError, ValueError):
        return None
    if answer != answer:  # NaN: the question was not answered
        return None
    rule = definition["barrier_when"]
    return definition["code"] if _OPS[rule["op"]](answer, rule["value"]) else None
