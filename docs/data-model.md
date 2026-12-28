# Data model (MongoDB)

The database name comes from the `MONGODB_DB` environment variable (default `vaxreach`). The
access code is in `backend/app/db/mongo.py`; when the backend has connected to the database it
creates the indexes and loads the sample data.

In API responses `_id` is always renamed `id`, and dates are ISO 8601 strings in UTC.

## Collections

### `profiles`

Sample residents, so that the application can be tried without typing a questionnaire. They come
from `data/raw/test_set_features.csv` (the unlabelled half of the survey, used neither for
training nor for evaluation); `scripts/build_sample_profiles.py` writes
`backend/app/data/sample_profiles.json`, which is packaged with the backend. The collection is
filled when it is empty; when the database is unavailable the API reads the packaged file.

| Field | Type | Meaning |
| --- | --- | --- |
| `_id` | string | Profile ID, e.g. `P-001` |
| `name` | string | Generic label (`Sample resident 01`), not a real name |
| `summary` | string | One line: age group, sex, employment status |
| `answers` | object | Questionnaire answers, only the 26 questions the model uses; unanswered questions are absent |
| `source` | object | `dataset` and the original `respondent_id` |
| `created_at` | date | When it was loaded |

14 profiles: one for each of the three priority tiers × four personas (12, all 26 questions
answered), one that answers only 14 questions (it triggers `low_completeness`, given below 22
answers), and one with none of the three opinion questions answered (its `persona` is `null`).

Indexes: the default `_id` only.

### `predictions`

One record per successful prediction, written by `POST /api/v1/predict` and
`POST /api/v1/profiles/{id}/predict`. (`POST /api/v1/predict/batch`, used by the Prioritise
page, stores nothing.)

| Field | Type | Meaning |
| --- | --- | --- |
| `_id` | string | `prediction_id`: `pred_` and 16 hexadecimal digits |
| `created_at` | date | When the prediction was made (UTC) |
| `request_id` | string | The request's `X-Request-ID`, to match the logs |
| `profile_id` | string or null | The sample profile, when the prediction was made for one |
| `answers` | object | The questions answered in the request, with their answers |
| `result` | object | The full response body (`PredictResponse`), including `prediction_id` |
| `probability`, `label`, `risk_tier`, `model_version` | — | Copied from `result` to the top level for filtering |

Indexes: `created_at` descending; `(profile_id ascending, created_at descending)`.

When the write fails, nothing is stored and the prediction is still returned, with
`prediction_id: null` and `not_saved` in `warnings`.

### `kb_chunks`

The knowledge-base passages, one record each. The backend writes them in the background after
start-up from the packaged build (`kb/build/`), or after re-embedding them when the embedding
provider has changed (see `backend/app/services/knowledge.py`). Reads and writes go through
Haystack's MongoDB Atlas integration (`mongodb-atlas-haystack`), which defines the layout:

| Field | Type | Meaning |
| --- | --- | --- |
| `id` | string | Passage ID, e.g. `cdc-flu-misconceptions#003` (document ID and number); Haystack's own field, next to MongoDB's `_id` |
| `content` | string | Passage text (cleaned, without the heading path) |
| `embedding` | array of 1,024 floats | Vector of `title | section path` followed by the text |
| `meta.doc_id`, `meta.title`, `meta.publisher`, `meta.url`, `meta.category` | string | Source, used in citations |
| `meta.section` | string | Section path, e.g. `Vaccine side effects > Serious side effects` |
| `meta.page` | int or null | First page in a PDF |
| `meta.barrier_codes` | array of string | Barrier codes the document helps with (tagged by hand in `kb/manifest.json`) |
| `meta.words` | int | Number of words |

Indexes (Atlas Search, defined in `backend/app/rag/store.py`):

- vector index `kb_vector_index`: `embedding`, 1,024 dimensions, cosine; filter fields
  `meta.category`, `meta.barrier_codes`, `meta.doc_id`;
- full-text index `kb_fulltext_index`: `content` with `lucene.english` (lower case, stop
  words, stemming); `meta.category`, `meta.barrier_codes` and `meta.doc_id` as tokens.

Search indexes are updated asynchronously: the knowledge base is reported ready only when the
full-text index counts as many documents as there are passages and the last passage finds
itself through its own vector.

### `kb_documents`

The document registry, one record per document, with the same content as
`GET /api/v1/kb/documents` (that endpoint reads the packaged build and does not depend on this
collection; the collection is there for queries).

