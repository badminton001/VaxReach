"""Entry point of the agent for the API: readiness, one run, streaming, storage.

``AgentService.stream`` runs the graph in a task and yields its events as they
happen (``step``, ``tool_call``, ``tool_result``, ``error``), then the answer as
``token`` events and finally ``final``. ``token`` events carry the *checked*
answer in pieces: the text is streamed only after its citations have been
validated, so a citation number that would later be removed never reaches the
user (see docs/design-decisions.md).

After every run the conversation (``conversations``) and the full trace
(``agent_runs``) are stored. When the database is down the run still completes;
the final payload says what could not be saved.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import AsyncIterator, Callable
from typing import Any

import httpx

from app.agent.context import RunContext, new_id
from app.agent.graph import AgentGraph, build_final, dump_messages, search_summary
from app.core.config import Settings
from app.core.errors import AppError
from app.core.providers import ProviderError, create_chat_model, resolve_llm
from app.db.mongo import DatabaseUnavailableError, load_sample_profiles
from app.services.knowledge import SEARCHABLE

logger = logging.getLogger("vaxreach.agent")

INTERNAL_BASE_URL = "http://vaxreach.internal"
TOKEN_WORDS = 4  # words per streamed ``token`` event
FINAL_EVENTS = ("final",)
BUSY_RETRY_AFTER_S = 10  # Retry-After of a 429 agent_busy


def agent_capability(checks: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """``capabilities.agent`` of ``/health``: the agent needs the prediction model,
    a searchable knowledge base and the language-model key. The database is not
    required, but without it nothing the agent does is saved."""
    reasons = []
    if checks["model"]["status"] != "ok":
        reasons.append("the prediction model is not loaded")
    kb = checks["knowledge_base"]
    if kb["status"] not in SEARCHABLE:
        reasons.append(f"the knowledge base is not ready ({kb['status']})")
    llm = checks["llm"]
    if llm["status"] != "ok":
        reasons.append(llm.get("detail") or "the language model is not configured")
    if reasons:
        text = "; ".join(r.rstrip(".") for r in reasons)
        return {"available": False, "reason": text[0].upper() + text[1:] + "."}
    out: dict[str, Any] = {"available": True}
    notes = []
    if checks["database"]["status"] != "ok":
        notes.append(
            "The database is not available: the agent answers, but outreach plans, follow-up "
            "tasks and conversations cannot be saved."
        )
    if kb.get("search_methods") == ["keyword"]:
        notes.append("Retrieval uses keyword search only.")
    if notes:
        out["reason"] = " ".join(notes)
    return out


class AgentService:
    """Holds the compiled graph and the prediction-API client of one application.

    ``chat_model_factory`` (settings -> chat model) and ``prediction_transport``
    (an ``httpx`` transport) exist so that tests can run without keys or network.
    """

    def __init__(
        self,
        settings: Settings,
        *,
        chat_model_factory: Callable[[Settings], Any] | None = None,
        prediction_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.settings = settings
        self._chat_model_factory = chat_model_factory or (
            lambda s: create_chat_model(s, timeout=60.0, max_retries=1)
        )
        self._transport = prediction_transport
        self.app: Any = None
        self._client: httpx.AsyncClient | None = None
        self._graph: AgentGraph | None = None
        self._lock = asyncio.Lock()
        self._running = 0  # runs holding a slot (AGENT_MAX_CONCURRENCY)

    def attach(self, app: Any) -> None:
        self.app = app

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    # -- readiness --------------------------------------------------------------------

    def missing_llm_key(self) -> str | None:
        try:
            cfg = resolve_llm(self.settings)
        except ProviderError:
            return "LLM_PROVIDER"
        return cfg.key_env if cfg.api_key is None else None

    def require_ready(self) -> None:
        """Raise the 503 that explains why the agent cannot run."""
        missing = self.missing_llm_key()
        if missing:
            raise AppError(
                503,
                "provider_not_configured",
                f"The agent needs the environment variable {missing}, which is not set. Add "
                "it to .env and restart the service. See GET /health.",
                [{"field": missing, "message": "not set"}],
            )
        state = self.app.state
        if not state.prediction.ready:
            raise AppError(
                503, "model_unavailable",
                "The prediction model is not loaded. See GET /health for the reason.",
            )  # fmt: skip
        kb = state.knowledge.status()
        if kb["status"] not in SEARCHABLE:
            detail = kb.get("detail") or "The knowledge base is not ready."
            if kb.get("progress"):
                detail += f" Progress: {kb['progress']['done']}/{kb['progress']['total']}."
            raise AppError(
                503,
                "knowledge_base_unavailable",
                f"The knowledge base is not available ({kb['status']}). {detail}",
                [{"field": "knowledge_base", "message": detail, "input": kb["status"]}],
            )

    # -- set-up -----------------------------------------------------------------------

    def _prediction_client(self) -> httpx.AsyncClient:
        if self._client is None:
            url = self.settings.prediction_api_url.strip().rstrip("/")
            if url:
                self._client = httpx.AsyncClient(
                    base_url=url, timeout=30.0, transport=self._transport
                )
            else:
                # In-process: the same routes, validation and storage as an HTTP call.
                self._client = httpx.AsyncClient(
                    base_url=INTERNAL_BASE_URL,
                    timeout=30.0,
                    transport=self._transport or httpx.ASGITransport(app=self.app),
                )
        return self._client

    async def _get_graph(self) -> AgentGraph:
        async with self._lock:
            if self._graph is None:
                from app.agent.tools import AgentTools

                state = self.app.state
                tools = AgentTools(
                    knowledge=state.knowledge,
                    database=state.db,
                    prediction_client=self._prediction_client(),
                    feature_specs=state.prediction.feature_specs,
                )
                self._graph = AgentGraph(
                    self._chat_model_factory(self.settings), tools, self.profile_exists
                )
            return self._graph

    async def profile_exists(self, profile_id: str) -> bool:
        try:
            return await self.app.state.db.get_profile(profile_id) is not None
        except DatabaseUnavailableError:
            return any(p["id"] == profile_id for p in load_sample_profiles())

    async def _context(
        self, request: dict[str, Any], emit: Callable[[dict[str, Any]], None] | None
    ) -> RunContext:
        session_id = request.get("session_id") or new_id("sess")
        history: list[dict[str, Any]] = []
        carried: str | None = None
        warnings: list[str] = []
        try:
            conversation = await self.app.state.db.get_conversation(session_id)
        except DatabaseUnavailableError:
            conversation = None
            if request.get("session_id"):
                warnings.append("history_unavailable")
        if conversation:
            history = conversation.get("messages", [])
            carried = conversation.get("profile_id")
        attached = request.get("profile") is not None or request.get("profile_id")
        ctx = RunContext(
            session_id=session_id,
            message=request["message"],
            profile_id=request.get("profile_id") or (None if attached else carried),
            answers=request.get("profile"),
            history=history,
            emit_event=emit,
        )
        ctx.warnings.extend(warnings)
        if not attached and carried:
            ctx.step("start", f"Continuing with profile {carried} from this conversation")
        return ctx

    # -- admission --------------------------------------------------------------------

    @property
    def running(self) -> int:
        """Runs in progress (each holds a slot until it has finished and been stored)."""
        return self._running

    def _reserve(self) -> None:
        """Take a run slot, or raise 429 ``agent_busy`` when all are taken."""
        limit = self.settings.agent_max_concurrency
        if self._running >= limit:
            raise AppError(
                429,
                "agent_busy",
                f"The agent is already handling {self._running} request(s), the most it runs "
                f"at once (AGENT_MAX_CONCURRENCY={limit}). Try again in a few seconds.",
                [{"field": "AGENT_MAX_CONCURRENCY", "message": f"{limit}"}],
                headers={"Retry-After": str(BUSY_RETRY_AFTER_S)},
            )
        self._running += 1

    def _release(self) -> None:
        self._running = max(0, self._running - 1)

    # -- running ----------------------------------------------------------------------

    async def run(self, request: dict[str, Any]) -> dict[str, Any]:
        """Run to completion and return the final payload. Raises 429 when busy."""
        self._reserve()
        try:
            ctx = await self._context(request, emit=None)
            return await self._run(ctx)
        finally:
            self._release()

    async def start_stream(self, request: dict[str, Any]) -> AsyncIterator[dict[str, Any]]:
        """Start a run and return the iterator of its events (the last is ``final``).

        Raises 429 when busy - before anything is streamed, so the client gets a plain
        error response. The run starts at once and holds its slot until it has
        finished: if the client goes away it still finishes (and is stored), so that
        its actions and its record stay consistent; it is bounded by the run timeout.
        """
        self._reserve()
        try:
            queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
            ctx = await self._context(request, emit=queue.put_nowait)
            task = asyncio.create_task(self._run(ctx), name=f"agent-{ctx.run_id}")
        except BaseException:
            self._release()
            raise
        task.add_done_callback(lambda _: self._release())
        ctx.emit("start", run_id=ctx.run_id, session_id=ctx.session_id)
        return self._events(queue, task)

    async def stream(self, request: dict[str, Any]) -> AsyncIterator[dict[str, Any]]:
        """``start_stream`` as one async generator."""
        async for event in await self.start_stream(request):
            yield event

    async def _events(
        self, queue: asyncio.Queue[dict[str, Any]], task: asyncio.Task
    ) -> AsyncIterator[dict[str, Any]]:
        while True:
            getter = asyncio.ensure_future(queue.get())
            done, _ = await asyncio.wait({getter, task}, return_when=asyncio.FIRST_COMPLETED)
            if getter in done:
                event = getter.result()
                yield event
                if event["type"] in FINAL_EVENTS:
                    return
                continue
            getter.cancel()
            # The run ended; drain what is left (normally ends with "final").
            while not queue.empty():
                event = queue.get_nowait()
                yield event
                if event["type"] in FINAL_EVENTS:
                    return
            if task.exception() is not None:  # _run never raises; this is a last resort
                yield {"type": "error", "code": "internal_error", "fatal": True,
                       "message": "The agent stopped unexpectedly."}  # fmt: skip
            return

    async def _run(self, ctx: RunContext) -> dict[str, Any]:
        state: dict[str, Any] = {}
        try:
            graph = await self._get_graph()
            state = await asyncio.wait_for(
                graph.graph.ainvoke(
                    {}, config={"configurable": {"ctx": ctx}, "recursion_limit": 80}
                ),
                timeout=self.settings.agent_timeout_s,
            )
            final = state["final"]
        except TimeoutError:
            ctx.error(
                "timeout",
                f"The request took longer than {self.settings.agent_timeout_s:.0f} s and was "
                "stopped. Whatever was completed is reported below.",
                fatal=True,
            )
            final = self._partial_final(ctx)
        except Exception as exc:  # noqa: BLE001 - the run must always end with a result
            logger.exception("agent run %s failed", ctx.run_id)
            ctx.error("internal_error", f"The agent failed ({type(exc).__name__}).", fatal=True)
            final = self._partial_final(ctx)
        await self._store(ctx, final, state)
        for piece in _pieces(final["answer"]):
            ctx.emit("token", text=piece)
        ctx.emit("final", result=final)
        return final

    def _partial_final(self, ctx: RunContext) -> dict[str, Any]:
        plan = ctx.plan or {"intent": "unknown", "summary": None}
        result = ctx.result or {
            "answer": "The request could not be completed. "
            + (ctx.errors[-1]["message"] if ctx.errors else ""),
            "talking_points": [], "recommended_actions": [], "citations": [],
            "validation": None, "language": "English",
        }  # fmt: skip
        return build_final(ctx, plan, result)

    async def _store(self, ctx: RunContext, final: dict[str, Any], state: dict[str, Any]) -> None:
        db = self.app.state.db
        messages = [
            {"role": "user", "content": ctx.message, "at": ctx.created_at, "run_id": ctx.run_id,
             "profile_id": ctx.profile_id, "questionnaire_attached": ctx.answers is not None},
            {"role": "assistant", "content": final["answer"], "at": ctx.created_at,
             "run_id": ctx.run_id, "intent": final["intent"],
             "records": final["records"]},
        ]  # fmt: skip
        try:
            await db.append_conversation(
                ctx.session_id,
                messages,
                {"profile_id": ctx.prediction_profile_id or ctx.profile_id},
            )
        except DatabaseUnavailableError:
            final["warnings"].append("conversation_not_saved")
        record = {
            "id": ctx.run_id,
            "created_at": ctx.created_at,
            "session_id": ctx.session_id,
            "status": final["status"],
            "intent": final["intent"],
            "request": {
                "message": ctx.message,
                "profile_id": ctx.profile_id,
                "questionnaire": ctx.answers,
            },
            "plan": ctx.plan,
            "searches": search_summary(ctx),
            "trace": ctx.trace,
            "messages": {
                "research": dump_messages(state.get("research_messages", [])),
                "act": dump_messages(state.get("act_messages", [])),
            },
            "final": final,
            "duration_ms": ctx.elapsed_ms(),
            "llm_calls": ctx.llm_calls,
            "tool_calls": ctx.tool_calls,
            "fallbacks": ctx.fallbacks,
        }
        try:
            await db.save_agent_run(record)
        except DatabaseUnavailableError:
            final["warnings"].append("run_not_saved")


def _pieces(text: str) -> list[str]:
    words = re.findall(r"\S+\s*", text)
    return ["".join(words[i : i + TOKEN_WORDS]) for i in range(0, len(words), TOKEN_WORDS)]
