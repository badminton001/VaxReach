"""RAG building blocks: parsing, chunking, the build artifact, filters, retrieval fusion,
citation checking and abstention. No network, no keys, no database."""

from __future__ import annotations

import json

import numpy as np
import pytest
from app.core.config import REPO_ROOT
from app.rag.artifact import chunks_digest, load_artifact
from app.rag.chunking import CONFIGS, ChunkConfig, chunk_document, embedding_text
from app.rag.parsing import ParsedDocument, Section, clean_text, parse_html, parse_pdf
from app.rag.qa import ABSTAIN_MESSAGE, SENTINEL, AnswerGenerator, validate_citations
from app.rag.retrieval import Passage, Retriever, barrier_categories, build_filters
from haystack import Document

from tests.fakes_kb import (
    FakeChatGenerator,
    FakeKnowledgeStore,
    FakeTextEmbedder,
    unit_vector,
)

KB = REPO_ROOT / "kb"
MANIFEST = json.loads((KB / "manifest.json").read_text(encoding="utf-8"))

# --- parsing ------------------------------------------------------------------------

PAGE = b"""<html><body>
<header>Site header</header>
<nav><a href="/">Home</a></nav>
<main>
  <h1>Key Facts About Flu Vaccine</h1>
  <div class="on-this-page"><h2>On This Page</h2>
    <ul><li><a>Benefits of the vaccine</a></li></ul></div>
  <h2>Benefits</h2>
  <p>Flu vaccination reduces the risk of flu illness and hospitalization.</p>
  <h3>For older adults</h3>
  <p>People 65 years and older are at higher risk of serious complications.</p>
  <ul><li>Headache</li><li>Fever</li></ul>
  <div class="cdc-callout"><h3>Keep reading</h3><p>Another page</p></div>
  <div class="cdc-callout"><h3>Fact</h3><p>Hundreds of millions of people have safely
    received flu vaccines over the past fifty years, and research supports their safety
    every single season.</p></div>
  <span class="sr-only">Screen reader only text</span>
  <script>var tracking = 1;</script>
  <h2>References</h2>
  <p>Smith J. A study. Journal 2020.</p>
</main>
<footer>Footer links</footer>
</body></html>"""


def test_html_parsing_keeps_structure_and_drops_page_furniture() -> None:
    doc = parse_html("d", "Key Facts", PAGE)
    headings = [s.headings for s in doc.sections]
    assert headings == [["Benefits"], ["Benefits", "For older adults"]]
    text = " ".join(p for s in doc.sections for p in s.paragraphs)
    assert "reduces the risk of flu illness" in text
    assert "- Headache" in text and "- Fever" in text  # short list items are content
    assert "Fact: Hundreds of millions" in text  # a call-out box becomes a lead-in
    for gone in ("Site header", "Home", "On This Page", "Keep reading", "Screen reader",
                 "tracking", "Smith J", "Footer"):  # fmt: skip
        assert gone not in text


def test_clean_text_normalises_unicode_and_whitespace() -> None:
    assert clean_text("Flu vaccine – “safe”\n\n ( CDC ) .") == ('Flu vaccine - "safe" ( CDC).')


def test_pdf_parsing_removes_page_furniture() -> None:
    entry = next(d for d in MANIFEST["documents"] if d["doc_id"] == "cpstf-client-reminders")
    doc = parse_pdf(entry["doc_id"], entry["title"], KB / entry["file"])
    paragraphs = [p for s in doc.sections for p in s.paragraphs]
    assert doc.stats["pages"] == 2 and doc.stats["clean_words"] > 400
    assert not any(p.strip().isdigit() for p in paragraphs)  # no bare page numbers
    # The running header repeats on every page and must appear at most once.
    assert sum("Task Force Finding and Rationale Statement" == p for p in paragraphs) <= 1
    assert any("11 percentage points" in p for p in paragraphs)
    # Words hyphenated across a line break are re-joined.
    assert not any(" -\n" in p for p in paragraphs)


