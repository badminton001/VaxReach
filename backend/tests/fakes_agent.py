"""A chat model whose replies are scripted, for testing the agent without a network.

LangChain's own fake chat models do not implement ``bind_tools``, which the agent
needs for tool calling and (through ``with_structured_output``) for structured
output. ``ScriptedChatModel`` implements it and answers each call from a script
keyed by the step, recognised from the tools bound to the call:

``plan``      the RequestPlan schema is bound (step ``understand``);
``research``  predict_vaccination / search_guidance are bound;
``compose``   the ComposedAnswer schema is bound;
``act``       save_outreach_plan / create_followup_task are bound.

Each script entry is consumed in order. An entry is a ``dict`` of arguments for the
structured steps, a list of ``(tool name, args)`` pairs for the tool steps (an
empty list means "no tool call": the model is done), an ``AIMessage``, an
exception (raised, to simulate a failing provider) or a callable receiving the
messages and returning one of these. An exhausted script answers "done".
"""

from __future__ import annotations

import itertools
from collections.abc import Callable
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.utils.function_calling import convert_to_openai_tool

STEP_OF_TOOL = {
    "RequestPlan": "plan",
    "ComposedAnswer": "compose",
    "predict_vaccination": "research",
    "search_guidance": "research",
    "save_outreach_plan": "act",
    "create_followup_task": "act",
}
_ids = itertools.count(1)


def tool_calls(*calls: tuple[str, dict[str, Any]]) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[
            {"name": n, "args": a, "id": f"call_{next(_ids)}", "type": "tool_call"}
            for n, a in calls
        ],  # fmt: skip
    )


class ScriptedChatModel(BaseChatModel):
    script: dict[str, list[Any]]
    calls: list[dict[str, Any]] = []

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools: Any, *, tool_choice: Any = None, **kwargs: Any) -> Any:
        names = [
            t["function"]["name"] if isinstance(t, dict) and "function" in t
            else convert_to_openai_tool(t)["function"]["name"]
            for t in tools
        ]  # fmt: skip
        return self.bind(tool_names=names, **kwargs)

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        names = kwargs.get("tool_names") or []
        step = next((STEP_OF_TOOL[n] for n in names if n in STEP_OF_TOOL), "chat")
        self.calls.append({"step": step, "tools": names, "messages": messages})
        queue = self.script.get(step, [])
        entry: Any = queue.pop(0) if queue else []
        if callable(entry) and not isinstance(entry, BaseMessage):
            entry = entry(messages)
        if isinstance(entry, BaseException):
            raise entry
        if isinstance(entry, AIMessage):
            message = entry
        elif isinstance(entry, dict):  # structured output
            schema = "RequestPlan" if step == "plan" else "ComposedAnswer"
            message = tool_calls((schema, entry))
        elif entry:
            message = tool_calls(*entry)
        else:
            message = AIMessage(content="DONE")
        return ChatResult(generations=[ChatGeneration(message=message)])


def scripted(**script: list[Any]) -> Callable[[Any], ScriptedChatModel]:
    """A ``chat_model_factory`` for ``AgentService`` that returns one scripted model."""
    model = ScriptedChatModel(script={k: list(v) for k, v in script.items()}, calls=[])
    factory = lambda settings: model  # noqa: E731
    factory.model = model  # type: ignore[attr-defined]
    return factory
