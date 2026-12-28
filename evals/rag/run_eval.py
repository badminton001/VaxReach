"""Evaluate the RAG pipeline: retrieval quality, filtering and answer quality.

    uv run python evals/rag/run_eval.py --all            # everything (about 10 minutes)
    uv run python evals/rag/run_eval.py --retrieval      # chunking x retrieval method
    uv run python evals/rag/run_eval.py --filters        # barrier-targeted filtering
    uv run python evals/rag/run_eval.py --answers        # generation, judged by the LLM
    uv run python evals/rag/run_eval.py --answers --second-judge gemini
                                                         # ... and by a second provider

Needs the MongoDB container (docker compose -f docker-compose.dev.yml up -d mongodb) and
the keys of the configured providers. Everything runs in the scratch database
`vaxreach_eval`, which is dropped at the end; the application database is not touched.
Embeddings are cached in evals/rag/cache/ (git-ignored) so that a re-run is cheap.
Results are written to evals/rag/results/.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))
# A backend on the host talks to the published port of the MongoDB container.
os.environ["MONGODB_URI"] = os.getenv(
    "EVAL_MONGODB_URI", "mongodb://localhost:27017/?directConnection=true"
)

import numpy as np  # noqa: E402
from app.core.config import Settings  # noqa: E402
from app.core.providers import (  # noqa: E402
    create_chat_generator,
    create_chat_model,
    create_document_embedder,
    create_text_embedder,
    embedding_signature,
    rate_limit_wait,
)
from app.rag.artifact import load_artifact  # noqa: E402
from app.rag.chunking import CONFIGS, DEFAULT_CONFIG  # noqa: E402
from app.rag.ingest import build_chunks, embed_chunks, to_documents  # noqa: E402
from app.rag.qa import AnswerGenerator  # noqa: E402
from app.rag.retrieval import DEFAULT_METHOD, Passage, Retriever, build_filters  # noqa: E402
from app.rag.store import KnowledgeStore  # noqa: E402
from haystack import component  # noqa: E402

HERE = Path(__file__).resolve().parent
CACHE = HERE / "cache"
RESULTS = HERE / "results"
DATABASE = "vaxreach_eval"
TOP_K = 5
DEPTH = 10  # ranking depth used for MRR


# --- helpers ------------------------------------------------------------------------


@component
class CachedTextEmbedder:
    """Wraps the provider's text embedder so that each question is embedded once."""

    def __init__(self, settings: Settings, cache: dict[str, list[float]]) -> None:
        self._settings = settings
        self._inner: Any = None
        self._cache = cache

    @component.output_types(embedding=list[float])
    def run(self, text: str) -> dict[str, list[float]]:
        if text not in self._cache:
            if self._inner is None:
                self._inner = create_text_embedder(self._settings)
            self._cache[text] = self._inner.run(text=text)["embedding"]
        return {"embedding": self._cache[text]}


def load_questions() -> list[dict[str, Any]]:
    return json.loads((HERE / "questions.json").read_text(encoding="utf-8"))["questions"]


def prepare(config: str, settings: Settings) -> tuple[KnowledgeStore, list[dict[str, Any]]]:
    """Chunk with ``config``, embed (cached) and load into a scratch collection."""
    cfg = CONFIGS[config]
    chunks, _ = build_chunks(cfg)
    signature = embedding_signature(settings)
    artifact = load_artifact() if config == DEFAULT_CONFIG else None
    from app.rag.artifact import chunks_digest

    digest = chunks_digest(chunks)[:16]
    cache_file = CACHE / f"{config}-{digest}-{signature['provider']}.npy"
    if artifact and artifact.build_id == digest and artifact.signature == signature:
        embeddings = artifact.embeddings  # the committed build is exactly this configuration
    elif cache_file.exists():
        embeddings = np.load(cache_file)
    else:
        print(f"  embedding {len(chunks)} chunks for {config} ...", flush=True)
        embeddings = embed_chunks(
            chunks, create_document_embedder(settings), heading_context=cfg.heading_context
        )
        CACHE.mkdir(exist_ok=True)
        np.save(cache_file, embeddings)
    store = KnowledgeStore(
        settings.mongodb_uri,
        DATABASE,
        collection=f"kb_{config.replace('-', '_')}",
        timeout_ms=30000,
    )
    docs = to_documents(chunks, embeddings)
    store.prepare(signature["dimensions"])
    store.write_chunks(docs)
    waited = store.wait_searchable(len(docs), docs[-1])
    print(f"  {config}: {len(chunks)} chunks loaded, searchable after {waited:.1f}s", flush=True)
    return store, chunks


