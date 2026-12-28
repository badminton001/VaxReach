# Recorded backend responses

Responses recorded from the backend (DeepSeek + DashScope, model `seasonal-lgbm-1.1.0`) for the
`replay` tests, which run without a backend or keys. `p003-chat.sse` is the event stream of one run; its `predict_vaccination` result event carries the prediction (`risk_assessment`,
`barriers`).

| file | request |
| --- | --- |
| `health.json` | `GET /health` |
| `model-info.json` | `GET /api/v1/model/info` |
| `profiles.json` | `GET /api/v1/profiles` |
| `predict-p003.json` | `POST /api/v1/profiles/P-003/predict` |
| `predict-batch-samples.json` | `POST /api/v1/predict/batch` with the answers of every sample resident and `include_explanations: true` (the Prioritise page; the explanations are handed to the workbench) |
| `p003-chat.sse` | `POST /api/v1/agent/chat` with `profile_id` P-003 and "Prepare an outreach plan for this resident and schedule a follow-up call for Nurse Lee next Monday." (the raw event stream) |

To re-record, start the backend and the front end, then for example:

    curl -s -N -X POST http://localhost:3000/api/v1/agent/chat -H "Content-Type: application/json" \
      -d '{"message": "...", "profile_id": "P-003"}' > e2e/fixtures/p003-chat.sse
