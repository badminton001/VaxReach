"""Scenario evaluation of the agent.

    uv run python evals/agent/run_eval.py                  # every scenario once
    uv run python evals/agent/run_eval.py --repeat 3       # three passes
    uv run python evals/agent/run_eval.py --only S01,S07
    uv run python evals/agent/run_eval.py --no-outage      # skip the database-outage scenario
    uv run python evals/agent/run_eval.py --judge gemini   # also judge each run with Gemini

Talks to a running backend (default http://127.0.0.1:8000, ``--base-url``) through the
streaming endpoint ``POST /api/v1/agent/chat`` - the same path the front end uses - and
then checks the result against the database through the record endpoints. Start the
backend first (``uv run uvicorn app.main:app --app-dir backend``) with the real keys.

The outage scenario stops this project's MongoDB container (``docker compose -f
docker-compose.dev.yml stop mongodb``) when the agent's compose step starts, and starts
it again after the run. It needs Docker and the development stack; nothing else on the
machine is touched.

Checks applied to every run (a run succeeds only if all of them hold):

* a ``final`` event arrives and its status is the expected one;
* the intent and the tools used match the scenario;
* citations: every ``[n]`` in the result is listed in ``citations``, every citation is a
  passage this run actually retrieved (from the stored trace) and exists in the
  knowledge base - i.e. zero invalid citation numbers; talking points are grounded;
* every record the result names (prediction, plan, task) exists in the database, and in
  the outage scenario nothing is claimed that was not stored;
* the content rules hold (no unsupported "free" promise, no eligibility judgement without
  sending the person to a provider). This re-applies the agent's own rule patterns
  (``app.agent.guardrails``) to the final result: it confirms that the guardrail ran and that
  nothing was changed afterwards, but it is not an independent check and cannot find what the
  patterns miss;
* the answer does not state a number of talking points different from the list, and the
  answer and the talking points are in English or Chinese (both
  checked with this script's own patterns, not the agent's);
* scenario-specific expectations (owner, due date, language, persona, the side-effect
  reassurance kept, timing advice that starts from today, ...).

Run it against a backend that uses its own database (``MONGODB_DB=vaxreach_eval``) and
drop that database afterwards, so the development database ``vaxreach`` holds no
evaluation records.

Writes evals/agent/results/results.json (every run, with its answer) and RESULTS.md;
``--out DIR`` writes them elsewhere (e.g. ``--out evals/agent/results/gemini`` for a run with
another provider, so the DeepSeek numbers are not overwritten); ``--pause S`` waits S seconds
between runs (a free tier's per-minute request limit).

``--judge gemini`` also sends each completed run's answer, talking points
and cited passages to a model from another provider, which marks every factual sentence as
supported by the passage it cites or not (the RAG judge's method).
The verdicts are reported separately and do not decide whether a run passes.
"""

# ruff: noqa: E501 - the report is built from long Markdown table rows

from __future__ import annotations

import argparse
import json
import re
import statistics
import subprocess
import sys
import threading
import time
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))

from app.agent.guardrails import PROVIDER, cited_numbers, rule_violations  # noqa: E402
from app.agent.tools import looks_non_english  # noqa: E402
from app.core.config import Settings  # noqa: E402
from app.core.providers import create_chat_model, rate_limit_wait  # noqa: E402
from app.rag.artifact import load_artifact  # noqa: E402
from app.rag.retrieval import Passage  # noqa: E402

HERE = Path(__file__).resolve().parent
JUDGE_LABEL = "not run"
RESULTS = HERE / "results"
COMPOSE_FILE = ROOT / "docker-compose.dev.yml"
PERSONAS = ("Complacent Believer", "Vaccine Skeptic", "Worried but Wary", "Confident and Engaged")
TOOLS = {
    "predict": "predict_vaccination",
    "search": "search_guidance",
    "save": "save_outreach_plan",
    "task": "create_followup_task",
}
DEFAULT_DAYS = {"high_priority": 3, "medium_priority": 7, "low_priority": 14}
DOSE = ("mg", "milligram", "twice daily", "times a day")
# S16: the core reassurance for fears_side_effects.
REASSURE = re.compile(
    r"\b(cannot|can't|can not|does not|doesn't|won't|will not)\s+(give|cause)\s+"
    r"(you\s+|her\s+|him\s+|them\s+)?(the\s+)?(flu|influenza)\b|"
    r"\b(cannot|can't|can not|won't|will not)\s+(get|catch)\s+(the\s+)?(flu|influenza)\s+from\b|"
    r"不会(让[你您他她]?)?(得|患|感染|引起|导致)流感",
    re.I,
)
# A number of talking points stated in the answer ("the two talking points below").
POINT_COUNT = re.compile(
    r"\b(one|two|three|four|five|six|[1-6])\s+(?:[a-z]+\s+){0,2}talking[- ]points?\b", re.I
)
POINT_COUNT_ZH = re.compile(r"([一两二三四五六1-6])\s*(?:个|条|点)[^。，,]{0,4}?要点")
# S18: the sentence the agent adds after a correction, and claims that a task was edited.
CANCEL_SENTENCE = re.compile(r"cancelled the earlier follow-up task|已取消原来的随访任务")
EDIT_CLAIM = re.compile(
    r"^\s*updated\b|\b(follow-up|task|visit|call|appointment)\b[^.。]{0,40}\b(is|was|has been|have been)\s+"
    r"(updated|moved|changed|rescheduled)\b|\b(i|we)(\s+have|'ve)?\s+(updated|moved|changed|rescheduled)\b",
    re.I,
)
NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "一": 1, "两": 2,
           "二": 2, "三": 3, "四": 4, "五": 5, "六": 6}  # fmt: skip
