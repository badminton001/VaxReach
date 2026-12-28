# VaxReach agent: architecture and state graph

The agent is a LangGraph `StateGraph` (`backend/app/agent/graph.py`) that combines two bounded
tool-calling loops with deterministic checks: a **hybrid Agentic Workflow**.

## Architecture

### Components

| Component | In VaxReach |
| --- | --- |
| **Language model** | Selected via the provider adapter (`backend/app/core/providers.py`: DeepSeek by default, or Gemini / OpenAI). Handles intent planning (`RequestPlan`), tool selection in ReAct loops, and grounded synthesis (`ComposedAnswer`). |
| **Tools** | Six callable tools (`predict_vaccination`, `search_guidance`, `save_outreach_plan`, `create_followup_task`, `create_pdf_brief`, `create_calendar_file`) exposed strictly as function names, descriptions and Pydantic JSON schemas (`backend/app/agent/schemas.py`). Python execution, HTTP calls, MongoDB reads/writes and API keys never leave the server. |
| **Instructions** | Phase-specific prompts (`backend/app/agent/prompts.py`: `UNDERSTAND`, `RESEARCH`, `COMPOSE`, `ACT`) encoding role boundaries, citation and quantifier fidelity rules, vaccine-type separation, relative-date calendar rules, and prompt-injection isolation (user requests and retrieved passages are marked as data, not instructions). |
| **Memory** | In-run working memory lives in `AgentState` and `RunContext` (`backend/app/agent/context.py`: accumulated messages, run-wide passage numbering, prediction, records, trace). Cross-turn memory is persisted in MongoDB `conversations` (rolling window of 20 turns, active resident profile, booked tasks/plans) and full audit traces in `agent_runs`. |

### Why a hybrid workflow

- **Two bounded ReAct (*Think → Act → Observe*) loops:**
  1. `research ⇄ tools` — the model reasons about the resident and request, invokes `predict_vaccination` and barrier-targeted `search_guidance`, observes the returned scores/snippets, and repeats until it replies `DONE` (capped at `MAX_RESEARCH_ROUNDS = 6` and `MAX_TOOL_CALLS = 10`).
  2. `act ⇄ act_tools` — once the composed plan passes validation, the model calls `save_outreach_plan` and `create_followup_task`, observes the created IDs, and then invokes `create_pdf_brief` and `create_calendar_file` (capped at `MAX_ACT_ROUNDS = 4`).
- **Alternatives:**
  - A **fixed pipeline** is predictable but cannot adapt to varied requests (a knowledge question, a risk-only check, a correction in a second turn, an out-of-scope medical request).
  - A **fully autonomous agent** is flexible but risks missed evidence, invented citations, misread weekday dates, or incomplete persistence when the model skips a tool.
  - VaxReach combines both: the ReAct loops handle query formulation and tool orchestration, while deterministic code nodes (`_correct`, `ensure`, `validate`, date-weekday verification, `_replace_earlier_plan` / `_replace_earlier_task`, and `_finish_actions`) enforce safety rules, citation integrity, and completion guarantees.

## State graph

The diagram below is generated from the compiled graph (`AgentGraph(...).mermaid()`); solid arrows
are fixed edges, dotted arrows are conditional (the condition is chosen at run time).

```mermaid
graph TD;
	__start__([start]):::first
	understand(understand)
	research(research)
	tools(tools)
	ensure(ensure)
	compose(compose)
	validate(validate)
	act(act)
	act_tools(act_tools)
	finish(finish)
	__end__([end]):::last
	__start__ --> understand;
	understand -.->|needs_information / out_of_scope| finish;
	understand -.->|outreach_plan / risk_assessment / knowledge_question| research;
	research -.->|model called tools| tools;
	tools --> research;
	research -.->|model replied DONE / step limit| ensure;
	ensure --> compose;
	compose --> validate;
	validate -.->|problems, first draft| compose;
	validate -.->|outreach plan to save| act;
	validate -.->|nothing to save| finish;
	act -.->|model called tools| act_tools;
	act_tools --> act;
	act -.->|all done / DB down / limit, after fallback| finish;
	finish --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```

| Node | Who decides | What it does |
| --- | --- | --- |
| `understand` | language model (structured output `RequestPlan`) + code | Intent (outreach plan, risk assessment, knowledge question, needs information, out of scope), whether to save, follow-up owner and date, the number of talking points asked for, whether the message corrects the follow-up booked earlier in the conversation, reply language, English search queries. Code then checks the plan: a request about a resident with none attached becomes "needs information"; a profile ID written in the message is used only if it exists; a correction counts only if the conversation's latest task is still open and for the same resident. |
| `research` / `tools` | language model | The model calls `predict_vaccination` (HTTP `POST /api/v1/predict` or `/profiles/{id}/predict`) and `search_guidance` (barrier-tagged facts, communication advice), in parallel where it likes, until it replies DONE. At most 6 rounds and 10 tool calls. Knowledge questions get the search tool only. |
| `ensure` | code | Safety net: runs whatever the plan needs and the model did not do - the prediction; for an outreach plan, "facts" and "communication" evidence for the first two barriers (the reminder path for a likely vaccinator); for a knowledge question, the planned queries and, when the user asks how to respond to something, a communication search. Each step is marked as a fallback. One planned (not fallback) step: for an outreach plan whose passages do not yet say that vaccination is worth it throughout the season, one search for that guidance, so timing advice can cite it. |
| `compose` | language model (structured output `ComposedAnswer`) | Writes the answer, talking points and next steps from the prediction (with each answer's framing) and the numbered passages, citing them as `[n]`. |
| `validate` | code | Citation numbers against the passages of this run (renumbered across the whole result), content rules (no unsupported "free", no eligibility judgement without a provider), talking-point rules (each cited; none outside a plan; at most two on the short path). Problems in the first draft go back to `compose` once; what is still wrong after that is removed. If the user asked for more talking points than remain, one sentence says why. |
| `act` / `act_tools` | language model (ReAct loop), then code | The model calls `save_outreach_plan` and `create_followup_task`, then `create_pdf_brief` and `create_calendar_file` with the IDs they returned. `create_followup_task` deterministically checks `due_date` against any explicit English or Chinese weekday phrase (`backend/app/agent/dates.py`) and corrects mismatches in the trace. Anything the model leaves undone is completed by code with defaults (owner "Outreach team", due in 3 / 7 / 14 days by priority); nothing is retried once the database is known to be down. For a correction in the same conversation, code marks the earlier open outreach plan `superseded` (`supersede_outreach_plan`) and cancels the earlier open task (`cancel_followup_task`), each as its own step in the trace with a link to the new record. |
| `finish` | code | Builds the `final` payload (after a correction, the answer gets one sentence saying what was cancelled and created, from the actual outcome); the service then stores the conversation and the run trace and streams the checked answer as `token` events followed by `final`. |

Every model call in these nodes goes through one wrapper (`AgentGraph._llm`): at most 60 s per
call, and one more attempt after a connection error that came within 15 s (wait 3 s) or a
rate-limit answer asking for at most 30 s (wait that long). Any other failure, or a second one,
makes the node fall back as described above; the trace records each failed attempt (`error`) and
the retry (`attempt: 2`). A whole run is bounded by `AGENT_TIMEOUT_S` (150 s).

The prediction tool's `tool_result` event carries the prediction itself (`risk_assessment`,
`barriers`, as in the final result), so a client can show it about 2-3 s into the run.
