"""The provider adapter layer, exercised with fake HTTP responses (no network, no keys)."""

from __future__ import annotations

import json

import httpx
import pytest
from app.core import providers as P
from haystack import Document
from langchain_core.tools import tool

from tests.conftest import make_settings

KEYS = {
    "deepseek": "deepseek_api_key",
    "dashscope": "dashscope_api_key",
    "openai": "openai_api_key",
    "gemini": "gemini_api_key",
}


class Recorder:
    """httpx transport that records requests and answers like an OpenAI-compatible API."""

    def __init__(self, fail_from_call: int | None = None, tool_call: bool = False) -> None:
        self.requests: list[httpx.Request] = []
        self.bodies: list[dict] = []
        self.fail_from_call = fail_from_call
        self.tool_call = tool_call

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        body = json.loads(request.content)
        self.bodies.append(body)
        if self.fail_from_call is not None and len(self.requests) >= self.fail_from_call:
            return httpx.Response(400, json={"error": {"message": "batch too large"}})
        if request.url.path.endswith("/embeddings"):
            inputs = body["input"] if isinstance(body["input"], list) else [body["input"]]
            data = [
                {"object": "embedding", "index": i, "embedding": [0.0] * body["dimensions"]}
                for i in range(len(inputs))
            ]
            usage = {"prompt_tokens": 1, "total_tokens": 1}
            return httpx.Response(
                200, json={"object": "list", "data": data, "model": body["model"], "usage": usage}
            )
        if request.url.path.endswith("/responses"):
            # OpenAI Responses API (langchain-openai picks it for gpt-6 models with tools).
            call = {
                "type": "function_call",
                "id": "fc_1",
                "call_id": "call_1",
                "name": "predict_vaccination",
                "arguments": json.dumps({"profile_id": "P-001"}),
                "status": "completed",
            }
            usage = {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2}
            return httpx.Response(
                200,
                json={
                    "id": "resp_1",
                    "object": "response",
                    "created_at": 0,
                    "status": "completed",
                    "model": body["model"],
                    "output": [call],
                    "parallel_tool_calls": True,
                    "tool_choice": "auto",
                    "tools": [],
                    "usage": usage,
                },
            )
        message: dict = {"role": "assistant", "content": "pong"}
        finish = "stop"
        if self.tool_call:
            message = {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {
                            "name": "predict_vaccination",
                            "arguments": json.dumps({"profile_id": "P-001"}),
                        },
                    }
                ],
            }
            finish = "tool_calls"
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-1",
                "object": "chat.completion",
                "created": 0,
                "model": body["model"],
                "choices": [{"index": 0, "message": message, "finish_reason": finish}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            },
        )

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)


# --- chat models ---------------------------------------------------------------------


@pytest.mark.parametrize("provider", sorted(P.LLM_PRESETS))
def test_chat_model_calls_the_selected_provider(provider: str) -> None:
    preset = P.LLM_PRESETS[provider]
    settings = make_settings(llm_provider=provider, **{KEYS[provider]: "test-key"})
    recorder = Recorder()
    llm = P.create_chat_model(settings, http_client=httpx.Client(transport=recorder.transport))

    assert llm.invoke("ping").content == "pong"

    request, body = recorder.requests[0], recorder.bodies[0]
    assert str(request.url) == preset.base_url.rstrip("/") + "/chat/completions"
    assert request.headers["authorization"] == "Bearer test-key"
    assert body["model"] == preset.model
    assert body["temperature"] == 0
    if provider == "deepseek":
        assert body["thinking"] == {"type": "disabled"}
    else:
        assert "thinking" not in body


