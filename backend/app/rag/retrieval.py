"""Retrieval over the knowledge base: Haystack pipelines for three methods.

``vector``   embedding similarity only (the service's default, ``DEFAULT_METHOD``);
``hybrid``   vector search and full-text search run side by side and their result
             lists are merged with reciprocal rank fusion;
``keyword``  full-text search only - needs no embedding call, so it also works
             when no embedding key is configured.

Results can be restricted by document category and by barrier code. A barrier
code is matched either against the codes each document is tagged with
(``barrier_filter="tags"``) or, more coarsely, against the document categories
the code is mapped to in ``ml/artifacts/barrier_codes.json`` (``"categories"``).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any

from haystack import Document, Pipeline
from haystack.components.joiners import DocumentJoiner

from ml.barriers import load_barrier_config

METHODS = ("hybrid", "vector", "keyword")
# Candidates fetched from each retriever before fusion.
CANDIDATES = 20
# Extra results fetched so that identical passages (the two Vaccine Information
# Statements share several) can be dropped and ``top_k`` distinct ones still returned.
DUPLICATE_SPARE = 3
# Weights of the vector and keyword result lists in reciprocal rank fusion
# (None = equal weights, the standard form).
HYBRID_WEIGHTS: tuple[float, float] | None = None
# What the service uses when the caller does not choose. Vector search ranks best on the
# evaluation questions (evals/rag, docs/design-decisions.md); hybrid adds a little recall
# at the cost of precision and stays available on request.
DEFAULT_METHOD = "vector"


@dataclass
class Passage:
    chunk_id: str
    doc_id: str
    title: str
    publisher: str
    url: str
    category: str
    section: str
    page: int | None
    text: str
    # Cosine similarity between question and passage; None when the passage was
    # found by keyword search only.
    score: float | None
    found_by: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SearchResult:
    passages: list[Passage]
    method: str


def barrier_categories(codes: list[str]) -> list[str]:
    """Document categories the given barrier codes are mapped to."""
    by_code = {b["code"]: b for b in load_barrier_config()["barriers"]}
    out: list[str] = []
    for code in codes:
        for category in by_code[code]["kb_categories"]:
            if category not in out:
                out.append(category)
    return out


def build_filters(
    categories: list[str] | None = None,
    barrier_codes: list[str] | None = None,
    barrier_filter: str = "tags",
) -> dict[str, Any] | None:
    """Haystack filter expression for the optional restrictions."""
    conditions: list[dict[str, Any]] = []
    if categories:
        conditions.append({"field": "meta.category", "operator": "in", "value": list(categories)})
    if barrier_codes:
        if barrier_filter == "tags":
            conditions.append(
                {"field": "meta.barrier_codes", "operator": "in", "value": list(barrier_codes)}
            )
        else:
            conditions.append(
                {
                    "field": "meta.category",
                    "operator": "in",
                    "value": barrier_categories(barrier_codes),
                }
            )
    if not conditions:
        return None
    return conditions[0] if len(conditions) == 1 else {"operator": "AND", "conditions": conditions}


def _distinct(docs: list[Document]) -> list[Document]:
    """Drop passages whose text repeats a higher-ranked one (case and spacing ignored)."""
    seen: set[str] = set()
    out = []
    for doc in docs:
        key = " ".join((doc.content or "").lower().split())
        if key in seen:
            continue
        seen.add(key)
        out.append(doc)
    return out


def _passage(doc: Document, score: float | None, found_by: list[str]) -> Passage:
    meta = doc.meta
    return Passage(
        chunk_id=doc.id,
        doc_id=meta["doc_id"],
        title=meta["title"],
        publisher=meta["publisher"],
        url=meta["url"],
        category=meta["category"],
        section=meta.get("section") or "",
        page=meta.get("page"),
        text=doc.content or "",
        score=score,
        found_by=found_by,
    )


class Retriever:
    """Runs the retrieval pipelines.

    The three arguments are factories returning Haystack components (in production
    the MongoDB Atlas retrievers and the provider's text embedder). Factories are
    used because a Haystack component instance can belong to one pipeline only and
    each method has its own pipeline. ``text_embedder`` may be ``None`` when no
    embedding key is configured; only ``keyword`` is available then.
    """

    def __init__(
        self,
        vector_retriever: Callable[[], Any],
        fulltext_retriever: Callable[[], Any],
        text_embedder: Callable[[], Any] | None,
        *,
        hybrid_weights: tuple[float, float] | None = HYBRID_WEIGHTS,
        score_is_normalised: bool = True,
    ) -> None:
        self._weights = list(hybrid_weights) if hybrid_weights else None
        self._vector = vector_retriever
        self._fulltext = fulltext_retriever
        self._embedder = text_embedder
        # Atlas reports (1 + cosine) / 2 for cosine indexes; convert back to cosine.
        self._normalised = score_is_normalised
        self._pipelines: dict[str, Pipeline] = {}

    @property
    def can_embed(self) -> bool:
        return self._embedder is not None

    def _pipeline(self, method: str) -> Pipeline:
        if method not in self._pipelines:
            pipe = Pipeline()
            if method in ("hybrid", "vector"):
                pipe.add_component("embedder", self._embedder())
                pipe.add_component("vector", self._vector())
                pipe.connect("embedder.embedding", "vector.query_embedding")
            if method in ("hybrid", "keyword"):
                pipe.add_component("fulltext", self._fulltext())
            if method == "hybrid":
                # Weights apply to the lists in connection order: vector, then keyword.
                joiner = DocumentJoiner(
                    join_mode="reciprocal_rank_fusion", weights=self._weights, sort_by_score=True
                )
                pipe.add_component("joiner", joiner)
                pipe.connect("vector.documents", "joiner.documents")
                pipe.connect("fulltext.documents", "joiner.documents")
            self._pipelines[method] = pipe
        return self._pipelines[method]

    def search(
        self,
        query: str,
        top_k: int = 5,
        *,
        method: str = DEFAULT_METHOD,
        filters: dict[str, Any] | None = None,
        candidates: int = CANDIDATES,
    ) -> SearchResult:
        if method not in METHODS:
            raise ValueError(f"unknown retrieval method {method!r}")
        if method != "keyword" and self._embedder is None:
            method = "keyword"
        fetch = max(candidates, top_k) if method == "hybrid" else top_k + DUPLICATE_SPARE
        inputs: dict[str, dict[str, Any]] = {}
        if method in ("hybrid", "vector"):
            inputs["embedder"] = {"text": query}
            inputs["vector"] = {"filters": filters, "top_k": fetch}
        if method in ("hybrid", "keyword"):
            inputs["fulltext"] = {"query": query, "filters": filters, "top_k": fetch}
        if method == "hybrid":
            inputs["joiner"] = {"top_k": top_k}
        out = self._pipeline(method).run(inputs, include_outputs_from={"vector", "fulltext"})

        similarity: dict[str, float] = {}
        for doc in out.get("vector", {}).get("documents", []):
            raw = doc.score or 0.0
            similarity[doc.id] = round(2 * raw - 1 if self._normalised else raw, 4)
        keyword_ids = {d.id for d in out.get("fulltext", {}).get("documents", [])}
        final = out[
            "joiner" if method == "hybrid" else "vector" if method == "vector" else "fulltext"
        ]
        passages = []
        for doc in _distinct(final["documents"])[:top_k]:
            found_by = [
                name
                for name, hit in (
                    ("vector", doc.id in similarity),
                    ("keyword", doc.id in keyword_ids),
                )
                if hit
            ]
            passages.append(_passage(doc, similarity.get(doc.id), found_by))
        return SearchResult(passages=passages, method=method)