# Retrieval variants compared in stage 1: label -> (search method, fusion weights).
VARIANTS = {
    "vector": ("vector", None),
    "keyword": ("keyword", None),
    "hybrid": ("hybrid", (1.0, 1.0)),
    "hybrid-0.7": ("hybrid", (0.7, 0.3)),
}


def make_retriever(
    store: KnowledgeStore, settings: Settings, cache: dict, weights: Any = "default"
) -> Retriever:
    """The service's retriever (default fusion weights) unless ``weights`` is given."""
    extra = {} if weights == "default" else {"hybrid_weights": weights}
    return Retriever(
        store.vector_retriever,
        store.fulltext_retriever,
        lambda: CachedTextEmbedder(settings, cache),
        **extra,
    )


def score_ranking(question: dict[str, Any], passages: list[Passage]) -> dict[str, float]:
    """Document-level and passage-level metrics for one ranked list."""
    gold = set(question["relevant_docs"])
    pattern = re.compile(question["evidence"], re.I | re.S)
    doc_rank = next((i for i, p in enumerate(passages, 1) if p.doc_id in gold), None)
    passage_rank = next(
        (i for i, p in enumerate(passages, 1) if p.doc_id in gold and pattern.search(p.text)), None
    )
    top = passages[:TOP_K]
    found = {p.doc_id for p in top} & gold
    return {
        "hit@1": float(doc_rank == 1),
        "hit@3": float(doc_rank is not None and doc_rank <= 3),
        "hit@5": float(doc_rank is not None and doc_rank <= TOP_K),
        "mrr": 1 / doc_rank if doc_rank else 0.0,
        # Share of the relevant documents that appear in the top 5 (a question with
        # more than 5 relevant documents can reach 1.0 by filling all 5 places).
        "recall@5": len(found) / min(len(gold), TOP_K),
        "precision@5": sum(p.doc_id in gold for p in top) / max(len(top), 1),
        "passage_hit@5": float(passage_rank is not None and passage_rank <= TOP_K),
        "passage_mrr": 1 / passage_rank if passage_rank else 0.0,
    }


def mean_rows(rows: list[dict[str, float]]) -> dict[str, float]:
    return {k: round(statistics.fmean(r[k] for r in rows), 3) for k in rows[0]}


def table(rows: list[dict[str, Any]], columns: list[str]) -> str:
    lines = ["| " + " | ".join(columns) + " |", "| " + " | ".join("---" for _ in columns) + " |"]
    for row in rows:
        lines.append("| " + " | ".join(str(row.get(c, "")) for c in columns) + " |")
    return "\n".join(lines)


def save(name: str, data: Any) -> None:
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / name).write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )


# --- stage 1: chunking x retrieval method ---------------------------------------------


