import asyncio
import json
from typing import Any

import httpx2
import pytest
from pydantic import SecretStr

from config.settings import LLMProviderSettings
from services.json_types import JsonObject
from services.llm.errors import (
    ContextLengthError,
    InvalidLLMRequestError,
    ProviderAuthenticationError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    UnsupportedModelError,
)
from services.llm.models import (
    AssistantMessage,
    ChatRequest,
    ChatResponse,
    SystemMessage,
    ToolCall,
    ToolDefinition,
    ToolMessage,
    UserMessage,
)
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
            SystemMessage(content="be concise"),
            UserMessage(content="say hello"),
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
                    UserMessage(content="first"),
                    UserMessage(content="second"),
                ]
            ),
            "model",
        )
    finally:
        asyncio.run(provider.client.aclose())
    assert payload["messages"] == [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "first"},
                {"type": "text", "text": "second"},
            ],
        }
    ]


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


LOOKUP_SCHEMA: JsonObject = {
    "type": "object",
    "properties": {"query": {"type": "string"}},
    "required": ["query"],
}
LOOKUP = ToolDefinition(
    name="lookup", description="Finds parts.", input_schema=LOOKUP_SCHEMA
)
FUNCTION_TOOLS: list[dict[str, object]] = [
    {
        "type": "function",
        "function": {
            "name": "lookup",
            "description": "Finds parts.",
            "parameters": LOOKUP_SCHEMA,
        },
    }
]
OPENAI_TOOL_CALLS: dict[str, object] = {
    "id": "request-1",
    "choices": [
        {
            "message": {
                "content": None,
                "tool_calls": [
                    {
                        "id": "call-1",
                        "type": "function",
                        "function": {
                            "name": "lookup",
                            "arguments": '{"query": "pump"}',
                        },
                    }
                ],
            },
            "finish_reason": "tool_calls",
        }
    ],
}


def tool_history_request() -> ChatRequest:
    return ChatRequest.model_validate(
        {
            "messages": [
                SystemMessage(content="be concise"),
                UserMessage(content="find pump and valve"),
                AssistantMessage(
                    content="Looking.",
                    tool_calls=[
                        ToolCall(
                            id="call-1",
                            name="lookup",
                            arguments={"query": "pump"},
                            signature="sig-1",
                        ),
                        ToolCall(
                            id="call-2", name="lookup", arguments={"query": "valve"}
                        ),
                    ],
                ),
                ToolMessage(call_id="call-1", name="lookup", content="pump P-100"),
                ToolMessage(
                    call_id="call-2",
                    name="lookup",
                    content="lookup failed",
                    is_error=True,
                ),
            ],
            "tools": [LOOKUP],
        }
    )


async def complete_with(
    provider_type: type[HTTPProvider], request: ChatRequest, body: dict[str, object]
) -> tuple[ChatResponse, dict[str, Any]]:
    sent: list[httpx2.Request] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        sent.append(request)
        return httpx2.Response(200, json=body)

    client = httpx2.AsyncClient(transport=httpx2.MockTransport(handle))
    try:
        result: ChatResponse = await provider_type(build_config(), client).complete(
            request, "requested-model"
        )
    finally:
        await client.aclose()
    return result, json.loads(sent[0].content)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "provider_type", [OpenAIProvider, AnthropicProvider, GoogleProvider, OllamaProvider]
)
async def test_providers_send_no_tools_when_none_are_given(
    provider_type: type[HTTPProvider],
) -> None:
    body: dict[str, object] = next(
        case[2] for case in PROVIDER_CASES if case[1] is provider_type
    )
    _, payload = await complete_with(provider_type, build_request(), body)

    assert "tools" not in payload


@pytest.mark.anyio
async def test_openai_sends_tools_and_tool_history() -> None:
    _, payload = await complete_with(
        OpenAIProvider, tool_history_request(), OPENAI_TOOL_CALLS
    )

    assert payload["tools"] == FUNCTION_TOOLS
    assert payload["messages"] == [
        {"role": "system", "content": "be concise"},
        {"role": "user", "content": "find pump and valve"},
        {
            "role": "assistant",
            "content": "Looking.",
            "tool_calls": [
                {
                    "id": "call-1",
                    "type": "function",
                    "function": {"name": "lookup", "arguments": '{"query": "pump"}'},
                },
                {
                    "id": "call-2",
                    "type": "function",
                    "function": {"name": "lookup", "arguments": '{"query": "valve"}'},
                },
            ],
        },
        {"role": "tool", "tool_call_id": "call-1", "content": "pump P-100"},
        {"role": "tool", "tool_call_id": "call-2", "content": "lookup failed"},
    ]