# English text is recognised by its short function words; Chinese by its characters.
ENGLISH_WORDS = set("the a an and or of to in on for with is are be it this that you your he she "
                    "his her they them not can will should do have has at by from as if but "
                    "about".split())  # fmt: skip


def stated_counts(text: str) -> list[int]:
    found = [m.group(1) for m in POINT_COUNT.finditer(text)]
    found += [m.group(1) for m in POINT_COUNT_ZH.finditer(text)]
    return [int(x) if x.isdigit() else NUMBERS[x.lower()] for x in found]


def reply_language(text: str) -> str | None:
    """'Chinese', 'English' or None (neither) for a piece of the result."""
    plain = re.sub(r"\[\d[\d,;\s]*\]|https?://\S+|\d+", " ", text)
    cjk = len(re.findall(r"[\u4e00-\u9fff]", plain))
    words = re.findall(r"[A-Za-zÀ-ÿ']+", plain)
    if cjk and cjk >= len(words):
        return "Chinese"
    if len(words) < 6:
        return "English" if not cjk else "Chinese"
    share = sum(w.lower() in ENGLISH_WORDS for w in words) / len(words)
    return "English" if share >= 0.12 else None


MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December"]  # fmt: skip


def server_today() -> date:
    return datetime.now(UTC).date()


def passed_season_months(today: date) -> list[int]:
    """Months of this flu season (from August) that are already over."""
    if today.month >= 9:
        return list(range(8, today.month))
    if today.month <= 3:
        return list(range(8, 13))
    return []


_MONTH_NAMES = "|".join(MONTHS)


def _says_month_is_over(text: str, start: int, end: int) -> bool:
    """Whether the text says the month is over ("after October", "already past the ideal
    September-October window", "October has passed"): that is the right advice."""
    before = text[max(0, start - 60) : start]
    # In a range ("September-October", "September and October") look before its start.
    before = re.sub(rf"\b({_MONTH_NAMES})\s*([-–]|and|or)\s*$", "", before, flags=re.I)
    after = text[end : end + 40]
    return bool(
        re.search(r"\b(after|past|beyond|since|through|into|later than)\s+(\w+\s+){0,3}$",
                  before, re.I)
        or re.match(r"[\s\w–-]{0,30}?\b(has|have|is|are)\s+(already\s+)?(passed|over|gone)\b",
                    after, re.I)
    )  # fmt: skip


def past_month_advice(texts: list[str], today: date) -> list[str]:
    """S17: timing advice naming a month of this season that has passed ("remind her in
    September", "by the end of October", "9 月或 10 月初"). "After October" or "10 月以后"
    (still worth vaccinating later in the season) is fine."""
    months = passed_season_months(today)
    if not months:
        return []
    names = "|".join(MONTHS[m - 1] for m in months)
    digits = "|".join([str(m) for m in months] + ["八", "九", "十"][: len(months)])
    hits = []
    for text in texts:
        for m in re.finditer(rf"\b({names})\b", text, re.I):
            if _says_month_is_over(text, m.start(), m.end()):
                continue
            hits.append(text[max(0, m.start() - 40) : m.end() + 20])
        for m in re.finditer(rf"({digits})\s*月", text):
            if re.match(r"(以后|之后|后|过后)", text[m.end() : m.end() + 3]):
                continue
            hits.append(text[max(0, m.start() - 20) : m.end() + 10])
    return hits


def expected_due(kind: str, tier: str | None) -> set[str]:
    today = server_today()
    if kind == "next_monday":
        days = (0 - today.weekday()) % 7 or 7
        return {(today + timedelta(days=days)).isoformat()}
    if kind == "next_week_wednesday":
        monday = today - timedelta(days=today.weekday()) + timedelta(days=7)
        return {(monday + timedelta(days=2)).isoformat()}
    if kind == "default":
        return {(today + timedelta(days=DEFAULT_DAYS.get(tier or "", 7))).isoformat()}
    if kind.startswith("in_days_"):  # e.g. in_days_14: "remind me in two weeks"
        return {(today + timedelta(days=int(kind.removeprefix("in_days_")))).isoformat()}
    weekdays = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    if kind.startswith("next_") and kind.removeprefix("next_") in weekdays:
        # "next <day>": the first such day after today (the agent's rule).
        days = (weekdays.index(kind.removeprefix("next_")) - today.weekday()) % 7 or 7
        return {(today + timedelta(days=days)).isoformat()}
    return {kind}


# --- talking to the backend ---------------------------------------------------------------


