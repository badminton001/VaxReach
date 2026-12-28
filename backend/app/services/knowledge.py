"""Knowledge-base service: keeps the MongoDB copy of the knowledge base current and
answers searches and questions from it.

Life cycle (all in a background task, so start-up and predictions never wait):

1. wait until the database answers;
2. compare what is stored (``kb_meta``: build id, embedding provider/model/size,
   chunk count) with the packaged build and the configured embedding provider;
3. if they match, use the stored data as it is;
   if the database is empty or holds another build, seed it from the packaged
   chunks and vectors (no API call);
   if the configured embedding provider differs from the one that computed the
   packaged vectors, re-embed the packaged chunks with the configured provider
   and rebuild the vector index (needs that provider's key; without it the
   packaged chunks are loaded anyway so that keyword search works, and the
   status says which variable is missing);
4. keep checking: if the database goes away the status says so, and when it comes
   back (possibly empty) step 2 runs again.

``status()`` feeds ``/health``. Searches and answers run in worker threads because
the Haystack MongoDB integration and the model clients are synchronous.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any, Generic, TypeVar

from app.core.config import Settings
from app.core.providers import (
    ProviderError,
    create_chat_generator,
    create_document_embedder,
    create_text_embedder,
    embedding_signature,
    resolve_embedding,
    resolve_llm,
)
from app.rag.artifact import ArtifactError, KnowledgeArtifact, load_artifact
from app.rag.ingest import embed_chunks, to_documents
from app.rag.qa import Answer, AnswerGenerator
from app.rag.retrieval import DEFAULT_METHOD, Retriever, SearchResult
from app.rag.store import WRITE_BATCH

logger = logging.getLogger("vaxreach.knowledge")

RETRY_SECONDS = 5.0
RECHECK_SECONDS = 20.0
DB_UNREACHABLE = "The MongoDB server cannot be reached."

# States reported by status()["status"].
NOT_LOADED = "not_loaded"
WAITING = "waiting_for_database"
LOADING = "loading"
REBUILDING = "rebuilding"
READY = "ready"
REBUILD_REQUIRED = "rebuild_required"  # vectors from another provider, and no key to redo them
FAILED = "failed"
# States in which the stored chunks can be searched (at least by keyword).
SEARCHABLE = (READY, REBUILD_REQUIRED)


class KnowledgeBaseUnavailable(RuntimeError):
    """The knowledge base cannot serve searches right now; ``status`` says why."""

    def __init__(self, status: dict[str, Any]) -> None:
        super().__init__(status.get("detail") or status["status"])
        self.status = status


class _Stopped(Exception):
    pass


T = TypeVar("T")
POOL_IDLE = 8  # idle pipelines / generators kept per pool


class Pool(Generic[T]):
    """Objects that one request uses at a time, created on demand and reused.

    A Haystack pipeline and its components are not documented as safe to run from
    several threads at once, so each concurrent request borrows its own instead of
    queueing for a shared one behind a lock. ``key`` identifies how the objects were
    built (for retrievers: whether vectors are usable, and the build); when it
    changes, the pooled objects are dropped and new ones are built. At most
    ``max_idle`` objects are kept between requests.
    """

    def __init__(self, max_idle: int = POOL_IDLE) -> None:
        self._lock = threading.Lock()
        self._idle: list[T] = []
        self._key: Any = None
        self._max_idle = max_idle
        self.created = 0

    @contextmanager
    def borrow(self, key: Any, factory: Callable[[], T]) -> Iterator[T]:
        with self._lock:
            if key != self._key:
                self._idle.clear()
                self._key = key
            item = self._idle.pop() if self._idle else None
        if item is None:
            item = factory()
            with self._lock:
                self.created += 1
        try:
            yield item
        finally:
            with self._lock:
                if key == self._key and len(self._idle) < self._max_idle:
                    self._idle.append(item)


class KnowledgeBaseService:
    """``store`` is a ``KnowledgeStore`` (or a stand-in); ``None`` means no database is
    configured, in which case only the document list is served. The factories default
    to the provider adapter layer and exist so that tests can run without keys."""

    def __init__(
        self,
        settings: Settings,
        store: Any | None,
        *,
        artifact_loader: Callable[[], KnowledgeArtifact] = load_artifact,
        document_embedder_factory: Callable[[Settings], Any] = create_document_embedder,
        text_embedder_factory: Callable[[Settings], Any] = create_text_embedder,
        generator_factory: Callable[[Settings], Any] = create_chat_generator,
        retry_seconds: float = RETRY_SECONDS,
        recheck_seconds: float = RECHECK_SECONDS,
    ) -> None:
        self.settings = settings
        self.store = store
        self._artifact_loader = artifact_loader
        self._document_embedder_factory = document_embedder_factory
        self._text_embedder_factory = text_embedder_factory
        self._generator_factory = generator_factory
        self._retry = retry_seconds
        self._recheck = recheck_seconds

        self.artifact: KnowledgeArtifact | None = None
        self.artifact_error: str | None = None
        self._state: dict[str, Any] = {"status": NOT_LOADED}
        self._stored: dict[str, Any] | None = None  # kb_meta of the data being served
        self._lock = threading.Lock()  # guards _state and _stored
        # A retrieval pipeline (with its embedder's HTTP client) or an answer generator
        # is used by one request at a time; concurrent requests each borrow their own,
        # so none waits while another one waits for the provider.
        self._retrievers: Pool[Retriever] = Pool(max_idle=POOL_IDLE)
        self._generators: Pool[AnswerGenerator] = Pool(max_idle=POOL_IDLE)
        self._task: asyncio.Task | None = None
        self._stop = threading.Event()

        try:
            self.artifact = artifact_loader()
        except ArtifactError as exc:
            self.artifact_error = str(exc)
            self._set(FAILED, detail=self.artifact_error)
        if self.artifact is not None and store is None:
            self._set(WAITING, detail="no database configured")

    # -- state ---------------------------------------------------------------------

    def _set(self, status: str, **fields: Any) -> None:
        with self._lock:
            self._state = {"status": status, **fields}

    def _update(self, **fields: Any) -> None:
        with self._lock:
            self._state = {**self._state, **fields}

    @property
    def state(self) -> str:
        return self._state["status"]

    def _signature(self) -> dict[str, Any] | None:
        try:
            return embedding_signature(self.settings)
        except ProviderError:
            return None

    def embedding_key_missing(self) -> str | None:
        try:
            cfg = resolve_embedding(self.settings)
        except ProviderError:
            return "EMBEDDING_PROVIDER"
        return cfg.key_env if cfg.api_key is None else None

    def vectors_usable(self) -> bool:
        """The stored vectors match the configured embedding provider and its key is set,
        so questions can be embedded and compared with them."""
        stored = self._stored
        return (
            stored is not None
            and self.state in SEARCHABLE
            and stored.get("embedding") == self._signature()
            and self.embedding_key_missing() is None
        )

    def status(self) -> dict[str, Any]:
        with self._lock:
            out = dict(self._state)
            stored = self._stored
        if stored is not None and out["status"] in SEARCHABLE:
            out.update(
                documents=stored.get("document_count"),
                chunks=stored.get("chunk_count"),
                build_id=stored.get("build_id"),
                embedding=stored.get("embedding"),
            )
            out["search_methods"] = (
                ["vector", "hybrid", "keyword"] if self.vectors_usable() else ["keyword"]
            )
        return out

    # -- background loop -----------------------------------------------------------

    async def start(self) -> None:
        if self.artifact is None or self.store is None:
            return
        self._stop.clear()
        self._task = asyncio.create_task(self._run(), name="knowledge-base")

    async def close(self) -> None:
        self._stop.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
        if self.store is not None:
            await asyncio.to_thread(self.store.close)

    async def _run(self) -> None:
        while not self._stop.is_set():
            delay = self._retry
            try:
                if not await asyncio.to_thread(self.store.ping):
                    if self.state != WAITING:
                        logger.warning("knowledge base: database not reachable, waiting")
                    self._set(WAITING, detail=DB_UNREACHABLE)
                    with self._lock:
                        self._stored = None
                else:
                    await asyncio.to_thread(self.sync)
                    if self.state in SEARCHABLE:
                        delay = self._recheck
            except asyncio.CancelledError:
                raise
            except _Stopped:
                return
            except Exception as exc:  # noqa: BLE001 - retried; the reason is reported
                logger.warning("knowledge base: load failed (%s), retrying", type(exc).__name__)
                self._set(FAILED, detail=f"{type(exc).__name__}: {exc}"[:300], retrying=True)
                with self._lock:
                    self._stored = None
            await asyncio.sleep(delay)

    # -- synchronisation (runs in a worker thread) ---------------------------------

    def sync(self) -> None:
        """Bring the stored knowledge base in line with the build and the configuration."""
        art = self.artifact
        assert art is not None and self.store is not None
        wanted = self._signature()
        if wanted is None:
            self._set(FAILED, detail=f"EMBEDDING_PROVIDER={self.settings.embedding_provider!r} "
                                     "is not supported.")  # fmt: skip
            return
        meta = self.store.read_meta()
        current = (
            meta is not None
            and meta.get("build_id") == art.build_id
            and meta.get("complete") is True
            and self.store.count() == meta.get("chunk_count")
        )
        if current and meta.get("embedding") == wanted:
            self._serve(meta, READY)
            return
        if art.signature == wanted:
            # Empty database, another build, or vectors from another provider.
            self._load(art.embeddings, art.signature, LOADING)
            return
        # The configured provider is not the one that computed the packaged vectors.
        missing = self.embedding_key_missing()
        if missing is not None:
            if not current:
                self._load(art.embeddings, art.signature, LOADING, final=REBUILD_REQUIRED)
            self._serve(
                self.store.read_meta(),
                REBUILD_REQUIRED,
                detail=(
                    f"The knowledge-base vectors were computed with {art.signature['provider']}/"
                    f"{art.signature['model']}, but the configuration "
                    "(EMBEDDING_PROVIDER / EMBEDDING_MODEL) selects "
                    f"{wanted['provider']}/{wanted['model']}. Set {missing} so that they can be "
                    "recomputed. Until then only keyword search is available."
                ),
                missing_env=missing,
                required_embedding=wanted,
            )
            return
        self._rebuild(art, wanted)

    def _serve(self, meta: dict[str, Any], status: str, **fields: Any) -> None:
        with self._lock:
            self._stored = meta
            self._state = {"status": status, **fields}
        if status == READY:
            logger.info(
                "knowledge base ready: %s chunks, build %s, %s",
                meta.get("chunk_count"), meta.get("build_id"), meta.get("embedding"),
            )  # fmt: skip

    def _rebuild(self, art: KnowledgeArtifact, wanted: dict[str, Any]) -> None:
        logger.info("knowledge base: re-embedding %d chunks with %s", len(art.chunks), wanted)
        detail = "Recomputing the knowledge-base vectors with the configured embedding provider."
        self._set(
            REBUILDING,
            detail=detail,
            phase="embedding",
            progress={"done": 0, "total": len(art.chunks)},
            from_embedding=art.signature,
            to_embedding=wanted,
        )
        with self._lock:
            self._stored = None
        started = time.monotonic()
        embedder = self._document_embedder_factory(self.settings)

        def progress(done: int, total: int) -> None:
            if self._stop.is_set():
                raise _Stopped
            self._update(progress={"done": done, "total": total}, waiting_s=None, detail=detail)

        def on_wait(seconds: float, exc: BaseException) -> None:
            self._update(
                waiting_s=round(seconds),
                detail=f"{detail} The provider's rate limit was reached; continuing in "
                f"{seconds:.0f} s.",
            )

        def sleep(seconds: float) -> None:  # stops promptly when the service shuts down
            end = time.monotonic() + seconds
            while (left := end - time.monotonic()) > 0:
                if self._stop.is_set():
                    raise _Stopped
                time.sleep(min(0.5, left))

        vectors = embed_chunks(
            art.chunks, embedder, progress=progress, on_wait=on_wait, sleep=sleep
        )
        if vectors.shape[1] != wanted["dimensions"]:
            raise RuntimeError(
                f"the provider returned {vectors.shape[1]}-dimensional vectors, "
                f"expected {wanted['dimensions']}"
            )
        self._load(vectors, wanted, REBUILDING, embed_seconds=time.monotonic() - started)

    def _load(
        self,
        vectors: Any,
        signature: dict[str, Any],
        phase_status: str,
        final: str = READY,
        embed_seconds: float | None = None,
    ) -> None:
        art = self.artifact
        assert art is not None and self.store is not None
        docs = to_documents(art.chunks, vectors)
        total = len(docs)
        detail = (
            "Loading the packaged knowledge base into the database."
            if phase_status == LOADING
            else "Writing the recomputed vectors and rebuilding the vector index."
        )
        self._set(
            phase_status, detail=detail, phase="writing", progress={"done": 0, "total": total}
        )
        with self._lock:
            self._stored = None
        started = time.monotonic()
        # Mark the stored copy incomplete first, so that an interrupted load is redone.
        self.store.write_meta({"complete": False})
        self.store.prepare(signature["dimensions"])
        for start in range(0, total, WRITE_BATCH):
            if self._stop.is_set():
                raise _Stopped
            self.store.write_chunks(docs[start : start + WRITE_BATCH])
            self._update(progress={"done": min(start + WRITE_BATCH, total), "total": total})
        self._update(phase="indexing")
        self.store.wait_searchable(total, docs[-1], stop=self._stop)
        self.store.replace_registry(art.documents)
        meta = {
            "complete": True,
            "build_id": art.build_id,
            "chunk_count": total,
            "document_count": len(art.documents),
            "embedding": signature,
            "chunking": art.meta.get("chunking"),
            "load_seconds": round(time.monotonic() - started, 1),
        }
        if embed_seconds is not None:
            meta["embed_seconds"] = round(embed_seconds, 1)
        self.store.write_meta(meta)
        logger.info("knowledge base loaded in %.1fs", meta["load_seconds"])
        if final == READY:
            self._serve(meta, READY)
        else:
            with self._lock:
                self._stored = meta

    # -- search and answers --------------------------------------------------------

    def _require_searchable(self) -> None:
        if self.state not in SEARCHABLE:
            raise KnowledgeBaseUnavailable(self.status())

    def _retriever_key(self) -> tuple:
        return (self.vectors_usable(), self._stored.get("build_id") if self._stored else None)

    def _new_retriever(self, use_vectors: bool) -> Retriever:
        embedder = (lambda: self._text_embedder_factory(self.settings)) if use_vectors else None
        return Retriever(self.store.vector_retriever, self.store.fulltext_retriever, embedder)

    def search(
        self,
        query: str,
        top_k: int = 5,
        *,
        filters: dict[str, Any] | None = None,
        method: str = "auto",
    ) -> SearchResult:
        """Passages for ``query``. ``method="auto"`` is vector search when the vectors
        can be used and keyword search otherwise. Raises ``KnowledgeBaseUnavailable``
        or ``ProviderError``; errors from the database or the provider propagate."""
        self._require_searchable()
        if method in ("vector", "hybrid") and not self.vectors_usable():
            raise KnowledgeBaseUnavailable(
                {
                    **self.status(),
                    "detail": f"{method} search needs the embedding provider: "
                    + (self._state.get("detail") or "set the embedding API key."),
                }
            )
        key = self._retriever_key()
        with self._retrievers.borrow(key, lambda: self._new_retriever(key[0])) as retriever:
            try:
                return retriever.search(
                    query,
                    top_k,
                    method=DEFAULT_METHOD if method == "auto" else method,
                    filters=filters,
                )
            except Exception:
                # A failed search may mean the database has just gone away. Find out now
                # rather than at the next periodic check, so that the caller gets a
                # "knowledge base unavailable" answer and /health is current.
                if self.store.ping():
                    raise  # the database is fine: the provider or the query failed
                self._set(WAITING, detail=DB_UNREACHABLE)
                with self._lock:
                    self._stored = None
                raise KnowledgeBaseUnavailable(self.status()) from None

    def llm_ready(self) -> str | None:
        """``None`` when answers can be generated, otherwise the missing variable."""
        try:
            cfg = resolve_llm(self.settings)
        except ProviderError:
            return "LLM_PROVIDER"
        return cfg.key_env if cfg.api_key is None else None

    def answer(
        self, question: str, top_k: int = 5, *, filters: dict[str, Any] | None = None
    ) -> tuple[Answer, SearchResult]:
        result = self.search(question, top_k, filters=filters)
        make = lambda: AnswerGenerator(self._generator_factory(self.settings))  # noqa: E731
        with self._generators.borrow(None, make) as generator:
            return generator.answer(question, result.passages), result

    def documents(self) -> list[dict[str, Any]]:
        if self.artifact is None:
            raise KnowledgeBaseUnavailable(self.status())
        return self.artifact.documents

    def categories(self) -> dict[str, str]:
        return self.artifact.categories if self.artifact else {}
