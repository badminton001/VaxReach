"""Health and readiness."""

from typing import Any, Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app import __version__
from app.agent.service import agent_capability
from app.core.providers import provider_status

router = APIRouter(tags=["health"])


class Capability(BaseModel):
    available: bool
    reason: str | None = Field(None, description="Why it is not available, and what to set.")
    method: str | None = Field(None, description="knowledge_search only: the search used.")


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"] = Field(
        ...,
        description="ok when the parts that need no API key are ready: the prediction model, "
        "the database and the knowledge-base data. A missing key never makes it degraded; "
        "see `capabilities`.",
    )
    version: str
    checks: dict[str, dict[str, Any]] = Field(
        ...,
        description="One entry per dependency: model, database, knowledge_base, llm, embedding. "
        "Each has a status and, when not ok, a detail that says what to fix. knowledge_base "
        "status is one of not_loaded, waiting_for_database, loading, rebuilding (with "
        "progress), ready, rebuild_required (vectors from another embedding provider and no "
        "key to recompute them; keyword search only) or failed.",
    )
    capabilities: dict[str, Capability] = Field(
        ...,
        description="Which features can be used right now: prediction, knowledge_search, qa, "
        "agent.",
    )

    model_config = {
        "json_schema_extra": {
            "example": {
                "status": "ok",
                "version": "1.0.0",
                "checks": {
                    "model": {
                        "status": "ok",
                        "model_version": "seasonal-lgbm-1.1.0",
                        "library_versions_match": True,
                    },
                    "database": {"status": "ok", "database": "vaxreach"},
                    "knowledge_base": {
                        "status": "ready",
                        "documents": 38,
                        "chunks": 376,
                        "embedding": {
                            "provider": "dashscope",
                            "model": "text-embedding-v4",
                            "dimensions": 1024,
                        },
                        "search_methods": ["vector", "hybrid", "keyword"],
                    },
                    "llm": {"status": "ok", "provider": "deepseek", "model": "deepseek-flash"},
                    "embedding": {"status": "ok", "provider": "dashscope", "dimensions": 1024},
                },
                "capabilities": {
                    "prediction": {"available": True},
                    "knowledge_search": {"available": True, "method": "vector"},
                    "qa": {"available": True},
                    "agent": {"available": True},
                },
            }
        }
    }


def _capabilities(checks: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    model, kb, llm = checks["model"], checks["knowledge_base"], checks["llm"]
    out: dict[str, dict[str, Any]] = {}
    out["prediction"] = (
        {"available": True}
        if model["status"] == "ok"
        else {"available": False, "reason": model.get("detail", "The model is not loaded.")}
    )
    if kb["status"] in ("ready", "rebuild_required"):
        methods = kb.get("search_methods", ["keyword"])
        search: dict[str, Any] = {"available": True, "method": methods[0]}
        if methods == ["keyword"]:
            why = (
                checks["embedding"].get("detail")
                if checks["embedding"]["status"] != "ok"
                else kb.get("detail")
            )
            search["reason"] = f"Keyword search only. {why or ''}".strip()
    else:
        detail = kb.get("detail") or "The knowledge base is not loaded."
        search = {"available": False, "reason": f"Knowledge base {kb['status']}: {detail}"}
    out["knowledge_search"] = search
    if not search["available"]:
        out["qa"] = {"available": False, "reason": search["reason"]}
    elif llm["status"] != "ok":
        out["qa"] = {"available": False, "reason": llm.get("detail", "Language model not set.")}
    else:
        out["qa"] = {"available": True}
        if search["method"] == "keyword":
            out["qa"]["reason"] = "Answers use keyword search only. " + search.get("reason", "")
    out["agent"] = agent_capability(checks)
    return out


async def _health(request: Request) -> HealthResponse:
    state = request.app.state
    checks: dict[str, dict[str, Any]] = {
        "model": state.prediction.status(),
        "database": await state.db.status(),
        "knowledge_base": state.knowledge.status(),
        **provider_status(state.settings),
    }
    kb_ok = checks["knowledge_base"]["status"] in ("ready", "rebuild_required")
    core_ok = checks["model"]["status"] == "ok" and checks["database"]["status"] == "ok" and kb_ok
    return HealthResponse(
        status="ok" if core_ok else "degraded",
        version=__version__,
        checks=checks,
        capabilities=_capabilities(checks),
    )


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Service health and readiness",
    description=(
        "Always answers 200 while the process is alive. `status` is `degraded` when the "
        "prediction model, the database or the knowledge-base data is not ready (for example "
        "for a few seconds after start-up while the knowledge base loads). `capabilities` "
        "says which features can be used with the configured keys. The `llm` and `embedding` "
        "entries "
        "show which provider is selected and, if its API key is missing, the name of the "
        "environment variable to set. No key value is ever returned."
    ),
)
async def health(request: Request) -> HealthResponse:
    return await _health(request)


@router.get("/api/v1/health", response_model=HealthResponse, include_in_schema=False)
async def health_v1(request: Request) -> HealthResponse:
    return await _health(request)
