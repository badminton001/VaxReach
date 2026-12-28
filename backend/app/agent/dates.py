"""Deterministic date resolution for relative weekday follow-up requests.

The action prompt (``app.agent.prompts.ACT``) gives the model a 21-day calendar
and one rule per phrasing. Models still occasionally misread a weekday row (for
example writing Thursday 2026-11-26 for "下周三", next week's Wednesday). This
module applies the same calendar rules deterministically when the user's request
or the plan step's ``follow_up_when`` names a single weekday, so
``create_followup_task`` can correct a mismatched date and record the change in
the trace.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

_EN_WEEKDAYS: dict[str, int] = {
    "monday": 0,
    "tuesday": 1,
    "wednesday": 2,
    "thursday": 3,
    "friday": 4,
    "saturday": 5,
    "sunday": 6,
}
_ZH_WEEKDAYS: dict[str, int] = {
    "一": 0,
    "二": 1,
    "三": 2,
    "四": 3,
    "五": 4,
    "六": 5,
    "日": 6,
    "天": 6,
}

_ISO_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_EN_DAY_NAMES = "|".join(_EN_WEEKDAYS)
_EN_ANY_DAY = re.compile(rf"\b({_EN_DAY_NAMES})\b", re.I)
_EN_AFTER_NEXT = re.compile(rf"\b({_EN_DAY_NAMES})\s+after\s+next\b", re.I)
_EN_NEXT_WEEK_DAY = re.compile(
    rf"\b(?:next\s+week(?:'s)?\s+({_EN_DAY_NAMES})|({_EN_DAY_NAMES})\s+(?:of\s+)?next\s+week)\b",
    re.I,
)
_EN_SIMPLE_DAY = re.compile(rf"\b(?:(?:next|on|this)\s+)?({_EN_DAY_NAMES})\b", re.I)

_ZH_ANY_DAY = re.compile(r"(?:下(?:个)?|这(?:个)?|本(?:个)?)?(?:周|星期|礼拜)([一二三四五六日天])")
_ZH_NEXT_WEEK_DAY = re.compile(r"下(?:个)?(?:周|星期|礼拜)([一二三四五六日天])")
_ZH_THIS_WEEK_DAY = re.compile(r"(?:这|本)(?:个)?(?:周|星期|礼拜)([一二三四五六日天])")
_ZH_SIMPLE_DAY = re.compile(r"(?:周|星期|礼拜)([一二三四五六日天])")

_SPECIFIC_RULES = frozenset({"next_week_weekday", "weekday_after_next", "this_week_weekday"})


@dataclass(frozen=True)
class ResolvedDate:
    """A due date uniquely implied by a weekday phrase."""

    due_date: date
    weekday: int
    phrase: str
    rule: str


def _first_after(today: date, weekday: int) -> date:
    days = (weekday - today.weekday()) % 7 or 7
    return today + timedelta(days=days)


def _next_week_day(today: date, weekday: int) -> date:
    monday_next_week = today - timedelta(days=today.weekday()) + timedelta(days=7)
    return monday_next_week + timedelta(days=weekday)


def _this_week_day(today: date, weekday: int) -> date:
    monday_this_week = today - timedelta(days=today.weekday())
    candidate = monday_this_week + timedelta(days=weekday)
    return candidate if candidate >= today else _first_after(today, weekday)


def _parse_text(today: date, text: str | None) -> ResolvedDate | None:
    if not text or not text.strip():
        return None
    if _ISO_DATE.search(text):
        return None

    zh_days = {_ZH_WEEKDAYS[m.group(1)] for m in _ZH_ANY_DAY.finditer(text)}
    en_days = {_EN_WEEKDAYS[m.group(1).lower()] for m in _EN_ANY_DAY.finditer(text)}
    all_days = zh_days | en_days
    # Ambiguous (e.g. "Wednesday or Friday") or no weekday named: do not override.
    if len(all_days) != 1:
        return None

    # Chinese patterns (check most specific first).
    m = _ZH_NEXT_WEEK_DAY.search(text)
    if m:
        wd = _ZH_WEEKDAYS[m.group(1)]
        return ResolvedDate(_next_week_day(today, wd), wd, m.group(0), "next_week_weekday")
    m = _ZH_THIS_WEEK_DAY.search(text)
    if m:
        wd = _ZH_WEEKDAYS[m.group(1)]
        return ResolvedDate(_this_week_day(today, wd), wd, m.group(0), "this_week_weekday")
    m = _ZH_SIMPLE_DAY.search(text)
    if m:
        wd = _ZH_WEEKDAYS[m.group(1)]
        return ResolvedDate(_first_after(today, wd), wd, m.group(0), "next_weekday")

    # English patterns (check most specific first).
    m = _EN_AFTER_NEXT.search(text)
    if m:
        wd = _EN_WEEKDAYS[m.group(1).lower()]
        due = _first_after(today, wd) + timedelta(days=7)
        return ResolvedDate(due, wd, m.group(0), "weekday_after_next")
    m = _EN_NEXT_WEEK_DAY.search(text)
    if m:
        day_name = (m.group(1) or m.group(2)).lower()
        wd = _EN_WEEKDAYS[day_name]
        return ResolvedDate(_next_week_day(today, wd), wd, m.group(0), "next_week_weekday")
    m = _EN_SIMPLE_DAY.search(text)
    if m:
        wd = _EN_WEEKDAYS[m.group(1).lower()]
        return ResolvedDate(_first_after(today, wd), wd, m.group(0), "next_weekday")

    return None


def resolve_requested_due_date(
    today: date,
    follow_up_when: str | None,
    message: str | None = None,
) -> ResolvedDate | None:
    """Resolve an unambiguous weekday phrase from ``follow_up_when`` or ``message``.

    When the original user message gives a more specific calendar phrase for the
    same weekday (for example Chinese "下周三" that the plan step simplified to
    "next Wednesday"), the more specific phrasing wins.
    """
    from_plan = _parse_text(today, follow_up_when)
    from_msg = _parse_text(today, message)
    if from_plan is None:
        return from_msg
    if (
        from_msg is not None
        and from_msg.weekday == from_plan.weekday
        and from_msg.rule in _SPECIFIC_RULES
        and from_plan.rule not in _SPECIFIC_RULES
    ):
        return from_msg
    return from_plan