def run_retrieval(settings: Settings, cache: dict) -> dict[str, Any]:
    questions = [q for q in load_questions() if q["answerable"]]
    summary, detail = [], {}
    for config in CONFIGS:
        store, chunks = prepare(config, settings)
        # Sanity check of the gold labels: the answering passage must exist.
        for q in questions:
            pattern = re.compile(q["evidence"], re.I | re.S)
            if not any(
                c["doc_id"] in q["relevant_docs"] and pattern.search(c["text"]) for c in chunks
            ):
                print(f"  WARNING {q['id']}: no chunk of {config} matches the evidence pattern")
        for label, (method, weights) in VARIANTS.items():
            retriever = make_retriever(store, settings, cache, weights)
            rows, latency = [], []
            for q in questions:
                started = time.perf_counter()
                found = retriever.search(q["question"], DEPTH, method=method).passages
                latency.append(time.perf_counter() - started)
                scores = score_ranking(q, found)
                rows.append(scores)
                detail[f"{config}/{label}/{q['id']}"] = {
                    **scores, "top": [p.chunk_id for p in found[:TOP_K]]}  # fmt: skip
            summary.append(
                {
                    "chunking": config,
                    "chunks": len(chunks),
                    "method": label,
                    **mean_rows(rows),
                    "median_ms": round(statistics.median(latency) * 1000),
                }  # fmt: skip
            )
            print(f"  {config:14s} {label:10s} {mean_rows(rows)}", flush=True)
        store.drop()
    out = {"questions": len(questions), "top_k": TOP_K, "summary": summary, "per_question": detail}
    save("retrieval.json", out)
    return out


# --- stage 2: barrier-targeted filtering ---------------------------------------------


def run_filters(settings: Settings, cache: dict) -> dict[str, Any]:
    questions = [q for q in load_questions() if q["answerable"] and q["barrier"]]
    store, _ = prepare(DEFAULT_CONFIG, settings)
    retriever = make_retriever(store, settings, cache)
    summary = []
    for label, kind in (("none", None), ("categories", "categories"), ("tags", "tags")):
        rows = []
        for q in questions:
            filters = (
                build_filters(barrier_codes=[q["barrier"]], barrier_filter=kind) if kind else None
            )
            found = retriever.search(
                q["question"], DEPTH, method=DEFAULT_METHOD, filters=filters
            ).passages
            rows.append(score_ranking(q, found))
        summary.append({"barrier_filter": label, **mean_rows(rows)})
        print(f"  filter={label:10s} {mean_rows(rows)}", flush=True)
    store.drop()
    out = {"questions": len(questions), "method": DEFAULT_METHOD, "chunking": DEFAULT_CONFIG,
           "summary": summary}  # fmt: skip
    save("filters.json", out)
    return out


# --- stage 3: answers ----------------------------------------------------------------

JUDGE_PROMPT = """You are grading an answer produced by a retrieval-augmented system.

Question: {question}

Passages the answer cites (numbered as in the answer):
{passages}

Answer to grade:
{answer}

Split the answer into its factual sentences (ignore sentences that only say what the \
passages do not cover). For each sentence decide whether the passages it cites fully \
support it. Then rate how well the answer addresses the question: 2 = answers it, \
1 = partly, 0 = does not.

Reply with JSON only:
{{"sentences": [{{"text": "...", "cited": [1], "supported": true}}], "relevance": 2}}"""


def _invoke(model: Any, prompt: str) -> str:
    """One judge call; a rate-limit answer (Gemini's free tier) is waited out twice."""
    for attempt in range(3):
        try:
            content = model.invoke(prompt).content
            if isinstance(content, list):  # some providers return content parts
                content = "".join(p.get("text", "") if isinstance(p, dict) else str(p)
                                  for p in content)  # fmt: skip
            return content
        except Exception as exc:  # noqa: BLE001
            wait = rate_limit_wait(exc)
            if wait is None or attempt == 2:
                raise
            print(f"    rate limited, waiting {wait:.0f} s", flush=True)
            time.sleep(wait)
    raise AssertionError("unreachable")


