"""Knowledge-base routes: question answering, retrieval only, document list."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool

from app.core.errors import AppError, ErrorResponse
from app.core.limits import Slots
from app.rag.retrieval import build_filters
from app.rag.store import StoreUnavailableError
from app.schemas.kb import (
    DocumentsResponse,
    QARequest,
    QAResponse,
    SearchFilters,
    SearchRequest,
    SearchResponse,
)
from app.services.knowledge import KnowledgeBaseService, KnowledgeBaseUnavailable

logger = logging.getLogger("vaxreach.api.kb")

ERRORS = {
    422: {"model": ErrorResponse, "description": "Invalid request (e.g. unknown filter value)."},
    502: {"model": ErrorResponse, "description": "The model provider returned an error."},
    503: {
        "model": ErrorResponse,
        "description": "An API key is missing (`provider_not_configured`) or the knowledge base "
        "is not ready (`knowledge_base_unavailable`).",
    },
}

router = APIRouter(prefix="/api/v1", tags=["knowledge"])


def _slots(request: Request, kind: str) -> Slots:
    """The app's concurrency cap for ``qa`` or ``search`` (created on first use)."""
    state = request.app.state
    name = f"{kind}_slots"
    if not hasattr(state, name):
        settings = state.settings
        if kind == "qa":
            slots = Slots("qa_busy", "Question answering", "QA_MAX_CONCURRENCY",
                          settings.qa_max_concurrency)  # fmt: skip
        else:
            slots = Slots("search_busy", "Knowledge-base search", "SEARCH_MAX_CONCURRENCY",
                          settings.search_max_concurrency)  # fmt: skip
        setattr(state, name, slots)
    return getattr(state, name)


def _kb(request: Request) -> KnowledgeBaseService:
    return request.app.state.knowledge


def _filters(filters: SearchFilters | None) -> dict[str, Any] | None:
    if filters is None:
        return None
    return build_filters(categories=filters.categories, barrier_codes=filters.barrier_codes)


def _not_configured(variable: str, what: str) -> AppError:
    return AppError(
        503,
        "provider_not_configured",
        f"{what} needs the environment variable {variable}, which is not set. "
        "Add it to .env and restart the service. See GET /health.",
        [{"field": variable, "message": "not set"}],
    )


def _unavailable(exc: KnowledgeBaseUnavailable) -> AppError:
    status = exc.status
    progress = status.get("progress")
    message = status.get("detail") or "The knowledge base is not ready."
    if progress:
        message += f" Progress: {progress['done']}/{progress['total']}."
    return AppError(
        503,
        "knowledge_base_unavailable",
        f"The knowledge base is not available ({status['status']}). {message}",
        [{"field": "knowledge_base", "message": message, "input": status["status"]}],
    )


def _provider_failure(exc: Exception) -> AppError:
    # Never echo the provider's message: it may quote request details.
    logger.warning("model provider call failed: %s", type(exc).__name__)
    return AppError(
        502,
        "provider_error",
        f"The model provider returned an error ({type(exc).__name__}). Check the API key and "
        "the provider's status, then try again.",
    )


async def _call(func: Any, *args: Any, **kwargs: Any) -> Any:
    try:
        return await run_in_threadpool(func, *args, **kwargs)
    except KnowledgeBaseUnavailable as exc:
        raise _unavailable(exc) from exc
    except StoreUnavailableError as exc:
        raise AppError(
            503, "database_unavailable", "The database is not available. See GET /health."
        ) from exc
    except AppError:
        raise
    except Exception as exc:  # noqa: BLE001 - provider SDK errors have many types
        raise _provider_failure(exc) from exc


@router.post(
    "/qa",
    response_model=QAResponse,
    responses=ERRORS,
    summary="Answer a question from the knowledge base, with citations",
    description=(
        "Retrieves the most relevant passages (vector search), asks the "
        "language model to answer **only** from them and to cite each statement as `[n]`, "
        "then checks every citation against the retrieved passages.\n\n"
        "* Citation numbers that do not match a passage are removed and `grounded` is false.\n"
        "* When the passages do not support an answer, `abstained` is true and the answer says "
        "so; nothing is invented.\n"
        "* `filters` restricts retrieval to documents tagged with given barrier codes or of "
        "given categories; unknown values are rejected with 422.\n"
        "* Needs the language-model API key (503 `provider_not_configured` names the missing "
        "variable). Without the embedding key, retrieval falls back to keyword search "
        "(`retrieval.method`)."
    ),
)
async def qa(payload: QARequest, request: Request) -> dict[str, Any]:
    kb = _kb(request)
    missing = kb.llm_ready()
    if missing is not None:
        raise _not_configured(missing, "Question answering")
    with _slots(request, "qa").take():
        answer, result = await _call(
            kb.answer, payload.question, payload.top_k, filters=_filters(payload.filters)
        )
    return {
        "answer": answer.answer,
        "citations": answer.citations,
        "grounded": answer.grounded,
        "abstained": answer.abstained,
        "abstain_reason": answer.reason,
        "retrieval": {
            "method": result.method,
            "top_k": payload.top_k,
            "passages": len(result.passages),
        },
    }


@router.post(
    "/kb/search",
    response_model=SearchResponse,
    responses=ERRORS,
    summary="Retrieve passages without generating an answer",
    description=(
        "Same request as `/qa` plus an optional `method`. Returns the ranked passages with "
        "their source metadata and never calls the language model, so it works without the "
        "language-model key. Without the embedding key the search is keyword-only "
        "(`method: keyword`)."
    ),
)
async def kb_search(payload: SearchRequest, request: Request) -> dict[str, Any]:
    kb = _kb(request)
    if payload.method in ("vector", "hybrid"):
        missing = kb.embedding_key_missing()
        if missing is not None:
            raise _not_configured(missing, f"{payload.method.capitalize()} search")
    with _slots(request, "search").take():
        result = await _call(
            kb.search,
            payload.question,
            payload.top_k,
            filters=_filters(payload.filters),
            method=payload.method,
        )
    return {
        "question": payload.question,
        "method": result.method,
        "passages": [
            {"rank": i, **{k: v for k, v in p.to_dict().items()}, "section": p.section or None}
            for i, p in enumerate(result.passages, 1)
        ],
    }


@router.get(
    "/kb/documents",
    response_model=DocumentsResponse,
    responses={503: ERRORS[503]},
    summary="Documents in the knowledge base",
    description=(
        "Title, publisher, category, link, licence, the barrier codes each document helps "
        "with, and its number of passages. Served from the packaged build, so it works "
        "without the database and without any key."
    ),
)
async def kb_documents(request: Request) -> dict[str, Any]:
    kb = _kb(request)
    try:
        documents = kb.documents()
    except KnowledgeBaseUnavailable as exc:
        raise _unavailable(exc) from exc
    return {
        "count": len(documents),
        "categories": kb.categories(),
        "documents": documents,
        "knowledge_base": kb.status(),
    }
