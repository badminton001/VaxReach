"""MongoDB storage of the knowledge base, built on the Haystack Atlas integration.

Collections (see docs/data-model.md): ``kb_chunks`` (text, vector, metadata; one
vector-search index and one full-text index), ``kb_documents`` (the registry) and
``kb_meta`` (which build and which embedding model the stored vectors belong to).

The Haystack document store uses a synchronous client, so everything here is
synchronous; the service calls it from worker threads.
"""

from __future__ import annotations

import threading
import time
from datetime import UTC, datetime
from typing import Any

from haystack import Document
from haystack.document_stores.types import DuplicatePolicy
from haystack.utils import Secret
from haystack_integrations.components.retrievers.mongodb_atlas import (
    MongoDBAtlasEmbeddingRetriever,
    MongoDBAtlasFullTextRetriever,
)
from haystack_integrations.document_stores.mongodb_atlas import MongoDBAtlasDocumentStore
from pymongo import MongoClient
from pymongo.errors import PyMongoError
from pymongo.operations import SearchIndexModel

CHUNKS = "kb_chunks"
DOCUMENTS = "kb_documents"
META = "kb_meta"
META_ID = "knowledge_base"
VECTOR_INDEX = "kb_vector_index"
FULLTEXT_INDEX = "kb_fulltext_index"
WRITE_BATCH = 100


class StoreUnavailableError(RuntimeError):
    """MongoDB cannot be reached or refused the operation."""


def with_timeouts(uri: str, timeout_ms: int) -> str:
    """``uri`` with server-selection and connect timeouts, unless it already sets them."""
    lowered = uri.lower()
    extra = [
        f"{name}={timeout_ms}"
        for name in ("serverSelectionTimeoutMS", "connectTimeoutMS")
        if name.lower() not in lowered
    ]
    if not extra:
        return uri
    separator = "&" if "?" in uri.split("/", 3)[-1] else ("?" if uri.count("/") > 2 else "/?")
    return uri + separator + "&".join(extra)


def vector_index_definition(dimensions: int) -> dict[str, Any]:
    # Metadata used in filters must be declared here, with the `meta.` prefix under
    # which Haystack stores it.
    return {
        "fields": [
            {"type": "vector", "path": "embedding", "numDimensions": dimensions,
             "similarity": "cosine"},
            {"type": "filter", "path": "meta.category"},
            {"type": "filter", "path": "meta.barrier_codes"},
            {"type": "filter", "path": "meta.doc_id"},
        ]
    }  # fmt: skip


FULLTEXT_INDEX_DEFINITION: dict[str, Any] = {
    "mappings": {
        "dynamic": False,
        "fields": {
            # English analyzer: lower-casing, stop words and stemming.
            "content": {"type": "string", "analyzer": "lucene.english"},
            "meta": {
                "type": "document",
                "fields": {
                    "category": {"type": "token"},
                    "barrier_codes": {"type": "token"},
                    "doc_id": {"type": "token"},
                },
            },
        },
    }
}


