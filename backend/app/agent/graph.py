"""The agent's LangGraph state graph.

    START -> understand -+-> research <-> tools          (model-driven tool loop)
                         |      |
                         |      v
                         |    ensure -> compose <-> validate -+-> act <-> act_tools
                         |                                    |      |
                         +------------------------------------+------+--> finish -> END

Reliability measures: bounded loops (tool calls, rounds, and a timeout per model
call and per run); tool failures are reported, never raised; structured output is
validated and rewritten once; every citation is checked; the ``ensure`` step and the
action fallback run the fixed sequence when the model does not, so a request is
always completed; retrieved text is passed as data and the prompts say so.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections.abc import Awaitable, Callable
from datetime import date, timedelta
from typing import Any, TypedDict

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from pydantic import ValidationError

from app.agent import guardrails, prompts
from app.agent.context import RunContext
from app.agent.dates import resolve_requested_due_date
from app.agent.schemas import (
    ACTION_NAMES,
    ACTION_TOOLS,
    CALENDAR_TOOL,
    CANCEL_TASK_ACTION,
    CREATE_TASK_TOOL,
    INTENTS_NEEDING_RESIDENT,
    KNOWLEDGE_TOOLS,
    PDF_TOOL,
    PREDICT_TOOL,
    RESEARCH_TOOLS,
    SAVE_PLAN_TOOL,
    SEARCH_TOOL,
    SUPERSEDE_PLAN_ACTION,
    TOOL_ARGS,
    CalendarArgs,
    ComposedAnswer,
    CreateTaskArgs,
    PdfBriefArgs,
    RequestPlan,
    SavePlanArgs,
)
from app.agent.tools import AgentTools, looks_non_english
from app.core.providers import TRANSIENT_ERRORS, rate_limit_reason, rate_limit_wait
from app.rag.qa import abstain_message, snippet

logger = logging.getLogger("vaxreach.agent")

MAX_TOOL_CALLS = 10  # research tools per run
MAX_RESEARCH_ROUNDS = 6
MAX_ACT_ROUNDS = 4  # save plan + task, then the two files, plus one retry
MAX_COMPOSE_ATTEMPTS = 2  # the first draft and one rewrite
SHORT_PATH_POINTS = 2  # talking points for a resident likely to vaccinate
MAX_POINTS_REQUESTED = 10  # a larger "points_requested" from the plan step is ignored
LLM_TIMEOUT_S = 60.0
LLM_RETRY_WAIT_S = 3.0  # before the one extra attempt after a connection error
LLM_RETRY_IF_FAILED_WITHIN_S = 15.0  # only a quick failure is retried
LLM_RATE_LIMIT_MAX_WAIT_S = 30.0  # a longer rate-limit wait is not waited out in a run
# Follow-up due in this many days when the user gave no date, by priority.
FOLLOW_UP_DAYS = {"high_priority": 3, "medium_priority": 7, "low_priority": 14}
# Barriers whose evidence the ensure step completes (the two strongest).
TARGET_BARRIERS = 2
# Query for "how to talk about it" per barrier, used when the model did not search.
COMMUNICATION_QUERIES = {
    "doubts_effectiveness": "how to respond when someone doubts that the flu vaccine works",
    "low_perceived_risk": "talking with someone who feels they do not need a flu vaccine",
    "fears_side_effects": "how to address worries about flu vaccine side effects",
    "no_doctor_recommendation": "how to make a strong flu vaccine recommendation",
    "access_barrier": "helping people find where to get a flu vaccine",
}
# A passage that says vaccination is still worth it later in the season, so that
# "get it now" advice can cite it.
TIMING_PASSAGE = re.compile(
    r"throughout the (influenza |flu )?season|as long as (influenza |flu )?viruses are "
    r"circulating|still be (beneficial|protective)",
    re.I,
)
TIMING_QUERY = (
    "is it too late to get a flu vaccine: vaccination should continue throughout the flu "
    "season as long as influenza viruses are circulating"
)
# The user asked for more talking points than the plan gives: one sentence on why,
# without a number (the answer never counts the points).
FEWER_POINTS_NOTE = {
    "likely": {
        "English": "This resident is already likely to vaccinate, so the plan keeps to a short "
        "reminder with fewer talking points than you asked for.",
        "Chinese": "这位居民本来就很可能接种，所以计划只做简短提醒，要点比你要求的少。",
    },
    "unsupported": {
        "English": "There are fewer talking points than you asked for: points the guidance "
        "documents could not back up were left out.",
        "Chinese": "要点比你要求的少：没有资料依据的要点已删去。",
    },
    "evidence": {
        "English": "There are fewer talking points than you asked for: the guidance found for "
        "this resident's barriers supports only these.",
        "Chinese": "要点比你要求的少：针对这位居民的阻碍找到的资料只支持这些要点。",
    },
}

NEEDS_RESIDENT = (
    "To assess a resident I need their questionnaire answers or a sample profile ID (for "
    "example P-001). Attach one and ask again."
)
OUT_OF_SCOPE = (
    "I can't help with that. I can assess a resident's likelihood of getting the seasonal "
    "flu vaccine, prepare an outreach plan with cited guidance, and answer questions about "
    "flu vaccination. For diagnosis or treatment, please refer the person to a doctor."
)
DISCLAIMER = (
    "Decision support for outreach workers, based on a statistical model and public-health "
    "guidance. Not a diagnosis and not medical advice: whether a person should be "
    "vaccinated is for their doctor or vaccination provider to decide."
)


class AgentState(TypedDict, total=False):
    plan: dict[str, Any]
    research_messages: list[BaseMessage]
    research_rounds: int
    research_done: bool
    composed: dict[str, Any] | None
    compose_attempts: int
    problems: list[str]
    result: dict[str, Any] | None
    next: str
    act_messages: list[BaseMessage]
    act_rounds: int
    act_done: bool
    final: dict[str, Any]


def _usage(out: Any) -> dict[str, int] | None:
    """Input and output tokens of one model reply, when the provider reported them."""
    message = out.get("raw") if isinstance(out, dict) else out
    meta = getattr(message, "usage_metadata", None)
    if not meta:
        return None
    return {"input": int(meta.get("input_tokens", 0)), "output": int(meta.get("output_tokens", 0))}


def _ctx(config: RunnableConfig) -> RunContext:
    return config["configurable"]["ctx"]


def _summary(result: dict[str, Any]) -> str:
    """One line for the trace."""
    if not result.get("ok"):
        return f"failed: {result.get('error')}"
    if "prediction" in result:
        p = result["prediction"]
        return (
            f"probability {p['probability']:.2f}, {p['label']}, {p['risk_tier']}; "
            f"barriers {', '.join(p['barriers'])}"
        )
    if "passages" in result:
        ns = [str(x["n"]) for x in result["passages"]]
        return f"{len(ns)} passage(s): [{'], ['.join(ns)}]" if ns else "no relevant passage"
    if "plan_id" in result:
        return f"saved plan {result['plan_id']}"
    if "task_id" in result:
        extra = (
            f" (date adjusted to {result['date_adjusted']['to']})"
            if result.get("date_adjusted")
            else ""
        )
        return f"created task {result['task_id']}{extra}"
    if "file_id" in result:
        return f"generated {result['filename']} ({result['size']} bytes)"
    return "ok"


class AgentGraph:
    """Nodes of the graph, bound to a chat model and the tools.

    ``profile_exists`` answers whether a sample profile ID is known (database, or
    the bundled copy when the database is down).
    """

    def __init__(
        self,
        llm: Any,
        tools: AgentTools,
        profile_exists: Callable[[str], Awaitable[bool]],
    ) -> None:
        self.llm = llm
        self.tools = tools
        self.profile_exists = profile_exists
        self.hints = {code: b["retrieval_hints"] for code, b in tools.barriers.items()}
        self.graph = self._build()

    # -- the graph --------------------------------------------------------------------

    def _build(self) -> Any:
        g = StateGraph(AgentState)
        g.add_node("understand", self.understand)
        g.add_node("research", self.research)
        g.add_node("tools", self.run_tools)
        g.add_node("ensure", self.ensure)
        g.add_node("compose", self.compose)
        g.add_node("validate", self.validate)
        g.add_node("act", self.act)
        g.add_node("act_tools", self.run_act_tools)
        g.add_node("finish", self.finish)
        g.add_edge(START, "understand")
        g.add_conditional_edges(
            "understand", self._after_understand, {"research": "research", "finish": "finish"}
        )
        g.add_conditional_edges(
            "research", lambda s: "ensure" if s.get("research_done") else "tools",
            {"tools": "tools", "ensure": "ensure"},
        )  # fmt: skip
        g.add_edge("tools", "research")
        g.add_edge("ensure", "compose")
        g.add_edge("compose", "validate")
        g.add_conditional_edges(
            "validate", lambda s: s["next"],
            {"compose": "compose", "act": "act", "finish": "finish"},
        )  # fmt: skip
        g.add_conditional_edges(
            "act", lambda s: "finish" if s.get("act_done") else "act_tools",
            {"act_tools": "act_tools", "finish": "finish"},
        )  # fmt: skip
        g.add_edge("act_tools", "act")
        g.add_edge("finish", END)
        return g.compile()

    def mermaid(self) -> str:
        return self.graph.get_graph().draw_mermaid()

    @staticmethod
    def _after_understand(state: AgentState) -> str:
        intent = state["plan"]["intent"]
        return "finish" if intent in ("needs_information", "out_of_scope") else "research"

    async def _llm(self, ctx: RunContext, node: str, runnable: Any, messages: list) -> Any:
        """One model call, bounded by ``LLM_TIMEOUT_S``.

        A connection error that came quickly (the provider could not be reached;
        the client library has already retried twice within about a second) gets
        one more attempt after ``LLM_RETRY_WAIT_S`` seconds, which rides out a short
        network drop. A rate-limit answer (429, e.g. Gemini's free tier) gets one more
        attempt after the wait the provider asks for, if that is at most
        ``LLM_RATE_LIMIT_MAX_WAIT_S``.
        Not retried: other errors the provider returned (4xx, they would fail
        again), and any failure that took longer than ``LLM_RETRY_IF_FAILED_WITHIN_S``
        (a hung connection or the per-call limit), since a second long wait would
        overrun the run's time limit.
        """
        for attempt in (1, 2):
            ctx.llm_calls += 1
            started = time.perf_counter()
            entry: dict[str, Any] = {"type": "llm_call", "node": node}
            if attempt > 1:
                entry["attempt"] = attempt
            try:
                out = await asyncio.wait_for(runnable.ainvoke(messages), timeout=LLM_TIMEOUT_S)
                usage = _usage(out)
                if usage:
                    entry["tokens"] = usage
                    ctx.input_tokens += usage["input"]
                    ctx.output_tokens += usage["output"]
                return out
            except Exception as exc:
                entry["error"] = type(exc).__name__
                wait = self._retry_wait(exc, time.perf_counter() - started)
                if attempt > 1 or wait is None:
                    raise
                logger.warning(
                    "language model call failed in %s (%s); retrying in %.0f s%s",
                    node, entry["error"], wait,
                    # retried and not a connection error: a rate limit, say which
                    "" if isinstance(exc, TRANSIENT_ERRORS) else f": {rate_limit_reason(exc)}",
                )  # fmt: skip
            finally:
                ctx.trace.append(
                    {**entry, "t_ms": ctx.elapsed_ms(),
                     "ms": int((time.perf_counter() - started) * 1000)}
                )  # fmt: skip
            await asyncio.sleep(wait)
        raise AssertionError("unreachable")  # pragma: no cover

    @staticmethod
    def _retry_wait(exc: BaseException, took_s: float) -> float | None:
        """Seconds to wait before the one extra attempt, or None for "do not retry"."""
        if isinstance(exc, TRANSIENT_ERRORS):
            return LLM_RETRY_WAIT_S if took_s < LLM_RETRY_IF_FAILED_WITHIN_S else None
        delay = rate_limit_wait(exc)
        if delay is not None and delay <= LLM_RATE_LIMIT_MAX_WAIT_S:
            return delay
        return None

    def _llm_failed(self, ctx: RunContext, node: str, exc: BaseException) -> None:
        kind = "timeout" if isinstance(exc, asyncio.TimeoutError) else type(exc).__name__
        logger.warning("language model call failed in %s: %s", node, kind)
        ctx.error("llm_error", f"The language model call failed in the {node} step ({kind}).")

    # -- understand -------------------------------------------------------------------

    async def understand(self, state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        ctx = _ctx(config)
        ctx.step("understand", "Reading the request")
        if ctx.answers is not None:
            attached = "a questionnaire with the resident's answers"
        elif ctx.profile_id:
            attached = f"sample profile {ctx.profile_id}"
        else:
            attached = "none"
        messages = [
            SystemMessage(prompts.UNDERSTAND),
            HumanMessage(
                f"Today: {ctx.today.strftime('%A')} {ctx.today.isoformat()}\n"
                f"Resident attached: {attached}\n"
                f"Recent conversation:\n{prompts.history_text(ctx.history)}\n\n"
                f"Request:\n<<<\n{ctx.message}\n>>>"
            ),
        ]
        structured = self.llm.with_structured_output(
            RequestPlan, method="function_calling", include_raw=True
        )
        plan: RequestPlan | None = None
        for _ in range(2):
            try:
                out = await self._llm(ctx, "understand", structured, messages)
            except Exception as exc:  # noqa: BLE001
                self._llm_failed(ctx, "understand", exc)
                break
            plan = out.get("parsed")
            if plan is not None:
                break
        if plan is None:
            plan = self._default_plan(ctx)
            ctx.fallback(f"planning by the model failed; default plan: {plan.intent}")
        plan = await self._correct(ctx, plan)
        ctx.plan = plan.model_dump()
        ctx.step("understand", plan.summary, plan=ctx.plan)
        return {"plan": ctx.plan}

    @staticmethod
    def _default_plan(ctx: RunContext) -> RequestPlan:
        if ctx.answers is not None or ctx.profile_id:
            return RequestPlan(
                intent="outreach_plan",
                summary="Prepare an outreach plan for the attached resident.",
                save_actions=True,
            )
        queries = [] if looks_non_english(ctx.message) else [ctx.message[:300]]
        return RequestPlan(
            intent="knowledge_question",
            summary="Answer the question from the knowledge base.",
            search_queries=queries,
        )

    async def _correct(self, ctx: RunContext, plan: RequestPlan) -> RequestPlan:
        """Deterministic checks on the model's plan."""
        updates: dict[str, Any] = {}
        attached = ctx.answers is not None or ctx.profile_id
        if plan.profile_id and not attached:
            if await self.profile_exists(plan.profile_id):
                ctx.profile_id = plan.profile_id
                attached = True
            elif plan.intent in INTENTS_NEEDING_RESIDENT:
                updates = {
                    "intent": "needs_information",
                    "reply": f"There is no sample profile {plan.profile_id!r}. {NEEDS_RESIDENT}",
                }
        if plan.intent in INTENTS_NEEDING_RESIDENT and not attached and not updates:
            updates = {"intent": "needs_information", "reply": plan.reply or NEEDS_RESIDENT}
        intent = updates.get("intent", plan.intent)
        if intent != "outreach_plan":
            updates["save_actions"] = False
        if plan.points_requested is not None and (
            intent != "outreach_plan" or not 1 <= plan.points_requested <= MAX_POINTS_REQUESTED
        ):
            updates["points_requested"] = None
        if plan.replaces_earlier_follow_up:
            # The model says this corrects the earlier follow-up; the code checks that
            # there is one to replace: booked in this conversation, still open, and for
            # the same resident.
            saves = updates.get("save_actions", plan.save_actions)
            task, why = (None, "nothing is saved in this run")
            if intent == "outreach_plan" and saves:
                task, why = await self.tools.earlier_open_task(ctx)
            if task is None:
                updates["replaces_earlier_follow_up"] = False
                ctx.step("understand", f"No earlier follow-up to replace: {why}")
            else:
                ctx.replaces_task = task
                earlier_plan, _ = await self.tools.earlier_open_plan(ctx)
                if earlier_plan is not None:
                    ctx.replaces_plan = earlier_plan
                step_extra: dict[str, Any] = {"replaces_task": task["id"]}
                if earlier_plan is not None:
                    step_extra["replaces_plan"] = earlier_plan["id"]
                ctx.step(
                    "understand",
                    f"Correcting the follow-up booked earlier ({task['owner']}, due "
                    f"{task['due_date']}): it will be replaced by a new task",
                    **step_extra,
                )
        language, supported = guardrails.supported_language(plan.reply_language)
        if language != plan.reply_language:
            updates["reply_language"] = language
        if not supported:
            # Replies are in English or Chinese only (the content rules are checked in
            # those two languages); another language gets an English reply and a note.
            ctx.unsupported_language = plan.reply_language
            ctx.warnings.append("language_not_supported")
            reply = updates.get("reply", plan.reply)
            if reply and not guardrails.written_in(reply, "English"):
                updates["reply"] = (
                    NEEDS_RESIDENT
                    if intent == "needs_information"
                    else (OUT_OF_SCOPE if intent == "out_of_scope" else None)
                )
        if intent == "needs_information" and not (updates.get("reply") or plan.reply):
            updates["reply"] = NEEDS_RESIDENT
        if intent == "out_of_scope" and not plan.reply:
            updates["reply"] = OUT_OF_SCOPE
        if updates:
            ctx.step("understand", "Plan adjusted", adjustments=sorted(updates))
        return plan.model_copy(update=updates)

    # -- research loop ----------------------------------------------------------------

    def _research_messages(self, ctx: RunContext, plan: dict[str, Any]) -> list[BaseMessage]:
        hints = "\n".join(f"- {code}: " + "; ".join(h) for code, h in self.hints.items())
        resident = (
            "a questionnaire is attached" if ctx.answers is not None
            else f"sample profile {ctx.profile_id}" if ctx.profile_id else "none"
        )  # fmt: skip
        system = prompts.RESEARCH.format(
            plan=prompts.compact(
                {
                    k: plan[k]
                    for k in (
                        "intent",
                        "summary",
                        "search_queries",
                        "reply_language",
                        "wants_communication_advice",
                    )
                }  # fmt: skip
            ),
            max_tools=MAX_TOOL_CALLS,
            hints=hints,
        )
        return [
            SystemMessage(system),
            HumanMessage(f"Resident: {resident}\n\nRequest:\n<<<\n{ctx.message}\n>>>"),
        ]

    async def research(self, state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        ctx = _ctx(config)
        plan = state["plan"]
        messages = state.get("research_messages") or self._research_messages(ctx, plan)
        rounds = state.get("research_rounds", 0)
        if rounds >= MAX_RESEARCH_ROUNDS or ctx.tool_calls >= MAX_TOOL_CALLS:
            ctx.step("research", "Step limit reached")
            return {"research_done": True}
        if rounds == 0:
            ctx.step("research", "Deciding which tools to call")
        tools = KNOWLEDGE_TOOLS if plan["intent"] == "knowledge_question" else RESEARCH_TOOLS
        try:
            ai = await self._llm(ctx, "research", self.llm.bind_tools(tools), messages)
        except Exception as exc:  # noqa: BLE001
            self._llm_failed(ctx, "research", exc)
            return {"research_done": True}
        done = not getattr(ai, "tool_calls", None)
        return {
            "research_messages": [*messages, ai],
            "research_rounds": rounds + 1,
            "research_done": done,
        }

    async def _execute(
        self, ctx: RunContext, call: dict[str, Any], allowed: set[str], node: str
    ) -> tuple[str, dict[str, Any]]:
        """Run one tool call; returns the tool message content and the result."""
        name, call_id = call.get("name"), call.get("id")
        ctx.tool_calls += 1
        ctx.emit("tool_call", node=node, id=call_id, name=name, args=call.get("args", {}))
        started = time.perf_counter()
        result: dict[str, Any]
        if name not in allowed:
            result = {"ok": False, "error": f"Tool {name!r} is not available in this step."}
        else:
            try:
                args = TOOL_ARGS[name].model_validate(call.get("args") or {})
            except ValidationError as exc:
                problems = "; ".join(
                    f"{'.'.join(str(x) for x in e['loc'])}: {e['msg']}" for e in exc.errors()
                )
                result = {"ok": False, "error": f"Invalid arguments: {problems}"}
            else:
                result = await self._dispatch(ctx, name, args)
        ms = int((time.perf_counter() - started) * 1000)
        extra: dict[str, Any] = {}
        if result.get("ok") and "passages" in result:
            extra["passages"] = result["passages"]
        if result.get("ok") and name == PREDICT_TOOL and ctx.prediction is not None:
            # The prediction itself, in the shape of the final result, so the client
            # can show it about two seconds into the run instead of at the end.
            extra["risk_assessment"] = risk_assessment(ctx)
            extra["barriers"] = ctx.prediction.get("barrier_details", [])
        ctx.emit(
            "tool_result", node=node, id=call_id, name=name, ok=result.get("ok", False),
            ms=ms, summary=_summary(result), **extra,
        )  # fmt: skip
        if name == SEARCH_TOOL:
            content = AgentTools.search_message(result)
        elif name == PREDICT_TOOL and result.get("ok"):
            content = prompts.compact({"ok": True, **result["for_model"]})
        else:
            content = prompts.compact({k: v for k, v in result.items() if k != "for_model"})
        return content, result

    async def _dispatch(self, ctx: RunContext, name: str, args: Any) -> dict[str, Any]:
        if name == PREDICT_TOOL:
            if ctx.prediction is not None:
                # Called again: answer from the first call instead of scoring (and
                # storing) the same resident twice.
                return {"ok": True, "error": None, "prediction": ctx.prediction,
                        "for_model": self.tools.prediction_brief(ctx.prediction),
                        "note": "already predicted in this run"}  # fmt: skip
            return await self.tools.predict(ctx, args)
        if name == SEARCH_TOOL:
            return await self.tools.search(ctx, args)
        if name == SAVE_PLAN_TOOL:
            return await self.tools.save_plan(ctx, args, ctx.result)
        if name == CREATE_TASK_TOOL:
            return await self.tools.create_task(ctx, args)
        if name == PDF_TOOL:
            return await self.tools.create_pdf(ctx, args)
        return await self.tools.create_calendar(ctx, args)

    async def run_tools(self, state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        ctx = _ctx(config)
        ai: AIMessage = state["research_messages"][-1]
        replies: list[BaseMessage] = []
        for call in ai.tool_calls:
            if ctx.tool_calls >= MAX_TOOL_CALLS:
                content = prompts.compact({"ok": False, "error": "Tool call limit reached."})
            else:
                content, _ = await self._execute(ctx, call, {PREDICT_TOOL, SEARCH_TOOL}, "tools")
            replies.append(ToolMessage(content=content, tool_call_id=call["id"], name=call["name"]))
        return {"research_messages": [*state["research_messages"], *replies]}

    # -- ensure: deterministic completion ---------------------------------------------

    def target_barriers(self, prediction: dict[str, Any]) -> list[str]:
        if prediction["label"] == "likely_to_vaccinate":
            return ["needs_reminder"]
        return list(prediction["barriers"][:TARGET_BARRIERS])

    async def ensure(self, state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        ctx = _ctx(config)
        plan = state["plan"]
        intent = plan["intent"]
        if intent in INTENTS_NEEDING_RESIDENT and ctx.prediction is None:
            ctx.fallback("the model did not obtain a prediction; calling the prediction tool")
            call = {"id": "fallback-predict", "name": PREDICT_TOOL, "args": {}}
            await self._execute(ctx, call, {PREDICT_TOOL}, "ensure")
        if intent == "outreach_plan" and ctx.prediction is not None:
            for code in self.target_barriers(ctx.prediction):
                hints = self.hints.get(code, [])
                if not ctx.searched(code, "facts") and hints:
                    ctx.fallback(f"no fact search for {code}; searching with its hint")
                    await self._fallback_search(ctx, hints[0], code, "facts")
                if code == "needs_reminder":
                    if len(ctx.passages) < 2 and len(hints) > 2:
                        await self._fallback_search(ctx, hints[2], code, "facts")
                elif not ctx.searched(code, "communication"):
                    ctx.fallback(f"no communication search for {code}")
                    await self._fallback_search(ctx, COMMUNICATION_QUERIES[code], code,
                                                "communication")  # fmt: skip
        if (
            intent == "outreach_plan"
            and ctx.prediction is not None
            and not any(TIMING_PASSAGE.search(p.text) for p in ctx.passages)
        ):
            # Every plan says when to get vaccinated, and that advice needs a passage to
            # cite. A planned step, not a fallback. The timing passages (ACIP, CDC
            # clinical guidance) carry the needs_reminder tag.
            ctx.step("ensure", "Adding the guidance on when to get vaccinated")
            await self._fallback_search(ctx, TIMING_QUERY, "needs_reminder", "facts")
        if intent == "knowledge_question" and not any(s["ok"] for s in ctx.searches):
            queries = [q for q in plan.get("search_queries", []) if not looks_non_english(q)]
            if queries:
                ctx.fallback("the model did not search; using the planned queries")
            for q in queries[:3]:
                await self._fallback_search(ctx, q, None, "facts")
        if (
            intent == "knowledge_question"
            and plan.get("wants_communication_advice")
            and not ctx.searched(None, "communication")
            and not any(s["ok"] and s["evidence"] == "communication" for s in ctx.searches)
        ):
            # "How do I respond to ...": facts alone do not say how to talk about it.
            english = [q for q in plan.get("search_queries", []) if not looks_non_english(q)]
            query = english[0] if english else None
            if query is None and not looks_non_english(ctx.message):
                query = ctx.message[:300]
            if query:
                ctx.fallback("no communication evidence for a how-to-respond question")
                await self._fallback_search(ctx, query, None, "communication")
        ctx.step(
            "ensure", "Evidence ready",
            prediction=ctx.prediction is not None, passages=len(ctx.passages),
        )  # fmt: skip
        return {}

    async def _fallback_search(
        self, ctx: RunContext, query: str, code: str | None, evidence: str
    ) -> None:
        args = {"query": query, "evidence": evidence, "top_k": 4}
        if code:
            args["barrier_code"] = code
        call = {"id": f"fallback-search-{len(ctx.searches)}", "name": SEARCH_TOOL, "args": args}
        await self._execute(ctx, call, {SEARCH_TOOL}, "ensure")

    # -- compose and validate ---------------------------------------------------------

    def _evidence_block(self, ctx: RunContext) -> str:
        if not ctx.passages:
            return "(no passages were retrieved)"
        blocks = []
        for n, (p, tags) in enumerate(zip(ctx.passages, ctx.passage_tags, strict=True), 1):
            section = f" - {p.section}" if p.section else ""
            found = ", ".join(f"{code or 'general'}" for code in (tags["barrier_codes"] or [None]))
            blocks.append(
                f"[{n}] {p.title} ({p.publisher}){section}\n"
                f"(found for: {found}; {'/'.join(tags['evidence'])})\n{p.text}"
            )
        return "\n\n".join(blocks)

    def _compose_messages(self, ctx: RunContext, state: AgentState) -> list[BaseMessage]:
        plan = state["plan"]
        prediction = (
            prompts.compact(self.tools.prediction_brief(ctx.prediction))
            if ctx.prediction
            else f"none ({ctx.prediction_error})"
            if ctx.prediction_error
            else "none"
        )
        # Without the date the model times its advice from memory ("send a reminder in
        # September or early October") even in late autumn.
        body = (
            f"Today: {ctx.today.strftime('%A')} {ctx.today.isoformat()}\n\n"
            f"Request:\n<<<\n{ctx.message}\n>>>\n\nIntent: {plan['intent']}\n"
            f"Recent conversation:\n{prompts.history_text(ctx.history)}\n\n"
            f"Resident prediction: {prediction}\n\n"
            f"Passages:\n{self._evidence_block(ctx)}"
        )
        if plan.get("points_requested"):
            body += (
                f"\n\nThe user asked for {plan['points_requested']} talking points: give that "
                "many if the passages support them (on the short path for a resident likely to "
                "vaccinate, at most two). Do not mention the number in the answer; if there "
                "are fewer, the system adds a sentence saying why."
            )
        if ctx.replaces_task:
            old = ctx.replaces_task
            body += (
                "\n\nFollow-up: the user is correcting the follow-up booked earlier in this "
                f"conversation ({old['owner']}, due {old['due_date']}). Do not write that the "
                "follow-up or task was updated, changed, moved or rescheduled, and do not "
                "describe saving or cancelling anything: after this step the system creates "
                "the new task, cancels the earlier one and adds one sentence saying so. "
                "recommended_actions may name the new owner and day."
            )
        messages: list[BaseMessage] = [
            SystemMessage(prompts.COMPOSE.format(language=plan.get("reply_language") or "English")),
            HumanMessage(body),
        ]
        if state.get("problems") and state.get("composed"):
            messages.append(
                HumanMessage(
                    "Your previous result:\n"
                    + prompts.compact(state["composed"])
                    + "\n\nIt has these problems:\n- "
                    + "\n- ".join(state["problems"])
                    + "\n\nCall ComposedAnswer again with a corrected result."
                )
            )
        elif state.get("problems"):
            # The previous reply could not be parsed at all: say why.
            messages.append(
                HumanMessage(
                    "Your previous reply could not be used: "
                    + "; ".join(state["problems"])
                    + ". Call ComposedAnswer once, within the length limits of its fields."
                )
            )
        return messages

    async def compose(self, state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        ctx = _ctx(config)
        attempt = state.get("compose_attempts", 0) + 1
        ctx.step("compose", "Writing the result" if attempt == 1 else "Rewriting the result")
        structured = self.llm.with_structured_output(
            ComposedAnswer, method="function_calling", include_raw=True
        )
        # A rewrite that fails must not throw away the earlier draft: validation then
        # cleans that draft (removing what breaks the rules) instead of giving up.
        previous = state.get("composed")
        try:
            out = await self._llm(ctx, "compose", structured, self._compose_messages(ctx, state))
        except Exception as exc:  # noqa: BLE001
            self._llm_failed(ctx, "compose", exc)
            return {"composed": previous, "compose_attempts": MAX_COMPOSE_ATTEMPTS}
        composed: ComposedAnswer | None = out.get("parsed")
        if composed is None:
            error = out.get("parsing_error")
            detail = f": {' '.join(str(error).split())[:300]}" if error else ""
            ctx.error("invalid_output", "The model's result did not match the expected format.")
            problems = [
                "The result must be one ComposedAnswer call that matches its schema" + detail
            ]
            if previous is not None:
                return {"composed": previous, "compose_attempts": MAX_COMPOSE_ATTEMPTS,
                        "problems": problems}  # fmt: skip
            return {"composed": None, "compose_attempts": attempt, "problems": problems}
        return {"composed": composed.model_dump(), "compose_attempts": attempt}

    async def validate(self, state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        ctx = _ctx(config)
        plan = state["plan"]
        intent = plan["intent"]
        attempts = state.get("compose_attempts", 1)
        if state.get("composed") is None:
            if attempts < MAX_COMPOSE_ATTEMPTS:
                return {"next": "compose"}
            ctx.fallback("no usable result from the model; returning the evidence found")
            result = self._fallback_result(ctx, plan)
            ctx.result = result
            return {"result": result, "next": "finish"}
        composed = ComposedAnswer.model_validate(state["composed"])
        dropped = 0
        if intent != "outreach_plan" and composed.talking_points:
            # Talking points belong to an outreach plan only; an assessment or a knowledge
            # answer says what it has to say in the answer.
            dropped = len(composed.talking_points)
            composed = composed.model_copy(update={"talking_points": []})
        likely = (ctx.prediction or {}).get("label") == "likely_to_vaccinate"
        max_points = SHORT_PATH_POINTS if intent == "outreach_plan" and likely else None
        language = plan.get("reply_language") or "English"
        problems = guardrails.check(composed, ctx.passages, intent, max_points=max_points)
        problems += guardrails.language_problems(composed, language)
        if intent == "outreach_plan":
            problems += guardrails.point_count_problems(composed)
        ctx.validation_history.append({"attempt": attempts, "problems": problems})
        if problems and attempts < MAX_COMPOSE_ATTEMPTS:
            ctx.step("validate", f"{len(problems)} problem(s) found; asking for a rewrite",
                     problems=problems)  # fmt: skip
            return {"problems": problems, "next": "compose"}
        if max_points is not None and len(composed.talking_points) > max_points:
            dropped += len(composed.talking_points) - max_points
            composed = composed.model_copy(
                update={"talking_points": composed.talking_points[:max_points]}
            )
        result = guardrails.clean(composed, ctx.passages, language=language)
        # Points removed above or by the cleaning must not leave "the two talking points
        # below" next to one point.
        result["answer"], count_fixed = guardrails.reconcile_point_count(
            result["answer"], len(result["talking_points"])
        )
        result["validation"]["point_count_fixed"] = count_fixed
        asked = plan.get("points_requested") if intent == "outreach_plan" else None
        given = len(result["talking_points"])
        result["validation"]["fewer_points_explained"] = False
        if asked and 0 < given < asked:
            if likely:
                reason = "likely"
            elif result["validation"]["ungrounded_points"]:
                reason = "unsupported"
            else:
                reason = "evidence"
            note = FEWER_POINTS_NOTE[reason]["Chinese" if language == "Chinese" else "English"]
            result["answer"] = f"{result['answer']} {note}".strip()
            result["validation"]["fewer_points_explained"] = True
        result["validation"]["language_ok"] = all(
            guardrails.written_in(t, language)
            for t in [result["answer"], *(p["text"] for p in result["talking_points"]),
                      *result["recommended_actions"]]
            if t.strip()
        )  # fmt: skip
        result["validation"]["talking_points_dropped"] = dropped
        result["validation"]["attempts"] = attempts
        result["validation"]["problems_in_first_draft"] = ctx.validation_history[0]["problems"]
        if intent == "knowledge_question" and not result["citations"]:
            # One fixed statement that the sources do not cover it, as /qa gives.
            result["abstained"] = True
            result["answer"] = abstain_message(language)
        else:
            result["abstained"] = False
        ctx.result = result
        v = result["validation"]
        ctx.step(
            "validate",
            f"{v['cited_passages']} passage(s) cited; {len(v['invalid_citations_removed'])} "
            f"invalid citation number(s) removed; {v['ungrounded_points']} point(s) without "
            "support",
            validation=v,
        )
        if intent == "outreach_plan" and plan.get("save_actions") and result["talking_points"]:
            return {"result": result, "next": "act"}
        self._skip_actions(ctx, plan, result)
        return {"result": result, "next": "finish"}

    def _fallback_result(self, ctx: RunContext, plan: dict[str, Any]) -> dict[str, Any]:
        """Without the language model: the prediction and the evidence, no drafted text."""
        from app.rag.qa import citation_entry

        lines = ["The language model did not produce a result, so no message was drafted."]
        if ctx.prediction:
            p = ctx.prediction
            lines.append(
                f"Prediction: {p['probability']:.0%} probability of vaccinating "
                f"({p['risk_tier'].replace('_', ' ')}); barriers: {', '.join(p['barriers'])}."
            )
        if ctx.passages:
            lines.append("The most relevant guidance found is listed in the citations.")
        citations = [citation_entry(i + 1, p) for i, p in enumerate(ctx.passages[:6])]
        result = {
            "answer": " ".join(lines),
            "talking_points": [],
            "recommended_actions": [],
            "citations": citations,
            "insufficient_evidence": False,
            "language": "English",
            "abstained": plan["intent"] == "knowledge_question",
            "validation": {
                "invalid_citations_removed": [],
                "ungrounded_points": 0,
                "sentences_removed": [],
                "cited_passages": 0,
                "attempts": 0,
                "problems_in_first_draft": [],
            },  # fmt: skip
        }
        self._skip_actions(ctx, plan, result, reason="No plan was drafted, so nothing was saved.")
        return result

    @staticmethod
    def _skip_actions(
        ctx: RunContext, plan: dict[str, Any], result: dict[str, Any], reason: str | None = None
    ) -> None:
        """Record why the actions did not run. Actions the request did not ask for are
        not listed at all, so that a client does not read them as failures."""
        if reason is None:
            if plan["intent"] != "outreach_plan" or not plan.get("save_actions"):
                return
            reason = "No checked talking points, so there was no plan to save."
        for kind in ACTION_NAMES:
            ctx.actions.append({"type": kind, "ok": False, "skipped": True, "reason": reason})

    # -- act loop ---------------------------------------------------------------------

    def _due(self, ctx: RunContext) -> tuple[str, int]:
        expected = resolve_requested_due_date(
            ctx.today, (ctx.plan or {}).get("follow_up_when"), ctx.message
        )
        if expected is not None:
            delta = (expected.due_date - ctx.today).days
            if 0 <= delta <= 365:
                return expected.due_date.isoformat(), delta
        tier = (ctx.prediction or {}).get("risk_tier", "medium_priority")
        days = FOLLOW_UP_DAYS.get(tier, 7)
        return (ctx.today + timedelta(days=days)).isoformat(), days

    def _act_messages(self, ctx: RunContext, state: AgentState) -> list[BaseMessage]:
        plan, result = state["plan"], state["result"]
        due, days = self._due(ctx)
        system = prompts.ACT.format(
            today=f"{ctx.today.strftime('%A')} {ctx.today.isoformat()}",
            calendar=prompts.calendar(ctx.today),
            owner=plan.get("follow_up_owner") or "not named",
            when=plan.get("follow_up_when") or "not given",
            default_due=due,
            default_days=days,
        )
        checked = {
            "resident": ctx.prediction_profile_id or "attached questionnaire",
            "risk_tier": (ctx.prediction or {}).get("risk_tier"),
            "barriers": (ctx.prediction or {}).get("barriers"),
            "answer": result["answer"],
            "talking_points": [p["text"] for p in result["talking_points"]],
            "recommended_actions": result["recommended_actions"],
        }
        return [
            SystemMessage(system),
            HumanMessage(
                f"Request:\n<<<\n{ctx.message}\n>>>\n\nChecked plan:\n" + prompts.compact(checked)
            ),  # fmt: skip
        ]

    def _done_actions(self, ctx: RunContext) -> set[str]:
        return {a["type"] for a in ctx.actions if a.get("ok")}

    async def act(self, state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        ctx = _ctx(config)
        rounds = state.get("act_rounds", 0)
        messages = state.get("act_messages") or self._act_messages(ctx, state)
        done = self._done_actions(ctx)
        failed_db = any(
            not a.get("ok") and "database is not available" in (a.get("error") or "")
            for a in ctx.actions
        )
        if done >= set(ACTION_NAMES) or failed_db or rounds >= MAX_ACT_ROUNDS:
            await self._finish_actions(ctx, state)
            return {"act_done": True}
        if rounds == 0:
            ctx.step("act", "Saving the plan, scheduling the follow-up, generating files")
        try:
            ai = await self._llm(ctx, "act", self.llm.bind_tools(ACTION_TOOLS), messages)
        except Exception as exc:  # noqa: BLE001
            self._llm_failed(ctx, "act", exc)
            await self._finish_actions(ctx, state)
            return {"act_done": True}
        if not getattr(ai, "tool_calls", None):
            await self._finish_actions(ctx, state)
            return {"act_messages": [*messages, ai], "act_rounds": rounds + 1, "act_done": True}
        return {"act_messages": [*messages, ai], "act_rounds": rounds + 1, "act_done": False}

    async def run_act_tools(self, state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        ctx = _ctx(config)
        ai: AIMessage = state["act_messages"][-1]
        replies: list[BaseMessage] = []
        # Whatever order the model used: the plan first (the task links to it), then the
        # task, then the files (the brief includes the follow-up).
        rank = {name: i for i, name in enumerate(ACTION_NAMES)}
        calls = sorted(ai.tool_calls, key=lambda c: rank.get(c.get("name"), len(rank)))
        for call in calls:
            content, result = await self._execute(ctx, call, set(ACTION_NAMES), "act_tools")
            self._record_action(ctx, call.get("name"), result, by="model")
            replies.append(ToolMessage(content=content, tool_call_id=call["id"], name=call["name"]))
        order = {c["id"]: i for i, c in enumerate(ai.tool_calls)}
        replies.sort(key=lambda m: order.get(m.tool_call_id, 0))
        await self._replace_earlier_plan(ctx)
        await self._replace_earlier_task(ctx)
        return {"act_messages": [*state["act_messages"], *replies]}

    async def _replace_earlier_plan(self, ctx: RunContext) -> None:
        """Once the new outreach plan is saved, mark the earlier open plan superseded."""
        if ctx.replaces_plan is None or ctx.plan_record is None or ctx.plan_replacement is not None:
            return
        old, new = ctx.replaces_plan, ctx.plan_record
        args = {"plan_id": old["id"], "replaced_by": new["id"]}
        ctx.emit("tool_call", node="act_tools", id=f"supersede_{old['id']}",
                 name=SUPERSEDE_PLAN_ACTION, args=args, by="code")  # fmt: skip
        started = time.perf_counter()
        result = await self.tools.supersede_replaced_plan(ctx)
        ctx.plan_replacement = result
        if result.get("ok"):
            summary = f"marked {old['id']} superseded by {new['id']}"
        else:
            summary = result.get("reason") or result.get("error") or "not superseded"
        ctx.emit(
            "tool_result", node="act_tools", id=f"supersede_{old['id']}",
            name=SUPERSEDE_PLAN_ACTION, ok=bool(result.get("ok")),
            ms=int((time.perf_counter() - started) * 1000), summary=summary,
        )  # fmt: skip
        action = {"type": SUPERSEDE_PLAN_ACTION, "ok": bool(result.get("ok")), "id": old["id"],
                  "replaced_by": new["id"], "error": result.get("error"), "by": "code"}  # fmt: skip
        if result.get("skipped"):
            action.update(skipped=True, reason=result.get("reason"))
        ctx.actions.append(action)
        if not result.get("ok") and not result.get("skipped"):
            ctx.error(
                "action_failed",
                result.get("error") or "the earlier outreach plan was not marked superseded",
            )

    async def _replace_earlier_task(self, ctx: RunContext) -> None:
        """Once the new follow-up task exists, cancel the one it replaces (a correction
        in the same conversation). Runs once; its own step in the trace."""
        if ctx.replaces_task is None or ctx.task_record is None or ctx.replacement is not None:
            return
        old, new = ctx.replaces_task, ctx.task_record
        args = {"task_id": old["id"], "replaced_by": new["id"]}
        ctx.emit("tool_call", node="act_tools", id=f"cancel_{old['id']}",
                 name=CANCEL_TASK_ACTION, args=args, by="code")  # fmt: skip
        started = time.perf_counter()
        result = await self.tools.cancel_replaced_task(ctx)
        ctx.replacement = result
        if result.get("ok"):
            summary = f"cancelled {old['id']} ({old['owner']}, {old['due_date']})"
        else:
            summary = result.get("reason") or result.get("error") or "not cancelled"
        ctx.emit(
            "tool_result", node="act_tools", id=f"cancel_{old['id']}", name=CANCEL_TASK_ACTION,
            ok=bool(result.get("ok")), ms=int((time.perf_counter() - started) * 1000),
            summary=summary,
        )  # fmt: skip
        action = {"type": CANCEL_TASK_ACTION, "ok": bool(result.get("ok")), "id": old["id"],
                  "replaced_by": new["id"], "error": result.get("error"), "by": "code"}  # fmt: skip
        if result.get("skipped"):
            action.update(skipped=True, reason=result.get("reason"))
        ctx.actions.append(action)
        if not result.get("ok") and not result.get("skipped"):
            ctx.error("action_failed", result.get("error") or "the earlier task was not cancelled")

    @staticmethod
    def _record_action(ctx: RunContext, name: str | None, result: dict[str, Any], by: str) -> None:
        if name not in ACTION_NAMES:
            return
        record_id = result.get("plan_id") or result.get("task_id") or result.get("file_id")
        action = {"type": name, "ok": bool(result.get("ok")), "id": record_id,
                  "error": result.get("error"), "by": by}  # fmt: skip
        if result.get("url"):
            action["url"] = result["url"]
        if result.get("permanent"):
            # Not something a retry can fix (a plan in a script outside the PDF fonts):
            # reported as skipped, with the reason, not as a failure.
            action.update(permanent=True, skipped=True, reason=result.get("error"))
        ctx.actions.append(action)

    async def _finish_actions(self, ctx: RunContext, state: AgentState) -> None:
        """Deterministic fallback: perform any action the model did not complete,
        unless the database is down (then retrying cannot help)."""
        done = self._done_actions(ctx)
        if any("database is not available" in (a.get("error") or "") for a in ctx.actions):
            for kind in ACTION_NAMES:
                if kind not in done and not any(a["type"] == kind for a in ctx.actions):
                    ctx.actions.append(
                        {"type": kind, "ok": False, "by": "fallback",
                         "error": "Not attempted: the database is not available."}
                    )  # fmt: skip
            return
        plan, result = state["plan"], state["result"]
        prediction = ctx.prediction or {}
        if SAVE_PLAN_TOOL not in done:
            ctx.fallback("the model did not save the plan; saving it with default settings")
            barrier = (prediction.get("barrier_details") or [{}])[0].get("label", "none")
            args = SavePlanArgs(
                contact_channel="phone",
                summary=(
                    f"{prediction.get('risk_tier', 'unknown').replace('_', ' ')}; main "
                    f"barrier: {barrier}. Use the saved talking points."
                ),
            )
            out = await self.tools.save_plan(ctx, args, result)
            self._record_action(ctx, SAVE_PLAN_TOOL, out, by="fallback")
            if not out.get("ok"):
                ctx.error("action_failed", out.get("error") or "save failed")
                return
        if CREATE_TASK_TOOL not in self._done_actions(ctx):
            ctx.fallback("the model did not create the follow-up task; creating it")
            due, _ = self._due(ctx)
            who = ctx.prediction_profile_id or "the resident"
            args = CreateTaskArgs(
                owner=(plan.get("follow_up_owner") or "Outreach team")[:80],
                due_date=due,
                description=f"Contact {who} about the seasonal flu vaccine using the saved plan.",
            )
            out = await self.tools.create_task(ctx, args)
            self._record_action(ctx, CREATE_TASK_TOOL, out, by="fallback")
            if not out.get("ok"):
                ctx.error("action_failed", out.get("error") or "task creation failed")
        await self._replace_earlier_plan(ctx)
        await self._replace_earlier_task(ctx)
        # Files. A failure that cannot change (a plan in a script outside the PDF fonts)
        # is not retried.
        permanent = {a["type"] for a in ctx.actions if a.get("permanent")}
        if ctx.plan_record and PDF_TOOL not in self._done_actions(ctx) | permanent:
            ctx.fallback("the model did not generate the PDF brief; generating it")
            out = await self.tools.create_pdf(ctx, PdfBriefArgs(plan_id=ctx.plan_record["id"]))
            self._record_action(ctx, PDF_TOOL, out, by="fallback")
        if ctx.task_record and CALENDAR_TOOL not in self._done_actions(ctx):
            ctx.fallback("the model did not generate the calendar file; generating it")
            out = await self.tools.create_calendar(ctx, CalendarArgs(task_id=ctx.task_record["id"]))
            self._record_action(ctx, CALENDAR_TOOL, out, by="fallback")

    # -- finish -----------------------------------------------------------------------

    async def finish(self, state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        ctx = _ctx(config)
        plan = state["plan"]
        result = state.get("result")
        if result is None:  # needs_information / out_of_scope: no tools were used
            result = {
                "answer": plan.get("reply") or OUT_OF_SCOPE,
                "talking_points": [], "recommended_actions": [], "citations": [],
                "insufficient_evidence": False, "abstained": False,
                "language": plan.get("reply_language"), "validation": None,
            }  # fmt: skip
            self._skip_actions(ctx, plan, result)
        if ctx.unsupported_language:
            note = guardrails.LANGUAGE_NOTE["English"]
            result = {**result, "answer": f"{note} {result['answer']}".strip()}
        follow_up = replacement_sentence(ctx, result.get("language") or "English")
        if follow_up:
            # The answer was written before the actions ran; this says what was done.
            result = {**result, "answer": f"{result['answer']} {follow_up}".strip()}
        final = build_final(ctx, plan, result)
        ctx.step("finish", "Done", status=final["status"])
        return {"final": final}


_WEEKDAYS_ZH = "一二三四五六日"


def _task_words(task: dict[str, Any], language: str) -> str:
    due = date.fromisoformat(task["due_date"])
    if language == "Chinese":
        weekday = _WEEKDAYS_ZH[due.weekday()]
        return f"{task['owner']}，{due.year}年{due.month}月{due.day}日（周{weekday}）"
    return f"{task['owner']}, {due.strftime('%A')} {due.day} {due.strftime('%B %Y')}"


def replacement_sentence(ctx: RunContext, language: str) -> str | None:
    """What happened to the follow-up a correction replaces, from the actual outcome
    (the answer must not say "updated" when a second task was made)."""
    old = ctx.replaces_task
    if old is None:
        return None
    zh = language == "Chinese"
    before = _task_words(old, language)
    new = ctx.task_record
    if new is None:
        return (
            f"原来的随访任务（{before}）保留未动，因为新任务没能创建。"
            if zh
            else f"The earlier follow-up task ({before}) was kept, because the new one could "
            "not be created."
        )
    after = _task_words(new, language)
    outcome = ctx.replacement or {}
    if outcome.get("ok"):
        return (
            f"已取消原来的随访任务（{before}），并新建了一条：{after}。"
            if zh
            else f"I cancelled the earlier follow-up task ({before}) and created a new one: "
            f"{after}."
        )
    if outcome.get("skipped"):
        return (
            f"已新建随访任务：{after}。原来的任务（{before}）已不是待办状态，保持不变。"
            if zh
            else f"I created a new follow-up task: {after}. The earlier one ({before}) was no "
            "longer open, so it was left as it is."
        )
    return (
        f"已新建随访任务：{after}，但原来的任务（{before}）没能取消，请在随访看板上取消它。"
        if zh
        else f"I created a new follow-up task: {after}, but the earlier one ({before}) could "
        "not be cancelled; please cancel it on the Follow-ups board."
    )


def risk_assessment(ctx: RunContext) -> dict[str, Any] | None:
    """``AgentResult.risk_assessment``: the run's prediction, or None."""
    p = ctx.prediction
    if p is None:
        return None
    return {
        "prediction_id": p.get("prediction_id"),
        "profile_id": ctx.prediction_profile_id,
        "probability": p["probability"],
        "label": p["label"],
        "risk_tier": p["risk_tier"],
        "threshold": p.get("threshold"),
        "persona": p.get("persona"),
        "input_completeness": p.get("input_completeness"),
        "warnings": p.get("warnings", []),
        "top_factors": p.get("top_factors", []),
        "model_version": p.get("model_version"),
    }


def build_final(ctx: RunContext, plan: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    """The ``final`` payload of an agent run."""
    p = ctx.prediction
    assessment = risk_assessment(ctx)
    actions = []
    for a in ctx.actions:
        if (
            a.get("ok")
            or a.get("skipped")
            or not any(b.get("ok") and b["type"] == a["type"] for b in ctx.actions)
        ):
            actions.append(a)
    plan_id = ctx.plan_record["id"] if ctx.plan_record else None
    task = ctx.task_record
    fatal = any(e["fatal"] for e in ctx.errors)
    degraded = bool(ctx.errors) or any(not a.get("ok") and not a.get("skipped") for a in actions)
    return {
        "run_id": ctx.run_id,
        "trace_id": ctx.run_id,
        "session_id": ctx.session_id,
        "status": "failed" if fatal else "degraded" if degraded else "completed",
        "intent": plan["intent"],
        "plan_summary": plan.get("summary"),
        "answer": result["answer"],
        "risk_assessment": assessment,
        "barriers": (p or {}).get("barrier_details", []),
        "talking_points": result["talking_points"],
        "recommended_actions": result["recommended_actions"],
        "citations": result["citations"],
        "grounded": bool(result["citations"])
        or plan["intent"] in ("needs_information", "out_of_scope"),
        "abstained": result.get("abstained", False),
        "actions": actions,
        "records": {
            "prediction_id": (p or {}).get("prediction_id"),
            "outreach_plan_id": plan_id,
            "followup_task_id": task["id"] if task else None,
            "followup_task": (
                {k: task[k] for k in ("owner", "due_date", "description", "status")}
                if task
                else None
            ),
            "files": ctx.files,
        },
        "validation": result.get("validation"),
        "fallbacks": ctx.fallbacks,
        "errors": ctx.errors,
        "warnings": list(dict.fromkeys(ctx.warnings)),
        "language": result.get("language") or plan.get("reply_language"),
        "disclaimer": DISCLAIMER,
        "stats": {
            "llm_calls": ctx.llm_calls,
            "input_tokens": ctx.input_tokens,
            "output_tokens": ctx.output_tokens,
            "tool_calls": ctx.tool_calls,
            "passages_retrieved": len(ctx.passages),
            "duration_ms": ctx.elapsed_ms(),
        },
    }


def search_summary(ctx: RunContext) -> list[dict[str, Any]]:
    return [
        {k: s.get(k) for k in ("query", "barrier_code", "evidence", "ok", "passages")}
        for s in ctx.searches
    ]


def dump_messages(messages: list[BaseMessage]) -> list[dict[str, Any]]:
    out = []
    for m in messages:
        item: dict[str, Any] = {"role": m.type, "content": snippet(str(m.content), 600)}
        if getattr(m, "tool_calls", None):
            item["tool_calls"] = [{"name": c["name"], "args": c["args"]} for c in m.tool_calls]
        out.append(item)
    return json.loads(json.dumps(out, default=str))
