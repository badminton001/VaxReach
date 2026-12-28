"""Model-provider adapter layer.

This is the only module that knows provider names, endpoints and model names.
The agent, the RAG pipeline and everything else obtain their chat model and
embedders from the factory functions below and never mention a provider.

Switching provider is a matter of two environment variables::

    LLM_PROVIDER        deepseek | openai | gemini      (default deepseek)
    EMBEDDING_PROVIDER  dashscope | openai | gemini     (default dashscope)

All providers are reached through their OpenAI-compatible endpoints, so one client
implementation with different presets is enough. Two differences of Gemini's
compatible endpoint are absorbed here (see docs/design-decisions.md):

* its ``/embeddings`` responses carry no ``usage``, which Haystack's OpenAI
  embedders read unconditionally (``UsageTolerant*Embedder``);
* Gemini 3 models return ``tool_calls[].extra_content.google.thought_signature``
  and reject the next request of a tool loop unless it is sent back, which
  ``ChatOpenAI`` drops (``ToolCallExtrasChatOpenAI``).

Verification status: ``deepseek``, ``dashscope`` and ``gemini`` (chat and embeddings)
are exercised end to end with real keys. The ``openai`` presets come from the official
documentation and are covered by unit tests with fake HTTP responses only.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

import httpx
import openai
from haystack import component
from haystack.components.embedders import OpenAIDocumentEmbedder, OpenAITextEmbedder
from haystack.components.generators.chat import OpenAIChatGenerator
from haystack.utils import Secret
from langchain_core.exceptions import ModelConnectionError, ModelRateLimitError, ModelTimeoutError
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatResult
from langchain_openai import ChatOpenAI
from openai.types import CreateEmbeddingResponse
from openai.types.create_embedding_response import Usage
from pydantic import SecretStr

from app.core.config import Settings

# Every embedding provider is asked for the same vector size, so that changing
# provider only requires recomputing vectors, not redefining the vector index.
EMBEDDING_DIMENSIONS = 1024


@dataclass(frozen=True)
class LLMPreset:
    provider: str
    base_url: str
    model: str
    key_env: str
    verified: bool
    # Extra JSON merged into every chat request body.
    extra_body: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class EmbeddingPreset:
    provider: str
    base_url: str
    model: str
    key_env: str
    batch_size: int
    verified: bool
    dimensions: int = EMBEDDING_DIMENSIONS


LLM_PRESETS: dict[str, LLMPreset] = {
    "deepseek": LLMPreset(
        provider="deepseek",
        base_url="https://api.deepseek.com",
        model="deepseek-flash",
        key_env="DEEPSEEK_API_KEY",
        verified=True,
        # Thinking mode off: tool calling was validated in this mode.
        extra_body={"thinking": {"type": "disabled"}},
    ),
    "openai": LLMPreset(
        provider="openai",
        base_url="https://api.openai.com/v1",
        model="gpt-6-luna",
        key_env="OPENAI_API_KEY",
        verified=False,
    ),
    "gemini": LLMPreset(
        provider="gemini",
        base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
        model="gemini-3.5-flash-lite",
        key_env="GEMINI_API_KEY",
        verified=True,
        # Gemini 3 thinks at "high" by default: about 12 s per agent call, about 100 s
        # for a full outreach run, close to the 150 s run limit. "low" measured about
        # 7 s per call with the same tool choices; "none" is rejected (400).
        extra_body={"reasoning_effort": "low"},
    ),
}

# Where ``ToolCallExtrasChatOpenAI`` keeps the provider-specific fields of an
# assistant message's tool calls: {tool call id: extra_content}.
TOOL_CALL_EXTRAS_KEY = "tool_call_extra_content"

# Chat-model errors that mean "the provider could not be reached", whatever the
# provider (the LangChain integrations raise these provider-neutral classes).
# Rate limits and other errors the provider returned are not in the list.
TRANSIENT_ERRORS: tuple[type[Exception], ...] = (ModelConnectionError, ModelTimeoutError)

# Waiting on a rate limit (HTTP 429): what the provider asks for, within bounds.
RATE_LIMIT_DEFAULT_WAIT_S = 30.0
RATE_LIMIT_MAX_WAIT_S = 90.0
_RETRY_HINTS = (
    re.compile(r"retry in ([0-9]+(?:\.[0-9]+)?)\s*s", re.IGNORECASE),  # Gemini's message
    re.compile(r'"retryDelay"\s*:\s*"([0-9]+(?:\.[0-9]+)?)s"'),  # Gemini's RetryInfo
)


def rate_limit_wait(exc: BaseException) -> float | None:
    """Seconds to wait before retrying, if ``exc`` is a rate-limit answer (HTTP 429)
    from an OpenAI-compatible endpoint; None for any other error.

    Uses the wait the provider asks for: a ``Retry-After`` header, or the "Please
    retry in 19.1s" / ``retryDelay`` of Gemini's error, plus one second; otherwise
    ``RATE_LIMIT_DEFAULT_WAIT_S``. Never more than ``RATE_LIMIT_MAX_WAIT_S``. (Gemini's
    free tier allows 100 embedding inputs a minute, fewer than one knowledge-base
    rebuild needs.)
    """
    if not isinstance(exc, openai.RateLimitError | ModelRateLimitError):
        return None
    response = getattr(exc, "response", None)
    header = response.headers.get("retry-after") if response is not None else None
    if header:
        try:
            return min(max(float(header), 1.0), RATE_LIMIT_MAX_WAIT_S)
        except ValueError:
            pass  # an HTTP date: fall through
    text = rate_limit_reason(exc, limit=None)
    for hint in _RETRY_HINTS:
        if match := hint.search(text):
            return min(float(match.group(1)) + 1.0, RATE_LIMIT_MAX_WAIT_S)
    return RATE_LIMIT_DEFAULT_WAIT_S


def rate_limit_reason(exc: BaseException, limit: int | None = 240) -> str:
    """The provider's explanation of a rate-limit error (message and body), for logs.

    Holds no key: it is the text of the provider's error response."""
    parts = [str(exc)]
    body = getattr(exc, "body", None)
    if body is not None:
        parts.append(json.dumps(body, ensure_ascii=False, default=str))
    response = getattr(exc, "response", None)
    if response is not None:
        try:
            parts.append(response.text)
        except Exception:  # noqa: BLE001 - a streamed body that was not read
            pass
    text = " ".join(parts)
    return text if limit is None else " ".join(text.split())[:limit]