@pytest.mark.parametrize("provider", sorted(P.LLM_PRESETS))
def test_chat_model_tool_calling(provider: str) -> None:
    @tool
    def predict_vaccination(profile_id: str) -> str:
        """Predict vaccination for a stored resident profile."""
        return profile_id

    settings = make_settings(llm_provider=provider, **{KEYS[provider]: "test-key"})
    recorder = Recorder(tool_call=True)
    llm = P.create_chat_model(settings, http_client=httpx.Client(transport=recorder.transport))

    reply = llm.bind_tools([predict_vaccination]).invoke("assess P-001")

    assert reply.tool_calls[0]["name"] == "predict_vaccination"
    assert reply.tool_calls[0]["args"] == {"profile_id": "P-001"}
    sent = recorder.bodies[0]["tools"][0]
    path = recorder.requests[0].url.path
    if provider == "openai":
        # For OpenAI's current models the client library switches to the Responses
        # API as soon as tools are bound; the adapter must work on that route too.
        assert path.endswith("/responses") and sent["name"] == "predict_vaccination"
    else:
        assert path.endswith("/chat/completions")
        assert sent["function"]["name"] == "predict_vaccination"


def test_llm_overrides_replace_the_preset() -> None:
    settings = make_settings(
        llm_provider="openai",
        openai_api_key="k",
        llm_model="my-model",
        llm_base_url="https://proxy.example/v1",
    )
    recorder = Recorder()
    P.create_chat_model(settings, http_client=httpx.Client(transport=recorder.transport)).invoke(
        "ping"
    )
    assert str(recorder.requests[0].url) == "https://proxy.example/v1/chat/completions"
    assert recorder.bodies[0]["model"] == "my-model"


# --- embeddings ----------------------------------------------------------------------


@pytest.mark.parametrize("provider", sorted(P.EMBEDDING_PRESETS))
def test_text_embedder_calls_the_selected_provider(provider: str) -> None:
    preset = P.EMBEDDING_PRESETS[provider]
    settings = make_settings(embedding_provider=provider, **{KEYS[provider]: "test-key"})
    recorder = Recorder()
    embedder = P.create_text_embedder(
        settings, http_client_kwargs={"transport": recorder.transport}
    )

    vector = embedder.run(text="is the flu shot safe?")["embedding"]

    assert len(vector) == P.EMBEDDING_DIMENSIONS == 1024
    request, body = recorder.requests[0], recorder.bodies[0]
    assert str(request.url) == preset.base_url.rstrip("/") + "/embeddings"
    assert request.headers["authorization"] == "Bearer test-key"
    assert body["model"] == preset.model and body["dimensions"] == 1024


@pytest.mark.parametrize("provider", sorted(P.EMBEDDING_PRESETS))
def test_document_embedder_respects_the_batch_limit(provider: str) -> None:
    preset = P.EMBEDDING_PRESETS[provider]
    settings = make_settings(embedding_provider=provider, **{KEYS[provider]: "test-key"})
    recorder = Recorder()
    embedder = P.create_document_embedder(
        settings, http_client_kwargs={"transport": recorder.transport}
    )
    documents = [Document(content=f"chunk {i}") for i in range(2 * preset.batch_size + 5)]

    out = embedder.run(documents=documents)["documents"]

    assert len(out) == len(documents)
    assert all(len(d.embedding) == 1024 for d in out)
    sizes = [len(b["input"]) for b in recorder.bodies]
    assert sizes == [preset.batch_size, preset.batch_size, 5]
    assert all(b["model"] == preset.model and b["dimensions"] == 1024 for b in recorder.bodies)


def test_dashscope_batch_limit_is_ten() -> None:
    assert P.EMBEDDING_PRESETS["dashscope"].batch_size == 10


def test_document_embedder_fails_loudly_on_a_bad_batch() -> None:
    """A failed batch must raise, not leave some chunks silently without a vector."""
    settings = make_settings(dashscope_api_key="test-key")
    recorder = Recorder(fail_from_call=2)
    embedder = P.create_document_embedder(
        settings, max_retries=0, http_client_kwargs={"transport": recorder.transport}
    )
    with pytest.raises(Exception, match="batch too large"):
        embedder.run(documents=[Document(content=f"chunk {i}") for i in range(15)])