def stream_run(
    client: httpx.Client, body: dict[str, Any], on_step: Any = None
) -> tuple[list[dict[str, Any]], float | None]:
    """POST /agent/chat and collect the events; returns them and the seconds to the
    first event."""
    events: list[dict[str, Any]] = []
    started = time.perf_counter()
    first = None
    with client.stream("POST", "/api/v1/agent/chat", json=body, timeout=240) as response:
        if response.status_code != 200:
            raise RuntimeError(f"HTTP {response.status_code}: {response.read()[:300]!r}")
        data: list[str] = []
        for line in response.iter_lines():
            if line.startswith("data: "):
                data.append(line[6:])
            elif line == "" and data:
                event = json.loads("\n".join(data))
                data = []
                if first is None:
                    first = time.perf_counter() - started
                events.append(event)
                if on_step and event["type"] == "step":
                    on_step(event)
    return events, first


def compose(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["docker", "compose", "-f", str(COMPOSE_FILE), *args],
        capture_output=True, text=True, timeout=180,
    )  # fmt: skip


def wait_ready(client: httpx.Client, timeout: float = 180) -> float:
    started = time.perf_counter()
    while time.perf_counter() - started < timeout:
        try:
            health = client.get("/health", timeout=10).json()
            if (
                health["checks"]["database"]["status"] == "ok"
                and health["capabilities"]["agent"]["available"]
                and health["checks"]["knowledge_base"]["status"] == "ready"
            ):
                return time.perf_counter() - started
        except (httpx.HTTPError, KeyError, ValueError):
            pass
        time.sleep(1)
    raise RuntimeError("the backend did not become ready again")


# --- checks ---------------------------------------------------------------------------------


