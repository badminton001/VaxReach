# Throughput and concurrency

`run_perf.py` measures the running backend (see `docs/design-decisions.md`). Start a backend
on its own database, run the script, then drop that database:

```bash
MONGODB_DB=vaxreach_perf uv run uvicorn app.main:app --app-dir backend --port 8001
```

```bash
uv run python evals/perf/run_perf.py --base-url http://127.0.0.1:8001
```

```bash
docker compose -f docker-compose.dev.yml exec mongodb mongosh --quiet --eval "db.getSiblingDB('vaxreach_perf').dropDatabase()"
```

`--only predict,search,agent,burst` picks parts, `--label` keeps a separate result file. Each pass
sends 40 searches, 12 answers and 4 to 9 agent runs.

## Results (DeepSeek + DashScope, local MongoDB, one Windows 11 laptop)

Client and backend ran on the same machine; latencies are wall-clock per request at the client.
"Global lock" is a backend that holds one lock per request; "pooled" is the deployed design, with
pooled pipelines and a cap on concurrent agent runs.

| endpoint | clients | global lock: p50 / p95 (ms) | global lock: req/s | pooled: p50 / p95 (ms) | pooled: req/s |
| --- | --- | --- | --- | --- | --- |
| `POST /api/v1/kb/search` (vector) | 1 | 670 / 1569 | 1.22 | 512 / 1166 | 1.39 |
| `POST /api/v1/kb/search` (vector) | 8 | **8224 / 10254** | **0.95** | **735 / 1655** | **8.46** |
| `POST /api/v1/qa` | 1 | 2679 / 3093 | 0.40 | 1768 / 2598 | 0.50 |
| `POST /api/v1/qa` | 4 | **5972 / 6947** | **0.66** | **1912 / 3327** | **1.69** |
| `POST /api/v1/predict` | 1 | - | - | 57 / 112 | 15.3 |
| `POST /api/v1/predict` | 8 | - | - | 790 / 871 | 10.1 |

Agent, one outreach run with a follow-up (`POST /api/v1/agent/run`, limit 150 s):

| | global lock | pooled |
| --- | --- | --- |
| one run alone | 20.6 s, completed | 19.3 s, completed |
| three at once (P-003, P-001, P-010) | 19.9 / 20.8 / 16.0 s, all completed, no fallback | 19.7 / 17.7 / 13.6 s, all completed, no fallback |
| five at once, `AGENT_MAX_CONCURRENCY=4` | (no limit) | 4 completed in 17.7-19.3 s; the fifth refused at once (0.1 s) with 429 `agent_busy` |

Full tables: [results/RESULTS-global-lock.md](results/RESULTS-global-lock.md),
[results/RESULTS.md](results/RESULTS.md), [results/RESULTS-burst.md](results/RESULTS-burst.md)
(and the JSON next to them).

## What the numbers show

- **Search and question answering must not hold a lock while waiting for a provider.** With one
  lock around a whole search (embedding call included) and one around a whole answer (language-model
  call included), eight concurrent searches are no faster than one at a time (0.95 against
  1.22 req/s; median 8.2 s). In the deployed design each concurrent request borrows its own retrieval
  pipeline or answer generator from a small pool (`app.services.knowledge.Pool`); pipelines are not
  documented as safe to share between threads, so they are only reused. Eight concurrent searches
  then run at 8.5 req/s with a median of 0.7 s, four concurrent answers at 1.7 req/s. A unit test
  checks that four concurrent requests really have four provider calls in progress at once.
- **The agent needs a cap rather than more speed.** Its four searches per run are spread over
  15-20 s, so three runs at once finish as fast as one. Without a limit, a burst of requests would
  all call the provider at the same time (and run into its rate limits, see the Gemini evaluation)
  and queue towards the 150 s time limit. At most `AGENT_MAX_CONCURRENCY` runs (default 4) are
  handled at once; another request gets 429 `agent_busy` with `Retry-After: 10` before any
  streaming starts.
- **Prediction keeps its lock.** It is CPU work (preprocessing, the model and the exact TreeSHAP
  explanation, about 57 ms), and LightGBM and pandas do not document thread safety (see
  `docs/design-decisions.md`). One client gets 15 predictions a second; eight clients together get
  10 a second with a p95 under 0.9 s. For outreach staff scoring residents one at a time this is far
  more than needed; more would take several worker processes.

## Limits of these numbers

One laptop, client and server on the same machine, the public APIs of DeepSeek and DashScope with
their own variable latency, small sample sizes for the paid API calls, and no test above 8
concurrent clients or for longer than a few minutes. They show where a backend queues and that
pooling removes it; they are not a capacity plan.