def test_embedding_signature_identifies_the_vectors() -> None:
    assert P.embedding_signature(make_settings()) == {
        "provider": "dashscope",
        "model": "text-embedding-v4",
        "dimensions": 1024,
    }
    other = make_settings(embedding_provider="openai", embedding_model="text-embedding-3-large")
    assert P.embedding_signature(other) == {
        "provider": "openai",
        "model": "text-embedding-3-large",
        "dimensions": 1024,
    }


# --- Gemini's OpenAI-compatible endpoint -----------------------------------------------

SIGNATURE = "c2lnbmF0dXJlLW9mLXRoZS1maXJzdC1jYWxs"


class GeminiLike:
    """Fake of the two places where Gemini's compatible endpoint differs from OpenAI's.

    * ``/embeddings`` answers without a ``usage`` field.
    * Chat: a tool call comes with ``extra_content.google.thought_signature``; a
      request whose assistant tool calls lack that signature gets 400
      INVALID_ARGUMENT, as Gemini 3 models do. Otherwise the second turn answers.
    """

    def __init__(self) -> None:
        self.bodies: list[dict] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.bodies.append(body)
        if request.url.path.endswith("/embeddings"):
            inputs = body["input"] if isinstance(body["input"], list) else [body["input"]]
            data = [
                {"object": "embedding", "index": i, "embedding": [0.5] * body["dimensions"]}
                for i in range(len(inputs))
            ]
            return httpx.Response(
                200, json={"object": "list", "data": data, "model": body["model"]}
            )
        sent_calls = [
            call
            for m in body["messages"]
            if m["role"] == "assistant"
            for call in m.get("tool_calls") or []
        ]
        for call in sent_calls:
            if (call.get("extra_content") or {}).get("google", {}).get("thought_signature") != (
                SIGNATURE
            ):
                return httpx.Response(
                    400,
                    json={
                        "error": {
                            "code": 400,
                            "message": "Function call is missing a thought_signature in "
                            "functionCall parts.",
                            "status": "INVALID_ARGUMENT",
                        }
                    },
                )
        if sent_calls:
            message: dict = {"role": "assistant", "content": "done"}
            finish = "stop"
        else:
            message = {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "function-call-1",
                        "type": "function",
                        "function": {
                            "name": "predict_vaccination",
                            "arguments": json.dumps({"profile_id": "P-001"}),
                        },
                        "extra_content": {"google": {"thought_signature": SIGNATURE}},
                    }
                ],
            }
            finish = "tool_calls"
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-g",
                "object": "chat.completion",
                "created": 0,
                "model": body["model"],
                "choices": [{"index": 0, "message": message, "finish_reason": finish}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            },
        )


@tool
def predict_vaccination(profile_id: str) -> str:
    """Predict vaccination for a stored resident profile."""
    return profile_id


def _second_turn(first) -> list:  # noqa: ANN001
    from langchain_core.messages import HumanMessage, ToolMessage

    return [
        HumanMessage("assess P-001"),
        first,
        ToolMessage(content='{"ok": true}', tool_call_id=first.tool_calls[0]["id"]),
    ]


def _gemini_settings():  # noqa: ANN202
    return make_settings(
        llm_provider="gemini", embedding_provider="gemini", gemini_api_key="test-key"
    )


def test_plain_chatopenai_reproduces_the_missing_signature_400() -> None:
    """Baseline: plain ChatOpenAI drops the signature, so the second turn fails."""
    from langchain_openai import ChatOpenAI

    fake = GeminiLike()
    preset = P.LLM_PRESETS["gemini"]
    llm = ChatOpenAI(
        model=preset.model,
        api_key="test-key",
        base_url=preset.base_url,
        max_retries=0,
        http_client=httpx.Client(transport=httpx.MockTransport(fake)),
    ).bind_tools([predict_vaccination])
    first = llm.invoke("assess P-001")
    with pytest.raises(Exception, match="thought_signature"):
        llm.invoke(_second_turn(first))