@pytest.mark.anyio
async def test_anthropic_sends_tools_and_tool_history() -> None:
    _, payload = await complete_with(
        AnthropicProvider,
        tool_history_request(),
        {"content": [{"type": "text", "text": "done"}], "stop_reason": "end_turn"},
    )

    assert payload["tools"] == [
        {"name": "lookup", "description": "Finds parts.", "input_schema": LOOKUP_SCHEMA}
    ]
    assert payload["system"] == "be concise"
    assert payload["messages"] == [
        {"role": "user", "content": [{"type": "text", "text": "find pump and valve"}]},
        {
            "role": "assistant",
            "content": [
                {"type": "text", "text": "Looking."},
                {
                    "type": "tool_use",
                    "id": "call-1",
                    "name": "lookup",
                    "input": {"query": "pump"},
                },
                {
                    "type": "tool_use",
                    "id": "call-2",
                    "name": "lookup",
                    "input": {"query": "valve"},
                },
            ],
        },
        {
            "role": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": "call-1",
                    "content": "pump P-100",
                    "is_error": False,
                },
                {
                    "type": "tool_result",
                    "tool_use_id": "call-2",
                    "content": "lookup failed",
                    "is_error": True,
                },
            ],
        },
    ]


@pytest.mark.anyio
async def test_google_sends_tools_and_tool_history_with_signatures() -> None:
    _, payload = await complete_with(
        GoogleProvider,
        tool_history_request(),
        {"candidates": [{"content": {"parts": [{"text": "done"}]}}]},
    )

    assert payload["tools"] == [
        {
            "functionDeclarations": [
                {
                    "name": "lookup",
                    "description": "Finds parts.",
                    "parametersJsonSchema": LOOKUP_SCHEMA,
                }
            ]
        }
    ]
    assert payload["contents"] == [
        {"role": "user", "parts": [{"text": "find pump and valve"}]},
        {
            "role": "model",
            "parts": [
                {"text": "Looking."},
                {
                    "functionCall": {
                        "id": "call-1",
                        "name": "lookup",
                        "args": {"query": "pump"},
                    },
                    "thoughtSignature": "sig-1",
                },
                {
                    "functionCall": {
                        "id": "call-2",
                        "name": "lookup",
                        "args": {"query": "valve"},
                    }
                },
            ],
        },
        {
            "role": "user",
            "parts": [
                {
                    "functionResponse": {
                        "id": "call-1",
                        "name": "lookup",
                        "response": {"result": "pump P-100"},
                    }
                },
                {
                    "functionResponse": {
                        "id": "call-2",
                        "name": "lookup",
                        "response": {"error": "lookup failed"},
                    }
                },
            ],
        },
    ]


