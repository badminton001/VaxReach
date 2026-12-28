"""MongoDB access layer.

The service must stay usable when the database is down (predictions are still
returned, only not stored), so:

* the client is created without connecting, and a background task keeps probing
  the server; once it answers, indexes are created and sample data is seeded;
* while the server is known to be unreachable, operations fail immediately with
  ``DatabaseUnavailableError`` instead of each waiting for a network timeout.

Collections and indexes are documented in ``docs/data-model.md``.
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pymongo import ASCENDING, DESCENDING, AsyncMongoClient, ReturnDocument
from pymongo.errors import PyMongoError

logger = logging.getLogger("vaxreach.db")

SAMPLE_PROFILES_PATH = Path(__file__).resolve().parents[1] / "data" / "sample_profiles.json"

PROFILES = "profiles"
PREDICTIONS = "predictions"
# Agent
OUTREACH_PLANS = "outreach_plans"
FOLLOWUP_TASKS = "followup_tasks"
CONVERSATIONS = "conversations"
AGENT_RUNS = "agent_runs"
FILES = "files"
# Only this many messages of a conversation are returned (and fed back to the agent).
CONVERSATION_WINDOW = 20

RETRY_SECONDS = 5.0
RECHECK_SECONDS = 20.0


class DatabaseUnavailableError(RuntimeError):
    """The database cannot be reached right now."""


def load_sample_profiles(path: Path = SAMPLE_PROFILES_PATH) -> list[dict[str, Any]]:
    """Sample resident profiles bundled with the backend image."""
    return json.loads(path.read_text(encoding="utf-8"))["profiles"]


def _public(doc: dict[str, Any] | None) -> dict[str, Any] | None:
    """Rename Mongo's ``_id`` to ``id`` and make timestamps JSON-friendly."""
    if doc is None:
        return None
    out = {("id" if k == "_id" else k): v for k, v in doc.items()}
    for key, value in out.items():
        if isinstance(value, datetime):
            # Mongo returns naive UTC datetimes.
            out[key] = value.replace(tzinfo=UTC).isoformat().replace("+00:00", "Z")
    return out


