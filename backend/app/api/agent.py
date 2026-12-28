"""Agent routes: the streaming and non-streaming chat endpoints, and the records the
agent creates (outreach plans, follow-up tasks, run traces, conversations)."""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import APIRouter, Path, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import Response, StreamingResponse
from pydantic import ValidationError

from app.agent.service import AgentService
from app.core.errors import AppError, ErrorResponse
from app.db.mongo import DatabaseUnavailableError
from app.schemas.agent import (
    AgentChatRequest,
    AgentResult,
    AgentRunSummary,
    Conversation,
    FollowupTask,
    OutreachPlan,
    TaskStatus,
    TaskStatusUpdate,
)

logger = logging.getLogger("vaxreach.api.agent")

router = APIRouter(prefix="/api/v1")

ERRORS = {
    404: {"model": ErrorResponse, "description": "No sample profile with that ID."},
    422: {"model": ErrorResponse, "description": "Invalid request or questionnaire."},
    429: {
        "model": ErrorResponse,
        "description": "`agent_busy`: `AGENT_MAX_CONCURRENCY` runs are already in progress. "
        "Retry after the number of seconds in the `Retry-After` header.",
    },
    503: {
        "model": ErrorResponse,
        "description": "The language-model key is missing (`provider_not_configured`), the "
        "knowledge base is not ready (`knowledge_base_unavailable`) or the prediction model "
        "is not loaded (`model_unavailable`).",
    },
}
DB_ERRORS = {503: {"model": ErrorResponse, "description": "The database is not available."}}
NOT_FOUND = {404: {"model": ErrorResponse, "description": "No such record."}}

SSE_EXAMPLE = (
    'event: step\ndata: {"type": "step", "node": "understand", "label": "Reading the '
    'request", "t_ms": 3}\n\n'
    'event: tool_call\ndata: {"type": "tool_call", "name": "predict_vaccination", '
    '"args": {}, ...}\n\n'
    'event: tool_result\ndata: {"type": "tool_result", "name": "predict_vaccination", '
    '"ok": true, "summary": "probability 0.22, ...", "risk_assessment": {...}, '
    '"barriers": [...], ...}\n\n'
    'event: token\ndata: {"type": "token", "text": "Resident P-003 has a "}\n\n'
    'event: final\ndata: {"type": "final", "result": {...AgentResult...}}\n\n'
)

DESCRIPTION = (
    "Sends one request to the VaxReach agent. The agent plans the steps, calls the "
    "prediction tool (`POST /api/v1/predict` over HTTP), searches the guidance with "
    "barrier-targeted retrieval, writes a cited outreach plan, checks every citation, and "
    "saves the plan and a follow-up task.\n\n"
    "* Attach the resident as `profile` (a questionnaire, validated like `/predict`) or "
    "`profile_id` (a sample resident). Without one, the agent answers knowledge questions "
    "or asks for the resident.\n"
    "* `session_id` continues a conversation; the response gives the ID of a new one.\n"
    "* Every `[n]` in the result refers to `citations[n-1]`, a passage retrieved in this "
    "run.\n\n"
    "Decision support only - not a diagnosis and not medical advice."
)


def _agent(request: Request) -> AgentService:
    return request.app.state.agent


async def _prepare(request: Request, payload: AgentChatRequest) -> dict[str, Any]:
    """Checks that must fail before a stream starts: readiness, the questionnaire,
    the profile ID."""
    agent = _agent(request)
    agent.require_ready()
    body = payload.model_dump()
    if payload.profile is not None:
        model = request.app.state.prediction.request_model
        try:
            answers = model.model_validate(payload.profile).model_dump(exclude_none=True)
        except ValidationError as exc:
            raise RequestValidationError(
                [{**e, "loc": ("body", "profile", *e["loc"])} for e in exc.errors()]
            ) from exc
        request.app.state.prediction.check_answers(answers)
        body["profile"] = answers
    if payload.profile_id and not await agent.profile_exists(payload.profile_id):
        raise AppError(404, "not_found", f"No profile with id {payload.profile_id!r}.")
    return body


def _sse(event: dict[str, Any], seq: int) -> str:
    data = json.dumps(event, ensure_ascii=False, default=str)
    return f"id: {seq}\nevent: {event.get('type', 'message')}\ndata: {data}\n\n"


@router.post(
    "/agent/chat",
    tags=["agent"],
    responses={
        200: {
            "description": "Server-sent events: `start`, then `step`, `tool_call`, "
            "`tool_result` and `error` as the run proceeds, then `token` events with the "
            "checked answer, then one `final` event whose `result` is an AgentResult (see "
            "POST /api/v1/agent/run). The successful `tool_result` of "
            "`predict_vaccination` also carries `risk_assessment` and `barriers`, shaped "
            "as in AgentResult, so the prediction can be shown before the run ends; a "
            "`search_guidance` result carries the `passages` found.",
            "content": {"text/event-stream": {"example": SSE_EXAMPLE}},
        },
        **ERRORS,
    },
    response_class=StreamingResponse,
    summary="Ask the agent (streamed as server-sent events)",
    description=DESCRIPTION,
)
async def chat(payload: AgentChatRequest, request: Request) -> StreamingResponse:
    body = await _prepare(request, payload)
    # Started here, not inside the response: a 429 (busy) is still a normal response.
    source = await _agent(request).start_stream(body)

    async def events() -> AsyncIterator[str]:
        seq = 0
        async for event in source:
            seq += 1
            yield _sse(event, seq)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post(
    "/agent/run",
    response_model=AgentResult,
    tags=["agent"],
    responses=ERRORS,
    summary="Ask the agent (one JSON response)",
    description=DESCRIPTION.replace(
        "Sends one request",
        "Same as `POST /api/v1/agent/chat`, without streaming. Sends one request",
    ),  # fmt: skip
)
async def run(payload: AgentChatRequest, request: Request) -> dict[str, Any]:
    body = await _prepare(request, payload)
    return await _agent(request).run(body)


