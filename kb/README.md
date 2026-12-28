# Knowledge base

Public documents that the RAG pipeline retrieves from, and the build that turns them into
searchable passages.

## Indexing and query pipelines

Retrieval runs on MongoDB Atlas Local (`kb_chunks` with vector and full-text search indexes) and is
split into an indexing part and a query part:

1. **Indexing (offline build and start-up ingestion):**
   - `kb/build_kb.py` parses raw HTML and PDF documents (`backend/app/rag/parsing.py`), splits them
     into structure-aware passages with heading context (`backend/app/rag/chunking.py`), embeds
     each passage into a 1,024-dimensional vector through `OpenAIDocumentEmbedder`, and writes the
     reproducible build artifact (`kb/build/`).
   - On startup, `backend/app/services/knowledge.py` writes the passages into MongoDB using
     `DuplicatePolicy.OVERWRITE` (idempotent reload) and verifies both search indexes. If
     `EMBEDDING_PROVIDER` or the model changes, the service automatically re-embeds the packaged
     chunks before marking retrieval ready.
2. **Query (at request time):**
   - **Retrieve:** `OpenAITextEmbedder` embeds the user's question (or the agent's English search
     query), and `MongoDBAtlasEmbeddingRetriever` fetches the top-$k$ passages by cosine similarity
     with optional metadata filters (`barrier_codes`, `category`), deduplicating repeated snippets.
     When no embedding key is configured, search falls back to full-text keyword search.
   - **Prompt:** If the best passage falls below `MIN_SIMILARITY = 0.35`, generation is skipped
     and the service abstains. Otherwise, Haystack's `ChatPromptBuilder` (`backend/app/rag/qa.py`)
     formats the numbered passages as quoted reference material next to the question.
   - **Generate & verify:** The chat model generates a concise answer at `temperature = 0` with
     strict rules (faithful quantifiers, complete coverage of cited lists, vaccine-type matching,
     and an explicit `INSUFFICIENT_EVIDENCE` sentinel). `validate_citations` checks every `[n]`
     against the retrieved passages, renumbers them sequentially, strips invalid numbers, and
     retries once (or abstains) if no valid citation is produced.

**What retrieval adds over a standalone LLM:**

| Weakness of a standalone LLM | What the pipeline does |
| --- | --- |
| **Knowledge cutoff** | Grounds answers in current seasonal ACIP/CDC guidelines (2025–26 MMWR recommendations and Vaccine Information Statements) without retraining the model. |
| **No curated domain sources** | Restricts retrieval to 38 vetted, openly licensed CDC, CPSTF, Medicare and WHO outreach documents tagged by vaccination barrier. |
| **Fabricated statements** | Enforces a similarity gate (`0.35`), passage-only instructions, quantifier/formulation accuracy rules, and deterministic abstention when sources do not cover the question. |
| **No verifiable attribution** | Answers carry `[n]` citations, checked in code against the retrieved passages and linked to the passage, its publisher and its URL. |

| Path | Content |
| --- | --- |
| `manifest.json` | Registry of every document: title, publisher, canonical URL, category, licence, the barrier codes it helps with, retrieval date, size and SHA-256 |
| `sources/` | The raw files exactly as downloaded (`<doc_id>.html` or `<doc_id>.pdf`) |
| `fetch_sources.py` | Downloads the documents in the manifest and records their metadata |
| `build_kb.py` | Parses, chunks and embeds every document; writes `build/` |
| `build/` | The build artifact, committed and packaged into the backend image: `chunks.jsonl` (passage text and citation metadata), `embeddings.npy` (float32 vectors, one row per passage) and `build_meta.json` (chunking and embedding configuration, per-document statistics) |

## Collection

38 documents (28 web pages, 10 PDFs), all with an explicit open licence.

| Publisher | Documents | Licence |
| --- | --- | --- |
| CDC (web pages, ACIP recommendations in MMWR, Vaccine Information Statements) | 27 | U.S. Government work, public domain |
| Community Preventive Services Task Force (The Community Guide) | 9 | U.S. Government work, public domain |
| Centers for Medicare & Medicaid Services (Medicare.gov) | 1 | U.S. Government work, public domain |
| WHO Regional Office for Europe (TIP: Tailoring Immunization Programmes) | 1 | CC BY-NC-SA 3.0 IGO, stated in the document |

The documents answer three kinds of question, recorded as `category`:

| Category | Documents | Answers |
| --- | --- | --- |
| `vaccine_facts` | 19 | Effectiveness, safety, who should and should not be vaccinated, burden of flu |
| `communication` | 5 | How to respond to specific concerns and make a strong recommendation |
| `interventions` | 14 | Reminders, recall, standing orders, provider feedback, reducing cost and access barriers, where adults can get vaccinated and how to pay |

Each document is also tagged with the barrier codes (`ml/artifacts/barrier_codes.json`) it can
help address (`barrier_codes`); retrieval can be filtered by these tags.