class MongoDatabase:
    """Async MongoDB client with lazy connection, index creation and seeding."""

    def __init__(self, uri: str, name: str, timeout_ms: int = 2000) -> None:
        self._uri = uri
        self._name = name
        self._timeout_ms = timeout_ms
        self._client: AsyncMongoClient | None = None
        self._monitor: asyncio.Task | None = None
        self.available = False
        self.initialised = False
        self.last_error: str | None = "not connected yet"

    # -- lifecycle -------------------------------------------------------------

    async def start(self) -> None:
        self._client = AsyncMongoClient(
            self._uri,
            serverSelectionTimeoutMS=self._timeout_ms,
            connectTimeoutMS=self._timeout_ms,
            tz_aware=False,
        )
        await self._probe()
        self._monitor = asyncio.create_task(self._monitor_loop(), name="mongodb-monitor")

    async def close(self) -> None:
        if self._monitor is not None:
            self._monitor.cancel()
            try:
                await self._monitor
            except asyncio.CancelledError:
                pass
        if self._client is not None:
            await self._client.close()

    @property
    def _db(self):  # noqa: ANN202
        if self._client is None or not self.available:
            raise DatabaseUnavailableError(self.last_error or "database is not available")
        return self._client[self._name]

    async def _probe(self) -> None:
        """Ping the server; on first success create indexes and seed sample data."""
        assert self._client is not None
        try:
            await self._client.admin.command("ping")
            if not self.initialised:
                await self._initialise()
                self.initialised = True
            if not self.available:
                logger.info("MongoDB is available (database %r)", self._name)
            self.available, self.last_error = True, None
        except PyMongoError as exc:
            if self.available or self.last_error == "not connected yet":
                logger.warning("MongoDB is not reachable: %s", type(exc).__name__)
            self.available = False
            self.last_error = f"{type(exc).__name__}: cannot reach the MongoDB server"

    async def _monitor_loop(self) -> None:
        while True:
            await asyncio.sleep(RECHECK_SECONDS if self.available else RETRY_SECONDS)
            await self._probe()

    async def _initialise(self) -> None:
        assert self._client is not None
        db = self._client[self._name]
        await db[PREDICTIONS].create_index([("created_at", DESCENDING)])
        await db[PREDICTIONS].create_index([("profile_id", ASCENDING), ("created_at", DESCENDING)])
        for name in (OUTREACH_PLANS, FOLLOWUP_TASKS, AGENT_RUNS):
            await db[name].create_index([("created_at", DESCENDING)])
        await db[OUTREACH_PLANS].create_index(
            [("profile_id", ASCENDING), ("created_at", DESCENDING)]
        )
        await db[FOLLOWUP_TASKS].create_index([("status", ASCENDING), ("due_date", ASCENDING)])
        await db[AGENT_RUNS].create_index([("session_id", ASCENDING), ("created_at", DESCENDING)])
        await db[CONVERSATIONS].create_index([("updated_at", DESCENDING)])
        if await db[PROFILES].estimated_document_count() == 0:
            now = datetime.now(UTC)
            docs = [
                {"_id": p["id"], **{k: v for k, v in p.items() if k != "id"}, "created_at": now}
                for p in load_sample_profiles()
            ]
            await db[PROFILES].insert_many(docs)
            logger.info("seeded %d sample profiles", len(docs))

    def _failed(self, exc: PyMongoError) -> DatabaseUnavailableError:
        self.available = False
        self.last_error = f"{type(exc).__name__}: cannot reach the MongoDB server"
        logger.warning("MongoDB operation failed: %s", type(exc).__name__)
        return DatabaseUnavailableError(self.last_error)

    def knowledge_store(self) -> Any:
        """Synchronous store for the knowledge base on the same server and database
        (the Haystack MongoDB integration is synchronous)."""
        from app.rag.store import KnowledgeStore

        return KnowledgeStore(self._uri, self._name, timeout_ms=self._timeout_ms)

    async def status(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "status": "ok" if self.available else "unavailable",
            "database": self._name,
        }
        if not self.available:
            out["detail"] = self.last_error
        return out

    # -- profiles --------------------------------------------------------------

    async def list_profiles(self) -> list[dict[str, Any]]:
        try:
            cursor = self._db[PROFILES].find().sort("_id", ASCENDING)
            return [_public(d) async for d in cursor]
        except PyMongoError as exc:
            raise self._failed(exc) from exc

    async def get_profile(self, profile_id: str) -> dict[str, Any] | None:
        try:
            return _public(await self._db[PROFILES].find_one({"_id": profile_id}))
        except PyMongoError as exc:
            raise self._failed(exc) from exc

    # -- predictions -----------------------------------------------------------

    async def insert_prediction(self, record: dict[str, Any]) -> None:
        doc = {"_id": record["id"], **{k: v for k, v in record.items() if k != "id"}}
        try:
            await self._db[PREDICTIONS].insert_one(doc)
        except PyMongoError as exc:
            raise self._failed(exc) from exc

    async def get_prediction(self, prediction_id: str) -> dict[str, Any] | None:
        try:
            return _public(await self._db[PREDICTIONS].find_one({"_id": prediction_id}))
        except PyMongoError as exc:
            raise self._failed(exc) from exc

    async def list_predictions(
        self, limit: int = 20, profile_id: str | None = None
    ) -> list[dict[str, Any]]:
        query = {"profile_id": profile_id} if profile_id else {}
        try:
            cursor = self._db[PREDICTIONS].find(query).sort("created_at", DESCENDING).limit(limit)
            return [_public(d) async for d in cursor]
        except PyMongoError as exc:
            raise self._failed(exc) from exc

    # -- agent: plans, tasks, runs, conversations, files ------------------------------
    #
    # Writes are keyed by an ID the caller derives from the run and the request, and
    # use replace-with-upsert, so a retried tool call never creates a second record.

    async def _save(self, collection: str, record: dict[str, Any]) -> None:
        doc = {"_id": record["id"], **{k: v for k, v in record.items() if k != "id"}}
        try:
            await self._db[collection].replace_one({"_id": doc["_id"]}, doc, upsert=True)
        except PyMongoError as exc:
            raise self._failed(exc) from exc

    async def _get(self, collection: str, record_id: str) -> dict[str, Any] | None:
        try:
            return _public(await self._db[collection].find_one({"_id": record_id}))
        except PyMongoError as exc:
            raise self._failed(exc) from exc

    async def _list(
        self, collection: str, query: dict[str, Any], limit: int, projection: Any = None
    ) -> list[dict[str, Any]]:
        try:
            cursor = (
                self._db[collection]
                .find(query, projection)
                .sort("created_at", DESCENDING)
                .limit(limit)
            )
            return [_public(d) async for d in cursor]
        except PyMongoError as exc:
            raise self._failed(exc) from exc

    async def save_outreach_plan(self, record: dict[str, Any]) -> None:
        await self._save(OUTREACH_PLANS, record)

    async def get_outreach_plan(self, plan_id: str) -> dict[str, Any] | None:
        return await self._get(OUTREACH_PLANS, plan_id)

    async def list_outreach_plans(
        self, limit: int = 20, profile_id: str | None = None
    ) -> list[dict[str, Any]]:
        return await self._list(
            OUTREACH_PLANS, {"profile_id": profile_id} if profile_id else {}, limit
        )

    async def set_outreach_plan_status(
        self,
        plan_id: str,
        status: str,
        note: str | None = None,
        replaced_by: str | None = None,
    ) -> dict[str, Any] | None:
        """Set an outreach plan's status (e.g. ``superseded`` on a correction) and record
        the change in its history. Idempotent when the plan already has that status."""
        now = datetime.now(UTC)
        change = {"status": status, "at": now.isoformat().replace("+00:00", "Z")}
        if note:
            change["note"] = note
        updates: dict[str, Any] = {"status": status, "updated_at": now}
        if replaced_by:
            updates["replaced_by"] = replaced_by
        plans = self._db[OUTREACH_PLANS]
        try:
            doc = await plans.find_one_and_update(
                {"_id": plan_id, "status": {"$ne": status}},
                {"$set": updates, "$push": {"status_history": change}},
                return_document=ReturnDocument.AFTER,
            )
            if doc is None:
                doc = await plans.find_one({"_id": plan_id})
        except PyMongoError as exc:
            raise self._failed(exc) from exc
        return _public(doc)

    async def save_followup_task(self, record: dict[str, Any]) -> None:
        await self._save(FOLLOWUP_TASKS, record)

    async def get_followup_task(self, task_id: str) -> dict[str, Any] | None:
        return await self._get(FOLLOWUP_TASKS, task_id)

    async def list_followup_tasks(
        self, limit: int = 50, status: str | None = None
    ) -> list[dict[str, Any]]:
        return await self._list(FOLLOWUP_TASKS, {"status": status} if status else {}, limit)

    async def set_followup_task_status(
        self, task_id: str, status: str, note: str | None = None
    ) -> dict[str, Any] | None:
        """Set a task's status, record when, and append the change to its history.

        Setting the status it already has changes nothing (idempotent). Returns the
        task, or None if there is no such task."""
        now = datetime.now(UTC)
        change = {"status": status, "at": now.isoformat().replace("+00:00", "Z")}
        if note:
            change["note"] = note
        tasks = self._db[FOLLOWUP_TASKS]
        try:
            doc = await tasks.find_one_and_update(
                {"_id": task_id, "status": {"$ne": status}},
                {
                    "$set": {"status": status, "updated_at": now},
                    "$push": {"status_history": change},
                },
                return_document=ReturnDocument.AFTER,
            )
            if doc is None:  # no such task, or already in that status
                doc = await tasks.find_one({"_id": task_id})
        except PyMongoError as exc:
            raise self._failed(exc) from exc
        return _public(doc)

    async def save_agent_run(self, record: dict[str, Any]) -> None:
        await self._save(AGENT_RUNS, record)

    async def get_agent_run(self, run_id: str) -> dict[str, Any] | None:
        return await self._get(AGENT_RUNS, run_id)

    async def list_agent_runs(
        self, limit: int = 20, session_id: str | None = None
    ) -> list[dict[str, Any]]:
        # The list leaves out the step-by-step trace; GET .../runs/{id} returns it.
        query = {"session_id": session_id} if session_id else {}
        return await self._list(AGENT_RUNS, query, limit, {"trace": 0})

    async def get_conversation(self, session_id: str) -> dict[str, Any] | None:
        try:
            doc = await self._db[CONVERSATIONS].find_one(
                {"_id": session_id}, {"messages": {"$slice": -CONVERSATION_WINDOW}}
            )
        except PyMongoError as exc:
            raise self._failed(exc) from exc
        return _public(doc)

    async def append_conversation(
        self, session_id: str, messages: list[dict[str, Any]], fields: dict[str, Any]
    ) -> None:
        """Add messages to a conversation, creating it on first use. ``fields`` (for
        example the profile last discussed) are set on the conversation."""
        now = datetime.now(UTC)
        try:
            await self._db[CONVERSATIONS].update_one(
                {"_id": session_id},
                {
                    "$push": {"messages": {"$each": messages}},
                    "$set": {**fields, "updated_at": now},
                    "$setOnInsert": {"created_at": now},
                },
                upsert=True,
            )
        except PyMongoError as exc:
            raise self._failed(exc) from exc

    async def save_file(self, record: dict[str, Any]) -> None:
        await self._save(FILES, record)

    async def get_file(self, file_id: str) -> dict[str, Any] | None:
        try:
            return await self._db[FILES].find_one({"_id": file_id})
        except PyMongoError as exc:
            raise self._failed(exc) from exc