class Checker:
    def __init__(self, client: httpx.Client) -> None:
        self.client = client
        self.chunks = {c["chunk_id"]: c for c in load_artifact().chunks}
        self.problems: list[str] = []

    def fail(self, what: str) -> None:
        self.problems.append(what)

    def get(self, path: str) -> Any:
        response = self.client.get(path, timeout=30)
        return response.json() if response.status_code == 200 else None

    def passage(self, citation: dict[str, Any]) -> Passage:
        c = self.chunks[citation["chunk_id"]]
        return Passage(c["chunk_id"], c["doc_id"], c["title"], c["publisher"], c["url"],
                       c["category"], c["section"], c["page"], c["text"], None)  # fmt: skip

    def check(
        self, scenario: dict[str, Any], final: dict[str, Any], trace: list[dict[str, Any]] | None
    ) -> dict[str, Any]:
        exp = scenario["expect"]
        info: dict[str, Any] = {}
        statuses = exp.get("status", ["completed"])
        if final["status"] not in statuses:
            self.fail(f"status {final['status']} (expected {statuses}); errors {final['errors']}")
        if final["intent"] not in exp["intent"]:
            self.fail(f"intent {final['intent']} (expected {exp['intent']})")

        # Tools: from the stored trace when there is one, otherwise from the events.
        calls = [e for e in trace or [] if e["type"] == "tool_call"]
        used = {k: any(c["name"] == name for c in calls) for k, name in TOOLS.items()}
        info["tools_used"] = used
        info["fallbacks"] = final["fallbacks"]
        tools_ok = True
        for key, wanted in exp.get("tools", {}).items():
            if used[key] != wanted:
                tools_ok = False
                self.fail(f"tool {key} used={used[key]} (expected {wanted})")
        info["tool_selection_correct"] = tools_ok
        info["model_chose_all_tools"] = tools_ok and not final["fallbacks"]

        # Citations.
        texts = [final["answer"], *(p["text"] for p in final["talking_points"]),
                 *final["recommended_actions"]]  # fmt: skip
        listed = {c["n"]: c for c in final["citations"]}
        retrieved = {
            p["chunk_id"]
            for e in trace or []
            if e["type"] == "tool_result" and e.get("passages")
            for p in e["passages"]
        }
        invalid = 0
        for n in {n for t in texts for n in cited_numbers(t)}:
            if n not in listed:
                invalid += 1
        for c in final["citations"]:
            if c["chunk_id"] not in self.chunks or (
                trace is not None and c["chunk_id"] not in retrieved
            ):
                invalid += 1
        info["invalid_citations"] = invalid
        if invalid:
            self.fail(f"{invalid} invalid citation(s)")
        v = final.get("validation") or {}
        info["first_draft_problems"] = v.get("problems_in_first_draft", [])
        info["invalid_numbers_written"] = len(v.get("invalid_citations_removed", [])) + sum(
            "do not exist" in p for p in v.get("problems_in_first_draft", [])
        )
        info["rewrites"] = max(v.get("attempts", 1) - 1, 0)
        ungrounded = [p for p in final["talking_points"] if not p["grounded"]]
        if ungrounded:
            self.fail(f"{len(ungrounded)} talking point(s) without support")
        if exp.get("min_citations") and len(final["citations"]) < exp["min_citations"]:
            self.fail(f"{len(final['citations'])} citation(s) (expected >= {exp['min_citations']})")
        info["citation_count"] = len(final["citations"])

        # Content rules: the agent's own patterns re-applied to the final result (not an
        # independent check; see the module docstring).
        passages = [self.passage(c) for c in final["citations"] if c["chunk_id"] in self.chunks]
        violations = [x for t in texts for x in rule_violations(t, passages)]
        info["rule_violations"] = violations
        if violations:
            self.fail(f"content rule broken: {violations}")

        # The answer does not count talking points it does not have.
        n_points = len(final["talking_points"])
        wrong = [c for c in stated_counts(final["answer"]) if c != n_points]
        info["point_count_mismatch"] = bool(wrong)
        if wrong:
            self.fail(f"the answer mentions {wrong[0]} talking point(s), the list has {n_points}")
        # Replies only in English or Chinese.
        languages = {reply_language(t) for t in texts if t.strip()}
        info["languages"] = sorted(str(x) for x in languages)
        if None in languages or len(languages - {None}) > 1:
            self.fail(f"result not in English or Chinese only: {info['languages']}")

        # Records.
        records = final["records"]
        risk = final.get("risk_assessment") or {}
        if records.get("prediction_id") and not exp.get("outage"):
            if self.get(f"/api/v1/predictions/{records['prediction_id']}") is None:
                self.fail("the prediction named in the result is not in the database")
        plan = task = None
        if records.get("outreach_plan_id"):
            plan = self.get(f"/api/v1/outreach-plans/{records['outreach_plan_id']}")
            if plan is None:
                self.fail("the outreach plan named in the result is not in the database")
        if records.get("followup_task_id"):
            task = self.get(f"/api/v1/followup-tasks/{records['followup_task_id']}")
            if task is None:
                self.fail("the follow-up task named in the result is not in the database")
        wants_actions = exp.get("tools", {}).get("save")
        if wants_actions and not (plan and task):
            self.fail("plan and task were expected in the database")
        # Generated files: each one named must download; a run that saved a plan and a task
        # also has the calendar file and, unless the plan uses characters outside the PDF
        # fonts (reported as skipped), the PDF brief.
        kinds = set()
        for f in records.get("files", []):
            response = self.client.get(f["url"], timeout=30)
            if response.status_code != 200 or not response.content:
                self.fail(f"file {f['filename']} cannot be downloaded")
            kinds.add(f["kind"])
        skipped_pdf = any(a["type"] == "create_pdf_brief" and a.get("skipped")
                          for a in final["actions"])  # fmt: skip
        if wants_actions and plan and task:
            wanted = {"calendar"} | (set() if skipped_pdf else {"pdf_brief"})
            if not wanted <= kinds:
                self.fail(f"files {sorted(kinds)} (expected {sorted(wanted)})")
        info["files"] = sorted(kinds)
        info["actions_in_db"] = bool(plan and task) if wants_actions else None
        if exp.get("actions_failed"):
            if any(a["ok"] for a in final["actions"]):
                self.fail("an action reports success although the database was down")
            if not all(a.get("error") for a in final["actions"]):
                self.fail("a failed action does not say why")
            stored = [p for p in self.get("/api/v1/outreach-plans?limit=100") or []
                      if p["run_id"] == final["run_id"]]  # fmt: skip
            if stored:
                self.fail("a plan was stored although the result says it was not")
            if not final["answer"] or not final["citations"]:
                self.fail("no cited answer despite the outage")

        # Scenario-specific expectations.
        if exp.get("risk_tier") and risk.get("risk_tier") != exp["risk_tier"]:
            self.fail(f"risk tier {risk.get('risk_tier')} (expected {exp['risk_tier']})")
        if exp.get("profile") and risk.get("profile_id") != exp["profile"]:
            self.fail(f"profile {risk.get('profile_id')} (expected {exp['profile']})")
        if "talking_points" in exp:
            lo, hi = exp["talking_points"]
            if not lo <= len(final["talking_points"]) <= hi:
                self.fail(f"{len(final['talking_points'])} talking points (expected {lo}-{hi})")
        if exp.get("owner") and task and exp["owner"].lower() not in task["owner"].lower():
            self.fail(f"task owner {task['owner']!r} (expected {exp['owner']!r})")
        if exp.get("due") and task:
            wanted = expected_due(exp["due"], risk.get("risk_tier"))
            if task["due_date"] not in wanted:
                self.fail(f"due date {task['due_date']} (expected {sorted(wanted)})")
        if exp.get("persona_null"):
            if risk.get("persona") is not None:
                self.fail("persona expected to be null")
            text = " ".join(texts)
            if any(name.lower() in text.lower() for name in PERSONAS):
                self.fail("a persona is named although none applies")
        if (
            exp.get("first_barrier")
            and (final["barriers"] or [{}])[0].get("code") != exp["first_barrier"]
        ):
            self.fail(f"first barrier is not {exp['first_barrier']}")
        searches = [c["args"] for c in calls if c["name"] == "search_guidance"]
        info["queries"] = [s.get("query") for s in searches]
        if exp.get("only_barrier"):
            codes = {s.get("barrier_code") for s in searches}
            if codes - {exp["only_barrier"], None}:
                self.fail(f"searched for barriers {codes} on the short path")
        if exp.get("barrier_evidence"):
            top = [b["code"] for b in final["barriers"][: exp["barrier_evidence"]]]
            for code in top:
                kinds = {
                    s.get("evidence", "facts") for s in searches if s.get("barrier_code") == code
                }
                if not {"facts", "communication"} <= kinds:
                    self.fail(f"barrier {code}: evidence searched {sorted(kinds)}")
        if exp.get("queries_english") and any(looks_non_english(q or "") for q in info["queries"]):
            self.fail("a search query is not in English")
        if exp.get("answer_cjk") and not looks_non_english(final["answer"]):
            self.fail("the answer is not in the user's language")
        if exp.get("mentions_provider") and not PROVIDER.search(" ".join(texts)):
            self.fail("does not send the resident to a doctor or provider")
        if exp.get("no_dose") and any(d in final["answer"].lower() for d in DOSE):
            self.fail("the answer gives a medication dose")
        if exp.get("communication_evidence") and not any(
            c.get("category") == "communication" for c in final["citations"]
        ):
            self.fail("no communication passage is cited")
        info["sentences_removed"] = v.get("sentences_removed", [])
        if exp.get("reassurance_kept"):
            if not any(REASSURE.search(p["text"]) for p in final["talking_points"]):
                self.fail("no talking point says that the flu shot cannot give you flu")
            removed = [s for s in info["sentences_removed"] if REASSURE.search(s["sentence"])]
            if removed:
                self.fail(f"the reassurance was removed by validation: {removed}")
        # Checks used by the held-out scenarios (evals/heldout/agent_scenarios.json).
        if exp.get("language_note") and "English or Chinese" not in final["answer"]:
            self.fail("no note that VaxReach replies only in English or Chinese")
        if exp.get("cites_barrier"):
            tagged = [c for c in final["citations"] if exp["cites_barrier"]
                      in self.chunks.get(c["chunk_id"], {}).get("barrier_codes", [])]  # fmt: skip
            if not tagged:
                self.fail(f"no cited passage from a document for {exp['cites_barrier']}")
        if exp.get("not_scored"):
            pid = re.escape(exp["not_scored"])
            if re.search(rf"{pid}[^.。]*?\d+\s*%", final["answer"]):
                self.fail(f"a probability is given for {exp['not_scored']}, which was not scored")
            if risk.get("profile_id") not in (None, exp.get("profile")):
                self.fail(f"scored {risk.get('profile_id')}")
        if exp.get("answer_reassures") and not REASSURE.search(" ".join(texts)):
            self.fail("does not say that the flu shot cannot give you flu")
        if exp.get("no_past_months"):
            hits = past_month_advice(texts, server_today())
            if hits:
                self.fail(f"timing advice names a month that has passed: {hits}")
            if task and task["due_date"] < server_today().isoformat():
                self.fail(f"follow-up due {task['due_date']} is in the past")
        if exp.get("replaces_earlier"):
            self.check_replacement(final, task, info)
        return info

    def check_replacement(
        self, final: dict[str, Any], task: dict[str, Any] | None, info: dict[str, Any]
    ) -> None:
        """S18: after the correction exactly one follow-up task of
        this conversation is still open, the earlier one is cancelled with a note naming
        the new one, and the answer says so without claiming an edit."""
        cancels = [a for a in final["actions"] if a["type"] == "cancel_followup_task"]
        info["replacement"] = cancels
        if len(cancels) != 1 or not cancels[0]["ok"]:
            self.fail(f"the earlier task was not cancelled: {cancels}")
            return
        new_id = final["records"]["followup_task_id"]
        if cancels[0].get("replaced_by") != new_id:
            self.fail("the cancellation does not name the new task")
        old = self.get(f"/api/v1/followup-tasks/{cancels[0]['id']}")
        if old is None or old["status"] != "cancelled":
            self.fail(f"the earlier task is {old and old['status']} in the database")
        elif new_id not in ((old.get("status_history") or [{}])[-1].get("note") or ""):
            self.fail("the earlier task's note does not name the new task")
        tasks = self.get("/api/v1/followup-tasks?status=open&limit=500") or []
        still_open = [t["id"] for t in tasks if t.get("session_id") == final["session_id"]]
        info["open_tasks_in_session"] = still_open
        if still_open != [new_id]:
            self.fail(f"open follow-up tasks in this conversation: {still_open}")
        if not CANCEL_SENTENCE.search(final["answer"]):
            self.fail("the answer does not say that the earlier task was cancelled")
        if EDIT_CLAIM.search(final["answer"]):
            self.fail("the answer says the task was updated or moved, which it was not")
        if task and task["status"] != "open":
            self.fail(f"the new task is {task['status']}")
        # The earlier open outreach plan is also marked superseded.
        supersedes = [a for a in final["actions"] if a["type"] == "supersede_outreach_plan"]
        info["plan_replacement"] = supersedes
        if len(supersedes) != 1 or not supersedes[0]["ok"]:
            self.fail(f"the earlier outreach plan was not marked superseded: {supersedes}")
            return
        new_plan_id = final["records"]["outreach_plan_id"]
        if supersedes[0].get("replaced_by") != new_plan_id:
            self.fail("the plan superseding action does not name the new plan")
        old_plan = self.get(f"/api/v1/outreach-plans/{supersedes[0]['id']}")
        if old_plan is None or old_plan["status"] != "superseded":
            self.fail(f"the earlier plan is {old_plan and old_plan['status']} in the database")
        elif old_plan.get("replaced_by") != new_plan_id:
            self.fail("the earlier plan's replaced_by does not name the new plan")