def test_gemini_tool_loop_sends_the_thought_signature_back() -> None:
    fake = GeminiLike()
    llm = P.create_chat_model(
        _gemini_settings(), max_retries=0, http_client=httpx.Client(transport=fake_transport(fake))
    ).bind_tools([predict_vaccination])

    first = llm.invoke("assess P-001")
    assert first.tool_calls[0]["args"] == {"profile_id": "P-001"}
    assert first.additional_kwargs[P.TOOL_CALL_EXTRAS_KEY] == {
        "function-call-1": {"google": {"thought_signature": SIGNATURE}}
    }
    second = llm.invoke(_second_turn(first))

    assert second.content == "done"
    returned = fake.bodies[1]["messages"][1]["tool_calls"][0]
    assert returned["id"] == "function-call-1"
    assert returned["extra_content"] == {"google": {"thought_signature": SIGNATURE}}


async def test_gemini_tool_loop_async() -> None:
    """The agent calls the model with ``ainvoke``."""
    fake = GeminiLike()
    llm = P.create_chat_model(
        _gemini_settings(),
        max_retries=0,
        http_async_client=httpx.AsyncClient(transport=fake_transport(fake)),
    ).bind_tools([predict_vaccination])

    first = await llm.ainvoke("assess P-001")
    second = await llm.ainvoke(_second_turn(first))

    assert second.content == "done"
    assert fake.bodies[1]["messages"][1]["tool_calls"][0]["extra_content"]["google"]


def test_tool_loop_request_is_unchanged_without_extras() -> None:
    """DeepSeek and OpenAI send no extra fields: the request is what ChatOpenAI sends."""
    from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
    from langchain_openai import ChatOpenAI

    call = {"name": "predict_vaccination", "args": {"profile_id": "P-001"}, "id": "call_1"}
    messages = [
        HumanMessage("assess P-001"),
        AIMessage(content="", tool_calls=[call]),
        ToolMessage(content="{}", tool_call_id="call_1"),
    ]
    settings = make_settings(deepseek_api_key="test-key")
    ours = P.create_chat_model(settings)
    plain = ChatOpenAI(
        model=ours.model_name, api_key="test-key", base_url=ours.openai_api_base, temperature=0
    )
    assert (
        ours._get_request_payload(messages)["messages"]
        == plain._get_request_payload(messages)["messages"]
    )
    assert "extra_content" not in json.dumps(ours._get_request_payload(messages))


def test_gemini_structured_output_keeps_working() -> None:
    """Planning uses ``with_structured_output(method="function_calling")`` (one turn)."""
    from pydantic import BaseModel

    class Pick(BaseModel):
        profile_id: str

    fake = GeminiLike()

    def answer(request: httpx.Request) -> httpx.Response:
        response = fake(request)
        data = json.loads(response.content)
        data["choices"][0]["message"]["tool_calls"][0]["function"]["name"] = "Pick"
        return httpx.Response(200, json=data)

    llm = P.create_chat_model(
        _gemini_settings(),
        max_retries=0,
        http_client=httpx.Client(transport=fake_transport(answer)),
    )
    out = llm.with_structured_output(Pick, method="function_calling", include_raw=True).invoke(
        "pick P-001"
    )
    assert out["parsed"] == Pick(profile_id="P-001")


def fake_transport(handler) -> httpx.MockTransport:  # noqa: ANN001
    return httpx.MockTransport(handler)


def test_plain_haystack_embedder_reproduces_the_missing_usage_error() -> None:
    from haystack.components.embedders import OpenAITextEmbedder
    from haystack.utils import Secret

    preset = P.EMBEDDING_PRESETS["gemini"]
    embedder = OpenAITextEmbedder(
        api_key=Secret.from_token("test-key"),
        api_base_url=preset.base_url,
        model=preset.model,
        dimensions=1024,
        http_client_kwargs={"transport": fake_transport(GeminiLike())},
    )
    with pytest.raises(TypeError):
        embedder.run(text="is the flu shot safe?")