class UnavailableDatabase:
    """Stand-in used when no database is configured (tests, the notebook demo).

    Every operation behaves exactly like a MongoDB server that cannot be reached.
    """

    available = False

    def __init__(self, reason: str = "no database configured") -> None:
        self.last_error = reason

    async def start(self) -> None:
        return None

    async def close(self) -> None:
        return None

    async def status(self) -> dict[str, Any]:
        return {"status": "unavailable", "detail": self.last_error}

    def knowledge_store(self) -> None:
        """No knowledge-base store: the knowledge base reports that no database is set."""
        return None

    def _raise(self, *args: Any, **kwargs: Any) -> Any:
        raise DatabaseUnavailableError(self.last_error)

    async def list_profiles(self) -> list[dict[str, Any]]:
        self._raise()

    async def get_profile(self, profile_id: str) -> dict[str, Any] | None:
        self._raise()

    async def insert_prediction(self, record: dict[str, Any]) -> None:
        self._raise()

    async def get_prediction(self, prediction_id: str) -> dict[str, Any] | None:
        self._raise()

    async def list_predictions(
        self, limit: int = 20, profile_id: str | None = None
    ) -> list[dict[str, Any]]:
        self._raise()

    # -- agent collections: every read and write fails in the same way ---------------

    async def save_outreach_plan(self, record: dict[str, Any]) -> None:
        self._raise()

    async def get_outreach_plan(self, plan_id: str) -> dict[str, Any] | None:
        self._raise()

    async def list_outreach_plans(
        self, limit: int = 20, profile_id: str | None = None
    ) -> list[dict[str, Any]]:
        self._raise()

    async def set_outreach_plan_status(
        self,
        plan_id: str,
        status: str,
        note: str | None = None,
        replaced_by: str | None = None,
    ) -> dict[str, Any] | None:
        self._raise()

    async def save_followup_task(self, record: dict[str, Any]) -> None:
        self._raise()

    async def get_followup_task(self, task_id: str) -> dict[str, Any] | None:
        self._raise()

    async def list_followup_tasks(
        self, limit: int = 50, status: str | None = None
    ) -> list[dict[str, Any]]:
        self._raise()

    async def set_followup_task_status(
        self, task_id: str, status: str, note: str | None = None
    ) -> dict[str, Any] | None:
        self._raise()

    async def save_agent_run(self, record: dict[str, Any]) -> None:
        self._raise()

    async def get_agent_run(self, run_id: str) -> dict[str, Any] | None:
        self._raise()

    async def list_agent_runs(
        self, limit: int = 20, session_id: str | None = None
    ) -> list[dict[str, Any]]:
        self._raise()

    async def get_conversation(self, session_id: str) -> dict[str, Any] | None:
        self._raise()

    async def append_conversation(
        self, session_id: str, messages: list[dict[str, Any]], fields: dict[str, Any]
    ) -> None:
        self._raise()

    async def save_file(self, record: dict[str, Any]) -> None:
        self._raise()

    async def get_file(self, file_id: str) -> dict[str, Any] | None:
        self._raise()
