"""Per-run state shared by the graph's nodes and the tools.

Everything one run accumulates lives here: the trace (every step and tool call,
with timings), the passages retrieved so far (numbered once for the whole run, so
that ``[n]`` means the same passage wherever it appears), the prediction, the
records written and the fallbacks taken. ``emit`` forwards events to the
streaming endpoint as they happen.
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any

from app.rag.retrieval import Passage

Emit = Callable[[dict[str, Any]], None]


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


@dataclass
class RunContext:
    session_id: str
    message: str
    profile_id: str | None = None  # sample profile attached to the request
    answers: dict[str, Any] | None = None  # questionnaire attached to the request
    history: list[dict[str, Any]] = field(default_factory=list)
    emit_event: Emit | None = None
    today: date = field(default_factory=lambda: datetime.now(UTC).date())
    run_id: str = field(default_factory=lambda: new_id("run"))

    started: float = field(default_factory=time.perf_counter)
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    trace: list[dict[str, Any]] = field(default_factory=list)
    passages: list[Passage] = field(default_factory=list)  # passage n is passages[n - 1]
    passage_tags: list[dict[str, Any]] = field(default_factory=list)  # per passage
    searches: list[dict[str, Any]] = field(default_factory=list)
    prediction: dict[str, Any] | None = None
    prediction_error: str | None = None
    prediction_profile_id: str | None = None  # profile actually scored
    plan: dict[str, Any] | None = None  # the corrected RequestPlan
    # The language the user asked for when it is not English or Chinese.
    unsupported_language: str | None = None
    result: dict[str, Any] | None = None  # the checked composition (guardrails.clean)
    validation_history: list[dict[str, Any]] = field(default_factory=list)
    plan_record: dict[str, Any] | None = None
    task_record: dict[str, Any] | None = None
    # A correction of the follow-up booked earlier in this conversation:
    # the earlier open task and plan this run replaces, and the outcome of updating them.
    replaces_task: dict[str, Any] | None = None
    replacement: dict[str, Any] | None = None
    replaces_plan: dict[str, Any] | None = None
    plan_replacement: dict[str, Any] | None = None
    files: list[dict[str, Any]] = field(default_factory=list)  # generated files
    actions: list[dict[str, Any]] = field(default_factory=list)
    fallbacks: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: list[dict[str, Any]] = field(default_factory=list)
    llm_calls: int = 0
    # Tokens the provider reported for this run's model calls; 0 if not reported.
    input_tokens: int = 0
    output_tokens: int = 0
    tool_calls: int = 0

    @property
    def resident_key(self) -> str | None:
        """Who this run is about: the sample profile, or a digest of the attached
        questionnaire (so that two turns about the same answers can be matched)."""
        if self.answers is not None:
            canonical = json.dumps(self.answers, sort_keys=True, default=str)
            return "answers:" + hashlib.sha1(canonical.encode("utf-8")).hexdigest()[:16]
        profile = self.prediction_profile_id or self.profile_id
        return f"profile:{profile}" if profile else None

    # -- events ---------------------------------------------------------------------

    def elapsed_ms(self) -> int:
        return int((time.perf_counter() - self.started) * 1000)

    def emit(self, event: str, **data: Any) -> dict[str, Any]:
        """Record an event in the trace and stream it. ``token`` events are streamed
        only (the final answer holds the same text)."""
        payload = {"type": event, "t_ms": self.elapsed_ms(), **data}
        if event != "token":
            self.trace.append(payload)
        if self.emit_event is not None:
            self.emit_event(payload)
        return payload

    def step(self, node: str, label: str, **data: Any) -> None:
        self.emit("step", node=node, label=label, **data)

    def error(self, code: str, message: str, *, fatal: bool = False) -> None:
        self.errors.append({"code": code, "message": message, "fatal": fatal})
        self.emit("error", code=code, message=message, fatal=fatal)

    def fallback(self, what: str) -> None:
        self.fallbacks.append(what)
        self.step("ensure", "Fallback: " + what, fallback=True)

    # -- passages -------------------------------------------------------------------

    def add_passages(
        self, passages: list[Passage], *, barrier_code: str | None, evidence: str, query: str
    ) -> list[tuple[int, Passage]]:
        """Register passages under run-wide numbers; a passage found twice keeps the
        number it got first. Returns ``(n, passage)`` pairs in result order."""
        index = {p.chunk_id: i + 1 for i, p in enumerate(self.passages)}
        out = []
        for passage in passages:
            n = index.get(passage.chunk_id)
            if n is None:
                self.passages.append(passage)
                self.passage_tags.append({"barrier_codes": [], "evidence": [], "queries": []})
                n = len(self.passages)
                index[passage.chunk_id] = n
            tags = self.passage_tags[n - 1]
            if barrier_code and barrier_code not in tags["barrier_codes"]:
                tags["barrier_codes"].append(barrier_code)
            if evidence not in tags["evidence"]:
                tags["evidence"].append(evidence)
            tags["queries"].append(query)
            out.append((n, passage))
        return out

    def searched(self, barrier_code: str | None, evidence: str) -> bool:
        """True if a search for this barrier and kind of evidence returned passages."""
        return any(
            s["ok"] and s["passages"] and s["barrier_code"] == barrier_code
            and s["evidence"] == evidence
            for s in self.searches
        )  # fmt: skip
