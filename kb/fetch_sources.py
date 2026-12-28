"""Download the knowledge-base source documents listed in kb/manifest.json.

For every entry the script saves the raw file under kb/sources/ and records the
retrieval date, final URL, content type, size and SHA-256 back into the manifest.

Usage:
    uv run python kb/fetch_sources.py            # fetch entries that have no local file yet
    uv run python kb/fetch_sources.py --force    # re-download everything
    uv run python kb/fetch_sources.py --check    # verify local files against recorded hashes
"""

import argparse
import hashlib
import json
import sys
from datetime import date
from pathlib import Path

import httpx

KB_DIR = Path(__file__).resolve().parent
MANIFEST = KB_DIR / "manifest.json"
SOURCES = KB_DIR / "sources"
# The client uses its own user agent. A site that refuses it is not included in the
# knowledge base.
USER_AGENTS = ("vaxreach-kb-fetcher/0.1 (academic coursework)",)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def looks_valid(fmt: str, data: bytes) -> bool:
    if fmt == "pdf":
        return data[:5] == b"%PDF-"
    head = data[:2000].lower()
    return b"<html" in head or b"<!doctype html" in head


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()

    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    SOURCES.mkdir(exist_ok=True)
    failures = 0

    with httpx.Client(follow_redirects=True, timeout=120) as client:
        for doc in manifest["documents"]:
            path = SOURCES / f"{doc['doc_id']}.{doc['format']}"
            if args.check:
                ok = path.exists() and sha256(path.read_bytes()) == doc.get("sha256")
                print(f"{'ok      ' if ok else 'MISMATCH'} {doc['doc_id']}")
                failures += not ok
                continue
            if path.exists() and doc.get("sha256") and not args.force:
                continue
            # `url` is the canonical address to cite; `fetch_url` (optional) is where the
            # bytes actually come from (repository API link or archive snapshot).
            resp, error = None, ""
            for agent in USER_AGENTS:
                try:
                    candidate = client.get(
                        doc.get("fetch_url", doc["url"]), headers={"User-Agent": agent}
                    )
                    candidate.raise_for_status()
                    if not looks_valid(doc["format"], candidate.content):
                        raise ValueError(
                            f"unexpected content ({candidate.headers.get('content-type')})"
                        )
                    resp = candidate
                    break
                except Exception as exc:  # noqa: BLE001
                    error = f"{type(exc).__name__}: {str(exc)[:120]}"
            if resp is None:
                failures += 1
                print(f"FAILED  {doc['doc_id']}: {error}")
                continue
            path.write_bytes(resp.content)
            doc.update(
                file=f"sources/{path.name}",
                final_url=str(resp.url),
                content_type=resp.headers.get("content-type", "").split(";")[0],
                bytes=len(resp.content),
                sha256=sha256(resp.content),
                retrieved=date.today().isoformat(),
            )
            print(f"fetched {doc['doc_id']}: {len(resp.content):,} bytes")

    if not args.check:
        MANIFEST.write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