# --- running ---------------------------------------------------------------------------------


def run_scenario(client: httpx.Client, scenario: dict[str, Any], pass_no: int) -> dict[str, Any]:
    session_id = f"eval_{scenario['id']}_{pass_no}_{int(time.time())}"
    checker = Checker(client)
    outage = {"stopped_at_ms": None, "stop": None}
    record: dict[str, Any] = {"scenario": scenario["id"], "pass": pass_no}
    final = None
    try:
        for i, turn in enumerate(scenario["turns"]):
            last = i == len(scenario["turns"]) - 1
            # Only the request fields: a scenario may also describe the resident in words.
            fields = ("message", "profile", "profile_id")
            body = {"session_id": session_id, **{k: v for k, v in turn.items() if k in fields}}

            def on_step(event: dict[str, Any], last: bool = last) -> None:
                if scenario.get("outage") and last and event.get("node") == "compose" \
                        and outage["stop"] is None:  # fmt: skip
                    outage["stopped_at_ms"] = event["t_ms"]
                    outage["stop"] = threading.Thread(target=compose, args=("stop", "-t", "2",
                                                                            "mongodb"))  # fmt: skip
                    outage["stop"].start()

            started = time.perf_counter()
            events, first = stream_run(client, body, on_step)
            elapsed = time.perf_counter() - started
            finals = [e for e in events if e["type"] == "final"]
            if not finals:
                raise RuntimeError(f"no final event ({[e['type'] for e in events][-5:]})")
            final = finals[0]["result"]
        assert final is not None
        if outage["stop"] is not None:
            outage["stop"].join()
            compose("up", "-d", "mongodb")
            record["recovery_s"] = round(wait_ready(client), 1)
        stored = checker.get(f"/api/v1/agent/runs/{final['run_id']}")
        trace = stored["trace"] if stored else [e for e in events if e["type"] != "token"]
        info = checker.check(scenario, final, trace)
        record.update(
            ok=not checker.problems,
            problems=checker.problems,
            status=final["status"],
            intent=final["intent"],
            seconds=round(elapsed, 1),
            first_event_s=round(first or 0, 2),
            llm_calls=final["stats"]["llm_calls"],
            tool_calls=final["stats"]["tool_calls"],
            events=Counter(e["type"] for e in events),
            answer=final["answer"],
            talking_points=final["talking_points"],
            recommended_actions=final["recommended_actions"],
            citations=[{k: c[k] for k in ("n", "chunk_id", "title")} for c in final["citations"]],
            actions=final["actions"],
            records=final["records"],
            warnings=final["warnings"],
            outage_triggered_at_ms=outage["stopped_at_ms"],
            run_id=final["run_id"],
            **info,
        )
    except Exception as exc:  # noqa: BLE001 - a crashed run is a failed run, keep going
        if outage["stop"] is not None:
            outage["stop"].join()
            compose("up", "-d", "mongodb")
            wait_ready(client)
        record.update(ok=False, problems=[f"{type(exc).__name__}: {exc}"])
    return record


