"""Shared fixtures. Nothing here needs a network connection, a database or an API key."""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any

import pytest
from app.core.config import Settings
from app.db.mongo import UnavailableDatabase, load_sample_profiles
from app.main import create_app
from app.services.prediction import PredictionService
from fastapi.testclient import TestClient

from tests.fakes_kb import FakeKnowledgeStore


def make_settings(**overrides: Any) -> Settings:
    """Settings that ignore the developer's .env and shell environment."""
    values: dict[str, Any] = {
        "llm_provider": "deepseek",
        "embedding_provider": "dashscope",
        "deepseek_api_key": None,
        "dashscope_api_key": None,
        "openai_api_key": None,
        "gemini_api_key": None,
        "llm_model": "",
        "llm_base_url": "",
        "embedding_model": "",
        "embedding_base_url": "",
        "mongodb_uri": "mongodb://127.0.0.1:1/?directConnection=true",
        "mongodb_db": "vaxreach_test",
        "log_level": "WARNING",
        "cors_origins": "http://localhost:3000",
    }
    return Settings(_env_file=None, **{**values, **overrides})


class FakeDatabase:
    """In-memory stand-in with the same interface as ``MongoDatabase``."""

    available = True

    def __init__(self) -> None:
        self.profiles = {p["id"]: p for p in load_sample_profiles()}
        self.predictions: dict[str, dict[str, Any]] = {}
        self.plans: dict[str, dict[str, Any]] = {}
        self.tasks: dict[str, dict[str, Any]] = {}
        self.runs: dict[str, dict[str, Any]] = {}
        self.conversations: dict[str, dict[str, Any]] = {}
        self.files: dict[str, dict[str, Any]] = {}
        self.kb_store = FakeKnowledgeStore()

    def knowledge_store(self) -> FakeKnowledgeStore:
        return self.kb_store

    async def start(self) -> None:
        return None

    async def close(self) -> None:
        return None

    async def status(self) -> dict[str, Any]:
        return {"status": "ok", "database": "fake"}

    async def list_profiles(self) -> list[dict[str, Any]]:
        return list(self.profiles.values())

    async def get_profile(self, profile_id: str) -> dict[str, Any] | None:
        return self.profiles.get(profile_id)

    async def insert_prediction(self, record: dict[str, Any]) -> None:
        self.predictions[record["id"]] = record

    @staticmethod
    def _public(record: dict[str, Any]) -> dict[str, Any]:
        created = record["created_at"]
        if isinstance(created, datetime):
            created = created.astimezone(UTC).isoformat()
        return {**record, "created_at": created}

    async def get_prediction(self, prediction_id: str) -> dict[str, Any] | None:
        record = self.predictions.get(prediction_id)
        return self._public(record) if record else None

    async def list_predictions(
        self, limit: int = 20, profile_id: str | None = None
    ) -> list[dict[str, Any]]:
        rows = [
            r for r in self.predictions.values() if not profile_id or r["profile_id"] == profile_id
        ]
        rows.sort(key=lambda r: r["created_at"], reverse=True)
        return [self._public(r) for r in rows[:limit]]

    # -- agent collections (same semantics as MongoDatabase: upsert by id) ---------------

    def _rows(self, table: dict[str, dict[str, Any]], limit: int, **match: Any) -> list[dict]:
        rows = [r for r in table.values() if all(v is None or r.get(k) == v
                                                 for k, v in match.items())]  # fmt: skip
        rows.sort(key=lambda r: r["created_at"], reverse=True)
        return [self._public(r) for r in rows[:limit]]

    async def save_outreach_plan(self, record: dict[str, Any]) -> None:
        self.plans[record["id"]] = record

    async def get_outreach_plan(self, plan_id: str) -> dict[str, Any] | None:
        record = self.plans.get(plan_id)
        return self._public(record) if record else None

    async def list_outreach_plans(
        self, limit: int = 20, profile_id: str | None = None
    ) -> list[dict[str, Any]]:
        return self._rows(self.plans, limit, profile_id=profile_id)

    async def set_outreach_plan_status(
        self,
        plan_id: str,
        status: str,
        note: str | None = None,
        replaced_by: str | None = None,
    ) -> dict[str, Any] | None:
        record = self.plans.get(plan_id)
        if record is None:
            return None
        if record["status"] != status:
            now = datetime.now(UTC)
            change = {"status": status, "at": now.isoformat().replace("+00:00", "Z")}
            if note:
                change["note"] = note
            record["status"] = status
            record["updated_at"] = change["at"]
            if replaced_by:
                record["replaced_by"] = replaced_by
            record["status_history"] = [*record.get("status_history", []), change]
        return self._public(record)

    async def save_followup_task(self, record: dict[str, Any]) -> None:
        self.tasks[record["id"]] = record

    async def get_followup_task(self, task_id: str) -> dict[str, Any] | None:
        record = self.tasks.get(task_id)
        return self._public(record) if record else None

    async def list_followup_tasks(
        self, limit: int = 50, status: str | None = None
    ) -> list[dict[str, Any]]:
        return self._rows(self.tasks, limit, status=status)

    async def set_followup_task_status(
        self, task_id: str, status: str, note: str | None = None
    ) -> dict[str, Any] | None:
        record = self.tasks.get(task_id)
        if record is None:
            return None
        if record["status"] != status:
            now = datetime.now(UTC)
            change = {"status": status, "at": now.isoformat().replace("+00:00", "Z")}
            if note:
                change["note"] = note
            record["status"] = status
            record["updated_at"] = change["at"]
            record["status_history"] = [*record.get("status_history", []), change]
        return self._public(record)

    async def save_agent_run(self, record: dict[str, Any]) -> None:
        self.runs[record["id"]] = record

    async def get_agent_run(self, run_id: str) -> dict[str, Any] | None:
        record = self.runs.get(run_id)
        return self._public(record) if record else None

    async def list_agent_runs(
        self, limit: int = 20, session_id: str | None = None
    ) -> list[dict[str, Any]]:
        rows = self._rows(self.runs, limit, session_id=session_id)
        return [{k: v for k, v in r.items() if k != "trace"} for r in rows]

    async def get_conversation(self, session_id: str) -> dict[str, Any] | None:
        conversation = self.conversations.get(session_id)
        if conversation is None:
            return None
        return {**conversation, "id": session_id, "messages": conversation["messages"][-20:]}

    async def append_conversation(
        self, session_id: str, messages: list[dict[str, Any]], fields: dict[str, Any]
    ) -> None:
        conversation = self.conversations.setdefault(session_id, {"messages": []})
        conversation["messages"].extend(messages)
        conversation.update(fields)

    async def save_file(self, record: dict[str, Any]) -> None:
        self.files[record["id"]] = record

    async def get_file(self, file_id: str) -> dict[str, Any] | None:
        return self.files.get(file_id)


@pytest.fixture(scope="session")
def service() -> PredictionService:
    return PredictionService.load()


@pytest.fixture
def settings() -> Settings:
    return make_settings()


@pytest.fixture
def db() -> FakeDatabase:
    return FakeDatabase()


def wait_for_knowledge(client: TestClient, states: tuple[str, ...] = ("ready",)) -> None:
    """Block until the background knowledge-base load reaches one of ``states``."""
    deadline = time.monotonic() + 20
    knowledge = client.app.state.knowledge
    while knowledge.state not in states:
        assert time.monotonic() < deadline, knowledge.status()
        time.sleep(0.02)


@pytest.fixture
def client(service: PredictionService, settings: Settings, db: FakeDatabase) -> TestClient:
    with TestClient(create_app(settings, prediction=service, database=db)) as c:
        wait_for_knowledge(c)
        yield c


@pytest.fixture
def client_no_db(service: PredictionService, settings: Settings) -> TestClient:
    with TestClient(create_app(settings, prediction=service, database=UnavailableDatabase())) as c:
        yield c
