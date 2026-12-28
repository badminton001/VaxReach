"""In-memory stand-ins for the knowledge-base infrastructure.

``FakeKnowledgeStore`` has the interface of ``app.rag.store.KnowledgeStore``; its
retrievers are real Haystack components (so the real retrieval pipelines run) that
score by cosine similarity and by word overlap. The embedders and the chat generator
return canned results and record what they were asked.
"""

from __future__ import annotations

import hashlib
import re
import threading
from collections.abc import Callable
from typing import Any

import numpy as np
from haystack import Document, component
from haystack.dataclasses import ChatMessage


def _value(doc: Document, field: str) -> Any:
    return doc.meta.get(field.removeprefix("meta."))


def matches(doc: Document, filters: dict[str, Any] | None) -> bool:
    """The subset of Haystack filter syntax that ``build_filters`` produces, with MongoDB's
    semantics for arrays (``in`` on an array field means any element matches)."""
    if not filters:
        return True
    if filters.get("operator") == "AND":
        return all(matches(doc, c) for c in filters["conditions"])
    assert filters["operator"] == "in", filters
    value = _value(doc, filters["field"])
    values = value if isinstance(value, list) else [value]
    return any(v in filters["value"] for v in values)


@component
class FakeVectorRetriever:
    def __init__(self, store: FakeKnowledgeStore) -> None:
        self.store = store

    @component.output_types(documents=list[Document])
    def run(
        self,
        query_embedding: list[float],
        filters: dict[str, Any] | None = None,
        top_k: int | None = None,
    ) -> dict[str, list[Document]]:
        self.store._check()
        self.store.calls.append("vector")
        q = np.asarray(query_embedding, dtype=np.float64)
        q /= np.linalg.norm(q) or 1.0
        scored = []
        for doc in self.store.docs.values():
            if doc.embedding is None or not matches(doc, filters):
                continue
            v = np.asarray(doc.embedding, dtype=np.float64)
            cosine = float(q @ v / (np.linalg.norm(v) or 1.0))
            # Atlas reports (1 + cosine) / 2 for a cosine index.
            scored.append((cosine, doc))
        scored.sort(key=lambda x: -x[0])
        out = [
            Document(id=d.id, content=d.content, meta=d.meta, score=(1 + c) / 2)
            for c, d in scored[: top_k or 10]
        ]
        return {"documents": out}


_WORD = re.compile(r"[a-z0-9]{3,}")


@component
class FakeFullTextRetriever:
    def __init__(self, store: FakeKnowledgeStore) -> None:
        self.store = store

    @component.output_types(documents=list[Document])
    def run(
        self,
        query: str | list[str],
        filters: dict[str, Any] | None = None,
        top_k: int = 10,
    ) -> dict[str, list[Document]]:
        self.store._check()
        self.store.calls.append("keyword")
        terms = set(_WORD.findall(str(query).lower()))
        scored = []
        for doc in self.store.docs.values():
            if not matches(doc, filters):
                continue
            hits = len(terms & set(_WORD.findall((doc.content or "").lower())))
            if hits:
                scored.append((hits, doc))
        scored.sort(key=lambda x: (-x[0], x[1].id))
        out = [Document(id=d.id, content=d.content, meta=d.meta, score=s) for s, d in scored]
        return {"documents": out[:top_k]}


class FakeKnowledgeStore:
    """Behaves like ``KnowledgeStore`` on a healthy, instantly indexing server."""

    def __init__(self) -> None:
        self.docs: dict[str, Document] = {}
        self.meta: dict[str, Any] | None = None
        self.registry: list[dict[str, Any]] = []
        self.available = True
        self.prepared_dimensions: list[int] = []
        self.loads = 0  # completed writes of a full knowledge base
        self.calls: list[str] = []
        self.lock = threading.Lock()

    def ping(self) -> bool:
        return self.available

    def close(self) -> None:
        return None

    def _check(self) -> None:
        if not self.available:
            from app.rag.store import StoreUnavailableError

            raise StoreUnavailableError("fake store is down")

    def read_meta(self) -> dict[str, Any] | None:
        self._check()
        return dict(self.meta) if self.meta else None

    def write_meta(self, meta: dict[str, Any]) -> None:
        self._check()
        self.meta = dict(meta)
        if meta.get("complete"):
            self.loads += 1

    def count(self) -> int:
        self._check()
        return len(self.docs)

    def prepare(self, dimensions: int, timeout: float = 180.0) -> None:
        self._check()
        self.docs.clear()
        self.prepared_dimensions.append(dimensions)

    def write_chunks(self, documents: list[Document]) -> int:
        self._check()
        for d in documents:
            self.docs[d.id] = d
        return len(documents)

    def wait_searchable(self, expected: int, probe: Document, timeout: float = 180.0,
                        stop: Any = None) -> float:  # fmt: skip
        self._check()
        assert len(self.docs) == expected
        return 0.0

    def replace_registry(self, documents: list[dict[str, Any]]) -> None:
        self.registry = list(documents)

    def drop(self) -> None:
        self.docs.clear()
        self.meta = None

    def vector_retriever(self) -> FakeVectorRetriever:
        return FakeVectorRetriever(self)

    def fulltext_retriever(self) -> FakeFullTextRetriever:
        return FakeFullTextRetriever(self)


def unit_vector(text: str, dimensions: int = 1024) -> list[float]:
    seed = int.from_bytes(hashlib.sha256(text.encode()).digest()[:8], "little")
    v = np.random.default_rng(seed).standard_normal(dimensions)
    return list(v / np.linalg.norm(v))


@component
class FakeTextEmbedder:
    """Embeds every query as ``vector`` (or a pseudo-random vector of the text)."""

    def __init__(self, vector: list[float] | None = None) -> None:
        self.vector = vector
        self.texts: list[str] = []

    @component.output_types(embedding=list[float])
    def run(self, text: str) -> dict[str, list[float]]:
        self.texts.append(text)
        return {"embedding": list(self.vector) if self.vector is not None else unit_vector(text)}


@component
class FakeDocumentEmbedder:
    """Pseudo-random unit vectors, one per document; records how many it embedded."""

    def __init__(self, dimensions: int = 1024) -> None:
        self.dimensions = dimensions
        self.embedded = 0

    @component.output_types(documents=list[Document])
    def run(self, documents: list[Document]) -> dict[str, list[Document]]:
        self.embedded += len(documents)
        out = [
            Document(id=d.id, content=d.content, meta=d.meta,
                     embedding=unit_vector(d.content or "", self.dimensions))
            for d in documents
        ]  # fmt: skip
        return {"documents": out}


@component
class FakeChatGenerator:
    """Answers with ``reply(prompt_text)``; records every prompt."""

    def __init__(self, reply: Callable[[str], str] | str = "Flu vaccines are safe [1].") -> None:
        self.reply = reply
        self.prompts: list[str] = []

    @component.output_types(replies=list[ChatMessage])
    def run(self, messages: list[ChatMessage]) -> dict[str, list[ChatMessage]]:
        prompt = "\n".join(m.text or "" for m in messages)
        self.prompts.append(prompt)
        text = self.reply(prompt) if callable(self.reply) else self.reply
        return {"replies": [ChatMessage.from_assistant(text)]}