@pytest.mark.parametrize("doc_id", ["cdc-vis-flu-live", "cdc-vis-flu-inactivated"])
def test_two_column_pdf_is_read_column_by_column(doc_id: str) -> None:
    """The vaccine information statements are set in two columns. Read line by line
    across the page, the "tell your provider" list would lose its introduction and the
    footer would run into the text, so precautions would read like contraindications."""
    entry = next(d for d in MANIFEST["documents"] if d["doc_id"] == doc_id)
    assert entry["layout"]["columns"] == 2
    doc = parse_pdf(entry["doc_id"], entry["title"], KB / entry["file"], layout=entry["layout"])
    headings = [s.headings[0] for s in doc.sections]
    assert headings[:3] == [
        "Why get vaccinated?",
        "Live, attenuated influenza vaccine" if "live" in doc_id else "Influenza vaccines",
        "Talk with your health care provider",
    ]
    assert "Risks of a vaccine reaction" in headings
    talk = doc.sections[2].paragraphs
    assert talk[0] == "Tell your vaccination provider if the person getting the vaccine:"
    assert talk[1].startswith("- Has had an allergic") or talk[1].startswith("- Is younger")

    chunks = chunk_document(doc, entry, CONFIGS["structure-200"])
    text = "\n".join(c["text"] for c in chunks)
    for furniture in ("OFFICE USE ONLY", "300aa-26", "Many vaccine information statements",
                      "What You Need to Know", "What you need to know"):  # fmt: skip
        assert furniture not in text
    lead_in = "Tell your vaccination provider if the person getting the vaccine:"
    # Every chunk holding items of that list starts with its introduction.
    for chunk in chunks:
        if "allergic reaction after a previous dose" in chunk["text"] or (
            "Guillain-Barr" in chunk["text"] and chunk["section"].startswith("Talk")
        ):
            assert chunk["text"].startswith(lead_in), chunk["chunk_id"]
    if "live" in doc_id:
        assert "not recommended for pregnant women" in text
        assert "Is 5 years or older and has asthma" in text


def test_the_committed_artifact_holds_the_corrected_statements() -> None:
    art = load_artifact()
    vis = [c for c in art.chunks if c["doc_id"].startswith("cdc-vis-flu-")]
    assert vis
    text = "\n".join(c["text"] for c in vis)
    assert text.count("Tell your vaccination provider if the person getting the vaccine:") >= 3
    assert "OFFICE USE ONLY" not in text
    assert all(c["section"] != "VACCINE INFORMATION STATEMENT" for c in vis)


# --- chunking -------------------------------------------------------------------------


def _doc(*sections: tuple[list[str], list[str]]) -> ParsedDocument:
    return ParsedDocument(
        "d", "T", [Section(headings=h, paragraphs=p) for h, p in sections], stats={}
    )


ENTRY = {"title": "T", "publisher": "CDC", "url": "https://x", "category": "vaccine_facts"}


def _sentences(n: int, word: str) -> str:
    return " ".join(f"{word.capitalize()} number {i} is here today." for i in range(n))


def test_structure_chunking_splits_long_sections_with_overlap() -> None:
    cfg = ChunkConfig("t", "structure", target_words=60, overlap_words=12)
    long = [_sentences(8, "alpha"), _sentences(8, "beta"), _sentences(8, "gamma")]
    chunks = chunk_document(_doc((["A"], long)), ENTRY, cfg)
    assert len(chunks) >= 3
    assert all(c["words"] <= cfg.target_words + cfg.overlap_words for c in chunks)
    assert all(c["section"] == "A" for c in chunks)
    # Each continuation starts with the last sentence(s) of the previous chunk.
    for prev, nxt in zip(chunks, chunks[1:], strict=False):
        assert nxt["text"].split("\n")[0] in prev["text"]
    assert [c["chunk_id"] for c in chunks] == [f"d#{i:03d}" for i in range(len(chunks))]


def test_structure_chunking_merges_small_sections() -> None:
    cfg = CONFIGS["structure-200"]
    chunks = chunk_document(
        _doc((["A"], ["Short intro here."]), (["A", "B"], ["Another short note."]),
             (["C"], ["Tiny."])),
        ENTRY, cfg,
    )  # fmt: skip
    assert len(chunks) == 1
    assert "B:" in chunks[0]["text"] and "C:" in chunks[0]["text"]


def test_a_list_split_across_chunks_keeps_its_introduction() -> None:
    cfg = ChunkConfig("t", "structure", target_words=40, overlap_words=0)
    items = [f"- Has condition number {i} that matters for this vaccine" for i in range(8)]
    intro = "Tell your provider if the person:"
    chunks = chunk_document(_doc((["Talk"], [intro, *items, "Closing remark here."])), ENTRY, cfg)
    assert len(chunks) >= 2
    for chunk in chunks:
        if "- Has condition" in chunk["text"]:
            assert chunk["text"].startswith(intro)
    # The introduction is not repeated once the list has ended.
    last = chunk_document(
        _doc((["Talk"], [intro, *items[:2], _sentences(12, "after")])), ENTRY, cfg
    )
    assert not last[-1]["text"].startswith(intro)


