"""Files the agent generates: a PDF brief of a saved outreach plan and an iCalendar
(.ics) event for a follow-up task.

Both are built in memory, stored in the ``files`` collection and downloaded through
``GET /api/v1/files/{id}``, so they survive a restart of the backend container and
need no shared disk.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

# --- iCalendar (RFC 5545) ---------------------------------------------------------------


def _ics_escape(text: str) -> str:
    return (
        text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
        .replace("\r\n", "\\n").replace("\n", "\\n")
    )  # fmt: skip


def _fold(line: str) -> list[str]:
    """Lines longer than 75 octets are folded (continuation lines start with a space),
    without splitting a UTF-8 character."""
    out, current = [], ""
    for ch in line:
        limit = 75 if not out else 74
        if len((current + ch).encode("utf-8")) > limit:
            out.append(current)
            current = ch
        else:
            current += ch
    out.append(current)
    return [out[0], *(" " + x for x in out[1:])]


def calendar_event(task: dict[str, Any], *, who: str, now: datetime | None = None) -> bytes:
    """An all-day event on the task's due date."""
    now = now or datetime.now(UTC)
    due = date.fromisoformat(task["due_date"])
    description = (
        f"{task['description']}\nOwner: {task['owner']}\nPriority: "
        f"{(task.get('risk_tier') or 'unknown').replace('_', ' ')}\n"
        f"Outreach plan: {task.get('plan_id') or 'not saved'}\nTask: {task['id']}\n"
        "Created by VaxReach (decision support, not medical advice)."
    )
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//VaxReach//Outreach follow-up//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "BEGIN:VEVENT",
        f"UID:{task['id']}@vaxreach",
        f"DTSTAMP:{now.strftime('%Y%m%dT%H%M%SZ')}",
        f"DTSTART;VALUE=DATE:{due.strftime('%Y%m%d')}",
        f"DTEND;VALUE=DATE:{(due + timedelta(days=1)).strftime('%Y%m%d')}",
        f"SUMMARY:{_ics_escape(f'Flu vaccine follow-up: {who}')}",
        f"DESCRIPTION:{_ics_escape(description)}",
        "CATEGORIES:VaxReach,Outreach",
        "STATUS:CONFIRMED",
        "TRANSP:TRANSPARENT",
        "END:VEVENT",
        "END:VCALENDAR",
    ]
    folded = [part for line in lines for part in _fold(line)]
    return ("\r\n".join(folded) + "\r\n").encode("utf-8")


# --- PDF brief ------------------------------------------------------------------------------

_PUNCTUATION = str.maketrans(
    {
        "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-",
        "\u2014": "-", "\u2022": "-", "\u2026": "...", "\u00a0": " ", "\u2264": "<=",
        "\u2265": ">=", "\u2192": "->",
    }
)  # fmt: skip


class UnsupportedText(ValueError):
    """The text uses characters that neither font of the PDF brief contains."""


# Noto Sans SC Regular (SIL Open Font License 1.1, see fonts/OFL.txt and NOTICE.md): used
# when a plan is not Latin-1 text, so that plans in Chinese also get a PDF.
UNICODE_FONT = Path(__file__).resolve().parent / "fonts" / "NotoSansSC-Regular.otf"
UNICODE_FAMILY = "NotoSansSC"


def _clean(text: str) -> str:
    return unicodedata.normalize("NFKC", str(text)).translate(_PUNCTUATION)


def _is_latin1(text: str) -> bool:
    try:
        text.encode("latin-1")
    except UnicodeEncodeError:
        return False
    return True


@lru_cache(maxsize=1)
def _unicode_charset() -> frozenset[int]:
    from fontTools.ttLib import TTFont

    return frozenset(TTFont(str(UNICODE_FONT), lazy=True).getBestCmap())


def _check_unicode(text: str) -> str:
    covered = _unicode_charset()
    missing = [ch for ch in text if not ch.isspace() and ord(ch) not in covered]
    if missing:
        raise UnsupportedText("".join(missing[:10]))
    return text