EMBEDDING_PRESETS: dict[str, EmbeddingPreset] = {
    "dashscope": EmbeddingPreset(
        provider="dashscope",
        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        model="text-embedding-v4",
        key_env="DASHSCOPE_API_KEY",
        batch_size=10,  # hard limit of the API: 11 inputs are rejected
        verified=True,
    ),
    "openai": EmbeddingPreset(
        provider="openai",
        base_url="https://api.openai.com/v1",
        model="text-embedding-3-small",
        key_env="OPENAI_API_KEY",
        batch_size=100,
        verified=False,
    ),
    "gemini": EmbeddingPreset(
        provider="gemini",
        base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
        model="gemini-embedding-001",
        key_env="GEMINI_API_KEY",
        batch_size=100,
        verified=True,
    ),
}


class ProviderError(RuntimeError):
    """Base class: the selected provider cannot be used as configured."""

    def __init__(self, kind: str, provider: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind  # "llm" or "embedding"
        self.provider = provider


class UnknownProviderError(ProviderError):
    def __init__(self, kind: str, provider: str, choices: list[str]) -> None:
        variable = "LLM_PROVIDER" if kind == "llm" else "EMBEDDING_PROVIDER"
        super().__init__(
            kind,
            provider,
            f"{variable}={provider!r} is not supported. Choose one of: {', '.join(choices)}.",
        )
        self.variable = variable


class ProviderNotConfiguredError(ProviderError):
    def __init__(self, kind: str, provider: str, missing_env: str) -> None:
        what = "language model" if kind == "llm" else "embedding model"
        super().__init__(
            kind,
            provider,
            f"The {what} provider '{provider}' needs the environment variable "
            f"{missing_env}, which is not set. Add it to .env and restart.",
        )
        self.missing_env = missing_env


@dataclass(frozen=True)
class ResolvedLLM:
    provider: str
    model: str
    base_url: str
    key_env: str
    api_key: SecretStr | None
    extra_body: dict[str, Any]
    verified: bool


@dataclass(frozen=True)
class ResolvedEmbedding:
    provider: str
    model: str
    base_url: str
    key_env: str
    api_key: SecretStr | None
    dimensions: int
    batch_size: int
    verified: bool


def _key(settings: Settings, key_env: str) -> SecretStr | None:
    value: SecretStr | None = getattr(settings, key_env.lower())
    return value if value is not None and value.get_secret_value().strip() else None


def resolve_llm(settings: Settings) -> ResolvedLLM:
    """Preset of the selected chat provider with the optional overrides applied."""
    name = settings.llm_provider.strip().lower()
    preset = LLM_PRESETS.get(name)
    if preset is None:
        raise UnknownProviderError("llm", settings.llm_provider, sorted(LLM_PRESETS))
    return ResolvedLLM(
        provider=preset.provider,
        model=settings.llm_model.strip() or preset.model,
        base_url=settings.llm_base_url.strip() or preset.base_url,
        key_env=preset.key_env,
        api_key=_key(settings, preset.key_env),
        extra_body=dict(preset.extra_body),
        verified=preset.verified,
    )


def resolve_embedding(settings: Settings) -> ResolvedEmbedding:
    """Preset of the selected embedding provider with the optional overrides applied."""
    name = settings.embedding_provider.strip().lower()
    preset = EMBEDDING_PRESETS.get(name)
    if preset is None:
        raise UnknownProviderError(
            "embedding", settings.embedding_provider, sorted(EMBEDDING_PRESETS)
        )
    return ResolvedEmbedding(
        provider=preset.provider,
        model=settings.embedding_model.strip() or preset.model,
        base_url=settings.embedding_base_url.strip() or preset.base_url,
        key_env=preset.key_env,
        api_key=_key(settings, preset.key_env),
        dimensions=preset.dimensions,
        batch_size=preset.batch_size,
        verified=preset.verified,
    )


class ToolCallExtrasChatOpenAI(ChatOpenAI):
    """``ChatOpenAI`` that carries provider-specific tool-call fields across turns.

    Gemini 3 models attach ``extra_content`` (holding ``google.thought_signature``)
    to each tool call they return, and answer the next request of the tool loop
    with 400 INVALID_ARGUMENT ("Function call is missing a thought_signature")
    unless the assistant message is sent back with it. ``ChatOpenAI`` keeps only
    ``id``, ``type`` and ``function`` of a tool call in both directions. This class
    stores ``extra_content`` per tool call ID in the message's ``additional_kwargs``
    and puts it back into the request. A provider that sends no such field gets
    exactly the request plain ``ChatOpenAI`` would send.
    """

    def _create_chat_result(self, response: Any, generation_info: dict | None = None) -> ChatResult:
        result = super()._create_chat_result(response, generation_info)
        raw = (
            response
            if isinstance(response, Mapping)
            else response.model_dump(
                exclude={"choices": {"__all__": {"message": {"parsed"}}}}, warnings=False
            )
        )
        for generation, choice in zip(result.generations, raw.get("choices") or [], strict=False):
            calls = (choice.get("message") or {}).get("tool_calls") or []
            extras = {
                call["id"]: call["extra_content"]
                for call in calls
                if call.get("id") and call.get("extra_content")
            }
            if extras and isinstance(generation.message, AIMessage):
                generation.message.additional_kwargs[TOOL_CALL_EXTRAS_KEY] = extras
        return result

    def _get_request_payload(
        self, input_: Any, *, stop: list[str] | None = None, **kwargs: Any
    ) -> dict:
        payload = super()._get_request_payload(input_, stop=stop, **kwargs)
        extras: dict[str, Any] = {}
        for message in self._convert_input(input_).to_messages():
            if isinstance(message, AIMessage):
                extras.update(message.additional_kwargs.get(TOOL_CALL_EXTRAS_KEY) or {})
        if extras:
            for message in payload.get("messages") or []:
                for call in message.get("tool_calls") or []:
                    if call.get("id") in extras:
                        call["extra_content"] = extras[call["id"]]
        return payload


def create_chat_model(
    settings: Settings,
    *,
    temperature: float = 0.0,
    timeout: float = 120.0,
    max_retries: int = 2,
    http_client: httpx.Client | None = None,
    http_async_client: httpx.AsyncClient | None = None,
    **kwargs: Any,
) -> ChatOpenAI:
    """Chat model of the configured provider (supports tool calling and streaming).

    Raises ``ProviderNotConfiguredError`` naming the missing variable when the
    provider's key is not set. The ``http_client`` arguments exist for tests.
    """
    cfg = resolve_llm(settings)
    if cfg.api_key is None:
        raise ProviderNotConfiguredError("llm", cfg.provider, cfg.key_env)
    return ToolCallExtrasChatOpenAI(
        model=cfg.model,
        api_key=cfg.api_key,
        base_url=cfg.base_url,
        temperature=temperature,
        timeout=timeout,
        max_retries=max_retries,
        extra_body=cfg.extra_body or None,
        http_client=http_client,
        http_async_client=http_async_client,
        **kwargs,
    )


def create_chat_generator(
    settings: Settings,
    *,
    temperature: float = 0.0,
    timeout: float = 120.0,
    max_retries: int = 2,
    http_client_kwargs: dict[str, Any] | None = None,
    **generation_kwargs: Any,
) -> OpenAIChatGenerator:
    """Haystack chat generator of the configured provider, for RAG pipelines.

    Same presets as ``create_chat_model`` (including the provider's extra request
    body, e.g. DeepSeek's "thinking disabled"), so a Haystack pipeline and the
    agent talk to the same model in the same way.
    """
    cfg = resolve_llm(settings)
    if cfg.api_key is None:
        raise ProviderNotConfiguredError("llm", cfg.provider, cfg.key_env)
    kwargs: dict[str, Any] = {"temperature": temperature, **generation_kwargs}
    if cfg.extra_body:
        kwargs["extra_body"] = cfg.extra_body
    return OpenAIChatGenerator(
        api_key=Secret.from_token(cfg.api_key.get_secret_value()),
        api_base_url=cfg.base_url,
        model=cfg.model,
        generation_kwargs=kwargs,
        timeout=timeout,
        max_retries=max_retries,
        http_client_kwargs=http_client_kwargs,
    )


def _with_usage(response: CreateEmbeddingResponse) -> CreateEmbeddingResponse:
    if getattr(response, "usage", None) is None:
        response.usage = Usage(prompt_tokens=0, total_tokens=0)
    return response


class _UsageDefaultingEmbeddings:
    """Stands in for ``OpenAI.embeddings``: ``create`` fills in a missing ``usage``."""

    def __init__(self, inner: Any) -> None:
        self.inner = inner

    def create(self, **kwargs: Any) -> CreateEmbeddingResponse:
        return _with_usage(self.inner.create(**kwargs))


class _AsyncUsageDefaultingEmbeddings(_UsageDefaultingEmbeddings):
    async def create(self, **kwargs: Any) -> CreateEmbeddingResponse:  # type: ignore[override]
        return _with_usage(await self.inner.create(**kwargs))


def _tolerate_missing_usage(client: Any, wrapper: type[_UsageDefaultingEmbeddings]) -> None:
    # ``embeddings`` is a cached property of the OpenAI client, so the instance
    # attribute replaces it; wrapping twice is avoided because warm-up can repeat.
    if client is not None and not isinstance(client.embeddings, _UsageDefaultingEmbeddings):
        client.embeddings = wrapper(client.embeddings)


@component
class UsageTolerantDocumentEmbedder(OpenAIDocumentEmbedder):
    """``OpenAIDocumentEmbedder`` that accepts responses without ``usage``.

    Haystack reads ``dict(response.usage)`` after every batch and fails without it;
    Gemini's compatible endpoint leaves the field out. A missing ``usage`` is
    reported as zero tokens. Responses that carry it are unchanged.
    (``@component`` rebuilds the class, so ``super`` needs its explicit form.)
    """

    def warm_up(self) -> None:
        super(UsageTolerantDocumentEmbedder, self).warm_up()  # noqa: UP008
        _tolerate_missing_usage(self.client, _UsageDefaultingEmbeddings)

    async def warm_up_async(self) -> None:
        await super(UsageTolerantDocumentEmbedder, self).warm_up_async()  # noqa: UP008
        _tolerate_missing_usage(self.async_client, _AsyncUsageDefaultingEmbeddings)


@component
class UsageTolerantTextEmbedder(OpenAITextEmbedder):
    """``OpenAITextEmbedder`` that accepts responses without ``usage`` (see above)."""

    def warm_up(self) -> None:
        super(UsageTolerantTextEmbedder, self).warm_up()  # noqa: UP008
        _tolerate_missing_usage(self.client, _UsageDefaultingEmbeddings)

    async def warm_up_async(self) -> None:
        await super(UsageTolerantTextEmbedder, self).warm_up_async()  # noqa: UP008
        _tolerate_missing_usage(self.async_client, _AsyncUsageDefaultingEmbeddings)


def create_document_embedder(
    settings: Settings,
    *,
    timeout: float = 60.0,
    max_retries: int = 3,
    progress_bar: bool = False,
    http_client_kwargs: dict[str, Any] | None = None,
    **kwargs: Any,
) -> OpenAIDocumentEmbedder:
    """Haystack embedder for knowledge-base chunks, batched to the provider's limit."""
    cfg = resolve_embedding(settings)
    if cfg.api_key is None:
        raise ProviderNotConfiguredError("embedding", cfg.provider, cfg.key_env)
    return UsageTolerantDocumentEmbedder(
        api_key=Secret.from_token(cfg.api_key.get_secret_value()),
        api_base_url=cfg.base_url,
        model=cfg.model,
        dimensions=cfg.dimensions,
        batch_size=cfg.batch_size,
        progress_bar=progress_bar,
        timeout=timeout,
        max_retries=max_retries,
        http_client_kwargs=http_client_kwargs,
        # The component's default is to log a failed batch and carry on, which
        # would silently leave chunks without a vector.
        raise_on_failure=True,
        **kwargs,
    )


def create_text_embedder(
    settings: Settings,
    *,
    timeout: float = 30.0,
    max_retries: int = 3,
    http_client_kwargs: dict[str, Any] | None = None,
    **kwargs: Any,
) -> OpenAITextEmbedder:
    """Haystack embedder for a single query; same model and size as the documents."""
    cfg = resolve_embedding(settings)
    if cfg.api_key is None:
        raise ProviderNotConfiguredError("embedding", cfg.provider, cfg.key_env)
    return UsageTolerantTextEmbedder(
        api_key=Secret.from_token(cfg.api_key.get_secret_value()),
        api_base_url=cfg.base_url,
        model=cfg.model,
        dimensions=cfg.dimensions,
        timeout=timeout,
        max_retries=max_retries,
        http_client_kwargs=http_client_kwargs,
        **kwargs,
    )


def embedding_signature(settings: Settings) -> dict[str, Any]:
    """What identifies a set of vectors: provider, model and size.

    The knowledge-base build records this; at start-up it is compared with the
    current configuration to decide whether the vectors must be recomputed.
    """
    cfg = resolve_embedding(settings)
    return {"provider": cfg.provider, "model": cfg.model, "dimensions": cfg.dimensions}


def _status(kind: str, resolve: Any, settings: Settings) -> dict[str, Any]:
    try:
        cfg = resolve(settings)
    except UnknownProviderError as exc:
        return {"status": "misconfigured", "provider": exc.provider, "detail": str(exc)}
    out: dict[str, Any] = {
        "status": "ok" if cfg.api_key is not None else "missing_key",
        "provider": cfg.provider,
        "model": cfg.model,
        "verified_with_real_key": cfg.verified,
    }
    if kind == "embedding":
        out["dimensions"] = cfg.dimensions
    if cfg.api_key is None:
        out["missing_env"] = cfg.key_env
        out["detail"] = str(ProviderNotConfiguredError(kind, cfg.provider, cfg.key_env))
    return out


def provider_status(settings: Settings) -> dict[str, dict[str, Any]]:
    """Configuration state of both providers for ``/health``. Never includes a key
    and makes no network call."""
    return {
        "llm": _status("llm", resolve_llm, settings),
        "embedding": _status("embedding", resolve_embedding, settings),
    }