def test_fixed_chunking_ignores_structure() -> None:
    cfg = ChunkConfig("f", "fixed", target_words=50, overlap_words=10, heading_context=False)
    chunks = chunk_document(_doc((["A"], [_sentences(30, "w")])), ENTRY, cfg)
    assert all(c["section"] == "" for c in chunks)
    assert all(c["words"] == 50 for c in chunks[:-1])
    first, second = chunks[0]["text"].split(), chunks[1]["text"].split()
    assert first[-10:] == second[:10]
    assert embedding_text(chunks[0], cfg) == chunks[0]["text"]


def test_embedding_text_carries_title_and_section() -> None:
    chunk = {"title": "Flu Safety", "section": "Side effects", "text": "Soreness is common."}
    assert embedding_text(chunk) == "Flu Safety | Side effects\nSoreness is common."


# --- the committed build artifact ------------------------------------------------------


@pytest.fixture(scope="module")
def artifact():  # noqa: ANN201
    return load_artifact()


def test_artifact_is_consistent(artifact) -> None:  # noqa: ANN001
    ids = [c["chunk_id"] for c in artifact.chunks]
    assert len(ids) == len(set(ids)) == artifact.meta["chunk_count"]
    assert artifact.embeddings.dtype == np.float32
    assert artifact.embeddings.shape == (len(ids), artifact.signature["dimensions"])
    norms = np.linalg.norm(artifact.embeddings, axis=1)
    assert np.allclose(norms, 1.0, atol=1e-3)  # the provider returns normalised vectors
    registered = {d["doc_id"] for d in MANIFEST["documents"]}
    assert {c["doc_id"] for c in artifact.chunks} == registered
    assert {d["doc_id"] for d in artifact.documents} == registered
    assert sum(d["chunks"] for d in artifact.documents) == len(ids)
    for chunk in artifact.chunks:
        assert chunk["url"].startswith("https://") and chunk["title"] and chunk["text"]


def test_artifact_matches_the_sources(artifact) -> None:  # noqa: ANN001
    """Re-running the ingestion gives exactly the committed chunks (repeatable build)."""
    from app.rag.ingest import build_chunks

    cfg = CONFIGS[artifact.meta["chunking"]["name"]]
    chunks, _ = build_chunks(cfg)
    assert chunks_digest(chunks)[:16] == artifact.build_id


def test_artifact_is_compact() -> None:
    size = sum(f.stat().st_size for f in (KB / "build").iterdir() if f.is_file())
    assert size < 5_000_000


# --- filters and retrieval -------------------------------------------------------------


def test_build_filters() -> None:
    assert build_filters() is None
    assert build_filters(categories=["communication"]) == {
        "field": "meta.category", "operator": "in", "value": ["communication"]}  # fmt: skip
    both = build_filters(categories=["interventions"], barrier_codes=["access_barrier"])
    assert both["operator"] == "AND" and len(both["conditions"]) == 2
    coarse = build_filters(barrier_codes=["access_barrier"], barrier_filter="categories")
    assert coarse["value"] == barrier_categories(["access_barrier"]) == ["interventions"]


def _store_with(texts: dict[str, str]) -> FakeKnowledgeStore:
    store = FakeKnowledgeStore()
    for i, (chunk_id, text) in enumerate(texts.items()):
        store.docs[chunk_id] = Document(
            id=chunk_id,
            content=text,
            embedding=unit_vector(chunk_id),
            meta={"doc_id": f"doc{i}", "title": "T", "publisher": "CDC", "url": "https://x",
                  "category": "vaccine_facts", "barrier_codes": [], "section": "", "page": None},
        )  # fmt: skip
    return store


def test_hybrid_search_fuses_vector_and_keyword_results() -> None:
    store = _store_with(
        {"a": "flu shot side effects soreness", "b": "reminder recall systems", "c": "cost"}
    )
    # Every query is embedded as the vector of "b", i.e. "b" is the semantic match.
    retriever = Retriever(
        store.vector_retriever,
        store.fulltext_retriever,
        lambda: FakeTextEmbedder(vector=unit_vector("b")),
    )
    result = retriever.search("flu shot soreness", top_k=3, method="hybrid")
    assert result.method == "hybrid"
    by_id = {p.chunk_id: p for p in result.passages}
    assert by_id["b"].found_by == ["vector"] and by_id["b"].score == pytest.approx(1.0, abs=1e-6)
    assert by_id["a"].found_by == ["vector", "keyword"]
    default = retriever.search("anything", top_k=1)
    assert default.method == "vector" and default.passages[0].chunk_id == "b"