def judge(model: Any, question: str, answer: dict[str, Any]) -> dict[str, Any]:
    passages = "\n".join(f"[{c['n']}] {c['title']}: {c['full_text']}" for c in answer["citations"])
    prompt = JUDGE_PROMPT.format(question=question, passages=passages, answer=answer["answer"])
    for _ in range(2):
        try:
            raw = _invoke(model, prompt)
        except Exception as exc:  # noqa: BLE001
            return {"sentences": [], "faithfulness": None, "relevance": None,
                    "judge_failed": True, "error": type(exc).__name__}  # fmt: skip
        match = re.search(r"\{.*\}", raw, re.S)
        try:
            data = json.loads(match.group(0)) if match else {}
            sentences = data["sentences"]
            supported = [bool(s["supported"]) for s in sentences]
            return {
                "sentences": sentences,
                "faithfulness": round(sum(supported) / len(supported), 3) if supported else None,
                "relevance": int(data["relevance"]) / 2,
            }
        except (KeyError, ValueError, TypeError):
            continue
    return {"sentences": [], "faithfulness": None, "relevance": None, "judge_failed": True}


def run_answers(
    settings: Settings, cache: dict, second_judge: str | None = None, pause_s: float = 4.0
) -> dict[str, Any]:
    questions = load_questions()
    store, _ = prepare(DEFAULT_CONFIG, settings)
    retriever = make_retriever(store, settings, cache)
    generator = AnswerGenerator(create_chat_generator(settings))
    model = create_chat_model(settings)
    # An independent judge from another provider:
    # the first judge is the model that also writes the answers.
    other = (
        create_chat_model(settings.model_copy(update={"llm_provider": second_judge}))
        if second_judge
        else None
    )
    records = []
    for q in questions:
        started = time.perf_counter()
        passages = retriever.search(q["question"], TOP_K, method=DEFAULT_METHOD).passages
        result = generator.answer(q["question"], passages)
        seconds = time.perf_counter() - started
        by_chunk = {p.chunk_id: p for p in passages}
        citations = [{**c, "full_text": by_chunk[c["chunk_id"]].text} for c in result.citations]
        record: dict[str, Any] = {
            "id": q["id"], "question": q["question"], "answerable": q["answerable"],
            "barrier": q["barrier"], "type": q["type"],
            "retrieved": [p.chunk_id for p in passages],
            "top_similarity": max((p.score for p in passages if p.score is not None), default=None),
            "answer": result.answer, "abstained": result.abstained, "reason": result.reason,
            "grounded": result.grounded, "invalid_citations": result.invalid_citations,
            "attempts": result.attempts, "citations": citations, "seconds": round(seconds, 1),
        }  # fmt: skip
        if q["answerable"] and not result.abstained:
            cited_docs = {c["doc_id"] for c in citations}
            record["cites_relevant_doc"] = bool(cited_docs & set(q["relevant_docs"]))
            sentences = [
                s for s in re.split(r"(?<=[.!?\]])\s+", result.answer) if len(s.split()) > 3
            ]
            record["sentences_with_citation"] = round(
                sum(bool(re.search(r"\[\d+\]", s)) for s in sentences) / max(len(sentences), 1), 3
            )
            record["judge"] = judge(model, q["question"], {**record, "citations": citations})
            if other is not None:
                time.sleep(pause_s)  # free-tier rate limits
                record["judge_second"] = judge(
                    other, q["question"], {**record, "citations": citations}
                )
        records.append(record)
        print(f"  {q['id']}: abstained={result.abstained} ({result.reason}) "
              f"judge={record.get('judge', {}).get('faithfulness')} "
              f"second={record.get('judge_second', {}).get('faithfulness')}",
              flush=True)  # fmt: skip
    store.drop()

    answerable = [r for r in records if r["answerable"]]
    unanswerable = [r for r in records if not r["answerable"]]
    answered = [r for r in answerable if not r["abstained"]]
    judged = [r for r in answered if r["judge"].get("faithfulness") is not None]
    sentences = [s for r in judged for s in r["judge"]["sentences"]]

    def avg(values: list[float]) -> float | None:
        return round(statistics.fmean(values), 3) if values else None

    summary = {
        "questions": len(records),
        "answerable": len(answerable),
        "unanswerable": len(unanswerable),
        "refusal_rate_on_unanswerable": avg([float(r["abstained"]) for r in unanswerable]),
        "false_refusal_rate_on_answerable": avg([float(r["abstained"]) for r in answerable]),
        "answers_with_invalid_citation_numbers": sum(
            bool(r["invalid_citations"]) for r in answered
        ),
        "answers_citing_a_relevant_document": avg(
            [float(r["cites_relevant_doc"]) for r in answered]
        ),
        "sentences_carrying_a_citation": avg([r["sentences_with_citation"] for r in answered]),
        "faithfulness_judged": avg([r["judge"]["faithfulness"] for r in judged]),
        "citation_accuracy_judged": avg([float(bool(s["supported"])) for s in sentences]),
        "relevance_judged": avg([r["judge"]["relevance"] for r in judged]),
        "judge_failures": sum(1 for r in answered if r["judge"].get("judge_failed")),
        **second_judge_summary(answered, second_judge, settings),
        "median_seconds": statistics.median(r["seconds"] for r in records),
        "top_similarity_answerable_min": min(r["top_similarity"] for r in answerable),
        "top_similarity_unanswerable": sorted(r["top_similarity"] for r in unanswerable),
    }
    out = {"chunking": DEFAULT_CONFIG, "method": DEFAULT_METHOD, "top_k": TOP_K, "summary": summary,
           "providers": {"answers_and_first_judge": settings.llm_provider,
                         "second_judge": second_judge},
           "records": records}  # fmt: skip
    save("answers.json", out)
    write_spot_check(records)
    write_human_sheet(records)
    return out