def test_gemini_embeddings_without_usage() -> None:
    fake = GeminiLike()
    settings = _gemini_settings()
    text = P.create_text_embedder(settings, http_client_kwargs={"transport": fake_transport(fake)})
    out = text.run(text="is the flu shot safe?")
    assert len(out["embedding"]) == 1024
    assert out["meta"]["usage"] == {"prompt_tokens": 0, "total_tokens": 0}
    text.warm_up()  # warming up again must not wrap the client twice
    assert len(text.run(text="again")["embedding"]) == 1024

    documents = P.create_document_embedder(
        settings, http_client_kwargs={"transport": fake_transport(fake)}
    )
    chunks = [Document(content=f"chunk {i}") for i in range(250)]
    embedded = documents.run(documents=chunks)
    assert len(embedded["documents"]) == 250
    assert all(len(d.embedding) == 1024 for d in embedded["documents"])
    assert embedded["meta"]["usage"] == {"prompt_tokens": 0, "total_tokens": 0}
    sizes = [len(b["input"]) for b in fake.bodies[2:]]
    assert sizes == [100, 100, 50]


async def test_gemini_embeddings_without_usage_async() -> None:
    fake = GeminiLike()
    settings = _gemini_settings()
    text = P.create_text_embedder(settings, http_client_kwargs={"transport": fake_transport(fake)})
    assert len((await text.run_async(text="is the flu shot safe?"))["embedding"]) == 1024
    documents = P.create_document_embedder(
        settings, http_client_kwargs={"transport": fake_transport(fake)}
    )
    out = await documents.run_async(documents=[Document(content="a"), Document(content="b")])
    assert len(out["documents"]) == 2


def test_embedders_keep_a_reported_usage() -> None:
    settings = make_settings(dashscope_api_key="test-key")
    recorder = Recorder()
    out = P.create_text_embedder(
        settings, http_client_kwargs={"transport": recorder.transport}
    ).run(text="x")
    assert out["meta"]["usage"] == {"prompt_tokens": 1, "total_tokens": 1}


# --- configuration problems ----------------------------------------------------------


@pytest.mark.parametrize("provider", sorted(P.LLM_PRESETS))
def test_missing_llm_key_names_the_variable(provider: str) -> None:
    settings = make_settings(llm_provider=provider)
    with pytest.raises(P.ProviderNotConfiguredError) as info:
        P.create_chat_model(settings)
    assert info.value.missing_env == P.LLM_PRESETS[provider].key_env
    assert info.value.missing_env in str(info.value)
    with pytest.raises(P.ProviderNotConfiguredError):
        P.create_chat_generator(settings)


@pytest.mark.parametrize("provider", sorted(P.LLM_PRESETS))
def test_haystack_chat_generator_uses_the_same_preset(provider: str) -> None:
    """The RAG pipeline's generator talks to the same endpoint and model as the agent's
    chat model, including DeepSeek's "thinking disabled" switch."""
    from haystack.dataclasses import ChatMessage

    preset = P.LLM_PRESETS[provider]
    settings = make_settings(llm_provider=provider, **{KEYS[provider]: "test-key"})
    recorder = Recorder()
    generator = P.create_chat_generator(
        settings, http_client_kwargs={"transport": recorder.transport}
    )
    reply = generator.run(messages=[ChatMessage.from_user("ping")])["replies"][0]

    assert reply.text == "pong"
    request, body = recorder.requests[0], recorder.bodies[0]
    assert str(request.url) == preset.base_url.rstrip("/") + "/chat/completions"
    assert request.headers["authorization"] == "Bearer test-key"
    assert body["model"] == preset.model and body["temperature"] == 0
    if provider == "deepseek":
        assert body["thinking"] == {"type": "disabled"}
    else:
        assert "thinking" not in body


