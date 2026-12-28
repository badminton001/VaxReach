# Scenario evaluation with Google Gemini

The same 17 scenarios as the main evaluation (`../RESULTS.md`, DeepSeek + DashScope), run once
each against a backend configured with `LLM_PROVIDER=gemini` and `EMBEDDING_PROVIDER=gemini`
(`gemini-3.5-flash-lite` with `reasoning_effort` "low", `gemini-embedding-001` at 1024
dimensions), with a free-tier key. This run used a
373-passage index and a prediction model trained without random blanking. See `docs/design-decisions.md`.

| file | run | result |
| --- | --- | --- |
| `RESULTS.md`, `results.json` | `run_eval.py --out evals/agent/results/gemini --pause 45`: 45 s between runs, so that the free tier's per-minute request limit is not exceeded | **17/17**; tools right 17/17 (16/17 chosen by the model alone); no invalid citation; no content-rule violation; median 11.1 s per run. One rate-limit answer (429) occurred and was waited out (15 s, as the provider asked); S16 had one fallback (a communication search the model skipped) and still passed |
| `RESULTS_UNPACED.md` | without pauses between runs (85 model calls in about 4 minutes) | 12/17. All five failures were rate-limit answers (429) from the free tier: in S05, S06, S16 and S17 a model step was rejected (either the provider asked for a longer wait than the agent takes inside a run, or the one retry was rejected too) and was completed by the fixed sequence (status `degraded`); in S13 planning and writing were rejected, so nothing was drafted to save. Three runs (S03, S07, S14) succeeded after one 30 s wait. No invalid citation and no content-rule violation in any run |

What this shows: with Gemini the agent's behaviour is as reliable as with DeepSeek when the
provider answers; on the free tier, several runs a minute exceed its request limits, and the agent
then degrades as designed (it says which step failed and completes it with the fixed sequence)
instead of failing. This evaluation was run once per scenario, not three times like the DeepSeek
evaluation.