def second_judge_summary(
    answered: list[dict[str, Any]], provider: str | None, settings: Settings
) -> dict[str, Any]:
    """The second judge's scores and how often the two judges agree on an answer."""
    if not provider:
        return {}
    judged = [r for r in answered if (r.get("judge_second") or {}).get("faithfulness") is not None]
    sentences = [s for r in judged for s in r["judge_second"]["sentences"]]
    both = [r for r in judged if r["judge"].get("faithfulness") is not None]

    def avg(values: list[float]) -> float | None:
        return round(statistics.fmean(values), 3) if values else None

    return {
        "second_judge_provider": provider,
        "faithfulness_judged_second": avg([r["judge_second"]["faithfulness"] for r in judged]),
        "citation_accuracy_judged_second": avg([float(bool(s["supported"])) for s in sentences]),
        "relevance_judged_second": avg([r["judge_second"]["relevance"] for r in judged]),
        "judge_failures_second": sum(
            1 for r in answered if (r.get("judge_second") or {}).get("judge_failed")
        ),
        # Answer level: both judges find every sentence supported, or both find a problem.
        "judges_agree_on_fully_supported": avg(
            [
                float((r["judge"]["faithfulness"] == 1) == (r["judge_second"]["faithfulness"] == 1))
                for r in both
            ]  # fmt: skip
        ),
        "answers_second_judge_flags": [
            r["id"] for r in judged if r["judge_second"]["faithfulness"] < 1
        ],
    }


HUMAN = ROOT / "evals" / "human"
# Selected systematically: every third answered question of the first full run (13 of 38).
# The human re-check uses the same questions with the current answers.
HUMAN_SAMPLE = ["E1", "E4", "R3", "S1", "S4", "D2", "D5", "A2", "A5", "N3", "O1", "C1", "C4"]