Three WHO documents are excluded because their files carry no explicit open licence: the 2014 SAGE
vaccine-hesitancy report, the seasonal-influenza fact sheet and the 2022 position paper (see
`docs/design-decisions.md`).

Two CDC pages, "How to Pay for Adult Vaccines" and "Where to Find Vaccines", cover adults without
health insurance (federally funded health centers with sliding fees, health departments,
pharmacies).

## Commands

```bash
uv run python kb/fetch_sources.py           # download documents that are not present yet
uv run python kb/fetch_sources.py --check   # verify local files against the recorded hashes
uv run python kb/build_kb.py --chunks-only  # parse and chunk only: statistics, no API call
uv run python kb/build_kb.py                # full build: needs the embedding provider's key
```

The build is deterministic: the same sources and code give the same chunks and the same
`build_id` (a test checks that the committed build matches the sources). Embedding uses the
provider selected by `EMBEDDING_PROVIDER` through the backend's provider adapter.

## Processing

Web pages: keep `<main>`; drop navigation, "on this page" menus, related-link cards, share and
print controls, screen-reader-only text, footnote markers and reference lists; keep the heading
hierarchy (h2-h4) and collect paragraphs, list items and table rows under it; turn call-out boxes
into a lead-in sentence of their section and drop boxes that only link elsewhere.

PDFs: extract text page by page (`pypdf`); remove running headers and footers (lines repeated at
the top or bottom of several pages) and bare page numbers; re-join words hyphenated across lines;
rebuild paragraphs from lines; detect headings from short title-like lines. Only the relevant
chapters of the 104-page WHO TIP guide are ingested (pages 9-26 and 72-84: barriers to
vaccination and the intervention chapter; `pages` in the manifest).

Two-column PDFs (the two Vaccine Information Statements, `layout` in the manifest): read line by
line across the page, the columns interleave, a list loses its introduction ("Tell your
vaccination provider if the person getting the vaccine:") and the footer ("OFFICE USE ONLY", the
statute number) runs into the text. These pages are rebuilt from the position of every text run
instead (`pypdf`'s `visitor_text`): the left column top to bottom, then the right column; only
runs in the fonts the manifest names for body text, bullets and section headings are kept (the
title block, the language note and the footer use other fonts); section headings come from
their font, and paragraph breaks from the vertical gap between lines (see `docs/design-decisions.md`).

Additional PDF clean-up: words split at the "fi" / "fl" ligatures
("specifi c", "infl uence") are re-joined, journal masthead lines ("... | MMWR | ...") are dropped,
and a title printed above the first heading that repeats the document title is not kept as a
passage of its own.

Both: Unicode NFKC normalisation, unified quotes and dashes, whitespace collapsing ("μ g" becomes
"μg"), removal of duplicate paragraphs within a document and of stray fragments. At search time,
a passage whose text repeats a higher-ranked one (the two Vaccine Information Statements share
several) is dropped, so the results are `top_k` distinct passages.

Chunking (`backend/app/rag/chunking.py`): structure-aware. Small sections under the same heading
are packed together; long sections are split at paragraph and then sentence boundaries with a
sentence overlap; each passage keeps its heading path, which is embedded together with the text.
When a list is split between two passages, the passage that continues it starts with the list's
introduction again, so that an item is never read without what it is a list of.

## Embedding model

The default is Alibaba Cloud Model Studio (DashScope) `text-embedding-v4` at 1024 dimensions
(see `docs/design-decisions.md`). The reasons:

- **Quality on this collection.** With structure-aware chunks it ranks a relevant document first
  for 97 % of the evaluation questions (`evals/rag/results/RESULTS.md`); unrelated passages score
  near 0 and relevant ones 0.55-0.76, so a similarity gate can separate them.
- **Languages.** It is multilingual, so a question asked in Chinese still finds the English
  passages; the application answers in English or Chinese.
- **Dimensions.** The model supports 64-2048 dimensions; 1024 is its default and a common middle
  ground: 376 passages take 1.5 MB, and all three supported providers can return 1024-dimensional
  vectors, so the index definition does not change when the provider does.
- **Practicalities.** Vectors come normalised (cosine equals the dot product), the price is low,
  and it uses the same account as the rest of the default stack.

No other embedding model was compared on the evaluation set. Gemini `gemini-embedding-001` and
OpenAI `text-embedding-3-small` are supported, and the backend re-embeds the passages automatically
when the provider changes.

## Notes on retrieval of the source files

- The downloader uses its own user agent. Sites that refuse it are not included.
- Documents from `thecommunityguide.org` come from Internet Archive snapshots of the same URLs. The manifest
  keeps the canonical address in `url` and the snapshot address in `fetch_url`.
- The WHO IRIS document is downloaded through the repository's public API; `url` is the citable
  handle page.
- Web pages change. `sha256` and `retrieved` in the manifest identify the exact version used.