@pytest.mark.parametrize("provider", sorted(P.EMBEDDING_PRESETS))
def test_missing_embedding_key_names_the_variable(provider: str) -> None:
    settings = make_settings(embedding_provider=provider)
    for factory in (P.create_text_embedder, P.create_document_embedder):
        with pytest.raises(P.ProviderNotConfiguredError) as info:
            factory(settings)
        assert info.value.missing_env == P.EMBEDDING_PRESETS[provider].key_env


def test_blank_key_counts_as_missing() -> None:
    with pytest.raises(P.ProviderNotConfiguredError):
        P.create_chat_model(make_settings(deepseek_api_key="   "))


def test_unknown_provider() -> None:
    with pytest.raises(P.UnknownProviderError, match="LLM_PROVIDER"):
        P.resolve_llm(make_settings(llm_provider="unsupported"))
    with pytest.raises(P.UnknownProviderError, match="EMBEDDING_PROVIDER"):
        P.resolve_embedding(make_settings(embedding_provider="local"))


def test_provider_name_is_case_insensitive() -> None:
    assert P.resolve_llm(make_settings(llm_provider=" OpenAI ")).provider == "openai"


def test_one_key_runs_everything() -> None:
    """With both providers set to the same vendor, a single key is enough."""
    for vendor in ("openai", "gemini"):
        settings = make_settings(
            llm_provider=vendor, embedding_provider=vendor, **{KEYS[vendor]: "only-key"}
        )
        status = P.provider_status(settings)
        assert status["llm"]["status"] == status["embedding"]["status"] == "ok"
        # Gemini was verified with a real key; OpenAI was not.
        verified = vendor == "gemini"
        assert status["llm"]["verified_with_real_key"] is verified
        assert status["embedding"]["verified_with_real_key"] is verified


def test_provider_status_never_contains_a_key() -> None:
    settings = make_settings(deepseek_api_key="fake-key-three")
    status = P.provider_status(settings)
    assert status["llm"]["status"] == "ok"
    assert status["embedding"]["status"] == "missing_key"
    assert status["embedding"]["missing_env"] == "DASHSCOPE_API_KEY"
    assert "fake-key-three" not in json.dumps(status)
    assert "fake-key-three" not in repr(P.resolve_llm(settings))


# --- rate limits -----------------------------------------------------------------------


def _rate_limited(body: dict | None = None, headers: dict | None = None):  # noqa: ANN202
    import openai

    request = httpx.Request("POST", "https://example.test/v1/embeddings")
    response = httpx.Response(429, request=request, json=body or {}, headers=headers or {})
    return openai.RateLimitError("Error code: 429", response=response, body=body)


GEMINI_429 = {
    "error": {
        "code": 429,
        "message": "You exceeded your current quota. Quota exceeded for metric: "
        "embed_content_free_tier_requests, limit: 100. Please retry in 19.141790798s.",
        "status": "RESOURCE_EXHAUSTED",
    }
}


def test_rate_limit_wait_uses_what_the_provider_asks_for() -> None:
    assert P.rate_limit_wait(_rate_limited(GEMINI_429)) == pytest.approx(20.14, abs=0.01)
    retry_info = {"error": {"details": [{"retryDelay": "7s"}]}}
    assert P.rate_limit_wait(_rate_limited(retry_info)) == 8.0
    assert P.rate_limit_wait(_rate_limited(headers={"retry-after": "3"})) == 3.0
    assert P.rate_limit_wait(_rate_limited()) == P.RATE_LIMIT_DEFAULT_WAIT_S
    long = {"error": {"message": "Please retry in 3600s."}}
    assert P.rate_limit_wait(_rate_limited(long)) == P.RATE_LIMIT_MAX_WAIT_S


def test_rate_limit_wait_ignores_other_errors() -> None:
    assert P.rate_limit_wait(RuntimeError("Please retry in 5s")) is None
    assert P.rate_limit_wait(TypeError("x")) is None
