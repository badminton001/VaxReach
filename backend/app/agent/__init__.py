"""The VaxReach agent.

A LangGraph state graph that turns one request from an outreach worker into an
answer, a recommendation and recorded actions:

``understand``  the language model reads the request and plans the steps;
``research``    the language model calls the prediction and retrieval tools in a
                loop (``tools`` runs the calls it asks for);
``ensure``      deterministic safety net: runs any step the plan requires that the
                model did not perform (prediction, evidence for the main barriers);
``compose``     the language model writes the result from the prediction and the
                numbered passages, as structured output;
``validate``    citation numbers and content rules are checked; one rewrite is
                requested when they fail;
``act``         the language model calls the action tools (save the plan, create
                the follow-up task; ``act_tools`` runs them), with a deterministic
                fallback;
``finish``      the final payload is assembled, the run and the conversation are
                stored.

The modules: ``schemas`` (what the model reads and writes), ``prompts``,
``context`` (per-run state shared with the tools), ``tools``, ``guardrails``,
``graph`` and ``service`` (entry point used by the API).
"""
