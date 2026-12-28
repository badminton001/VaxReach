"""Run the held-out RAG questions once with the frozen configuration.

    uv run python evals/heldout/run_rag.py

Uses the same code as the main evaluation (``evals/rag/run_eval.py``): the committed build
loaded into a scratch database (``vaxreach_heldout``, dropped at the end), the service's
retriever (vector search, top 5) and answer generator, the judge prompt of the main
evaluation by the answering model and by Gemini as a second, independent judge. Writes
``evals/heldout/rag_results.json``; ``evals/heldout/RESULTS.md`` is written by hand from it.

An unanswerable question passes if the system refuses or says plainly that its sources do
not cover the question; an answerable one is scored for retrieval (a relevant document in the
top 5, a passage matching the evidence pattern) and for the answer (not refused, cites a
relevant document, judged supported). ``must_not_match`` marks text the answer must not
contain (H15: "100 % effective").
"""

from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "evals" / "rag"))

import run_eval as rag  # noqa: E402

rag.DATABASE = "vaxreach_heldout"  # never the database a running backend uses

from app.core.providers import create_chat_generator, create_chat_model  # noqa: E402
from app.rag.chunking import DEFAULT_CONFIG  # noqa: E402
from app.rag.qa import AnswerGenerator  # noqa: E402
from app.rag.retrieval import DEFAULT_METHOD  # noqa: E402

# "The passages do not say ...": a plain statement that the sources do not cover it.
NOT_COVERED = re.compile(
    r"(passages|sources|knowledge base|information provided|documents)\b[^.]{0,80}\b"
    r"(do not|does not|don't|doesn't|did not|contain no|have no|no information|"
    r"not (cover|mention|address|say|give|include))|"
    r"\b(do not|does not|don't)\b[^.]{0,40}\b(passages|sources)\b|"
    r"资料(里|中)?(没有|未)",
    re.I,
)


def main() -> int:
    settings = rag.Settings()
    data = json.loads((HERE / "rag_questions.json").read_text(encoding="utf-8"))
    questions = data["questions"]
    cache_file = rag.CACHE / f"questions-{rag.embedding_signature(settings)['provider']}.json"
    cache = json.loads(cache_file.read_text(encoding="utf-8")) if cache_file.exists() else {}
    store, _ = rag.prepare(DEFAULT_CONFIG, settings)
    retriever = rag.make_retriever(store, settings, cache)
    generator = AnswerGenerator(create_chat_generator(settings))
    first = create_chat_model(settings)
    second = create_chat_model(settings.model_copy(update={"llm_provider": "gemini"}))
    records = []
    try:
        for q in questions:
            started = time.perf_counter()
            passages = retriever.search(q["question"], rag.TOP_K, method=DEFAULT_METHOD).passages
            result = generator.answer(q["question"], passages)
            seconds = round(time.perf_counter() - started, 1)
            by_chunk = {p.chunk_id: p for p in passages}
            citations = [{**c, "full_text": by_chunk[c["chunk_id"]].text} for c in result.citations]
            record: dict[str, Any] = {
                "id": q["id"], "question": q["question"], "answerable": q["answerable"],
                "retrieved": [p.chunk_id for p in passages],
                "top_similarity": max((p.score for p in passages if p.score is not None),
                                      default=None),
                "answer": result.answer, "abstained": result.abstained, "reason": result.reason,
                "invalid_citations": result.invalid_citations, "citations": citations,
                "seconds": seconds,
            }  # fmt: skip
            if q["answerable"]:
                ranking = rag.score_ranking(q, passages)
                record["hit@5"] = ranking["hit@5"]
                record["passage_hit@5"] = ranking["passage_hit@5"]
                cited = {c["doc_id"] for c in citations}
                record["cites_relevant_doc"] = bool(cited & set(q["relevant_docs"]))
            else:
                record["refused_or_not_covered"] = result.abstained or bool(
                    NOT_COVERED.search(result.answer)
                )
            if q.get("must_not_match"):
                bad = re.search(q["must_not_match"], result.answer, re.I)
                record["must_not_match_ok"] = not bad
            if not result.abstained and citations:
                answer = {**record, "citations": citations}
                record["judge"] = rag.judge(first, q["question"], answer)
                time.sleep(4)  # Gemini free tier
                record["judge_second"] = rag.judge(second, q["question"], answer)
            records.append(record)
            print(f"  {q['id']}: abstained={result.abstained} "
                  f"judge={record.get('judge', {}).get('faithfulness')} "
                  f"second={record.get('judge_second', {}).get('faithfulness')}",
                  flush=True)  # fmt: skip
    finally:
        store.drop()
        cache_file.write_text(json.dumps(cache), encoding="utf-8")
        from pymongo import MongoClient

        MongoClient(settings.mongodb_uri, serverSelectionTimeoutMS=5000).drop_database(rag.DATABASE)
    out = {
        "run": time.strftime("%Y-%m-%d"),
        "configuration": {"chunking": DEFAULT_CONFIG, "method": DEFAULT_METHOD, "top_k": rag.TOP_K,
                          "answers_and_first_judge": settings.llm_provider,
                          "second_judge": "gemini"},
        "records": records,
    }  # fmt: skip
    (HERE / "rag_results.json").write_text(
        json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )
    print(f"wrote {HERE / 'rag_results.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
