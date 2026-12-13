import asyncio
import json
from typing import Any

import httpx2
import pytest
from pydantic import SecretStr

from config.settings import LLMProviderSettings
from services.llm.errors import (
    ContextLengthError,
    InvalidLLMRequestError,
    ProviderAuthenticationError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    UnsupportedModelError,
)
from services.llm.models import ChatMessage, ChatRequest, ChatResponse
from services.llm.providers import (
    AnthropicProvider,
    AzureOpenAIProvider,
    GoogleProvider,
    HetznerProvider,
    HTTPProvider,
    MistralProvider,
    OllamaProvider,
    OpenAIProvider,
)

type ProviderCase = tuple[str, type[HTTPProvider], dict[str, object], str]

PROVIDER_CASES: list[ProviderCase] = [
    (
        "hetzner",
        HetznerProvider,
        {
            "id": "request-hetzner",
            "choices": [{"message": {"content": "hello"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5},
        },
        "/chat/completions",
    ),
    (
        "openai",
        OpenAIProvider,
        {
            "id": "request-1",
            "choices": [
                {
                    "message": {"content": "hello"},
                    "finish_reason": "stop",
                }
            ],
            "usage": {
                "prompt_tokens": 3,
                "completion_tokens": 2,
                "total_tokens": 5,
            },
        },
        "/chat/completions",
    ),
    (
        "mistral",
        MistralProvider,
        {
            "choices": [{"message": {"content": "hello"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5},
        },
        "/chat/completions",
    ),
    (
        "azure_openai",
        AzureOpenAIProvider,
        {
            "choices": [{"message": {"content": "hello"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5},
        },
        "/openai/deployments/requested-model/chat/completions",
    ),
    (
        "anthropic",
        AnthropicProvider,
        {
            "id": "message-1",
            "content": [{"type": "text", "text": "hello"}],
            "stop_reason": "end_turn",
            "usage": {"input_tokens": 3, "output_tokens": 2},
        },
        "/messages",
    ),
    (
        "google",
        GoogleProvider,
        {
            "candidates": [
                {
                    "content": {"parts": [{"text": "hello"}]},
                    "finishReason": "STOP",
                }
            ],
            "usageMetadata": {
                "promptTokenCount": 3,
                "candidatesTokenCount": 2,
                "totalTokenCount": 5,
            },
        },
        "/models/requested-model:generateContent",
    ),
    (
        "ollama",
        OllamaProvider,
        {
            "message": {"content": "hello"},
            "done_reason": "stop",
            "prompt_eval_count": 3,
            "eval_count": 2,
        },
        "/api/chat",
    ),
]


def build_config() -> LLMProviderSettings:
    return LLMProviderSettings(
        enabled=True,
        api_key=SecretStr("test-key"),
        base_url="https://provider.test",
        default_model="configured-model",
    )


def build_request(**kwargs: object) -> ChatRequest:
    values: dict[str, object] = {
        "messages": [
            ChatMessage(role="system", content="be concise"),
            ChatMessage(role="user", content="say hello"),
        ]
    }
    values.update(kwargs)
    return ChatRequest.model_validate(values)


@pytest.mark.anyio
@pytest.mark.parametrize(("name", "provider_type", "body", "path"), PROVIDER_CASES)
async def test_providers_normalize_completions(
    name: str,
    provider_type: type[HTTPProvider],
    body: dict[str, object],
    path: str,
) -> None:
    sent: list[httpx2.Request] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        sent.append(request)
        return httpx2.Response(200, json=body)

    client = httpx2.AsyncClient(transport=httpx2.MockTransport(handle))
    provider: HTTPProvider = provider_type(build_config(), client)
    try:
        result: ChatResponse = await provider.complete(
            build_request(), "requested-model"
        )
    finally:
        await client.aclose()

    assert result.provider == name
    assert result.model == "requested-model"
    assert result.content == "hello"
    assert result.finish_reason == "stop"
    assert result.usage is not None
    assert result.usage.prompt_tokens == 3
    assert result.usage.completion_tokens == 2
    assert sent[0].url.path.endswith(path)
    if name == "azure_openai":
        assert sent[0].headers["api-key"] == "test-key"
        assert "model" not in json.loads(sent[0].content)
    elif name == "anthropic":
        assert sent[0].headers["x-api-key"] == "test-key"
        payload: dict[str, Any] = json.loads(sent[0].content)
        assert payload["system"] == "be concise"
        assert payload["messages"][0]["role"] == "user"
    elif name == "google":
        assert sent[0].url.params["key"] == "test-key"
        assert json.loads(sent[0].content)["systemInstruction"]
    else:
        assert sent[0].headers["authorization"] == "Bearer test-key"


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("provider_type", "body", "expected"),
    [
        (HetznerProvider, {"data": [{"id": "model-a"}]}, ["model-a"]),
        (OpenAIProvider, {"data": [{"id": "model-a"}]}, ["model-a"]),
        (MistralProvider, {"data": [{"id": "model-a"}]}, ["model-a"]),
        (AnthropicProvider, {"data": [{"id": "model-a"}]}, ["model-a"]),
        (
            GoogleProvider,
            {
                "models": [
                    {
                        "name": "models/model-a",
                        "supportedGenerationMethods": ["generateContent"],
                    },
                    {
                        "name": "models/embedding-a",
                        "supportedGenerationMethods": ["embedContent"],
                    },
                ]
            },
            ["model-a"],
        ),
        (OllamaProvider, {"models": [{"name": "model-a:latest"}]}, ["model-a:latest"]),
    ],
)
async def test_provider_model_lists_are_normalized(
    provider_type: type[HTTPProvider],
    body: dict[str, object],
    expected: list[str],
) -> None:
    client = httpx2.AsyncClient(
        transport=httpx2.MockTransport(lambda request: httpx2.Response(200, json=body))
    )
    provider: HTTPProvider = provider_type(build_config(), client)
    try:
        assert await provider.list_models() == expected
    finally:
        await client.aclose()


@pytest.mark.anyio
async def test_hetzner_uses_documented_base_url_for_chat_and_models() -> None:
    sent: list[httpx2.Request] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        sent.append(request)
        if request.url.path.endswith("/models"):
            return httpx2.Response(200, json={"data": [{"id": "model-a"}]})
        return httpx2.Response(
            200,
            json={"choices": [{"message": {"content": "hello"}}]},
        )

    client = httpx2.AsyncClient(transport=httpx2.MockTransport(handle))
    provider = HetznerProvider(
        LLMProviderSettings(enabled=True, api_key=SecretStr("test-key")),
        client,
    )
    try:
        result: ChatResponse = await provider.complete(build_request(), "model-a")
        models: list[str] = await provider.list_models()
    finally:
        await client.aclose()

    assert result.provider == "hetzner"
    assert result.content == "hello"
    assert models == ["model-a"]
    assert json.loads(sent[0].content)["max_tokens"] == 4096
    assert [request.url for request in sent] == [
        httpx2.URL("https://inference.hetzner.com/api/v1/chat/completions"),
        httpx2.URL("https://inference.hetzner.com/api/v1/models"),
    ]
    assert all("authorization" in request.headers for request in sent)


def test_hetzner_preserves_an_explicit_output_token_limit() -> None:
    provider = HetznerProvider(build_config(), httpx2.AsyncClient())
    try:
        payload: dict[str, object] = provider._request_payload(
            build_request(max_tokens=512), "model"
        )
    finally:
        asyncio.run(provider.client.aclose())

    assert payload["max_tokens"] == 512


def test_anthropic_merges_adjacent_messages_of_the_same_role() -> None:
    provider = AnthropicProvider(build_config(), httpx2.AsyncClient())
    try:
        payload: dict[str, object] = provider._request_payload(
            build_request(
                messages=[
                    ChatMessage(role="user", content="first"),
                    ChatMessage(role="user", content="second"),
                ]
            ),
            "model",
        )
    finally:
        asyncio.run(provider.client.aclose())
    assert payload["messages"] == [{"role": "user", "content": "first\n\nsecond"}]


@pytest.mark.anyio
async def test_azure_model_list_uses_configured_deployment() -> None:
    provider = AzureOpenAIProvider(
        LLMProviderSettings(
            enabled=True,
            api_key=SecretStr("test-key"),
            base_url="https://azure.test",
            default_model="deployment",
        ),
        httpx2.AsyncClient(),
    )
    try:
        assert await provider.list_models() == ["deployment"]
    finally:
        await provider.client.aclose()


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("status_code", "message", "error"),
    [
        (401, "unauthorized", ProviderAuthenticationError),
        (429, "rate limited", ProviderRateLimitError),
        (404, "model not found", UnsupportedModelError),
        (400, "model does not exist", UnsupportedModelError),
        (413, "too large", ContextLengthError),
        (400, "context length exceeded", ContextLengthError),
        (400, "invalid request", InvalidLLMRequestError),
    ],
)
async def test_provider_errors_are_normalized(
    status_code: int,
    message: str,
    error: type[Exception],
) -> None:
    client = httpx2.AsyncClient(
        transport=httpx2.MockTransport(
            lambda request: httpx2.Response(status_code, text=message)
        )
    )
    provider = OpenAIProvider(build_config(), client)
    try:
        with pytest.raises(error):
            await provider.complete(build_request(), "model")
    finally:
        await client.aclose()


@pytest.mark.anyio
async def test_provider_timeout_is_normalized() -> None:
    def timeout(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectTimeout("timeout", request=request)

    client = httpx2.AsyncClient(transport=httpx2.MockTransport(timeout))
    provider = OpenAIProvider(build_config(), client)
    try:
        with pytest.raises(ProviderTimeoutError):
            await provider.complete(build_request(), "model")
    finally:
        await client.aclose()


@pytest.mark.anyio
async def test_generation_errors_are_not_retried() -> None:
    attempts: int = 0

    def unavailable(request: httpx2.Request) -> httpx2.Response:
        nonlocal attempts
        attempts += 1
        return httpx2.Response(503)

    client = httpx2.AsyncClient(transport=httpx2.MockTransport(unavailable))
    provider = OpenAIProvider(build_config(), client)
    try:
        with pytest.raises(ProviderUnavailableError):
            await provider.complete(build_request(), "model")
        assert attempts == 1
    finally:
        await client.aclose()


@pytest.mark.anyio
async def test_connection_failure_is_provider_unavailable() -> None:
    def unavailable(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("unreachable", request=request)

    client = httpx2.AsyncClient(transport=httpx2.MockTransport(unavailable))
    provider = OpenAIProvider(build_config(), client)
    try:
        with pytest.raises(ProviderUnavailableError):
            await provider.complete(build_request(), "model")
    finally:
        await client.aclose()
