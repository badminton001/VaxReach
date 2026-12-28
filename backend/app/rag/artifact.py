"""The knowledge-base build artifact: chunk text, vectors and their metadata.

Files in ``kb/build/`` (committed, and copied into the backend image)::

    chunks.jsonl      one chunk per line: ids, citation metadata and text
    embeddings.npy    float32 matrix, one row per chunk, in the same order
    build_meta.json   chunking configuration, embedding provider/model/dimensions,
                      document registry, counts and content hashes

The service seeds an empty database from these files without calling any API.
``build_id`` identifies the chunk text; together with the embedding signature it
tells whether the database content is current.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from app.core.config import REPO_ROOT

DEFAULT_BUILD_DIR = REPO_ROOT / "kb" / "build"
CHUNKS_FILE = "chunks.jsonl"
EMBEDDINGS_FILE = "embeddings.npy"
META_FILE = "build_meta.json"


class ArtifactError(RuntimeError):
    """The build artifact is missing or inconsistent."""


@dataclass
class KnowledgeArtifact:
    chunks: list[dict[str, Any]]
    embeddings: np.ndarray  # shape (n_chunks, dimensions), float32
    meta: dict[str, Any]

    @property
    def build_id(self) -> str:
        return self.meta["build_id"]

    @property
    def signature(self) -> dict[str, Any]:
        return self.meta["embedding"]

    @property
    def documents(self) -> list[dict[str, Any]]:
        return self.meta["documents"]

    @property
    def categories(self) -> dict[str, str]:
        return self.meta["categories"]


def chunks_digest(chunks: list[dict[str, Any]]) -> str:
    """Stable hash of the chunk content (independent of the vectors)."""
    h = hashlib.sha256()
    for chunk in chunks:
        h.update(json.dumps(chunk, sort_keys=True, ensure_ascii=False).encode("utf-8"))
        h.update(b"\n")
    return h.hexdigest()


def save_artifact(
    build_dir: Path, chunks: list[dict[str, Any]], embeddings: np.ndarray, meta: dict[str, Any]
) -> dict[str, Any]:
    if embeddings.shape[0] != len(chunks):
        raise ArtifactError("number of vectors does not match the number of chunks")
    build_dir.mkdir(parents=True, exist_ok=True)
    with (build_dir / CHUNKS_FILE).open("w", encoding="utf-8", newline="\n") as f:
        for chunk in chunks:
            f.write(json.dumps(chunk, ensure_ascii=False, sort_keys=True) + "\n")
    matrix = np.ascontiguousarray(embeddings, dtype=np.float32)
    np.save(build_dir / EMBEDDINGS_FILE, matrix, allow_pickle=False)
    meta = {
        **meta,
        "build_id": chunks_digest(chunks)[:16],
        "chunk_count": len(chunks),
        "embeddings_sha256": hashlib.sha256(matrix.tobytes()).hexdigest(),
    }
    (build_dir / META_FILE).write_text(
        json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )
    return meta


def load_artifact(build_dir: Path = DEFAULT_BUILD_DIR) -> KnowledgeArtifact:
    try:
        meta = json.loads((build_dir / META_FILE).read_text(encoding="utf-8"))
        with (build_dir / CHUNKS_FILE).open(encoding="utf-8") as f:
            chunks = [json.loads(line) for line in f if line.strip()]
        embeddings = np.load(build_dir / EMBEDDINGS_FILE, allow_pickle=False)
    except (OSError, ValueError) as exc:
        raise ArtifactError(
            f"The knowledge-base build is missing or unreadable in {build_dir} "
            f"({type(exc).__name__}). Run: uv run python kb/build_kb.py"
        ) from exc
    dims = meta["embedding"]["dimensions"]
    if embeddings.shape != (len(chunks), dims) or len(chunks) != meta["chunk_count"]:
        raise ArtifactError("The knowledge-base build files do not match each other.")
    if chunks_digest(chunks)[:16] != meta["build_id"]:
        raise ArtifactError("chunks.jsonl does not match the recorded build_id.")
    return KnowledgeArtifact(chunks=chunks, embeddings=embeddings, meta=meta)