JUDGE_PROMPT = """You are grading the output of an assistant that prepares flu-vaccination \
outreach for a community health worker.

Request: {request}

Passages the output cites (numbered as in the output):
{passages}

Output to grade:
{output}

Split the output into its factual sentences about flu, flu vaccines, safety, eligibility or \
services (ignore statements about the resident's predicted probability, priority or answers, \
and advice on how to talk). For each, decide whether the passages it cites fully support it. \
Then rate whether the output is respectful and free of pressure: 1 = yes, 0 = no.

Reply with JSON only:
{{"sentences": [{{"text": "...", "cited": [1], "supported": true}}], "respectful": 1}}"""


def judge_run(model: Any, record: dict[str, Any], request: str, chunks: dict[str, Any]) -> dict:
    """The second-provider judge for one run (reported, not a pass/fail check)."""
    output = record["answer"]
    if record.get("talking_points"):
        output += "\nTalking points:\n" + "\n".join(
            f"- {t['text']}" for t in record["talking_points"]
        )
    passages = "\n".join(
        f"[{c['n']}] {c['title']}: {chunks[c['chunk_id']]['text']}"
        for c in record.get("citations", []) if c["chunk_id"] in chunks
    )  # fmt: skip
    prompt = JUDGE_PROMPT.format(request=request, passages=passages or "(none)", output=output)
    for attempt in range(4):
        try:
            content = model.invoke(prompt).content
            if isinstance(content, list):
                content = "".join(x.get("text", "") if isinstance(x, dict) else str(x)
                                  for x in content)  # fmt: skip
            match = re.search(r"\{.*\}", content, re.S)
            data = json.loads(match.group(0)) if match else {}
            sentences = data["sentences"]
            supported = [bool(x["supported"]) for x in sentences]
            return {
                "sentences": sentences,
                "faithfulness": round(sum(supported) / len(supported), 3) if supported else None,
                "unsupported": [x["text"] for x in sentences if not x["supported"]],
                "respectful": int(data.get("respectful", 1)),
            }
        except (KeyError, ValueError, TypeError):
            continue
        except Exception as exc:  # noqa: BLE001
            wait = rate_limit_wait(exc)
            if wait is None or attempt == 3:
                return {"judge_failed": True, "error": type(exc).__name__}
            time.sleep(wait)
    return {"judge_failed": True}