| Field | Type | Meaning |
| --- | --- | --- |
| `_id` | string | Document ID, e.g. `cdc-flu-misconceptions` |
| `title`, `publisher`, `url`, `category`, `license`, `format`, `retrieved` | string | From `kb/manifest.json` |
| `barrier_codes` | array of string | Barrier codes the document helps with |
| `chunks` | int | Number of passages |

### `kb_meta`

One record (`_id`: `knowledge_base:kb_chunks`) saying which build the stored passages come from
and which model computed their vectors. At start-up the backend uses it to decide whether to
use the stored passages, load them again, or re-embed them.

| Field | Type | Meaning |
| --- | --- | --- |
| `complete` | bool | Written as `false` when loading starts; the full record is written only when everything is stored and the indexes are ready, so an interrupted load is redone at the next start |
| `build_id` | string | First 16 characters of the hash of the passages, as in `kb/build/build_meta.json` |
| `chunk_count`, `document_count` | int | Numbers of passages and documents |
| `embedding` | object | `{provider, model, dimensions}`, compared with `embedding_signature(settings)` |
| `chunking` | object | Chunking configuration |
| `load_seconds`, `embed_seconds` | number | Time taken to write; and to embed, when the vectors were recomputed |
| `updated_at` | date | When it was written |

### `outreach_plans`

Outreach plans written by the agent's action tool `save_outreach_plan`, at most one per run.
What is stored is the **checked** result (citations verified, sentences that broke a content
rule removed), not the model's raw output.

| Field | Type | Meaning |
| --- | --- | --- |
| `_id` | string | `plan_` and 16 hexadecimal digits, derived from the run ID: a repeated call in the same run overwrites the same record (idempotent) |
| `created_at` | date | When the run started |
| `run_id`, `session_id` | string | The agent run and conversation |
| `profile_id` | string or null | Sample profile ID; null when a questionnaire was sent with the request |
| `prediction_id` | string or null | The record in `predictions`; null if the database was unavailable at prediction time |
| `probability`, `label`, `risk_tier`, `barriers`, `persona` | — | Copied from the prediction for lists and filters |
| `resident_key` | string or null | Who the plan is about (`profile:<ID>` or `answers:<digest>`), used to match a later correction in the same conversation |
| `contact_channel` | string | `phone`, `home_visit`, `clinic_visit`, `text_message` or `email`, chosen by the model |
| `summary` | string | A one- or two-sentence summary written by the model |
| `answer`, `talking_points`, `recommended_actions`, `citations` | — | As in the agent's `final` result; each talking point is `{barrier_code, text, grounded}`; citations have the `/qa` format |
| `language` | string | Language of the reply (English or Chinese) |
| `status` | string | `open` when created; `superseded` when a later correction in the same conversation saves a newer plan for the same resident |
| `replaced_by` | string or null | ID of the newer outreach plan when `status` is `superseded` |
| `updated_at` | date | Last status change; absent if it never changed (the API returns `null`) |
| `status_history` | array | One `{status, at, note?}` per change, oldest first |

Indexes: `created_at` descending; `(profile_id ascending, created_at descending)`.

### `followup_tasks`

Follow-up tasks written by the action tool `create_followup_task`.

| Field | Type | Meaning |
| --- | --- | --- |
| `_id` | string | `task_` and 16 hexadecimal digits, derived from the run ID, owner, date and description (idempotent) |
| `created_at`, `run_id`, `session_id`, `profile_id`, `prediction_id` | — | As above |
| `plan_id` | string or null | The plan saved in the same run; the plan is saved first, so this is normally set |
| `risk_tier` | string | The resident's priority tier |
| `resident_key` | string or null | Who the task is about: `profile:<ID>` for a sample profile, `answers:` and a 16-digit digest of the questionnaire otherwise; used to recognise a correction for the same resident (see `docs/design-decisions.md`) |
| `owner` | string | The person the user named, or `Outreach team` |
| `due_date` | string | `YYYY-MM-DD`, between today and one year ahead (the tool refuses other dates); 3, 7 or 14 days ahead by priority when the user gave no date |
| `description` | string | What to do |
| `status` | string | `open` when created; `done` or `cancelled` through `PATCH /api/v1/followup-tasks/{id}`, which can also set it back to `open` |
| `updated_at` | date | Last status change; absent if it never changed (the API returns `null`) |
| `status_history` | array | One `{status, at, note?}` per change, `at` an ISO 8601 string (UTC), `note` optional (≤ 500 characters); setting the current status again adds nothing |

