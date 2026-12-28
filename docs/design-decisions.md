# VaxReach Design Decisions

This document summarises the key engineering, modelling, retrieval, agent, front-end and
deployment decisions in VaxReach, together with the alternatives considered and the evidence
behind each choice.

---

## 1. Python environment and library version consistency

- **Decision**: Maintain a single root `pyproject.toml` and `uv.lock` (Python `>=3.11,<3.13`),
  with analysis-only packages (`jupyterlab`, `matplotlib`, `seaborn`, `mlxtend`, `shap`,
  `nbconvert`, `nbformat`) separated into the `analysis` dependency group and test/lint tools in
  `dev`.
- **Rationale**: The predictive model is serialised with `joblib` (scikit-learn pipeline +
  LightGBM). Sharing one lockfile between training and the backend container guarantees that
  runtime package versions match those recorded in `ml/artifacts/model_metadata.json`. At
  start-up `PredictionService` compares installed versions of `scikit-learn`, `lightgbm`,
  `numpy`, `pandas`, `joblib` and the Python minor version against the metadata and reports
  `library_versions_match` on `GET /health`.

## 2. Dataset, online feature set and demographic attributes

- **Decision**:
  1. Train the deployed model (`seasonal-lgbm-1.1.0`) on the 26 questionnaire items an outreach
     worker can reasonably ask in the field (`ml.features.ONLINE_FEATURES`), excluding three
     anonymised survey codes (`hhs_geo_region`, `employment_industry`, `employment_occupation`)
     and six 2009 H1N1-pandemic-specific items (`h1n1_concern`, `h1n1_knowledge`,
     `opinion_h1n1_*`, `doctor_recc_h1n1`). Keep the 35-feature model only as an offline
     reference.
  2. Retain `race`, `sex` and `income_poverty` as model inputs, while treating them as
     non-actionable background attributes that are never mapped to barriers.
  3. Send the external LLM only what the conversation needs. The prediction summary
     (`AgentTools.prediction_brief`) carries the probability, label and tier, the answers to the
     five actionable questions that act as barriers (vaccine effectiveness, flu risk, side-effect
     worry, doctor's recommendation, insurance), the attitude persona, completeness and warnings.
     Every background answer (age, race, sex, income, education, marital status, housing,
     employment, household, area, health conditions, protective behaviours) stays in the backend
     and in the local interface.
  4. Commit the three public-domain NHFS CSV files (curated in DrivenData's MIT-licensed
     tutorial repository) in `data/raw/` so the notebook and training script run offline with
     full source attribution in `data/README.md` and `NOTICE.md`.
- **Evidence**: On 5-fold cross-validation of the training split, dropping the nine unusable
  items reduces LightGBM ROC-AUC by only 0.0068 (0.8619 -> 0.8551), and performs better than
  leaving those nine columns blank in a 35-feature model (0.8524, mean probability biased high).
  Removing `race`, `sex` and `income_poverty` from the deployed configuration
  (`seasonal-lgbm-1.1.0`, notebook section 15) barely changes CV ROC-AUC (0.8535 -> 0.8520) but
  degrades group calibration: the predicted probability for Black respondents becomes 6.4
  percentage points too high (vs 1.8 when retained), and outreach coverage (recall) falls from
  90.8% to 86.8% of unvaccinated Black respondents and from 90.4% to 88.4% of unvaccinated
  respondents below the poverty line. Unit tests score all 14 sample residents and fully answered
  questionnaires and check that no background answer appears in what is sent to the LLM.

## 3. Attitude personas (unsupervised clustering)

- **Decision**: Fit a 4-cluster K-Means model (`ml/personas.py`) on four standardised
  attitude/behaviour features (`opinion_seas_vacc_effective`, `opinion_seas_risk`,
  `opinion_seas_sick_from_vacc`, `behavior_count`), and only report a persona when at least two
  of the three seasonal-vaccine opinion questions are answered (`PERSONA_MIN_OPINIONS = 2`).
- **Evidence**: Clustering on all 15 raw attitude, knowledge and behaviour columns gave poor
  silhouette scores (0.11-0.14 for k = 2 to 7) and let rare binary behaviours dominate distances
  (from k = 4 one cluster is the 4.9% who took antiviral medication); the three opinions with the
  seven individual behaviours reached 0.19-0.23. The 4-feature solution achieves silhouette 0.32,
  ARI 1.00 across random seeds, and separates four outreach-relevant vaccination rates (15.7% to
  74.3%). Compared against agglomerative hierarchical clustering
  (Ward linkage ARI 0.921 vs K-Means on a stratified sample, but $O(n^2)$ memory and no online
  `.predict()` centroids) and DBSCAN (fragments into 24 micro-clusters with 67.5% noise at small
  `eps` and collapses into one cluster at `eps = 1.0` across 813 discrete grid points), K-Means
  is the practical choice for real-time scoring. With fewer than two opinion answers, median
  imputation pulls residents toward one cluster (matching the full-answer persona only 38-64% of
  the time), so returning `persona: null` with `persona_unavailable` avoids misleading labels.

## 4. Predictive model, thresholds, blank answers and explainability

- **Decision**:
  1. Deploy tuned **LightGBM** (`seasonal-lgbm-1.1.0`) without post-hoc calibration.
  2. Set the decision threshold to **0.60** (`high_priority < 0.30`, `medium_priority 0.30-0.60`,
     `low_priority >= 0.60`), stored in `ml/artifacts/model_metadata.json`.
  3. Wrap the pipeline with `RandomBlanker` during training (`rate = 0.50` on
     `doctor_recc_seasonal` and `health_insurance`; no-op at inference time), mark both as key
     questions in `/model/info`, and warn when either is blank (`key_question_unanswered`).
  4. Use LightGBM's exact TreeSHAP (`pred_contrib`), aggregated back to original survey
     questions; attribute each question's missingness indicator (`*_missing`) to that question
     and keep only `n_missing` in `unanswered_questions`.
  5. Set `LOW_COMPLETENESS_BELOW = 22` and require at least one of the five actionable questions
     to be answered on `POST /api/v1/predict`.
  6. Keep one 26-question model rather than maintaining a separate short-form model.
- **Evidence**: Across seven model families on the same 5-fold CV (Decision Tree, KNN, RBF SVM,
  Logistic Regression, Random Forest, HistGradientBoosting, LightGBM), tuned LightGBM leads
  (CV ROC-AUC 0.8556 without blanking; paired bootstrap 95% CI strictly above tuned Logistic
  Regression and HistGradientBoosting) and provides exact TreeSHAP at ~50 ms per resident without
  loading `shap` at runtime. Raw probabilities are already well calibrated (test ECE 0.015).
  Assuming missing an unvaccinated resident costs 1.5x contacting a likely vaccinator gives optimal
  threshold $1.5 / (1.5 + 1) = 0.60$. In the 2009 survey, leaving doctor recommendation or
  insurance blank correlated with non-vaccination, so a model trained without correction lowers
  the estimate by 9.1 and 4.9 percentage points when they are blank. 50% random blanking reduces
  these biases to -1.8 and -2.1 points while changing CV ROC-AUC by only -0.0021 (test ROC-AUC
  0.8579, 95% CI 0.848-0.868). The curve is flat above that rate: 60% and 70% change CV ROC-AUC by
  0.0001 and the two biases by at most 0.2 points. Merging per-question missingness flags into
  their own questions ensures a blank doctor question shows its small net effect rather than an
  apparent negative push offset by `unanswered_questions`. On CV folds answered from top to
  bottom of the form, 22 is the smallest count from which mean bias relative to full answers
  stays within 2 percentage points.

## 5. Knowledge base, parsing, chunking and retrieval (RAG)

- **Decision**:
  1. Curate 38 public-health documents (CDC, CPSTF, Medicare.gov, WHO Regional Office for
     Europe), keeping only documents with explicit public-domain or open-licence terms visible in
     the source file (which excludes three WHO documents) and including two CDC pages on
     low-cost vaccination for uninsured adults.
  2. Parse two-column Vaccine Information Statement (VIS) PDFs by column geometry and font
     metadata, clean ligatures and journal running headers, and chunk by section structure to
     ~200 words (`structure-200`, 30-word sentence overlap -> 376 chunks).
  3. Store chunks, float32 vectors and metadata in MongoDB Atlas Local (`kb_chunks`,
     `kb_documents`, `kb_meta`) with a committed offline build (`kb/build/`) seeded automatically
     on first start-up without API calls.
  4. Default to pure **vector search** (`text-embedding-v4`, 1024 dimensions), with optional
     hybrid search, keyword fallback when no embedding key is configured, barrier-tagged document
     filtering, and normalised text deduplication before trimming to `top_k`.
  5. Do **not** add LLM query rewriting in front of `/api/v1/qa`.
  6. Refuse in two stages. A similarity gate (`MIN_SIMILARITY = 0.35`) stops unrelated questions
     before any LLM call; questions that share the flu vocabulary but have no answer in the
     passages are refused by the generation rules at temperature 0. Citation numbers are checked
     deterministically (in range, renumbered in order); whether a passage supports the sentence is
     measured offline by two LLM judges and by hand, not by a second LLM call on every request.
- **Evidence**: On the 43 answerable questions of the main evaluation
  (`evals/rag/results/RESULTS.md`), `structure-200` outperformed fixed 200-word sliding windows on
  Hit@1 (0.953 vs 0.884) and passage MRR (0.922 vs 0.861) and produced tighter, easier-to-verify
  citations than `structure-350`; pure vector search beat equal-weight hybrid search on Hit@1
  (0.953 vs 0.837) and MRR. No single threshold can do the refusing: the lowest top similarity of
  an answerable question is 0.40, while four of the five unanswerable ones score 0.49-0.62, so a
  higher gate would refuse answerable questions in everyday wording first. Column-wise VIS parsing
  prevents mixed-column text in which precautions read like contraindications. Query rewriting
  degraded main-set Hit@1 by at least 0.049 across all tested variants and weakened refusal on
  out-of-scope questions, so it was rejected.

## 6. Model provider adapter and cross-provider compatibility

- **Decision**: Isolate all LLM and embedding creation inside one adapter module
  (`backend/app/core/providers.py`) supporting DeepSeek + DashScope (default), Google Gemini, and
  OpenAI via OpenAI-compatible HTTP endpoints, standardised on **1024-dimensional embeddings**
  across all three providers so vector index definitions remain invariant.
- **Provider-specific adaptations absorbed in the adapter**:
  - **DeepSeek**: Defaults to `deepseek-flash` with `thinking: {"type": "disabled"}` and uses
    tool calling (`function_calling`) for structured output (the endpoint rejects `json_schema`).
  - **DashScope**: Defaults to `text-embedding-v4` with `batch_size=10` (API hard limit) and
    `raise_on_failure=True` so failed batches never silently leave unembedded chunks.
  - **Google Gemini**: Preserves `extra_content.google.thought_signature` across multi-turn tool
    calls (`ToolCallExtrasChatOpenAI`), sets `reasoning_effort: "low"` (reducing full agent
    runs from ~100 s to 10-30 s), tolerates embedding responses that omit `usage`, and handles
    HTTP 429 rate-limit wait intervals during automatic vector rebuilds.
  - **OpenAI**: Uses `langchain-openai`'s built-in routing (Responses API when tool schemas are
    attached to `gpt-6-*`). Covered by mock-transport unit tests; **not** verified with a real
    API key.