@pytest.mark.anyio
async def test_ollama_sends_tools_and_tool_history() -> None:
    _, payload = await complete_with(
        OllamaProvider,
        tool_history_request(),
        {"message": {"content": "done"}, "done_reason": "stop"},
    )

    assert payload["tools"] == FUNCTION_TOOLS
    assert payload["messages"][2:] == [
        {
            "role": "assistant",
            "content": "Looking.",
            "tool_calls": [
                {"function": {"name": "lookup", "arguments": {"query": "pump"}}},
                {"function": {"name": "lookup", "arguments": {"query": "valve"}}},
            ],
        },
        {"role": "tool", "tool_name": "lookup", "content": "pump P-100"},
        {"role": "tool", "tool_name": "lookup", "content": "lookup failed"},
    ]


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("provider_type", "body", "call_id", "content", "signature"),
    [
        (OpenAIProvider, OPENAI_TOOL_CALLS, "call-1", "", None),
        (MistralProvider, OPENAI_TOOL_CALLS, "call-1", "", None),
        (HetznerProvider, OPENAI_TOOL_CALLS, "call-1", "", None),
        (AzureOpenAIProvider, OPENAI_TOOL_CALLS, "call-1", "", None),
        (
            AnthropicProvider,
            {
                "id": "message-1",
                "content": [
                    {"type": "text", "text": "Looking."},
                    {
                        "type": "tool_use",
                        "id": "toolu_1",
                        "name": "lookup",
                        "input": {"query": "pump"},
                    },
                ],
                "stop_reason": "tool_use",
            },
            "toolu_1",
            "Looking.",
            None,
        ),
        (
            GoogleProvider,
            {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "functionCall": {
                                        "name": "lookup",
                                        "args": {"query": "pump"},
                                    },
                                    "thoughtSignature": "sig-1",
                                }
                            ]
                        },
                        "finishReason": "STOP",
                    }
                ]
            },
            None,
            "",
            "sig-1",
        ),
        (
            OllamaProvider,
            {
                "message": {
                    "content": "",
                    "tool_calls": [
                        {"function": {"name": "lookup", "arguments": {"query": "pump"}}}
                    ],
                },
                "done_reason": "stop",
            },
            None,
            "",
            None,
        ),
    ],
)
async def test_providers_normalize_tool_calls(
    provider_type: type[HTTPProvider],
    body: dict[str, object],
    call_id: str | None,
    content: str,
    signature: str | None,
) -> None:
    result, _ = await complete_with(provider_type, tool_history_request(), body)

    assert result.content == content
    assert result.finish_reason == "tool_calls"
    assert len(result.tool_calls) == 1
    call: ToolCall = result.tool_calls[0]
    assert call.name == "lookup"
    assert call.arguments == {"query": "pump"}
    assert call.signature == signature
    assert call.id == (call_id or call.id)
    assert call.id


@pytest.mark.anyio
@pytest.mark.parametrize(
    "arguments",
    [
        '{"query": ',
        "[1, 2]",
        '"pump"',
        "",
        "NaN",
        '{"limit": Infinity}',
        '{"limit": ' + "9" * 5000 + "}",
    ],
)
async def test_malformed_tool_arguments_are_an_invalid_response(
    arguments: str,
) -> None:
    body: dict[str, object] = {
        "choices": [
            {
                "message": {
                    "tool_calls": [
                        {
                            "id": "call-1",
                            "function": {"name": "lookup", "arguments": arguments},
                        }
                    ]
                }
            }
        ]
    }

    with pytest.raises(ProviderUnavailableError):
        await complete_with(OpenAIProvider, tool_history_request(), body)


@pytest.mark.anyio
async def test_google_keeps_function_call_ids() -> None:
    result, _ = await complete_with(
        GoogleProvider,
        tool_history_request(),
        {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {"functionCall": {"id": "fc-1", "name": "lookup"}},
                            {"functionCall": {"id": "fc-2", "name": "lookup"}},
                        ]
                    }
                }
            ]
        },
    )

    assert [call.id for call in result.tool_calls] == ["fc-1", "fc-2"]
    assert [call.arguments for call in result.tool_calls] == [{}, {}]


@pytest.mark.anyio
async def test_anthropic_sends_tool_results_before_user_text() -> None:
    request: ChatRequest = ChatRequest.model_validate(
        {
            "messages": [
                UserMessage(content="find pump"),
                AssistantMessage(
                    tool_calls=[
                        ToolCall(id="call-1", name="lookup", arguments={"q": "pump"})
                    ]
                ),
                UserMessage(content="hurry"),
                ToolMessage(call_id="call-1", name="lookup", content="pump P-100"),
            ]
        }
    )

    _, payload = await complete_with(
        AnthropicProvider,
        request,
        {"content": [{"type": "text", "text": "done"}], "stop_reason": "end_turn"},
    )

    assert [block["type"] for block in payload["messages"][2]["content"]] == [
        "tool_result",
        "text",
    ]


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("stop_reason", "expected"),
    [("tool_use", "tool_calls"), ("end_turn", "tool_calls"), ("max_tokens", "length")],
)
async def test_tool_call_finish_reason_keeps_truncation(
    stop_reason: str, expected: str
) -> None:
    result, _ = await complete_with(
        AnthropicProvider,
        tool_history_request(),
        {
            "content": [
                {"type": "tool_use", "id": "toolu_1", "name": "lookup", "input": {}}
            ],
            "stop_reason": stop_reason,
        },
    )

    assert result.finish_reason == expected