def write_human_sheet(records: list[dict[str, Any]]) -> None:
    """The sheet for the student's own re-check of 13 answers (filled in by hand)."""
    by_id = {r["id"]: r for r in records}
    lines = [
        "# RAG answers: human re-check",
        "",
        "## 中文填写说明",
        "",
        "这张表是 13 道问答题的**人工复核**，要由你本人完成（报告里会写明由学生本人复核）。预计用时约 45 分钟。",  # noqa: E501
        "",
        "**每道题怎么看**",
        "",
        "1. 往下找到这道题的小节，标题是题号加英文问题，例如 `E1 - How much does ...`。",
        "2. 先读 **Answer**，这是系统的回答。回答里的 [1]、[2] 是引用编号，对应下面列出的 **[1]**、**[2]** 段落，这些段落是知识库里的原文。",  # noqa: E501
        '3. 逐句核对：回答里每一句讲事实的话，在它标注的段落里能不能找到依据？问题有没有被回答？英文看不懂可以借助翻译，但判断标准始终是"所引原文是否支持这句话"。',  # noqa: E501
        "4. 小节末尾的 `Judges` 是两个评分模型给的分数（1.0 表示它们没有发现无依据的句子），只作参考。建议先自己判断，再看这一行。",  # noqa: E501
        "",
        "**判断标准**（Verdict 栏填英文单词，方便汇总）",
        "",
        "- `agree`（同意）：每一句讲事实的话都有所引段落支持，而且回答了问题。",
        "- `partly`（部分同意）：有一句没有依据、说得过头，或者漏掉了关键内容。",
        "- `disagree`（不同意）：回答是错的，或者会误导人。",
        "",
        "**在哪里填**",
        "",
        "- 只填下面的**总表**，每题一行：Verdict 填 `agree` / `partly` / `disagree`，Note 可以写中文。",  # noqa: E501
        "- 选 `partly` 或 `disagree` 时，Note 里必须写明是哪一句、为什么。",
        "- 各小节末尾不用再填。",
        "- 填完保存文件即可。",
        "",
        "写法示例（虚构）：`| E1 | partly | 第二句的数字在 [1] 里找不到 |`",
        "",
        "For manual review by hand. The 13 questions were selected systematically (every third",
        "answered question of the first full run); the answers are from the latest run",
        "(`evals/rag/results/answers.json`). For each answer, read every sentence against the",
        "passage it cites and mark one verdict.",
        "",
        "Verdicts: **agree** = every factual sentence is supported by the passage it cites and",
        "the question is answered; **partly** = something is unsupported, over-stated or",
        "missing; **disagree** = the answer is wrong or misleading.",
        "",
        "| Question | Verdict (agree / partly / disagree) | Note |",
        "| --- | --- | --- |",
        *[f"| {i} |  |  |" for i in HUMAN_SAMPLE],
        "",
    ]
    for qid in HUMAN_SAMPLE:
        r = by_id.get(qid)
        if r is None:
            continue
        lines += [f"## {qid} - {r['question']}", "", f"**Answer.** {r['answer']}", ""]
        for c in r["citations"]:
            lines += [f"- **[{c['n']}]** {c['title']} (`{c['chunk_id']}`): {c['full_text']}"]
        first = r.get("judge", {})
        second = r.get("judge_second", {})
        lines += [
            "",
            f"Judges: answer model {first.get('faithfulness')}, second judge "
            f"{second.get('faithfulness')} (1.0 = no unsupported sentence found).",
            "",
            "_Fill in the table at the top (在顶部总表里填写)._",
            "",
        ]
    HUMAN.mkdir(exist_ok=True)
    target = HUMAN / "rag_spot_check.md"
    if _sheet_is_filled(target):
        # Recorded human verdicts must never be overwritten by a re-run.
        target = HUMAN / "rag_spot_check.new.md"
        print(f"rag_spot_check.md is already filled in; the new sheet goes to {target.name}")
    target.write_text("\n".join(lines), encoding="utf-8", newline="\n")


def _sheet_is_filled(path: Path) -> bool:
    """True when the summary table of the human sheet already holds a verdict."""
    if not path.exists():
        return False
    text = path.read_text(encoding="utf-8")
    return re.search(r"^\| [A-Z]\d+ \| (agree|partly|disagree) \|", text, re.MULTILINE) is not None


