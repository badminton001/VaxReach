# Held-out evaluation sets

These questions and scenarios were not run against the system during
development, so they measure how it does on requests it was not tuned on.

| File | Content | How it was written |
| --- | --- | --- |
| `rag_questions.json` | 30 questions for `/api/v1/qa`: 17 in everyday wording (H01–H17) and 13 taken from public flu-vaccine FAQ pages that are not in the knowledge base (F01–F13; source and access date per question) | authored before the evaluation freeze, without running them |
| `agent_scenarios.json` | 6 agent scenarios (HA1–HA6) with behavioural expectations in plain words | authored before the evaluation freeze, without viewing the sample residents' predictions |

Rules:

1. Do not use these sets to choose or tune anything (chunking, retrieval, prompts, thresholds,
   documents, guardrails).
2. Before the run, label `relevant_docs` and `evidence` of the RAG questions by searching the
   corpus, and map the agent expectations to automatic checks. Labelling does not change the
   system.
3. Run each set once with the frozen configuration and report it in
   `evals/heldout/RESULTS.md`, separately from the main evaluations.
4. A change made because of a problem found here can no longer be evaluated on this set.

Limits: the author of the questions knew the titles of the knowledge-base documents, so the everyday
questions are not fully independent of the corpus; the FAQ questions are. The FAQ questions are
quoted as questions only (no answers), with their sources.
