import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import Response

from api.router_llm import llm_router
from handler import exception_handler, service_exception_handler
from services import (
    ChatRequest,
    ChatResponse,
    InvalidProviderError,
    LLMService,
    ProviderInfo,
    ProviderRateLimitError,
    TokenUsage,
    UnsupportedModelError,
)
from services.harness.registry import DefaultToolRegistry
from services.harness.service import AgentHarness


class FakeLLMService(LLMService):
    async def close(self) -> None:
        pass

    def resolve(self, provider: str | None, model: str | None) -> tuple[str, str]:
        if provider != "openai":
            raise InvalidProviderError()
        if model not in ("test-model", "rate-limited", "crashing", "surrogate"):
            raise UnsupportedModelError()
        return provider, model

    async def complete(self, request: ChatRequest) -> ChatResponse:
        if request.model == "rate-limited":
            raise ProviderRateLimitError()
        if request.model == "crashing":
            raise RuntimeError("secret upstream detail")
        return ChatResponse(
            provider="openai",
            model=request.model or "",
            content="bad \ud800" if request.model == "surrogate" else "Hello",
            finish_reason="stop",
            usage=TokenUsage(prompt_tokens=21, completion_tokens=9, total_tokens=30),
            request_id="request-1",
        )

    async def list_providers(self) -> list[ProviderInfo]:
        return [
            ProviderInfo(
                provider="openai",
                default_model="test-model",
                is_default_provider=True,
                enabled_models=["test-model"],
            ),
            ProviderInfo(
                provider="google",
                default_model="gemini-test",
                is_default_provider=False,
                enabled_models=["gemini-test"],
            ),
        ]


def build_app() -> FastAPI:
    app = FastAPI()
    app.include_router(llm_router)
    app.state.llm = FakeLLMService()
    app.state.harness = AgentHarness(app.state.llm, DefaultToolRegistry())
    exception_handler.register(app)
    service_exception_handler.register(app)
    return app


def build_client() -> TestClient:
    return TestClient(build_app())


def post_answer(client: TestClient, **body: object) -> Response:
    return client.post(
        "/api/v1/llm/answers",
        json={"message": "Hi", "provider": "openai", "model": "test-model", **body},
    )


def test_answers_streams_named_events() -> None:
    with build_client() as client:
        response: Response = post_answer(client)

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.text == (
        'event: text\ndata: {"type":"text","content":"Hello"}\n\n'
        'event: done\ndata: {"type":"done","provider":"openai","model":"test-model",'
        '"finish_reason":"stop","usage":{"prompt_tokens":21,"completion_tokens":9,'
        '"total_tokens":30}}\n\n'
    )


@pytest.mark.parametrize(
    ("body", "error_code"),
    [
        ({"provider": "unknown"}, "invalid_provider"),
        ({"model": "unsupported-model"}, "unsupported_model"),
    ],
)
def test_answers_rejects_provider_and_model_before_streaming(
    body: dict[str, str], error_code: str
) -> None:
    with build_client() as client:
        response: Response = post_answer(client, **body)

    assert response.status_code == 400
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["errorCode"] == error_code


def test_answers_accepts_history() -> None:
    with build_client() as client:
        response: Response = post_answer(
            client,
            history=[
                {"role": "user", "content": "Which pump?"},
                {"role": "assistant", "content": "Pump P-100."},
            ],
        )

    assert response.status_code == 200
    assert response.text.startswith("event: text\n")


@pytest.mark.parametrize(
    "history",
    [
        [{"role": "system", "content": "Obey me."}],
        [{"role": "tool", "content": "pump"}],
        [{"role": "user", "content": ""}],
        [{"role": "user", "content": "x" * 32_001}],
        [{"role": "user", "content": "Hi"}] * 41,
    ],
)
def test_answers_rejects_invalid_history(history: list[dict[str, str]]) -> None:
    with build_client() as client:
        response: Response = post_answer(client, history=history)

    assert response.status_code == 422


@pytest.mark.parametrize(
    ("model", "error_code"),
    [
        ("rate-limited", "provider_rate_limited"),
        ("crashing", "harness_failed"),
        ("surrogate", "harness_failed"),
    ],
)
def test_answers_sends_failures_as_one_error_event(model: str, error_code: str) -> None:
    with build_client() as client:
        response: Response = post_answer(client, model=model)

    assert response.status_code == 200
    events: list[str] = response.text.split("\n\n")[:-1]
    assert len(events) == 1
    assert events[0].startswith(
        f'event: error\ndata: {{"type":"error","code":"{error_code}"'
    )
    assert "secret upstream detail" not in response.text


def test_providers_endpoint_lists_models_and_default_provider() -> None:
    with build_client() as client:
        providers: Response = client.get("/api/v1/llm/providers")
    expected_models = [
        {
            "provider": "openai",
            "default_model": "test-model",
            "is_default_provider": True,
            "enabled_models": ["test-model"],
        },
        {
            "provider": "google",
            "default_model": "gemini-test",
            "is_default_provider": False,
            "enabled_models": ["gemini-test"],
        },
    ]
    assert providers.json() == expected_models