Indexes: `created_at` descending; `(status ascending, due_date ascending)`.

A status change uses `find_one_and_update` with the condition `{_id, status: {$ne: new status}}`,
so repeating it changes nothing (idempotent). The agent writes a task as a whole record (a retry
in the same run does not create a second one); it never touches a task whose status was changed
later, because the task ID is derived from the run ID. One exception (see
`docs/design-decisions.md`): when a later message in the same conversation corrects the follow-up
("it should be Nurse Tan, on Wednesday"), the agent first creates the new task and then sets the
earlier one, if it is still `open` and for the same resident, to `cancelled` with the note
"Replaced by follow-up task <new ID> …".

### `conversations`

One record per `session_id`; every run adds two messages (the user's request and the agent's
answer). The agent reads the last 20 messages as context and keeps the `profile_id`, so the next
turn without an attached resident is about the same resident.

| Field | Type | Meaning |
| --- | --- | --- |
| `_id` | string | Conversation ID (from the client, or `sess_` and 16 hexadecimal digits) |
| `created_at`, `updated_at` | date | First and latest write |
| `profile_id` | string or null | The sample profile of the latest run |
| `messages` | array | `{role: user or assistant, content, at, run_id, ...}`; a user message also records `profile_id` and whether a questionnaire was attached, an assistant message `intent` and `records` |

Indexes: `updated_at` descending. LangGraph checkpoints are not used: the
conversation history is enough, and each run is stored whole in `agent_runs`.

### `agent_runs`

One complete record per agent run, returned by `GET /api/v1/agent/runs/{id}` (the list endpoint
leaves out `trace`).

| Field | Type | Meaning |
| --- | --- | --- |
| `_id` | string | Run ID (`run_` and 16 hexadecimal digits), also `final.trace_id`; the prediction tool sends it as `X-Request-ID` |
| `created_at`, `session_id`, `status`, `intent` | — | `status` is `completed`, `degraded` or `failed` |
| `request` | object | The user's message, profile ID and any questionnaire sent with it |
| `plan` | object | The corrected plan (intent, whether to save, follow-up owner and time, reply language, search queries) |
| `searches` | array | Each search: query, barrier code, kind of evidence, success, passage numbers found |
| `trace` | array | Events in order: `step`, `tool_call` (arguments), `tool_result` (success, summary, time, passages; a successful prediction also carries `risk_assessment` and `barriers` in the format of `final`), `llm_call` (step, time, tokens when the provider reports them; a failed call has `error`, a retry `attempt: 2`), `error`; each with `t_ms` |
| `messages` | object | Messages exchanged with the model in the research and action loops (cut to 600 characters) |
| `final` | object | The result returned to the user |
| `duration_ms`, `llm_calls`, `tool_calls`, `fallbacks` | — | Statistics (`final.stats` also has `input_tokens` and `output_tokens`) |

Indexes: `created_at` descending; `(session_id ascending, created_at descending)`.

### `files`

Files the agent generates: the PDF brief of an outreach plan (`create_pdf_brief`) and the
calendar event of a follow-up task (`create_calendar_file`, an all-day iCalendar event). They are
stored in the database rather than on the container's disk, so they can still be downloaded
after the backend restarts, through `GET /api/v1/files/{id}`.

| Field | Type | Meaning |
| --- | --- | --- |
| `_id` | string | `file_` and 16 hexadecimal digits, derived from the run ID and the kind of file (idempotent) |
| `created_at`, `run_id`, `session_id` | — | As above |
| `kind` | string | `pdf_brief` or `calendar` |
| `plan_id` / `task_id` | string | The plan or task the file belongs to |
| `filename`, `content_type`, `size` | — | Download name, `application/pdf` or `text/calendar`, size in bytes (a Latin-script PDF about 3–5 kB, a Chinese one about 30–60 kB, a calendar file about 0.7 kB) |
| `data` | binary | The file |

Indexes: the default `_id` only. A plan in English uses the PDF core fonts; a plan in Chinese is
set in the bundled Noto Sans SC font, and only the glyphs used are embedded. A plan with
characters outside both fonts gets no PDF (the action is reported as skipped with the reason);
the calendar file is still created.

When the database is unavailable these writes fail without an exception reaching the user: the
action tools return `ok: false` with the reason, the conversation and the run are not stored,
and the agent's `final` says so in `actions` and `warnings` (`conversation_not_saved`,
`run_not_saved`); the read endpoints return 503.