class KnowledgeStore:
    def __init__(
        self, uri: str, database: str, collection: str = CHUNKS, timeout_ms: int = 2000
    ) -> None:
        self.database_name = database
        self.collection_name = collection
        self._client: MongoClient = MongoClient(
            uri, serverSelectionTimeoutMS=timeout_ms, connectTimeoutMS=timeout_ms
        )
        self._db = self._client[database]
        # The connection string is passed explicitly: the integration's default is
        # to read the environment variable MONGO_CONNECTION_STRING. It creates its own
        # client, so the timeouts go into the string; otherwise a search against a
        # stopped server would block for the driver's default 30 seconds.
        self.haystack = MongoDBAtlasDocumentStore(
            mongo_connection_string=Secret.from_token(with_timeouts(uri, max(timeout_ms, 5000))),
            database_name=database,
            collection_name=collection,
            vector_search_index=VECTOR_INDEX,
            full_text_search_index=FULLTEXT_INDEX,
        )

    # -- helpers ---------------------------------------------------------------

    @property
    def _chunks(self):  # noqa: ANN202
        return self._db[self.collection_name]

    def _guard(self, exc: Exception) -> StoreUnavailableError:
        return StoreUnavailableError(f"{type(exc).__name__}: MongoDB operation failed")

    def ping(self) -> bool:
        try:
            self._client.admin.command("ping")
            return True
        except PyMongoError:
            return False

    def close(self) -> None:
        self._client.close()

    # -- build metadata --------------------------------------------------------

    def read_meta(self) -> dict[str, Any] | None:
        try:
            return self._db[META].find_one({"_id": f"{META_ID}:{self.collection_name}"})
        except PyMongoError as exc:
            raise self._guard(exc) from exc

    def write_meta(self, meta: dict[str, Any]) -> None:
        doc = {**meta, "_id": f"{META_ID}:{self.collection_name}", "updated_at": datetime.now(UTC)}
        try:
            self._db[META].replace_one({"_id": doc["_id"]}, doc, upsert=True)
        except PyMongoError as exc:
            raise self._guard(exc) from exc

    def count(self) -> int:
        try:
            return self._chunks.count_documents({})
        except PyMongoError as exc:
            raise self._guard(exc) from exc

    # -- loading ---------------------------------------------------------------

    def _index_states(self) -> dict[str, dict[str, Any]]:
        return {i["name"]: i for i in self._chunks.list_search_indexes()}

    def prepare(self, dimensions: int, timeout: float = 180.0) -> None:
        """Empty the chunk collection and make sure both search indexes exist with
        the right definition. The vector index is recreated when its size changed."""
        try:
            if self.collection_name not in self._db.list_collection_names():
                self._db.create_collection(self.collection_name)
            self._chunks.delete_many({})
            states = self._index_states()
            current = states.get(VECTOR_INDEX, {}).get("latestDefinition", {}).get("fields", [])
            wanted = vector_index_definition(dimensions)
            if VECTOR_INDEX in states and current != wanted["fields"]:
                self._chunks.drop_search_index(VECTOR_INDEX)
                deadline = time.monotonic() + timeout
                while VECTOR_INDEX in self._index_states():
                    if time.monotonic() > deadline:
                        raise StoreUnavailableError("the old vector index was not removed in time")
                    time.sleep(0.5)
                states.pop(VECTOR_INDEX)
            models = []
            if VECTOR_INDEX not in states:
                models.append(
                    SearchIndexModel(name=VECTOR_INDEX, type="vectorSearch", definition=wanted)
                )
            if FULLTEXT_INDEX not in states:
                models.append(
                    SearchIndexModel(
                        name=FULLTEXT_INDEX, type="search", definition=FULLTEXT_INDEX_DEFINITION
                    )
                )
            if models:
                self._chunks.create_search_indexes(models)
        except PyMongoError as exc:
            raise self._guard(exc) from exc

    def write_chunks(self, documents: list[Document]) -> int:
        try:
            return self.haystack.write_documents(documents, policy=DuplicatePolicy.OVERWRITE)
        except Exception as exc:  # the integration wraps driver errors in its own types
            raise self._guard(exc) from exc

    def wait_searchable(
        self,
        expected: int,
        probe: Document,
        timeout: float = 180.0,
        stop: threading.Event | None = None,
    ) -> float:
        """Block until both indexes are queryable and have indexed every chunk.

        Search indexes are updated asynchronously after a write. Full text: the
        index must report ``expected`` documents. Vector: the stored vector of
        ``probe`` must retrieve ``probe`` itself.
        """
        start = time.monotonic()
        last = "indexes not queryable yet"
        while time.monotonic() - start < timeout:
            if stop is not None and stop.is_set():
                raise StoreUnavailableError("stopped while waiting for the search indexes")
            try:
                states = self._index_states()
                if all(states.get(n, {}).get("queryable") for n in (VECTOR_INDEX, FULLTEXT_INDEX)):
                    counted = list(
                        self._chunks.aggregate(
                            [
                                {
                                    "$searchMeta": {
                                        "index": FULLTEXT_INDEX,
                                        "exists": {"path": "content"},
                                        "count": {"type": "total"},
                                    }
                                }
                            ]
                        )
                    )
                    total = counted[0]["count"]["total"] if counted else 0
                    hits = self.haystack._embedding_retrieval(probe.embedding, top_k=1)
                    if total == expected and hits and hits[0].id == probe.id:
                        return time.monotonic() - start
                    last = f"full-text index has {total} of {expected} chunks"
            except PyMongoError as exc:
                raise self._guard(exc) from exc
            except Exception as exc:  # noqa: BLE001 - index still initialising
                last = f"{type(exc).__name__}"
            time.sleep(0.5)
        raise StoreUnavailableError(f"search indexes were not ready after {timeout:.0f}s ({last})")

    def replace_registry(self, documents: list[dict[str, Any]]) -> None:
        try:
            self._db[DOCUMENTS].delete_many({})
            if documents:
                self._db[DOCUMENTS].insert_many(
                    [{"_id": d["doc_id"], **{k: v for k, v in d.items() if k != "doc_id"}}
                     for d in documents]
                )  # fmt: skip
        except PyMongoError as exc:
            raise self._guard(exc) from exc

    def drop(self) -> None:
        """Remove the chunk collection with its indexes and metadata (evaluation runs)."""
        try:
            self._chunks.drop()
            self._db[META].delete_one({"_id": f"{META_ID}:{self.collection_name}"})
        except PyMongoError as exc:
            raise self._guard(exc) from exc

    # -- retrieval components --------------------------------------------------

    def vector_retriever(self) -> MongoDBAtlasEmbeddingRetriever:
        return MongoDBAtlasEmbeddingRetriever(document_store=self.haystack)

    def fulltext_retriever(self) -> MongoDBAtlasFullTextRetriever:
        return MongoDBAtlasFullTextRetriever(document_store=self.haystack)