- **Automatic vector rebuild**: On start-up `KnowledgeBaseService` compares the configured
  embedding signature `(provider, model, dimensions)` against `kb_meta` and `kb/build/`. On a
  mismatch with a valid key, it recomputes all 376 chunk vectors in the background while
  reporting progress on `/health`, preventing silent cross-model vector corruption.

## 7. Hybrid Agentic Workflow, guardrails and actions

- **Decision**: Implement the outreach agent (`backend/app/agent/`) as a LangGraph state graph
  combining bounded ReAct loops (`research <-> tools`, `act <-> act_tools`) with deterministic
  `ensure` and `validate` nodes.
- **Key rules and design choices**:
  - **HTTP prediction tool**: Calls `POST /api/v1/predict` (or `/profiles/{id}/predict`) over
    HTTP when `PREDICTION_API_URL` is configured (set to `http://backend:8000` in Docker Compose)
    and via `httpx.ASGITransport` in-process otherwise, enforcing identical routing and
    validation in every environment.
  - **Citation integrity**: All passages retrieved during a run share one contiguous `[n]` index;
    `validate` removes any talking point lacking a valid citation and flags invalid citations.
  - **Language and content guardrails**: Replies are restricted to English and Chinese (other
    languages receive an English reply with a one-sentence notice) so deterministic regex checks
    for "no unverified promise of free vaccination" and "no medical eligibility decision" remain
    auditable, with negation handling to avoid false positives (e.g. "cannot get flu from a flu
    shot", "cannot confirm it will be free"). A "free" claim passes only if a passage it cites
    talks about price ("no-cost vaccines", "free and low-cost vaccines"); "egg-free", "free of
    thimerosal" and "free and equal access" do not count.
  - **Precision and count consistency**: The answer text does not state a numeric count of
    talking points (avoiding mismatches if validation drops a point); if fewer points than
    requested are produced, a concise non-numeric explanation is appended. Prompt rules require
    faithful quantifiers, complete summarisation of cited lists, and matching vaccine formulations
    (inactivated shot vs nasal spray).
  - **Date and weekday consistency (`backend/app/agent/dates.py`)**: Explicit English and Chinese
    weekday requests ("next Monday", "Thursday after next", "下周三") are resolved
    deterministically; if the model passes a mismatched `due_date` to `create_followup_task`,
    code corrects it and records `date_adjusted` in the trace. *Known boundary*: when the
    plan step omits `follow_up_when`, the resolver falls back to scanning the raw user message for
    a single weekday phrase; if a message mentions a single weekday only as narrative context
    without specifying a follow-up date, that weekday will be used as the due date.
  - **Second-turn corrections**: When a follow-up turn in the same conversation corrects an
    earlier booking for the same resident (`replaces_earlier_follow_up`), the agent creates the
    new plan and task first, marks the earlier open plan `superseded` (`replaced_by` pointing to
    the new plan), cancels the earlier open task with a note naming its replacement, and appends
    an exact summary of the database outcome to the reply.
  - **PDF generation**: Latin-1 plans use core Helvetica (compact files); plans containing
    Chinese or other non-Latin characters embed Noto Sans SC Regular (SIL OFL 1.1, subsetted to
    used glyphs).

## 8. Backend reliability, concurrency, security and observability

- **Decision**:
  - Load the prediction model inside `create_app()` so `/api/v1/predict`'s Pydantic request
    schema is dynamically generated from `feature_specs`; if model loading fails, fall back to
    `ml.schema` and report 503 while keeping `/health` and `/docs` online.
  - Connect to MongoDB lazily with background health probing (`5 s` retry / `20 s` recheck) so
    predictions work even without a database (`warnings: ["not_saved"]`).
  - Pool Haystack retrieval pipelines and answer generators (`Pool` in `services/knowledge.py`)
    instead of holding a global lock across external API calls; keep a single lock around
    in-memory prediction (~50 ms CPU work).
  - Enforce explicit concurrency caps (`AGENT_MAX_CONCURRENCY=4`, `QA_MAX_CONCURRENCY=8`,
    `SEARCH_MAX_CONCURRENCY=16`) returning HTTP 429 with `Retry-After` rather than queueing to
    timeout.
  - Cap request bodies at 64 kB (413 `payload_too_large`), distinguish malformed JSON
    (`invalid_json`), attach `X-Request-ID` and structured error bodies even on unhandled 500s,
    and log request method/path/status/duration without logging request payloads or secrets.
  - **No authentication by design**: VaxReach targets a single outreach team running locally or
    on a trusted network; adding user accounts is out of scope for this prototype and
    is documented as a prerequisite before any public-internet deployment.
- **Evidence**: Compared with a global lock, per-request pools raise 8-way concurrent
  `/kb/search` throughput from 0.95 to 8.46 req/s (median latency 8.2 s -> 0.73 s) and 4-way
  `/qa` throughput from 0.66 to 1.69 req/s (6.0 s -> 1.9 s).

## 9. Front-end architecture and UX

- **Decision**:
  - Build a Next.js App Router (TypeScript + Tailwind CSS) front end whose server route handlers
    (`frontend/src/lib/server/proxy.ts`) forward `/api/v1/*` and `/api/health` to `BACKEND_URL`
    at request time, streaming SSE unbuffered with a timeout of `AGENT_TIMEOUT_S + 30 s`.
  - Provide a stateless `POST /api/v1/predict/batch` endpoint (up to 200 rows, optional
    `include_explanations`, nothing stored) to power the `/prioritise` page and pass the computed
    score into the workbench via `sessionStorage` without re-scoring or polluting prediction
    history.
  - Emit `risk_assessment` and `barriers` inside the `predict_vaccination` SSE `tool_result`
    event so the workbench displays the prediction card in ~3-4 s while retrieval and drafting
    continue.
  - Support updating follow-up task status (`PATCH /api/v1/followup-tasks/{id}`) with full
    `status_history` auditing, WCAG AA text contrast, reduced-motion support, and a compact
    mobile navigation menu.

## 10. Containerisation and deployment

- **Decision**:
  - **Backend image** (`backend/Dockerfile`): Multi-stage build on `python:3.11-slim` (matching
    training Python 3.11 so `library_versions_match` is `true`), installing locked runtime
    dependencies via `uv sync --frozen --no-dev`, adding `libgomp1` for LightGBM, bundling
    `backend/app/` (including sample profiles and Noto Sans SC), `ml/` (including
    `ml/artifacts/`), `kb/build/` and `kb/manifest.json` (excluding `kb/sources/` and
    `data/raw/`), running as a non-root user (`vaxreach`) with one uvicorn worker and a
    `/health` `HEALTHCHECK`.
  - **Front-end image** (`frontend/Dockerfile`): Multi-stage build on Node Alpine with Next.js
    `output: "standalone"`, copying only the standalone runtime bundle (zero dev dependencies)
    into a non-root (`nextjs`) image with `NEXT_TELEMETRY_DISABLED=1` and a `/model`
    `HEALTHCHECK`.
  - **Compose stacks**:
    - `docker-compose.yml` pulls pinned version tags (`badminton001/vaxreach-backend:1.0.0`,
      `badminton001/vaxreach-frontend:1.0.0`) alongside `mongodb/mongodb-atlas-local:9.0.4` with
      all three persistent volumes (`/data/db`, `/data/configdb`, `/data/mongot`), sets
      `MONGODB_URI=mongodb://mongodb:27017/?directConnection=true` and
      `PREDICTION_API_URL=http://backend:8000` in Compose environment (so `.env` only supplies
      provider choice and keys, and `required: false` allows zero-config no-key start-up), and
      binds host ports to loopback (`127.0.0.1:3000` for the web UI and `127.0.0.1:8000` for
      direct API / `/docs` access) while keeping MongoDB internal to the Compose network.
    - `docker-compose.dev.yml` builds the local Dockerfiles and exposes MongoDB on
      `127.0.0.1:27017` for host-based development and evaluations.

## 11. Evaluation methodology and known limitations

- **Decision**: Combine automated retrieval/scenario benchmarks (`evals/rag/`, `evals/agent/`),
  a second independent LLM judge (Google Gemini), a one-shot frozen held-out test set
  (`evals/heldout/`), and human spot-checks and plan ratings (`evals/human/`).
- **Known limitations**:
  - Historical 2009-10 NHFS survey data (unweighted, pandemic season, cross-sectional
    post-season self-report) is used to demonstrate the methodology and requires local
    retraining before clinical deployment.
  - Dense vector retrieval has documented recall misses on colloquial symptom wording (`H10`),
    antiviral queries (`F06`), and contrastive phrasing ("injectable ... as opposed to nasal
    spray", `O4`, where generation refuses rather than mixing formulations).
  - OpenAI presets are implemented and unit-tested with mocked HTTP responses, not verified with
    a live OpenAI API key.