def test_fusion_weights_apply_to_vector_then_keyword() -> None:
    """With all weight on one list, hybrid ranking equals that list's ranking, which shows
    the weights are matched to the intended lists."""
    store = _store_with(
        {"a": "flu shot side effects soreness", "b": "reminder recall systems", "c": "cost"}
    )

    def retriever(weights: tuple[float, float]) -> Retriever:
        return Retriever(
            store.vector_retriever,
            store.fulltext_retriever,
            lambda: FakeTextEmbedder(vector=unit_vector("b")),
            hybrid_weights=weights,
        )

    query = "flu shot soreness"
    vector_first = retriever((1.0, 0.0)).search(query, top_k=1, method="hybrid")
    keyword_first = retriever((0.0, 1.0)).search(query, top_k=1, method="hybrid")
    assert vector_first.passages[0].chunk_id == "b"  # best by similarity
    assert keyword_first.passages[0].chunk_id == "a"  # best by shared words


def test_search_falls_back_to_keywords_without_an_embedder() -> None:
    store = _store_with({"a": "flu shot side effects soreness", "b": "reminder recall"})
    retriever = Retriever(store.vector_retriever, store.fulltext_retriever, None)
    result = retriever.search("soreness after the flu shot", top_k=5)
    assert result.method == "keyword"
    assert [p.chunk_id for p in result.passages] == ["a"]
    assert result.passages[0].score is None and store.calls == ["keyword"]


# --- citations and abstention -------------------------------------------------------------


def test_validate_citations_renumbers_and_drops_invalid_numbers() -> None:
    text, order, invalid = validate_citations("A [3]. B [1, 3] and C [7]. D [1][1].", 3)
    assert text == "A [1]. B [2][1] and C. D [2]."
    assert order == [3, 1] and invalid == [7]


def _passages(n: int = 3, score: float | None = 0.6) -> list[Passage]:
    return [
        Passage(chunk_id=f"c{i}", doc_id=f"d{i}", title=f"Title {i}", publisher="CDC",
                url="https://x", category="vaccine_facts", section="S", page=None,
                text=f"Passage number {i} says something useful.", score=score)
        for i in range(1, n + 1)
    ]  # fmt: skip


def test_answer_with_valid_citations() -> None:
    llm = FakeChatGenerator("Vaccines are safe [2]. They work [1][2].")
    answer = AnswerGenerator(llm).answer("Are vaccines safe?", _passages())
    assert not answer.abstained and answer.grounded
    assert answer.answer == "Vaccines are safe [1]. They work [2][1]."
    assert [(c["n"], c["chunk_id"]) for c in answer.citations] == [(1, "c2"), (2, "c1")]
    prompt = llm.prompts[0]
    assert "Are vaccines safe?" in prompt and "[3] Title 3 (CDC) - S" in prompt
    assert SENTINEL in prompt  # the model is told how to decline


def test_invalid_citation_number_marks_the_answer_ungrounded() -> None:
    answer = AnswerGenerator(FakeChatGenerator("Fact [1]. Invented [9].")).answer("q", _passages())
    assert not answer.abstained and not answer.grounded
    assert answer.invalid_citations == [9] and "[9]" not in answer.answer


def test_model_sentinel_means_abstain() -> None:
    answer = AnswerGenerator(FakeChatGenerator(SENTINEL)).answer("q", _passages())
    assert answer.abstained and answer.reason == "model_abstained"
    assert answer.answer == ABSTAIN_MESSAGE and answer.citations == []


def test_refusal_is_the_same_fixed_statement_in_english_or_chinese() -> None:
    """/qa and the agent refuse with one fixed statement, in the reply language."""
    from app.rag.qa import ABSTAIN_MESSAGES, abstain_message

    generator = AnswerGenerator(FakeChatGenerator(["unused"]))
    assert generator.answer("Is the flu shot free?", []).answer == ABSTAIN_MESSAGE
    assert generator.answer("流感疫苗免费吗？", []).answer == ABSTAIN_MESSAGES["Chinese"]
    assert abstain_message("Chinese") == ABSTAIN_MESSAGES["Chinese"]
    assert abstain_message("English", question="流感") == ABSTAIN_MESSAGE


def test_uncited_answer_is_retried_then_refused() -> None:
    llm = FakeChatGenerator("No citations here.")
    answer = AnswerGenerator(llm).answer("q", _passages())
    assert answer.abstained and answer.reason == "no_valid_citation"
    assert len(llm.prompts) == 2 and "previous answer had no citation" in llm.prompts[1]

    replies = iter(["Uncited.", "Cited now [1]."])
    second = AnswerGenerator(FakeChatGenerator(lambda _: next(replies))).answer("q", _passages())
    assert not second.abstained and second.attempts == 2


