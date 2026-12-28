"""VaxReach backend entry point.

    uv run uvicorn app.main:app --app-dir backend --reload

``create_app`` accepts ready-made components so that tests and the notebook can
run the real application in-process without a database or network access.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.agent.service import AgentService
from app.api import agent as agent_api
from app.api import health, kb, v1
from app.core.config import Settings, get_settings
from app.core.errors import install_error_handlers
from app.core.logging import configure_logging, install_request_middleware
from app.db.mongo import MongoDatabase
from app.schemas.predict import build_request_model
from app.services.knowledge import KnowledgeBaseService
from app.services.prediction import PredictionService, example_answers

DESCRIPTION = """
**VaxReach** helps community health workers decide whom to contact about the seasonal
flu vaccine and what to say.

This service exposes the prediction model: `POST /api/v1/predict` returns the probability
that a resident gets vaccinated, the outreach priority, the answers that drive the
prediction, the barriers to address and an attitude persona. `GET /api/v1/model/info`
describes the questionnaire and the model.

The knowledge base of public-health guidance is searched by `POST /api/v1/kb/search` and
answers questions with cited sources through `POST /api/v1/qa`.

The agent (`POST /api/v1/agent/chat`, streamed; `POST /api/v1/agent/run`, one response)
plans the steps for a request, calls the prediction API and the retrieval tool, writes a
cited outreach plan and saves it with a follow-up task. `GET /health` lists which features
are available with the configured API keys (`capabilities`).

All error responses share one format: `{"error": {"code", "message", "details"}, "request_id"}`.
Every response carries an `X-Request-ID` header.

*Decision support only. Not a diagnosis and not medical advice.*
"""

TAGS = [
    {"name": "prediction", "description": "Vaccination prediction and model information."},
    {"name": "profiles", "description": "Sample residents for demonstrations."},
    {"name": "history", "description": "Stored predictions."},
    {"name": "knowledge", "description": "Question answering and search over the guidance."},
    {"name": "agent", "description": "The outreach agent: prediction, retrieval and actions."},
    {"name": "agent records", "description": "Outreach plans, follow-up tasks, agent runs."},
    {"name": "health", "description": "Service health and readiness."},
]


def create_app(
    settings: Settings | None = None,
    *,
    prediction: PredictionService | None = None,
    database: Any | None = None,
    knowledge: KnowledgeBaseService | None = None,
    agent: AgentService | None = None,
) -> FastAPI:
    """Build the application.

    ``prediction``, ``database``, ``knowledge`` and ``agent`` default to the real model,
    MongoDB, the knowledge base stored there and the agent with the configured language
    model; pass substitutes (for example ``UnavailableDatabase()``) to run without them.
    """
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    # The model is loaded here rather than in the lifespan hook because the request
    # schema of /predict is generated from the model's feature specification.
    prediction = prediction or PredictionService.load()
    prediction.request_model = build_request_model(prediction.feature_specs, example_answers())
    database = (
        database
        if database is not None
        else MongoDatabase(settings.mongodb_uri, settings.mongodb_db, settings.mongodb_timeout_ms)
    )

    # The knowledge base is loaded in the background once the database answers, so
    # neither start-up nor predictions wait for it.
    knowledge = knowledge or KnowledgeBaseService(settings, database.knowledge_store())
    agent = agent or AgentService(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        await database.start()
        await knowledge.start()
        try:
            yield
        finally:
            await agent.close()
            await knowledge.close()
            await database.close()

    app = FastAPI(
        title="VaxReach API",
        summary="An agentic flu vaccination outreach advisor.",
        description=DESCRIPTION,
        version=__version__,
        openapi_tags=TAGS,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.prediction = prediction
    app.state.db = database
    app.state.knowledge = knowledge
    app.state.agent = agent
    agent.attach(app)

    install_error_handlers(app)
    install_request_middleware(app)
    if settings.cors_origin_list:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origin_list,
            allow_methods=["*"],
            allow_headers=["*"],
            expose_headers=["X-Request-ID"],
        )

    app.include_router(health.router)
    app.include_router(v1.build_router(prediction))
    app.include_router(kb.router)
    app.include_router(agent_api.router)
    return app


app = create_app()