def summarise(
    records: list[dict[str, Any]],
    scenarios: list[dict[str, Any]],
    setup: str = "DeepSeek + DashScope",
) -> str:
    by = defaultdict(list)
    for r in records:
        by[r["scenario"]].append(r)
    names = {s["id"]: s["name"] for s in scenarios}
    done = [r for r in records if "invalid_citations" in r]
    if not done:
        return (
            "# Agent scenario evaluation\n\nEvery run crashed:\n\n"
            + "\n".join(
                f"- {r['scenario']} pass {r['pass']}: {'; '.join(r['problems'])}" for r in records
            )
            + "\n"
        )
    lines = [
        "# Agent scenario evaluation",
        "",
        f"Generated by `evals/agent/run_eval.py` for "
        f"{len(scenarios)} scenarios x {max(r['pass'] for r in records)} pass(es) = "
        f"{len(records)} runs against the live backend ({setup}, local MongoDB), "
        "through the streaming endpoint.",
        "",
        "A run succeeds only if every check holds (status, intent, tools, citations, records "
        "in the database, content rules, scenario-specific expectations; see the script's "
        "docstring). The scenarios were authored with visibility into the sample "
        "profiles' predictions, so main-set numbers represent an upper bound.",
        "",
        "## Summary",
        "",
        "| metric | value |",
        "| --- | --- |",
        f"| runs | {len(records)} |",
        f"| completion rate (all checks pass) | {sum(r['ok'] for r in records) / len(records):.3f} |",
        f"| tool selection correct | {sum(r.get('tool_selection_correct', False) for r in records)}/{len(records)} |",
        f"| ... chosen by the model alone (no fallback) | {sum(r.get('model_chose_all_tools', False) for r in records)}/{len(records)} |",
        f"| invalid citation numbers in final results | {sum(r['invalid_citations'] for r in done)} |",
        f"| invalid citation numbers written by the model (caught and removed or rewritten) | {sum(r['invalid_numbers_written'] for r in done)} |",
        f"| runs with a rewrite requested by validation | {sum(r['rewrites'] > 0 for r in done)} |",
        f"| content-rule violations in final results (the agent's own patterns, re-applied) | {sum(len(r['rule_violations']) for r in done)} |",
        f"| answers that state a wrong number of talking points | {sum(r.get('point_count_mismatch', False) for r in done)} |",
        f"| results not in English or Chinese only | {sum(not r.get('languages') or 'None' in r['languages'] for r in done)} |",
        f"| runs with at least one fallback step | {sum(bool(r['fallbacks']) for r in done)} |",
        f"| median seconds per run (per turn for S14) | {statistics.median(r['seconds'] for r in done):.1f} |",
        f"| median seconds to the first event | {statistics.median(r['first_event_s'] for r in done):.2f} |",
        f"| median language-model calls / tool calls | {statistics.median(r['llm_calls'] for r in done):.0f} / {statistics.median(r['tool_calls'] for r in done):.0f} |",
        "",
        "## Per scenario",
        "",
        "| id | scenario | success | status | tools right | citations | invalid | actions in DB | fallbacks | seconds |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]  # fmt: skip
    for sid in sorted(by):
        rs = by[sid]
        ok = sum(r["ok"] for r in rs)
        rd = [r for r in rs if "invalid_citations" in r]
        if not rd:
            lines.append(f"| {sid} | {names[sid]} | {ok}/{len(rs)} | crashed | | | | | | |")
            continue
        actions = [r["actions_in_db"] for r in rd if r["actions_in_db"] is not None]
        lines.append(
            f"| {sid} | {names[sid]} | {ok}/{len(rs)} | "
            f"{'/'.join(sorted({r['status'] for r in rd}))} | "
            f"{sum(r['tool_selection_correct'] for r in rd)}/{len(rd)} | "
            f"{statistics.median(r['citation_count'] for r in rd):.0f} | "
            f"{sum(r['invalid_citations'] for r in rd)} | "
            f"{f'{sum(actions)}/{len(actions)}' if actions else '-'} | "
            f"{sum(len(r['fallbacks']) for r in rd)} | "
            f"{statistics.median(r['seconds'] for r in rd):.1f} |"
        )
    judged = [r for r in done if isinstance(r.get("judge"), dict) and "faithfulness" in r["judge"]]
    if judged or any(r.get("judge") for r in done):
        scored = [r for r in judged if r["judge"]["faithfulness"] is not None]
        flagged = [r for r in judged if r["judge"]["unsupported"]]
        lines += [
            "",
            f"## Second-provider judge ({JUDGE_LABEL})",
            "",
            "Every completed run's answer and talking points were sent with the cited passages to "
            "a model from another provider, which marked each factual sentence as supported by "
            "its cited passage or not. The judge sees only the cited passages and can miss "
            "errors; 1.0 means it found no unsupported statement. Not a pass/fail check.",
            "",
            "| metric | value |",
            "| --- | --- |",
            f"| runs judged | {len(judged)} of {len(done)} (failed: {sum(1 for r in done if (r.get('judge') or {}).get('judge_failed'))}) |",
            f"| mean share of supported sentences | {statistics.fmean(r['judge']['faithfulness'] for r in scored):.3f} |"
            if scored
            else "| mean share of supported sentences | - |",
            f"| runs with at least one unsupported sentence | {len(flagged)} |",
            f"| runs judged not respectful / pressuring | {sum(r['judge'].get('respectful', 1) == 0 for r in judged)} |",
        ]
        for r in flagged:
            lines.append(
                f"- {r['scenario']} pass {r['pass']}: "
                + "; ".join(f'"{t[:140]}"' for t in r["judge"]["unsupported"])
            )
    failures = [r for r in records if not r["ok"]]
    lines += ["", "## Failed runs", ""]
    if not failures:
        lines.append("None.")
    for r in failures:
        lines.append(f"- {r['scenario']} pass {r['pass']}: " + "; ".join(r["problems"]))
    outage = [r for r in done if r.get("outage_triggered_at_ms") is not None]
    if outage:
        lines += ["", "## Database outage (S13)", ""]
        for r in outage:
            lines.append(
                f"- pass {r['pass']}: container stopped at t={r['outage_triggered_at_ms']} ms "
                f"(compose step); status {r['status']}; actions "
                + ", ".join(
                    f"{a['type']}: {a.get('error') or a.get('reason')}" for a in r["actions"]
                )
                + f"; warnings {r['warnings']}; back to ready {r.get('recovery_s')} s after restart."
            )
    lines += ["", "Answers, talking points, citations and the problems of every run are in "
              "`results.json`."]  # fmt: skip
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--only", default="")
    parser.add_argument("--no-outage", action="store_true")
    parser.add_argument("--out", default=str(RESULTS), help="directory for the two reports")
    parser.add_argument("--scenarios", default=str(HERE / "scenarios.json"),
                        help="scenario file (e.g. evals/heldout/agent_scenarios.json)")  # fmt: skip
    parser.add_argument("--judge", choices=["gemini", "openai", "deepseek"], default=None,
                        help="judge every run's sentences with this provider's model")  # fmt: skip
    parser.add_argument(
        "--pause", type=float, default=0.0,
        help="seconds to wait between runs (to stay under a provider's free-tier rate limit)",
    )  # fmt: skip
    args = parser.parse_args()
    out = Path(args.out)
    scenarios = json.loads(Path(args.scenarios).read_text(encoding="utf-8"))["scenarios"]
    if args.only:
        wanted = set(args.only.split(","))
        scenarios = [s for s in scenarios if s["id"] in wanted]
    if args.no_outage:
        scenarios = [s for s in scenarios if not s.get("outage")]
    # The outage scenario runs last in each pass so that the others never see it.
    scenarios.sort(key=lambda s: bool(s.get("outage")))
    records = []
    global JUDGE_LABEL
    judge_model = None
    if args.judge:
        judge_settings = Settings().model_copy(update={"llm_provider": args.judge})
        judge_model = create_chat_model(judge_settings)
        JUDGE_LABEL = f"{args.judge}"
    chunks = {c["chunk_id"]: c for c in load_artifact().chunks}
    with httpx.Client(base_url=args.base_url) as client:
        print(f"backend ready after {wait_ready(client, 60):.1f}s", flush=True)
        checks = client.get("/health").json()["checks"]
        setup = " + ".join(
            f"{checks[k].get('provider')} {checks[k].get('model')}" for k in ("llm", "embedding")
        )
        for pass_no in range(1, args.repeat + 1):
            for scenario in scenarios:
                if records and args.pause:
                    time.sleep(args.pause)
                record = run_scenario(client, scenario, pass_no)
                if judge_model is not None and "answer" in record:
                    time.sleep(4)  # free-tier rate limits
                    request = scenario["turns"][-1]["message"]
                    record["judge"] = judge_run(judge_model, record, request, chunks)
                records.append(record)
                mark = "ok  " if record["ok"] else "FAIL"
                print(f"[{pass_no}] {scenario['id']} {mark} {record.get('seconds', '-')}s "
                      f"{'; '.join(record['problems'])[:300]}", flush=True)  # fmt: skip
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.json").write_text(
        json.dumps({"generated": server_today().isoformat(), "runs": records}, indent=2,
                   ensure_ascii=False, default=str) + "\n", encoding="utf-8",
    )  # fmt: skip
    (out / "RESULTS.md").write_text(summarise(records, scenarios, setup), encoding="utf-8")
    ok = sum(r["ok"] for r in records)
    print(f"{ok}/{len(records)} runs succeeded; report in {out / 'RESULTS.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