def test_irrelevant_retrieval_abstains_without_calling_the_model() -> None:
    llm = FakeChatGenerator()
    answer = AnswerGenerator(llm).answer("Who won the World Cup?", _passages(score=0.2))
    assert answer.abstained and answer.reason == "low_similarity" and llm.prompts == []
    assert AnswerGenerator(FakeChatGenerator()).answer("q", []).reason == "no_passages"


def test_keyword_only_passages_still_reach_the_model() -> None:
    llm = FakeChatGenerator("Fact [1].")
    answer = AnswerGenerator(llm).answer("q", _passages(score=None))
    assert not answer.abstained and len(llm.prompts) == 1


# --- store helpers ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("uri", "expected"),
    [
        (
            "mongodb://localhost:27017/?directConnection=true",
            "mongodb://localhost:27017/?directConnection=true"
            "&serverSelectionTimeoutMS=5000&connectTimeoutMS=5000",
        ),
        (
            "mongodb://mongodb:27017",
            "mongodb://mongodb:27017/?serverSelectionTimeoutMS=5000&connectTimeoutMS=5000",
        ),
        (
            "mongodb://h:27017/vaxreach",
            "mongodb://h:27017/vaxreach?serverSelectionTimeoutMS=5000&connectTimeoutMS=5000",
        ),
        (
            "mongodb://h/?serverSelectionTimeoutMS=100",
            "mongodb://h/?serverSelectionTimeoutMS=100&connectTimeoutMS=5000",
        ),
    ],
)
def test_haystack_connection_string_gets_timeouts(uri: str, expected: str) -> None:
    from app.rag.store import with_timeouts

    assert with_timeouts(uri, 5000) == expected


# --- embedding under a provider's rate limit -------------------------------------------


class RateLimitedEmbedder:
    """Document embedder that answers 429 on the given calls (1-based), like Gemini's
    free tier once 100 inputs were embedded within a minute."""

    def __init__(self, limited_calls: set[int], error: Exception | None = None) -> None:
        self.calls = 0
        self.limited = limited_calls
        self.error = error
        self.sizes: list[int] = []

    def run(self, documents: list[Document]) -> dict:
        import httpx
        import openai

        self.calls += 1
        if self.calls in self.limited:
            if self.error is not None:
                raise self.error
            request = httpx.Request("POST", "https://example.test/v1/embeddings")
            body = {"error": {"message": "Quota exceeded. Please retry in 4s."}}
            response = httpx.Response(429, request=request, json=body)
            raise openai.RateLimitError("Error code: 429", response=response, body=body)
        self.sizes.append(len(documents))
        return {"documents": [Document(id=d.id, content=d.content, embedding=[0.1] * 4)
                              for d in documents]}  # fmt: skip


def test_embedding_waits_out_a_rate_limit_and_keeps_its_progress() -> None:
    from app.rag.ingest import EMBED_SLICE, embed_chunks

    chunks = load_artifact().chunks[: 2 * EMBED_SLICE + 10]
    embedder = RateLimitedEmbedder({2, 3})
    waits: list[float] = []
    slept: list[float] = []
    progress: list[int] = []
    vectors = embed_chunks(
        chunks, embedder, progress=lambda done, total: progress.append(done),
        on_wait=lambda s, exc: waits.append(s), sleep=slept.append,
    )  # fmt: skip
    assert vectors.shape == (len(chunks), 4)
    # The second slice was rate-limited twice, then retried: no slice was embedded twice.
    assert embedder.sizes == [EMBED_SLICE, EMBED_SLICE, 10]
    assert waits == slept == [5.0, 5.0]
    assert progress == [EMBED_SLICE, 2 * EMBED_SLICE, len(chunks)]


def test_embedding_gives_up_after_its_wait_budget_and_on_other_errors() -> None:
    from app.rag.ingest import embed_chunks

    chunks = load_artifact().chunks[:5]
    with pytest.raises(Exception, match="429"):
        embed_chunks(chunks, RateLimitedEmbedder(set(range(1, 100))), sleep=lambda s: None,
                     wait_budget_s=12)  # fmt: skip
    failing = RateLimitedEmbedder({1}, error=RuntimeError("bad request"))
    slept: list[float] = []
    with pytest.raises(RuntimeError, match="bad request"):
        embed_chunks(chunks, failing, sleep=slept.append)
    assert slept == []