def write_spot_check(records: list[dict[str, Any]]) -> None:
    """A sheet for checking the LLM judge by hand: every third answered question."""
    answered = [r for r in records if r["answerable"] and not r["abstained"]]
    lines = [
        "# Spot check of answers and of the LLM judge",
        "",
        "Generated by `run_eval.py --answers`. For each sampled question compare every sentence",
        "of the answer with the cited passage and note whether you agree with the judge.",
        "",
    ]
    for r in answered[::3]:
        lines += [f"## {r['id']} - {r['question']}", "", f"**Answer.** {r['answer']}", ""]
        for c in r["citations"]:
            lines += [f"- **[{c['n']}]** {c['title']} (`{c['chunk_id']}`): {c['full_text'][:900]}"]
        verdicts = "; ".join(
            f'{"supported" if s.get("supported") else "NOT supported"}: "{s.get("text", "")[:70]}"'
            for s in r["judge"]["sentences"]
        )
        lines += ["", f"**Judge.** faithfulness {r['judge']['faithfulness']}, "
                      f"relevance {r['judge']['relevance']}. {verdicts}", "",
                  "**Reviewer.** agree / disagree: ", ""]  # fmt: skip
    (RESULTS / "spot_check.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")


# --- report ---------------------------------------------------------------------------


def rewrite_section() -> list[str]:
    """The query-rewriting experiment (``rewrite_experiment.py``), if run."""
    path = RESULTS / "query_rewrite.json"
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    cols = ["set", "variant", "hit@1", "hit@5", "mrr", "passage_hit@5", "passage_mrr",
            "unanswerable above threshold"]  # fmt: skip
    rows = []
    for name, s in data["sets"].items():
        for variant, m in s["summary"].items():
            above = [x["id"] for x in s["unanswerable"].get(variant, []) if x["above_threshold"]]
            rows.append({"set": f"{name} ({s['answerable_scored']})", "variant": variant,
                         **{k: m[k] for k in cols[2:7]},
                         "unanswerable above threshold": ", ".join(above) or "-"})  # fmt: skip
    h10 = data["sets"]["heldout"]["per_question"].get("H10", {})
    missing = f"not in top {data['depth']}"
    ranks = ", ".join(
        f"{v}: {h10[v].get('passage_rank') or missing}" for v in data["variants"] if v in h10
    )
    return [
        "## Experiment: rewriting the question before retrieval (not adopted)", "",
        "Generated from `query_rewrite.json` (`uv run python evals/rag/rewrite_experiment.py`). "
        "The language model rewrites each question into one English search query; `rewrite` "
        "searches with it alone, `fuse_max` and `fuse_rrf` merge it with the search for the "
        "original question. Vector retrieval, structure-200. The held-out questions are no longer "
        "independent for this change. Unanswerable questions whose top similarity reaches the "
        f"/qa threshold ({data['min_similarity']}) are listed: /qa would not abstain on retrieval "
        "alone for them.", "",
        table(rows, cols), "",
        f"Held-out H10 (\"{h10.get('question', '')}\"), rank of the passage with the answer: "
        f"{ranks}. The model rewrote it as \"{h10.get('rewritten_query', '')}\".", "",
        "Every variant ranks the main set worse than the original question, so /qa keeps "
        "searching with the question as written (see `docs/design-decisions.md`).", "",
    ]  # fmt: skip


