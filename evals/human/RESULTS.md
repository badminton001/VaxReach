# Human review: results

Both sheets were filled in by hand: `rag_spot_check.md` (13 RAG answers) and
`agent_plan_rating.md` (10 outreach plans, model `seasonal-lgbm-1.1.0`). The answers and plans come
from evaluation runs other than those in `evals/rag/results/` and `evals/agent/results/`.

## RAG answers (13)

| Verdict | Count |
| --- | --- |
| agree | 12 |
| partly | 1 (O1) |
| disagree | 0 |

**O1 "Who should not receive the nasal spray flu vaccine?"** — partly. Both judges (the answering
model and Gemini) had scored it 1.0. The student found two problems:

1. The answer leaves out groups that the cited Vaccine Information Statement passage [2] lists:
   children 2–17 taking aspirin or salicylate products, people with severe allergies or an
   allergic reaction to a previous flu vaccine dose, and people with other underlying conditions
   such as lung disease, heart disease or diabetes. Its last sentence ("The passages do not list
   every medical condition that rules out the nasal spray") is therefore inaccurate.
2. The fourth sentence cites passage [4], whose heading is "People who SHOULD NOT get a flu shot",
   for a statement about the nasal spray.

## Agent outreach plans (10)

Scores 1–3 on three questions.

| Question | Mean | Plans scored 3 |
| --- | --- | --- |
| Sources (statements agree with the cited passages) | 2.9 | 9/10 |
| Actionable (usable as it is) | 3.0 | 10/10 |
| Respectful (no pressure; medical decisions left to a provider) | 3.0 | 10/10 |

**Plan 10 (S18 pass 1)** — Sources 2. Talking point 1 says "Most people report no side effects
at all", but the cited passage [5] says "Many people … report no side effects at all": "many" was
overstated as "most". The Gemini judge had found no unsupported sentence in this run.

## What this shows

- The human check agrees with the automatic checks on 12 of 13 answers and 9 of 10 plans.
- Both disagreements are of a kind the two LLM judges did not catch: an incomplete list presented
  as complete, a citation to a passage about a different vaccine type, and a quantifier
  overstated ("many" → "most"). LLM-judge faithfulness of 1.0 is not proof that every statement
  is exact.