def _plan_texts(plan: dict[str, Any], task: dict[str, Any] | None, who: str) -> list[str]:
    texts = [who, plan.get("summary") or "", plan.get("answer") or "",
             *(p["text"] for p in plan.get("talking_points", [])),
             *plan.get("recommended_actions", []),
             *(f"{c['title']} {c['publisher']}" for c in plan.get("citations", []))]  # fmt: skip
    if task:
        texts += [task["owner"], task["description"]]
    return [_clean(t) for t in texts]


def pdf_brief(plan: dict[str, Any], task: dict[str, Any] | None, *, who: str) -> bytes:
    """A one- or two-page brief of a saved outreach plan for the outreach worker.

    A Latin-1 plan uses the PDF core fonts (Helvetica; small files). Any other plan is
    set in Noto Sans SC, which covers Chinese, Latin and common symbols; the PDF holds
    only the glyphs used. Characters outside that font (for example Arabic or Thai)
    raise ``UnsupportedText``; the plan itself is still saved and shown in the
    application.
    """
    from fpdf import FPDF

    latin = all(_is_latin1(t) for t in _plan_texts(plan, task, who))
    pdf = FPDF(format="A4")
    pdf.set_auto_page_break(auto=True, margin=15)
    if latin:
        family, bold, italic = "Helvetica", "B", "I"
        prepare = _clean
    else:
        pdf.add_font(UNICODE_FAMILY, "", str(UNICODE_FONT))
        family, bold, italic = UNICODE_FAMILY, "", ""  # one weight: headings are larger instead

        def prepare(text: str) -> str:
            return _check_unicode(_clean(text))

    pdf.set_title(prepare(f"VaxReach outreach brief - {who}"))
    pdf.set_author("VaxReach")
    pdf.add_page()

    def heading(text: str) -> None:
        pdf.ln(2)
        pdf.set_font(family, bold, 12 if latin else 12.5)
        pdf.multi_cell(0, 7, prepare(text), new_x="LMARGIN", new_y="NEXT")
        pdf.set_font(family, size=10)

    def para(text: str, indent: str = "") -> None:
        pdf.multi_cell(0, 5.5, prepare(f"{indent}{text}"), new_x="LMARGIN", new_y="NEXT")

    pdf.set_font(family, bold, 16)
    pdf.multi_cell(0, 9, prepare(f"Outreach brief: {who}"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font(family, size=9)
    created = plan.get("created_at")
    created = created.strftime("%Y-%m-%d") if isinstance(created, datetime) else str(created)[:10]
    para(
        f"Plan {plan['id']} - created {created} - contact by "
        + plan["contact_channel"].replace("_", " ")
    )

    heading("Assessment")
    if plan.get("probability") is not None:
        para(
            f"{(plan.get('risk_tier') or '').replace('_', ' ').capitalize()}: "
            f"{plan['probability']:.0%} predicted probability of getting the seasonal flu "
            "vaccine."
        )
    if plan.get("barriers"):
        para("Barriers: " + ", ".join(b.replace("_", " ") for b in plan["barriers"]) + ".")
    para(plan["summary"])

    heading("Summary")
    para(re.sub(r"\s+", " ", plan["answer"]).strip())

    heading("Talking points")
    for point in plan["talking_points"]:
        para(point["text"], indent="- ")
    if plan.get("recommended_actions"):
        heading("Next steps")
        for action in plan["recommended_actions"]:
            para(action, indent="- ")
    if task:
        heading("Follow-up")
        para(f"{task['owner']}, due {task['due_date']}: {task['description']}")
    heading("Sources")
    pdf.set_font(family, size=8.5)
    for c in plan["citations"]:
        para(f"[{c['n']}] {c['title']} ({c['publisher']}). {c['url']}")
    pdf.ln(3)
    pdf.set_font(family, italic, 8)
    para(
        "Decision support for outreach workers, based on a statistical model and public-health "
        "guidance. Not a diagnosis and not medical advice: whether a person should be "
        "vaccinated is for their doctor or vaccination provider to decide."
    )
    return bytes(pdf.output())
