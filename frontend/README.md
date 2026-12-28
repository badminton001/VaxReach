# VaxReach front end

Next.js 16 (App Router, TypeScript, Tailwind CSS 4). See the root [README](../README.md) for how to
run it with the backend.

## Pages

| Path | Page |
| --- | --- |
| `/prioritise` | Prioritise: every sample resident (or a CSV of questionnaires) scored and ranked from the least to the most likely to vaccinate; "Plan outreach" opens the resident in the workbench; no language model, nothing stored |
| `/` | Workbench: resident (sample or questionnaire) · conversation with the agent and its live trace · prediction, evidence, actions and checks of the selected answer |
| `/history` | Agent runs (open one to replay it), saved outreach plans, predictions |
| `/history/runs/[id]` | Replay of a stored run, marked as a recording |
| `/tasks` | Follow-up board: open tasks by due date, marked done or cancelled (and reopened) here; closed tasks below |
| `/knowledge` | Cited answers from the knowledge base, search-only mode, the document list |
| `/model` | Model metrics, tiers, questionnaire, barrier codes, personas, limitations |

## How it talks to the backend

The browser calls only this app. `src/app/api/v1/[...path]/route.ts` and `src/app/api/health/route.ts`
forward to the backend named by `BACKEND_URL` (read on the server at request time; default
`http://localhost:8000`) with `src/lib/server/proxy.ts`:

- the agent's event stream is passed through chunk by chunk (`text/event-stream`,
  `Cache-Control: no-cache, no-transform`, `X-Accel-Buffering: no`); agent requests may take
  `AGENT_TIMEOUT_S` + 30 s; a browser that disconnects cancels the backend request;
- `Content-Type`, `Content-Disposition` (file downloads) and `X-Request-ID` are passed through;
- the backend's error body (`error.code`, `error.message`, `details`, `request_id`) is passed
  through unchanged and shown as it is; an unreachable backend becomes 502 `backend_unreachable`.

`GET /health` → `capabilities` decides which entry points are enabled.

## Code map

| Path | Content |
| --- | --- |
| `src/lib/api-schema.d.ts` | Types generated from the backend's OpenAPI document (`npm run gen:api` with the backend running) |
| `src/lib/types.ts` | Aliases of those types, plus the hand-written model-information, health and stream-event types |
| `src/lib/sse.ts` | Stream reader and parser for `POST /api/v1/agent/chat` |
| `src/components/workbench/` | Workbench state (kept in `localStorage`, one conversation at a time) and its three panels |
| `src/components/trace.tsx` | Turns stream events or a stored trace into the timeline |
| `src/components/citations.tsx` | `[n]` buttons and the evidence list |
| `src/components/result-view.tsx`, `result-tabs.tsx` | Answer, talking points, actions, checks |

## Checks and tests

```bash
npm run check          # ESLint + tsc
npm run test:e2e       # build, then Playwright against recorded responses (no backend, no key)
E2E_LIVE=1 npm run test:e2e:live   # build, then the P-003 flow against the running backend
```

**Browser.** Playwright needs a browser. Either download its own once with
`npx playwright install chromium`, or use one that is already installed with `PW_CHANNEL`:

```bash
PW_CHANNEL=msedge npm run test:e2e     # Windows: the installed Microsoft Edge
PW_CHANNEL=chrome npm run test:e2e     # an installed Google Chrome
```

In PowerShell set the variable first:
`$env:PW_CHANNEL = "msedge"; npm run test:e2e`.

The nine replay tests cover the Prioritise page (ranking, tier filter, hand-over to the
workbench), the P-003 flow (trace, answer, every citation, actions, checks), the prediction card
appearing as soon as the prediction tool returns and before the answer (the recorded stream is held
at that point), marking a follow-up done and reopening it, the navigation at seven widths, the
greyed-out agent without a key, error display, an unreachable backend, and the SSE parser. The
recordings are described in `e2e/fixtures/README.md`.
