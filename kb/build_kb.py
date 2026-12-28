"""Build the knowledge-base artifact: parse, chunk and embed every registered document.

    uv run python kb/build_kb.py                       # default configuration
    uv run python kb/build_kb.py --config structure-350 --out <dir>
    uv run python kb/build_kb.py --chunks-only         # no API call: print statistics

Writes chunks.jsonl, embeddings.npy and build_meta.json to kb/build/. Embedding needs
the key of the configured embedding provider (read from the environment / .env by the
backend settings; never printed). Re-running gives the same chunks and build_id.
"""

from __future__ import annotations

import argparse
import statistics
import sys
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.core.config import Settings  # noqa: E402
from app.core.providers import create_document_embedder, embedding_signature  # noqa: E402
from app.rag.artifact import DEFAULT_BUILD_DIR, chunks_digest, save_artifact  # noqa: E402
from app.rag.chunking import CONFIGS, DEFAULT_CONFIG  # noqa: E402
from app.rag.ingest import build_chunks, document_registry, embed_chunks, load_manifest  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--config", default=DEFAULT_CONFIG, choices=sorted(CONFIGS))
    parser.add_argument("--out", type=Path, default=DEFAULT_BUILD_DIR)
    parser.add_argument("--chunks-only", action="store_true")
    args = parser.parse_args()
    cfg = CONFIGS[args.config]

    chunks, stats = build_chunks(cfg)
    words = [c["words"] for c in chunks]
    print(
        f"{len(stats)} documents -> {len(chunks)} chunks ({cfg.name}); words per chunk: "
        f"median {statistics.median(words):.0f}, min {min(words)}, max {max(words)}; "
        f"total {sum(words):,} words; digest {chunks_digest(chunks)[:16]}"
    )
    if args.chunks_only:
        for row in stats:
            print(f"  {row['doc_id']:38s} {row['clean_words']:6d} words {row['chunks']:4d} chunks")
        return 0

    settings = Settings()
    embedder = create_document_embedder(settings)
    started = time.perf_counter()
    embeddings = embed_chunks(
        chunks,
        embedder,
        heading_context=cfg.heading_context,
        progress=lambda done, total: print(f"  embedded {done}/{total}", end="\r"),
    )
    print(f"\nembedded in {time.perf_counter() - started:.0f}s")
    manifest = load_manifest()
    meta = save_artifact(
        args.out,
        chunks,
        embeddings,
        {
            "built_on": date.today().isoformat(),
            "chunking": cfg.to_dict(),
            "embedding": embedding_signature(settings),
            "categories": manifest["categories"],
            "document_count": len(stats),
            "documents": document_registry(manifest, chunks),
            "parsing": stats,
        },
    )
    size = sum(f.stat().st_size for f in args.out.iterdir() if f.is_file())
    print(f"wrote {args.out} (build_id {meta['build_id']}, {size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