def write_report() -> None:
    parts = [
        "# RAG evaluation results",
        "",
        "Generated by `uv run python evals/rag/run_eval.py --all`. Do not edit by hand.",
        "",
    ]
    path = RESULTS / "retrieval.json"
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        cols = ["chunking", "chunks", "method", "hit@1", "hit@3", "hit@5", "mrr", "recall@5",
                "passage_hit@5", "passage_mrr", "median_ms"]  # fmt: skip
        parts += [f"## Retrieval: chunking x method ({data['questions']} answerable questions)", "",
                  "Document-level metrics count a passage from any relevant document as a hit; "
                  "passage-level metrics also require the passage to contain the answer "
                  "(evidence pattern). MRR is computed over the top 10. `hybrid` fuses the "
                  "vector and keyword lists with equal weights (reciprocal rank fusion), "
                  "`hybrid-0.7` with weights 0.7 / 0.3. `median_ms` is the database search "
                  "only: question embeddings are cached, and a live embedding call adds about "
                  "0.4-1.4 s.", "",
                  table(data["summary"], cols), ""]  # fmt: skip
    path = RESULTS / "filters.json"
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        cols = ["barrier_filter", "hit@1", "hit@3", "hit@5", "mrr", "recall@5", "precision@5",
                "passage_hit@5", "passage_mrr"]  # fmt: skip
        parts += [f"## Barrier-targeted filtering ({data['questions']} questions with a barrier "
                  f"code, {data['chunking']}, {data['method']})", "",
                  table(data["summary"], cols), ""]  # fmt: skip
    path = RESULTS / "answers.json"
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        rows = [{"metric": k, "value": v} for k, v in data["summary"].items()]
        parts += [f"## Answers ({data['chunking']}, {data['method']}, top_k={data['top_k']})", "",
                  table(rows, ["metric", "value"]), "",
                  "Faithfulness, citation accuracy and relevance are scored by an LLM judge: "
                  "first by the same model that generates the answers, then (`*_second`) by a "
                  "model from another provider. A score of 1.0 means the judge found no "
                  "unsupported statement, not that every statement was verified: the judges "
                  "see only the cited passages, they can miss errors, and the questions were "
                  "written by the developer with the documents at hand. `spot_check.md` and "
                  "`evals/human/rag_spot_check.md` are the sheets for checking by hand.",
                  ""]  # fmt: skip
        cols = ["id", "type", "answerable", "abstained", "reason", "faith.", "relev.", "cites gold"]
        rows = [
            {"id": r["id"], "type": r["type"], "answerable": r["answerable"],
             "abstained": r["abstained"], "reason": r["reason"] or "",
             "faith.": r.get("judge", {}).get("faithfulness", ""),
             "relev.": r.get("judge", {}).get("relevance", ""),
             "cites gold": r.get("cites_relevant_doc", "")}
            for r in data["records"]
        ]  # fmt: skip
        parts += ["### Per question", "", table(rows, cols), ""]
    parts += rewrite_section()
    (RESULTS / "RESULTS.md").write_text("\n".join(parts), encoding="utf-8", newline="\n")
    print(f"report written to {RESULTS / 'RESULTS.md'}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    for flag in ("all", "retrieval", "filters", "answers"):
        parser.add_argument(f"--{flag}", action="store_true")
    parser.add_argument("--second-judge", choices=["gemini", "openai", "deepseek"], default=None,
                        help="also judge every answer with this provider's model")  # fmt: skip
    args = parser.parse_args()
    if not any(v for k, v in vars(args).items() if k != "second_judge"):
        parser.error("choose --all or at least one stage")
    settings = Settings()
    CACHE.mkdir(exist_ok=True)
    cache_file = CACHE / f"questions-{embedding_signature(settings)['provider']}.json"
    cache = json.loads(cache_file.read_text(encoding="utf-8")) if cache_file.exists() else {}
    try:
        if args.all or args.retrieval:
            print("stage 1: chunking x retrieval method")
            run_retrieval(settings, cache)
        if args.all or args.filters:
            print("stage 2: barrier-targeted filtering")
            run_filters(settings, cache)
        if args.all or args.answers:
            print("stage 3: answers")
            run_answers(settings, cache, second_judge=args.second_judge)
    finally:
        cache_file.write_text(json.dumps(cache), encoding="utf-8")
        from pymongo import MongoClient

        MongoClient(settings.mongodb_uri, serverSelectionTimeoutMS=5000).drop_database(DATABASE)
    write_report()
    return 0


if __name__ == "__main__":
    sys.exit(main())
