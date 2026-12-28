"""Ingestion: source files -> chunks -> vectors -> Haystack documents.

The same functions serve three callers: the offline build (``kb/build_kb.py``), the
evaluation scripts (``evals/rag``) and the running service, which re-embeds the
packaged chunks when another embedding provider is configured.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
from haystack import Document

from app.core.config import REPO_ROOT
from app.core.providers import rate_limit_wait
from app.rag.chunking import ChunkConfig, chunk_document, embedding_text

logger = logging.getLogger("vaxreach.ingest")

KB_DIR = REPO_ROOT / "kb"
# Chunks embedded per call of the embedder component. The component itself splits
# this into the provider's request size; a small slice keeps progress reporting fine.
EMBED_SLICE = 50

# Longest total time one embedding run waits on the provider's rate limits before
# giving up (a daily quota would otherwise be waited on forever).
RATE_LIMIT_BUDGET_S = 900.0

Progress = Callable[[int, int], None]
OnWait = Callable[[float, BaseException], None]


def load_manifest(kb_dir: Path = KB_DIR) -> dict[str, Any]:
    return json.loads((kb_dir / "manifest.json").read_text(encoding="utf-8"))


def build_chunks(
    cfg: ChunkConfig, kb_dir: Path = KB_DIR
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Parse and chunk every document in the registry.

    Returns the chunks and one statistics row per document. Deterministic: the
    same source files and configuration always give the same chunks.
    """
    from app.rag.parsing import parse_document  # needs bs4/pypdf: build time only

    chunks: list[dict[str, Any]] = []
    stats: list[dict[str, Any]] = []
    for entry in load_manifest(kb_dir)["documents"]:
        parsed = parse_document(entry, kb_dir)
        doc_chunks = chunk_document(parsed, entry, cfg)
        chunks.extend(doc_chunks)
        stats.append({"doc_id": entry["doc_id"], **parsed.stats, "chunks": len(doc_chunks)})
    return chunks, stats


def embed_chunks(
    chunks: list[dict[str, Any]],
    embedder: Any,
    heading_context: bool = True,
    progress: Progress | None = None,
    *,
    on_wait: OnWait | None = None,
    sleep: Callable[[float], None] = time.sleep,
    wait_budget_s: float = RATE_LIMIT_BUDGET_S,
) -> np.ndarray:
    """Vectors for ``chunks`` (float32, one row per chunk) from a Haystack document embedder.

    The embedder comes from ``app.core.providers.create_document_embedder``; it
    batches to the provider's limit, retries with back-off and raises on failure.
    When the provider answers that its rate limit is reached (429), the slice is
    retried after the wait the provider asks for, keeping the vectors computed so
    far, up to ``wait_budget_s`` seconds of waiting in total; ``on_wait`` is told
    each wait (to report it) and ``sleep`` performs it.
    """
    cfg = None if heading_context else ChunkConfig("", "fixed", 0, 0, heading_context=False)
    rows: list[list[float]] = []
    waited = 0.0
    for start in range(0, len(chunks), EMBED_SLICE):
        batch = chunks[start : start + EMBED_SLICE]
        while True:
            docs = [Document(id=c["chunk_id"], content=embedding_text(c, cfg)) for c in batch]
            try:
                embedded = embedder.run(documents=docs)["documents"]
                break
            except Exception as exc:
                delay = rate_limit_wait(exc)
                if delay is None or waited + delay > wait_budget_s:
                    raise
                logger.info(
                    "embedding: rate limit reached after %d of %d chunks; waiting %.0f s",
                    len(rows), len(chunks), delay,
                )  # fmt: skip
                if on_wait is not None:
                    on_wait(delay, exc)
                sleep(delay)
                waited += delay
        if len(embedded) != len(batch) or any(d.embedding is None for d in embedded):
            raise RuntimeError("the embedding provider returned fewer vectors than chunks")
        rows.extend(d.embedding for d in embedded)
        if progress is not None:
            progress(len(rows), len(chunks))
    return np.asarray(rows, dtype=np.float32)


def to_documents(chunks: list[dict[str, Any]], embeddings: np.ndarray) -> list[Document]:
    """Haystack documents as stored in ``kb_chunks``: the chunk text is the content,
    everything needed for filtering and citing is metadata."""
    docs = []
    for chunk, vector in zip(chunks, embeddings, strict=True):
        meta = {k: v for k, v in chunk.items() if k not in ("chunk_id", "text")}
        docs.append(
            Document(
                id=chunk["chunk_id"],
                content=chunk["text"],
                embedding=[float(x) for x in vector],
                meta=meta,
            )
        )
    return docs


def document_registry(
    manifest: dict[str, Any], chunks: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """The public description of each document, with its number of chunks."""
    counts: dict[str, int] = {}
    for chunk in chunks:
        counts[chunk["doc_id"]] = counts.get(chunk["doc_id"], 0) + 1
    keys = ("doc_id", "title", "publisher", "url", "category", "license", "format", "retrieved")
    return [
        {
            **{k: d.get(k) for k in keys},
            "barrier_codes": d.get("barrier_codes", []),
            "chunks": counts.get(d["doc_id"], 0),
        }
        for d in manifest["documents"]
    ]
