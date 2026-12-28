"""Experimental query-rewriting study (see docs/design-decisions.md): does rewriting the user's
question into a guidance-style search query help retrieval for colloquial questions without hurting
the main RAG evaluation?

    uv run python evals/rag/rewrite_experiment.py

The held-out question H10 ("I've got a bit of a cold today. Should I still go for my flu
shot?") does not retrieve the vaccine information statement's "People with minor illnesses,
such as a cold, may be vaccinated". Four variants of vector retrieval are compared, each with
the same knowledge base and the RAG evaluation's scoring (``run_eval.score_ranking``):

* ``original``  - the question as the user wrote it (as /qa does);
* ``rewrite``   - the language model rewrites the question into one English search query;
* ``fuse_max``  - both searches, each passage kept with its higher similarity;
* ``fuse_rrf``  - both searches, merged by reciprocal rank fusion.

Run on the main set (41 answerable + 5 unanswerable) and on the held-out set (26 + 4). The
held-out questions used here are no longer independent for this change. For unanswerable
questions the top similarity is compared with the /qa threshold (``MIN_SIMILARITY``): a
variant that lifts them above it would weaken abstention.

Needs the MongoDB container and the provider keys, like ``run_eval.py``; uses its scratch
database ``vaxreach_eval`` (dropped at the end) and reads its question-embedding cache without
adding to it. Writes ``evals/rag/results/query_rewrite.json``.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import run_eval as R  # noqa: E402  (puts backend/ and the repo on sys.path)
from app.core.config import Settings  # noqa: E402
from app.core.providers import create_chat_model  # noqa: E402
from app.rag.chunking import DEFAULT_CONFIG  # noqa: E402
from app.rag.qa import MIN_SIMILARITY  # noqa: E402

OUT = HERE / "results" / "query_rewrite.json"
VARIANTS = ("original", "rewrite", "fuse_max", "fuse_rrf")
REWRITE_PROMPT = """Rewrite the question below as one short search query for a collection of \
public-health guidance documents about seasonal flu and flu vaccines (CDC, WHO). Use the \
documents' wording: name the medical or public-health concept the question is about (for \
example "minor illness", "contraindication", "side effects", "effectiveness"), keep every \
condition the question mentions, and do not add facts or an answer. Write the query in \
English. Reply with the query only.

Question: {question}"""


def rewrite(model: Any, question: str) -> str:
    for attempt in range(3):
        try:
            out = model.invoke(REWRITE_PROMPT.format(question=question))
            text = " ".join(str(out.content).split()).strip().strip('"')
            return text[:300] or question
        except Exception as exc:  # noqa: BLE001 - a failed rewrite falls back to the question
            print("  rewrite failed:", type(exc).__name__, flush=True)
            time.sleep(3 * (attempt + 1))
    return question


def fuse_max(a: list, b: list, k: int) -> list:
    best: dict[str, Any] = {}
    for p in [*a, *b]:
        if p.chunk_id not in best or (p.score or 0) > (best[p.chunk_id].score or 0):
            best[p.chunk_id] = p
    return sorted(best.values(), key=lambda p: -(p.score or 0))[:k]


def fuse_rrf(a: list, b: list, k: int, c: int = 60) -> list:
    score: dict[str, float] = {}
    keep: dict[str, Any] = {}
    for ranked in (a, b):
        for i, p in enumerate(ranked, 1):
            score[p.chunk_id] = score.get(p.chunk_id, 0) + 1 / (c + i)
            keep.setdefault(p.chunk_id, p)
    return [keep[i] for i in sorted(score, key=lambda i: -score[i])][:k]


def main() -> int:
    settings = Settings()
    cache_file = R.CACHE / f"questions-{R.embedding_signature(settings)['provider']}.json"
    cache = json.loads(cache_file.read_text(encoding="utf-8")) if cache_file.exists() else {}
    model = create_chat_model(settings, temperature=0.0)
    store, _ = R.prepare(DEFAULT_CONFIG, settings)
    retriever = R.make_retriever(store, settings, cache)
    sets = {
        "main": R.load_questions(),
        "heldout": json.loads((ROOT / "evals/heldout/rag_questions.json").read_text("utf-8"))[
            "questions"
        ],
    }
    report: dict[str, Any] = {
        "description": __doc__.split("\n\n")[0],
        "method": "vector",
        "depth": R.DEPTH,
        "min_similarity": MIN_SIMILARITY,
        "variants": list(VARIANTS),
        "sets": {},
    }
    try:
        for name, questions in sets.items():
            rows: dict[str, list] = {v: [] for v in VARIANTS}
            per_q: dict[str, Any] = {}
            unanswerable: dict[str, list] = {v: [] for v in VARIANTS}
            for q in questions:
                query = rewrite(model, q["question"])
                orig = retriever.search(q["question"], R.DEPTH, method="vector").passages
                rew = retriever.search(query, R.DEPTH, method="vector").passages
                ranked = {"original": orig, "rewrite": rew,
                          "fuse_max": fuse_max(orig, rew, R.DEPTH),
                          "fuse_rrf": fuse_rrf(orig, rew, R.DEPTH)}  # fmt: skip
                entry: dict[str, Any] = {"question": q["question"], "rewritten_query": query}
                scored = bool(q.get("answerable") and q.get("relevant_docs") and q.get("evidence"))
                for v, passages in ranked.items():
                    top = passages[0] if passages else None
                    result = {"top1": top.chunk_id if top else None,
                              "top1_similarity": top.score if top else None}  # fmt: skip
                    if scored:
                        s = R.score_ranking(q, passages)
                        rows[v].append(s)
                        result.update(hit_at_1=s["hit@1"], passage_hit_at_5=s["passage_hit@5"],
                                      passage_rank=round(1 / s["passage_mrr"])
                                      if s["passage_mrr"] else None)  # fmt: skip
                    elif not q.get("answerable"):
                        unanswerable[v].append(
                            {"id": q["id"], "top1_similarity": result["top1_similarity"],
                             "above_threshold": bool(top and top.score is not None
                                                     and top.score >= MIN_SIMILARITY)}
                        )  # fmt: skip
                    entry[v] = result
                per_q[q["id"]] = entry
                print(f"  {name} {q['id']}: {query[:100]}", flush=True)
            report["sets"][name] = {
                "answerable_scored": len(rows["original"]),
                "summary": {v: R.mean_rows(r) for v, r in rows.items() if r},
                "unanswerable": unanswerable,
                "per_question": per_q,
            }
    finally:
        store.drop()
        from pymongo import MongoClient

        MongoClient(settings.mongodb_uri, serverSelectionTimeoutMS=5000).drop_database(R.DATABASE)
    OUT.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8",
                   newline="\n")  # fmt: skip
    for name, s in report["sets"].items():
        for v, m in s["summary"].items():
            print(name, v, {k: m[k] for k in ("hit@1", "mrr", "passage_hit@5", "passage_mrr")})
    return 0


if __name__ == "__main__":
    sys.exit(main())