# --- records --------------------------------------------------------------------------


def _db_unavailable() -> AppError:
    return AppError(503, "database_unavailable", "The database is not available. See GET /health.")


async def _read(coro: Any) -> Any:
    try:
        return await coro
    except DatabaseUnavailableError as exc:
        raise _db_unavailable() from exc


def _found(record: Any, what: str, record_id: str) -> Any:
    if record is None:
        raise AppError(404, "not_found", f"No {what} with id {record_id!r}.")
    return record


Limit = Annotated[int, Query(ge=1, le=500, description="Maximum number of records (at most 500).")]
RecordId = Annotated[str, Path(max_length=64)]


@router.get(
    "/outreach-plans", response_model=list[OutreachPlan], responses=DB_ERRORS,
    tags=["agent records"], summary="Saved outreach plans, newest first",
)  # fmt: skip
async def list_plans(
    request: Request,
    limit: Limit = 20,
    profile_id: Annotated[str | None, Query(max_length=64)] = None,
) -> list[dict[str, Any]]:
    return await _read(request.app.state.db.list_outreach_plans(limit=limit, profile_id=profile_id))


@router.get(
    "/outreach-plans/{plan_id}", response_model=OutreachPlan,
    responses={**NOT_FOUND, **DB_ERRORS}, tags=["agent records"], summary="One outreach plan",
)  # fmt: skip
async def get_plan(plan_id: RecordId, request: Request) -> dict[str, Any]:
    record = await _read(request.app.state.db.get_outreach_plan(plan_id))
    return _found(record, "outreach plan", plan_id)


@router.get(
    "/followup-tasks", response_model=list[FollowupTask], responses=DB_ERRORS,
    tags=["agent records"], summary="Follow-up tasks, newest first",
)  # fmt: skip
async def list_tasks(
    request: Request,
    limit: Limit = 50,
    status: Annotated[
        TaskStatus | None, Query(description="Only tasks in this status: open, done or cancelled.")
    ] = None,
) -> list[dict[str, Any]]:
    return await _read(request.app.state.db.list_followup_tasks(limit=limit, status=status))


@router.get(
    "/followup-tasks/{task_id}", response_model=FollowupTask,
    responses={**NOT_FOUND, **DB_ERRORS}, tags=["agent records"], summary="One follow-up task",
)  # fmt: skip
async def get_task(task_id: RecordId, request: Request) -> dict[str, Any]:
    record = await _read(request.app.state.db.get_followup_task(task_id))
    return _found(record, "follow-up task", task_id)


@router.patch(
    "/followup-tasks/{task_id}", response_model=FollowupTask,
    responses={**NOT_FOUND, **DB_ERRORS}, tags=["agent records"],
    summary="Mark a follow-up task done or cancelled (or reopen it)",
    description="Sets the task's `status` to `open`, `done` or `cancelled`, records "
    "`updated_at` and appends the change (with the optional `note`) to `status_history`. "
    "Setting the status the task already has changes nothing. This closes the outreach "
    "loop: the agent creates the task, the outreach worker closes it.",
)  # fmt: skip
async def update_task(
    task_id: RecordId, payload: TaskStatusUpdate, request: Request
) -> dict[str, Any]:
    db = request.app.state.db
    record = await _read(db.set_followup_task_status(task_id, payload.status, payload.note))
    found = _found(record, "follow-up task", task_id)
    logger.info("follow-up task %s set to %s", task_id, found["status"])
    return found


@router.get(
    "/agent/runs", response_model=list[AgentRunSummary], responses=DB_ERRORS,
    tags=["agent records"], summary="Agent runs, newest first (without the trace)",
)  # fmt: skip
async def list_runs(
    request: Request,
    limit: Limit = 20,
    session_id: Annotated[str | None, Query(max_length=64)] = None,
) -> list[dict[str, Any]]:
    return await _read(request.app.state.db.list_agent_runs(limit=limit, session_id=session_id))


@router.get(
    "/agent/runs/{run_id}", responses={**NOT_FOUND, **DB_ERRORS}, tags=["agent records"],
    summary="One agent run with its full trace",
    description="Every step, tool call (with arguments, result summary and duration), "
    "language-model call, the plan, the searches and the final result.",
)  # fmt: skip
async def get_run(run_id: RecordId, request: Request) -> dict[str, Any]:
    record = await _read(request.app.state.db.get_agent_run(run_id))
    return _found(record, "agent run", run_id)


@router.get(
    "/agent/sessions/{session_id}", response_model=Conversation,
    responses={**NOT_FOUND, **DB_ERRORS}, tags=["agent records"],
    summary="A conversation (the last 20 messages)",
)  # fmt: skip
async def get_session(session_id: RecordId, request: Request) -> dict[str, Any]:
    record = await _read(request.app.state.db.get_conversation(session_id))
    return _found(record, "conversation", session_id)


@router.get(
    "/files/{file_id}",
    response_class=Response,
    responses={
        200: {
            "description": "The file: a PDF brief (application/pdf) or a calendar event "
            "(text/calendar).",
            "content": {"application/pdf": {}, "text/calendar": {}},
        },
        **NOT_FOUND,
        **DB_ERRORS,
    },
    tags=["agent records"],
    summary="Download a file the agent generated",
)
async def get_file(file_id: RecordId, request: Request) -> Response:
    record = _found(await _read(request.app.state.db.get_file(file_id)), "file", file_id)
    return Response(
        content=bytes(record["data"]),
        media_type=record["content_type"],
        headers={"Content-Disposition": f'attachment; filename="{record["filename"]}"'},
    )
