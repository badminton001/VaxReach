# VaxReach

**An Agentic Flu Vaccination Outreach Advisor**

VaxReach helps community health workers decide whom to contact first about the seasonal flu
vaccine and what to say. For a given resident it predicts the likelihood of seasonal flu
vaccination, explains the main driving factors and actionable barriers, retrieves authoritative
public-health guidance tailored to those barriers, drafts a cited outreach plan, and saves the
plan, follow-up task, PDF brief and calendar file.

> Decision support for outreach professionals only. It does not diagnose and does not provide
> medical advice.

- **Demonstration video**: [Google Drive folder](https://drive.google.com/drive/folders/1AeJvzS1aTd_NhdFZqFAZC5NW0JO-kipd)
- **Project report**: [report/main.pdf](report/main.pdf)
- **Data analysis and modelling notebook**:
  [notebooks/vaccination_analysis_and_modeling.ipynb](notebooks/vaccination_analysis_and_modeling.ipynb)
- **Docker images**: [backend](https://hub.docker.com/r/badminton001/vaxreach-backend) and
  [front end](https://hub.docker.com/r/badminton001/vaxreach-frontend)

![Workbench: the resident list, the agent's cited outreach plan, and the passage behind citation 1](outputs/workbench.png)

---

## How It Works

A request such as *"Prepare an outreach plan for this resident and schedule a follow-up call for
Nurse Lee next Monday"* goes through four stages:

1. **Input.** The worker picks a sample resident or fills in a 26-question survey. The API checks
   the answers before anything is scored.
2. **Prediction.** LightGBM estimates the probability of vaccination and sets a priority tier.
   TreeSHAP finds the answers that lower it and maps them to barriers, such as worry about side
   effects. K-Means assigns an attitude persona that sets the tone.
3. **Retrieval.** The barriers filter the search over 38 public-health documents, so the agent
   reads guidance on this resident's concerns.
4. **Agent and actions.** The agent drafts a plan with `[n]` citations, code checks it, and the plan,
   follow-up task, PDF brief and calendar file are saved.

![How one prediction drives retrieval and the agent, with sample resident P-003](outputs/diagrams/prediction_rag_agent_loop.png)

---

## Architecture

![System architecture: browser, front end, backend, MongoDB and hosted model APIs](outputs/diagrams/system_architecture.png)

Three containers run in one Compose stack:

- **frontend** serves the Next.js interface and forwards `/api/v1/*` to the backend, so the browser
  never sees an API key or the backend address.
- **backend** runs FastAPI with the prediction model, the Haystack RAG pipeline and the LangGraph
  agent. The agent uses the first two as tools: `predict_vaccination` calls the prediction endpoint
  over HTTP, and `search_guidance` queries the RAG retriever. Four action tools save plans, tasks,
  PDF briefs and calendar files.
- **mongodb** stores requests, predictions, agent responses and generated files, together with the
  knowledge base and its vector and full-text indexes.

Design rationale and measured trade-offs are documented in
[docs/design-decisions.md](docs/design-decisions.md). See also
[docs/agent-graph.md](docs/agent-graph.md) (agent workflow), [docs/data-model.md](docs/data-model.md)
(MongoDB schema) and [kb/README.md](kb/README.md) (RAG architecture and knowledge base).

## Stack

| Layer | Choice |
| --- | --- |
| Front end | Next.js 16 + TypeScript + Tailwind CSS 4 (`output: "standalone"`) |
| Backend | Python 3.11, FastAPI, Uvicorn |
| Predictive model | LightGBM 4.7.0 + scikit-learn 1.9.1 (exact TreeSHAP + K-Means attitude personas) |
| RAG | Haystack 3 (`haystack-ai`, `mongodb-atlas-haystack`) |
| Agent | LangGraph (bounded ReAct loops + deterministic guardrail & correction nodes) |
| Database | MongoDB Atlas Local (`mongodb/mongodb-atlas-local:9.0.4`): app data + vector/full-text search |
| LLM | DeepSeek by default (`deepseek-flash`); Google Gemini or OpenAI selectable via env var |
| Embeddings | Alibaba Cloud Model Studio / DashScope by default (`text-embedding-v4`, 1024-dim); Gemini or OpenAI selectable |
| Deployment | Multi-stage non-root Docker images, Docker Compose, Docker Hub |

## Results

| Part | Evaluation | Result |
| --- | --- | --- |
| Prediction | Hold-out split, 5,342 respondents | ROC-AUC 0.858 (95% CI 0.848–0.868), calibration error (ECE) 0.015 |
| Retrieval | 43 answerable questions | A relevant document in the top 5 for 43 of 43; mean reciprocal rank 0.973 |
| Answers | 48 questions, two LLM judges | No invalid citation; 0 of 43 answerable questions refused; 4 of 5 unanswerable questions refused |
| Agent | 18 scenarios, 3 runs each | 53 of 54 runs passed every check; median 11.2 s |
| Held-out set | 30 questions and 6 agent scenarios, run once | A relevant document in the top 5 for 24 of 26 answerable questions; 6 of 6 scenarios passed the automated checks |
| Human review | 13 answers and 10 outreach plans | 12 answers agreed with, 1 partly; plans rated 2.9–3.0 out of 3 |

Seven model families are compared in the
[notebook](notebooks/vaccination_analysis_and_modeling.ipynb), and its charts are in
[outputs/](outputs/README.md). Section 5 of the
[report](report/main.pdf) discusses the evaluation scope, the failures and the limitations.

---

## Quick Start

**Prerequisites:** [Docker Desktop](https://www.docker.com/products/docker-desktop/) (or Docker
Engine with Docker Compose v2). No local Python, Node.js or MongoDB installation is required.

### 1. Prepare `.env`

Clone the repository (or place `docker-compose.yml` and `.env.example` in an empty directory):

```bash
git clone https://github.com/badminton001/VaxReach.git
cd VaxReach
```

Copy `.env.example` to `.env` and fill in the API keys for your chosen providers:

```bash
cp .env.example .env
```

In PowerShell:

```powershell
Copy-Item .env.example .env
```

### 2. Start all services

```bash
docker compose up -d
```

On first start, wait roughly **35–60 seconds** for MongoDB Atlas Local (`mongodb`) to become
healthy and for `backend` to seed the 14 sample residents and 376 pre-embedded knowledge-base
passages (no API call is made when using the default DashScope embeddings). Check readiness with:

```bash
docker compose ps
```

### 3. Open the application

- **Web UI**: <http://localhost:3000> (opens the Workbench; use **Prioritise** to rank residents)
- **Interactive API documentation (Swagger UI)**: <http://localhost:8000/docs>
- **Health & capability check**: <http://localhost:8000/health>

To stop containers while keeping stored data: `docker compose down`.
To stop and wipe all stored data and volumes: `docker compose down -v`.

### Local build from source

To build the backend and front-end containers locally instead of pulling from Docker Hub:

```bash
docker compose -f docker-compose.dev.yml up --build -d
```

If `registry-1.docker.io` is slow or unreachable on your network when building locally, pass the
official AWS ECR Public mirror of Docker Official Images:

```bash
docker build --build-arg PYTHON_IMAGE=public.ecr.aws/docker/library/python:3.11-slim -f backend/Dockerfile -t badminton001/vaxreach-backend:1.0.0 .
docker build --build-arg NODE_IMAGE=public.ecr.aws/docker/library/node:24-alpine -f frontend/Dockerfile -t badminton001/vaxreach-frontend:1.0.0 ./frontend
```

---

## Docker Hub Images

| Service | Docker Hub Repository | Tags |
| --- | --- | --- |
| Backend | <https://hub.docker.com/r/badminton001/vaxreach-backend> | `1.0.0`, `latest` |
| Front end | <https://hub.docker.com/r/badminton001/vaxreach-frontend> | `1.0.0`, `latest` |

The release `docker-compose.yml` pins `:1.0.0` explicitly so deployments are reproducible. Both
images are published for `linux/amd64` and `linux/arm64`.

---

## API Keys and Providers

No API keys are committed to the repository or bundled into any Docker image. There are three ways
to run the system:

1. **Without any API key:** You can start `docker compose up -d` even without
   creating `.env` (or with all keys left blank). The system starts cleanly (`GET /health`
   reports `status: "ok"`), seeds the database, and enables:
   - the **Prioritise** page and `POST /api/v1/predict` / `/predict/batch`,
   - `/model` and `GET /api/v1/model/info`,
   - `/docs` (Swagger UI), `/history`, `/tasks`, and
   - keyword search on `/knowledge` (`POST /api/v1/kb/search`).
   Endpoints that require a missing key (`/api/v1/qa`, `/api/v1/agent/chat`, `/api/v1/agent/run`)
   return HTTP `503` (`provider_not_configured`) naming the exact environment variable to set.
2. **With a single Google Gemini or OpenAI key:** Set both `LLM_PROVIDER` and
   `EMBEDDING_PROVIDER` to `gemini` (with `GEMINI_API_KEY`) or both to `openai` (with
   `OPENAI_API_KEY`). No extra command is needed: on startup the backend detects that the
   packaged vectors were built with DashScope and automatically re-embeds all 376 knowledge-base
   passages using your configured embedding provider, showing progress on `GET /health`.
3. **With the default stack (DeepSeek + DashScope):** Fill `DEEPSEEK_API_KEY` and
   `DASHSCOPE_API_KEY` in `.env`. Pre-computed DashScope vectors are loaded directly from the
   image in ~3 seconds with zero indexing API cost.

Official provider consoles for obtaining API keys:
- DeepSeek: <https://platform.deepseek.com/>
- Alibaba Cloud Model Studio (DashScope): <https://bailian.console.aliyun.com/> (international: <https://modelstudio.console.alibabacloud.com/>)
- Google AI Studio (Gemini): <https://aistudio.google.com/apikey>
- OpenAI: <https://platform.openai.com/api-keys>

### Provider Status

| Provider | Default Chat / Embedding Model | Status |
| --- | --- | --- |
| **DeepSeek + DashScope** (default) | `deepseek-flash` / `text-embedding-v4` (1024-dim) | Tested end to end with real keys; used for the main evaluations |
| **Google Gemini** | `gemini-3.5-flash-lite` / `gemini-embedding-001` (1024-dim) | Tested end to end with a real key ([results](evals/agent/results/gemini/RESULTS.md)) |
| **OpenAI** | `gpt-6-luna` / `text-embedding-3-small` (1024-dim) | Unit-tested with mocked HTTP responses; not tested with a real key |

Notes on Google Gemini (see [docs/design-decisions.md](docs/design-decisions.md)):
- The preset sets `reasoning_effort: "low"` so full agent runs finish in ~10–30 s instead of ~100 s.
- Gemini's free tier enforces low per-minute embedding limits (~100 inputs/min). Switching
  `EMBEDDING_PROVIDER=gemini` recomputes 376 chunks in ~3.5–4 minutes while `/health` reports
  progress and rate-limit waits; subsequent restarts reuse the persisted MongoDB vectors.

### Capabilities Matrix (`GET /health` → `capabilities`)

| Keys Configured | Prediction | Knowledge Search | Question Answering | Agent |
| --- | --- | --- | --- | --- |
| None | Yes | Keyword search only | No (503 naming missing variable) | No (503 naming missing variable) |
| Embedding only | Yes | Vector (default), hybrid, keyword | No | No |
| LLM only | Yes | Keyword search only | Yes (from keyword search) | Yes (with keyword search) |
| Both | Yes | Vector (default), hybrid, keyword | Yes | Yes |

---

## Configuration

All runtime settings come from environment variables (see [.env.example](.env.example)). `.env`
is git-ignored and must never be committed.

| Variable | Purpose | Default |
| --- | --- | --- |
| `LLM_PROVIDER` | `deepseek`, `openai`, or `gemini` | `deepseek` |
| `EMBEDDING_PROVIDER` | `dashscope`, `openai`, or `gemini` | `dashscope` |
| `DEEPSEEK_API_KEY`, `DASHSCOPE_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY` | API key per provider; set only those needed by your chosen providers | empty |
| `LLM_MODEL`, `LLM_BASE_URL`, `EMBEDDING_MODEL`, `EMBEDDING_BASE_URL` | Optional overrides of each provider's built-in preset | empty |
| `MONGODB_URI` | MongoDB connection string; normally left unset (`docker-compose.yml` sets `mongodb://mongodb:27017/?directConnection=true` for the backend container) | `mongodb://localhost:27017/?directConnection=true` |
| `MONGODB_DB` | MongoDB database name | `vaxreach` |
| `PREDICTION_API_URL` | Base URL the agent's prediction tool calls over HTTP (`docker-compose.yml` sets `http://backend:8000`) | empty (in-process ASGI call through the same route and validation) |
| `AGENT_TIMEOUT_S` | Upper bound on one agent run in seconds (front-end proxy waits 30 s longer; set identically for both containers) | `150` |
| `AGENT_MAX_CONCURRENCY` | Concurrent agent runs allowed before returning 429 `agent_busy` with `Retry-After` | `4` |
| `QA_MAX_CONCURRENCY`, `SEARCH_MAX_CONCURRENCY` | Concurrent `/api/v1/qa` and `/api/v1/kb/search` requests before returning 429 `qa_busy` / `search_busy` | `8`, `16` |
| `LOG_LEVEL` | Backend log level (`DEBUG`, `INFO`, `WARNING`, `ERROR`) | `INFO` |
| `CORS_ORIGINS` | Comma-separated browser origins allowed to call the API directly | `http://localhost:3000` |
| `BACKEND_URL` | Backend URL read only by the front-end server proxy (never exposed to the browser; `docker-compose.yml` sets `http://backend:8000`) | `http://localhost:8000` |

---

## API Endpoints

Interactive documentation: <http://localhost:8000/docs>.

| Endpoint | Purpose |
| --- | --- |
| `GET /health` | Readiness of model (`library_versions_match`), database, knowledge base (including rebuild progress), providers, and `capabilities` |
| `POST /api/v1/predict` | Score one questionnaire: probability, priority tier, top factors (TreeSHAP log-odds), barriers, attitude persona |
| `POST /api/v1/predict/batch` | Score up to 200 questionnaires for the Prioritise page (optional `include_explanations`; nothing stored) |
| `GET /api/v1/model/info` | Model version, metrics, thresholds, 26 questions ordered by importance, barrier codes, personas |
| `GET /api/v1/profiles`, `POST /api/v1/profiles/{id}/predict` | 14 sample residents and one-click scoring |
| `GET /api/v1/predictions`, `/predictions/{id}` | Stored predictions, newest first (`limit` up to 500) |
| `POST /api/v1/qa` | Cited question answering from the knowledge base; abstains when evidence is insufficient |
| `POST /api/v1/kb/search` | Retrieval-only ranked passages (vector, hybrid, or keyword fallback without LLM) |
| `GET /api/v1/kb/documents` | Knowledge-base document registry with publishers, categories, licences, and chunk counts |
| `POST /api/v1/agent/chat` | Streaming agent endpoint (SSE: `step`, `tool_call`, `tool_result`, `token`, `final`, `error`) |
| `POST /api/v1/agent/run` | Non-streaming equivalent of `/agent/chat` returning one JSON response |
| `GET /api/v1/outreach-plans`, `/followup-tasks`, `/agent/runs/{id}`, `/agent/sessions/{id}`, `/files/{id}` | Saved plans, follow-up tasks, full execution traces, conversations, PDF briefs and `.ics` calendar files |
| `PATCH /api/v1/followup-tasks/{id}` | Update follow-up task status (`open`, `done`, `cancelled`) with optional note and audit history |

### Example: prediction request

Every question is optional as long as at least one of the five modifiable ones is answered. This
request answers 8 of 26:

```bash
curl -X POST http://localhost:8000/api/v1/predict -H "Content-Type: application/json" -d '{
  "opinion_seas_vacc_effective": 4, "opinion_seas_risk": 2, "opinion_seas_sick_from_vacc": 5,
  "doctor_recc_seasonal": 1, "health_insurance": 1,
  "age_group": "45 - 54 Years", "chronic_med_condition": 1, "health_worker": 0
}'
```

Response (shortened):

```json
{
  "probability": 0.352,
  "label": "unlikely_to_vaccinate",
  "risk_tier": "medium_priority",
  "top_factors": [
    {"feature": "doctor_recc_seasonal", "value": 1, "contribution": 0.728, "direction": "increases"},
    {"feature": "opinion_seas_sick_from_vacc", "value": 5, "contribution": -0.633, "direction": "decreases"}
  ],
  "barriers": ["fears_side_effects", "low_perceived_risk", "doubts_effectiveness"],
  "persona": {"name": "Worried but Wary", "primary_barrier": "fears_side_effects"},
  "input_completeness": 0.3077,
  "warnings": ["low_completeness"],
  "model_version": "seasonal-lgbm-1.1.0"
}
```

---

## Repository Layout

```text
backend/      FastAPI application, Dockerfile, and unit/API tests (pytest)
frontend/     Next.js 16 web application, Dockerfile, and Playwright E2E tests
ml/           Shared preprocessing, training script, inference, and model artefacts
notebooks/    Data analysis and modelling notebook, with outputs
data/         Structured NHFS dataset (raw + stratified train/test split) and documentation
kb/           38 open-licence guidance documents, manifest, build script, and committed build
evals/        RAG, agent, performance, held-out, and human-review evaluations
scripts/      Sample-profile builder
docs/         Design decisions, data model, and agent graph
report/       Project report (PDF)
outputs/      Notebook charts, system diagrams, and a screenshot of the application
```

The code is released under the MIT License ([LICENSE](LICENSE)); third-party datasets, documents
and the bundled Noto Sans SC font retain their own licences listed in [NOTICE.md](NOTICE.md).

---

## Local Development

Prerequisites: [uv](https://docs.astral.sh/uv/), Node.js 20.9+ (developed on Node 24), and Docker
Desktop (for MongoDB Atlas Local).

### Backend & tests

```bash
uv sync --group dev
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

All 328 backend/ML tests run offline with mocked provider transports and require no API keys or
database. To run the backend locally against the development MongoDB container:

```bash
docker compose -f docker-compose.dev.yml up -d mongodb
uv run uvicorn app.main:app --app-dir backend --reload
```

### Front end & tests

```bash
npm ci --prefix frontend
npm run dev --prefix frontend
```

Checks and end-to-end smoke tests:

```bash
npm run check --prefix frontend
npm run test:e2e --prefix frontend
```

`test:e2e` builds the standalone app and runs 9 Playwright tests against recorded fixtures (no
backend or keys required). On Windows without Playwright's bundled Chromium, use an installed
browser via `PW_CHANNEL=msedge` (PowerShell: `$env:PW_CHANNEL = "msedge"; npm run test:e2e --prefix frontend`).
Against a live backend with keys configured, run `E2E_LIVE=1 npm run test:e2e:live --prefix frontend`.

### Notebook & predictive model

[notebooks/vaccination_analysis_and_modeling.ipynb](notebooks/vaccination_analysis_and_modeling.ipynb)
contains the full analysis with its outputs, and checks the refitted model against the deployed files
in `ml/artifacts/`. To re-run it:

```bash
uv sync --group analysis
uv run jupyter nbconvert --to notebook --execute --inplace notebooks/vaccination_analysis_and_modeling.ipynb
```

The deployed model (`seasonal-lgbm-1.1.0`, 26 online questionnaire items, hold-out ROC-AUC 0.858,
95% CI 0.848–0.868) is documented in [ml/artifacts/MODEL_CARD.md](ml/artifacts/MODEL_CARD.md).
To refit it without the notebook: `uv run python -m ml.train` (add `--tune` to repeat the search).

### Knowledge base & evaluations

- Rebuild the committed knowledge base (`kb/build/`, requires embedding key):
  `uv run python kb/build_kb.py`
- Run the 48-question RAG evaluation (43 answerable, 5 unanswerable, with Gemini as second judge):
  `uv run python evals/rag/run_eval.py --all --second-judge gemini`
  (results in [evals/rag/results/RESULTS.md](evals/rag/results/RESULTS.md)).
- Run the 18-scenario agent evaluation (3 repeats, against a dedicated scratch database):
  Start backend with `MONGODB_DB=vaxreach_eval` (PowerShell: `$env:MONGODB_DB = "vaxreach_eval"`),
  run `uv run python evals/agent/run_eval.py --repeat 3 --judge gemini`, then drop `vaxreach_eval`
  (results in [evals/agent/results/RESULTS.md](evals/agent/results/RESULTS.md)).
- Held-out evaluation: [evals/heldout/RESULTS.md](evals/heldout/RESULTS.md); manual review
  results: [evals/human/RESULTS.md](evals/human/RESULTS.md); throughput benchmarks:
  [evals/perf/README.md](evals/perf/README.md).

---

## Troubleshooting & FAQ

- **First start takes ~40 seconds:** MongoDB Atlas Local (`mongodb/mongodb-atlas-local:9.0.4`,
  ~2 GB) initializes both `mongod` and the `mongot` search node before becoming healthy, after
  which the backend seeds 376 chunks in ~3 seconds. Check `docker compose ps` and `GET /health`.
- **`503 provider_not_configured` on `/qa` or `/agent`:** The selected provider's API key is not
  set in `.env`. Read `GET /health` to see the exact environment variable name, add it to `.env`,
  and restart with `docker compose up -d --force-recreate backend`.
- **Gemini free tier is slow or hits 429:** Switching `EMBEDDING_PROVIDER=gemini` triggers a
  one-time ~4-minute rebuild of the 376 vectors with automatic rate-limit backoff; `/health`
  reports live progress and wait seconds. Rapidly running several agent requests in succession on
  the free tier can also hit per-minute limits.
- **Port 3000 or 8000 already in use:** Stop other local servers on those ports, or change the
  host-side port mapping in `docker-compose.yml` (e.g. `"127.0.0.1:3001:3000"`).
- **Resetting all stored data:** Run `docker compose down -v` and `docker compose up -d`. The
  backend automatically re-seeds the 14 sample profiles and 376 knowledge-base chunks.
- **Supported reply languages:** The agent replies in English or Chinese only so deterministic
  safety guardrails remain auditable; requests in other languages receive an English reply with a
  one-sentence notice.

---

## Data, Privacy and Licences

**What is stored and where.** All runtime records are stored in the MongoDB database configured
by `MONGODB_DB` (default `vaxreach`; persisted in named Docker volumes), documented in
[docs/data-model.md](docs/data-model.md). The questionnaire has no fields for names, addresses,
or phone numbers; do not enter personally identifiable information into free-text agent messages
or follow-up notes. The browser stores only the current workbench conversation (up to 20 turns)
in `localStorage` (`vaxreach.workbench.v1`). Access logs record method, path, status and duration,
never request bodies or secrets.

**What leaves the machine.** Only API calls to your configured LLM and embedding providers. The
agent sends the request text, recent conversation turns, retrieved guidance passages, and a
prediction summary: probability, priority tier, the answers to the five actionable questions
(vaccine effectiveness, flu risk, side-effect worry, doctor's recommendation, insurance), the
attitude persona and completeness warnings. Every other questionnaire answer (age, race, sex,
income, education, household, employment, area, health conditions and so on) is **never** sent to
the LLM provider; it stays a model input and is shown only in the local UI. Free text you type in a
request is sent as written, so leave such details out of it. Set a spending limit or budget alert in
your provider console.

**Access control.** By design there is no sign-in: VaxReach is a single-team decision-support
prototype intended for local or trusted-network use (`docker-compose.yml` binds host ports to
`127.0.0.1` only). Public-internet deployment would require authentication, TLS, and a
data-processing agreement with the chosen model provider under applicable privacy regulations.

**Data & document sources:**
- Structured dataset: CDC *National 2009 H1N1 Flu Survey* (public domain), curated by DrivenData
  ([data/README.md](data/README.md)).
- Knowledge base: 38 open-licence public-health documents from CDC, CPSTF, Medicare.gov and WHO
  Regional Office for Europe ([kb/README.md](kb/README.md), [kb/manifest.json](kb/manifest.json)).
- Third-party licences and attributions: [NOTICE.md](NOTICE.md).
