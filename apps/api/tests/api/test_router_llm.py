from collections.abc import AsyncIterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import Response

from api.router_llm import llm_router
from handler import exception_handler, service_exception_handler
from services.llm.errors import ProviderRateLimitError, UnsupportedModelError
from services.llm.models import (
    ChatRequest,
    ChatResponse,
    ChatStreamChunk,
    ProviderInfo,
)


class FakeLLMService:
    async def complete(self, request: ChatRequest) -> ChatResponse:
        if request.model == "rate-limited":
            raise ProviderRateLimitError()
        if request.model == "unsupported-model":
            raise UnsupportedModelError()
        return ChatResponse(
            provider=request.provider or "openai",
            model=request.model or "test-model",
            content="Hello",
            finish_reason="stop",
            request_id="request-1",
        )

    async def _stream(self) -> AsyncIterator[ChatStreamChunk]:
        yield ChatStreamChunk(provider="openai", model="test-model", content="Hello")

    def stream(self, request: ChatRequest) -> AsyncIterator[ChatStreamChunk]:
        if request.model == "unsupported-model":
            raise UnsupportedModelError()
        return self._stream()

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
    exception_handler.register(app)
    service_exception_handler.register(app)
    return app


def build_client() -> TestClient:
    return TestClient(build_app())


def test_chat_endpoint_returns_normalized_response() -> None:
    with build_client() as client:
        response: Response = client.post(
            "/api/v1/llm/chat",
            json={
                "provider": "openai",
                "messages": [{"role": "user", "content": "Hi"}],
            },
        )
    assert response.status_code == 200
    assert response.json() == {
        "provider": "openai",
        "model": "test-model",
        "content": "Hello",
        "finish_reason": "stop",
        "usage": None,
        "request_id": "request-1",
    }


@pytest.mark.parametrize("endpoint", ["/api/v1/llm/chat", "/api/v1/llm/chat/stream"])
def test_unsupported_model_uses_problem_response_for_both_chat_endpoints(
    endpoint: str,
) -> None:
    with build_client() as client:
        response: Response = client.post(
            endpoint,
            json={
                "provider": "openai",
                "model": "unsupported-model",
                "messages": [{"role": "user", "content": "Hi"}],
            },
        )
    assert response.status_code == 400
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["errorCode"] == "unsupported_model"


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


def test_stream_endpoint_uses_sse_and_normalized_chunks() -> None:
    with build_client() as client:
        response: Response = client.post(
            "/api/v1/llm/chat/stream",
            json={
                "provider": "openai",
                "messages": [{"role": "user", "content": "Hi"}],
            },
        )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert (
        'data: {"provider":"openai","model":"test-model","content":"Hello"'
        in response.text
    )
    assert "data: [DONE]" in response.text


def test_stream_openapi_declares_server_sent_events() -> None:
    response: dict[str, Any] = build_app().openapi()["paths"][
        "/api/v1/llm/chat/stream"
    ]["post"]["responses"]["200"]

    assert "text/event-stream" in response["content"]


def test_invalid_chat_body_uses_problem_response() -> None:
    with build_client() as client:
        response: Response = client.post(
            "/api/v1/llm/chat",
            json={
                "provider": "openai",
                "temperature": 5,
                "messages": [{"role": "user", "content": "Hi"}],
            },
        )
    assert response.status_code == 422
    assert response.headers["content-type"].startswith("application/problem+json")


def test_provider_errors_use_problem_responses() -> None:
    with build_client() as client:
        response: Response = client.post(
            "/api/v1/llm/chat",
            json={
                "provider": "openai",
                "model": "rate-limited",
                "messages": [{"role": "user", "content": "Hi"}],
            },
        )
    assert response.status_code == 429
    assert response.json()["errorCode"] == "provider_rate_limited"
