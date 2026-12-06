from pathlib import Path

import httpx2
import pytest
from pydantic import SecretStr, ValidationError

from config.settings import LLMProviderSettings, Settings
from services.llm.errors import (
    InvalidLLMRequestError,
    InvalidProviderError,
    ProviderDisabledError,
    UnsupportedModelError,
)
from services.llm.models import ChatMessage, ChatRequest, ChatResponse, ProviderInfo
from services.llm.service import ConfiguredLLMService


def build_settings(
    *,
    default_provider: str | None = None,
    openai: LLMProviderSettings | None = None,
    hetzner: LLMProviderSettings | None = None,
) -> Settings:
    return Settings(
        ontology_path=Path("unused.jsonld"),
        s3_endpoint_url="http://localhost:9000",
        s3_bucket="test",
        s3_access_key="test",
        s3_secret_key=SecretStr("test"),
        s3_region="us-east-1",
        s3_public_url="/storage",
        llm_default_provider=default_provider,
        llm_openai=openai or LLMProviderSettings(),
        llm_ollama=LLMProviderSettings(),
        llm_hetzner=hetzner or LLMProviderSettings(),
    )


def chat_request(**values: object) -> ChatRequest:
    request: dict[str, object] = {
        "messages": [ChatMessage(role="user", content="Hello")],
    }
    request.update(values)
    return ChatRequest.model_validate(request)


def test_system_messages_must_precede_conversation_history() -> None:
    with pytest.raises(ValidationError):
        chat_request(
            messages=[
                ChatMessage(role="user", content="Hello"),
                ChatMessage(role="system", content="Be brief"),
            ]
        )


@pytest.mark.anyio
async def test_default_provider_and_model_are_resolved() -> None:
    def respond(request: httpx2.Request) -> httpx2.Response:
        assert request.url.path.endswith("/chat/completions")
        assert request.headers["authorization"] == "Bearer test-key"
        assert b'"model":"configured-model"' in request.content
        return httpx2.Response(
            200,
            json={
                "id": "request-123",
                "choices": [{"message": {"content": "Hello"}, "finish_reason": "stop"}],
            },
        )

    client = httpx2.AsyncClient(transport=httpx2.MockTransport(respond))
    service = ConfiguredLLMService(
        build_settings(
            default_provider="openai",
            openai=LLMProviderSettings(
                enabled=True,
                api_key=SecretStr("test-key"),
                default_model="configured-model",
                models=["additional-model"],
            ),
        ),
        client,
    )
    try:
        response: ChatResponse = await service.complete(chat_request())
        assert response.provider == "openai"
        assert response.model == "configured-model"
        assert response.content == "Hello"
        assert response.request_id == "request-123"
        providers: list[ProviderInfo] = await service.list_providers()
        assert [
            provider for provider in providers if provider.provider == "openai"
        ] == [
            ProviderInfo(
                provider="openai",
                default_model="configured-model",
                is_default_provider=True,
                enabled_models=["configured-model", "additional-model"],
            )
        ]
    finally:
        await client.aclose()


@pytest.mark.anyio
async def test_providers_use_only_configured_models_without_provider_requests() -> None:
    requests: list[httpx2.Request] = []

    def respond(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return httpx2.Response(200)

    client = httpx2.AsyncClient(transport=httpx2.MockTransport(respond))
    service = ConfiguredLLMService(
        build_settings(
            openai=LLMProviderSettings(
                enabled=True,
                api_key=SecretStr("must-not-be-returned"),
                default_model="model-a",
                models=["model-b"],
            )
        ),
        client,
    )
    try:
        providers: list[ProviderInfo] = await service.list_providers()
        assert [
            provider for provider in providers if provider.provider == "openai"
        ] == [
            ProviderInfo(
                provider="openai",
                default_model="model-a",
                is_default_provider=False,
                enabled_models=["model-a", "model-b"],
            )
        ]
        assert requests == []
        assert "must-not-be-returned" not in repr(providers)
    finally:
        await client.aclose()


@pytest.mark.anyio
async def test_enabled_provider_is_listed_without_configured_models() -> None:
    service = ConfiguredLLMService(
        build_settings(
            openai=LLMProviderSettings(
                enabled=True,
                api_key=SecretStr("test-key"),
            )
        )
    )
    try:
        providers: list[ProviderInfo] = await service.list_providers()
        assert [
            provider for provider in providers if provider.provider == "openai"
        ] == [
            ProviderInfo(
                provider="openai",
                default_model=None,
                is_default_provider=False,
                enabled_models=[],
            )
        ]
    finally:
        await service.close()


@pytest.mark.anyio
async def test_missing_provider_is_an_explicit_request_error() -> None:
    service = ConfiguredLLMService(build_settings())
    try:
        with pytest.raises(InvalidLLMRequestError):
            service.stream(chat_request())
    finally:
        await service.close()


@pytest.mark.anyio
async def test_unknown_provider_is_rejected() -> None:
    service = ConfiguredLLMService(build_settings())
    try:
        with pytest.raises(InvalidProviderError):
            service.stream(chat_request(provider="unknown"))
    finally:
        await service.close()


@pytest.mark.anyio
@pytest.mark.parametrize("operation", ["complete", "stream"])
async def test_disabled_provider_is_rejected_for_chat_operations(
    operation: str,
) -> None:
    service = ConfiguredLLMService(build_settings())
    try:
        with pytest.raises(ProviderDisabledError):
            request: ChatRequest = chat_request(provider="openai")
            if operation == "complete":
                await service.complete(request)
            else:
                service.stream(request)
    finally:
        await service.close()


@pytest.mark.anyio
@pytest.mark.parametrize("operation", ["complete", "stream"])
async def test_model_not_enabled_for_provider_is_rejected(
    operation: str,
) -> None:
    requests: list[httpx2.Request] = []

    def respond(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return httpx2.Response(200)

    client = httpx2.AsyncClient(transport=httpx2.MockTransport(respond))
    service = ConfiguredLLMService(
        build_settings(
            openai=LLMProviderSettings(
                enabled=True,
                api_key=SecretStr("test-key"),
                default_model="default-model",
                models=["enabled-model"],
            )
        ),
        client,
    )
    try:
        with pytest.raises(UnsupportedModelError):
            request: ChatRequest = chat_request(provider="openai", model="not-enabled")
            if operation == "complete":
                await service.complete(request)
            else:
                service.stream(request)
        assert requests == []
    finally:
        await client.aclose()


@pytest.mark.anyio
async def test_hetzner_provider_is_resolved_and_model_can_be_selected() -> None:
    def respond(request: httpx2.Request) -> httpx2.Response:
        assert request.url.host == "inference.hetzner.com"
        assert request.url.path.endswith("/chat/completions")
        assert b'"model":"Qwen/Qwen3.8-27B"' in request.content
        return httpx2.Response(
            200,
            json={
                "choices": [{"message": {"content": "Hello"}, "finish_reason": "stop"}]
            },
        )

    client = httpx2.AsyncClient(transport=httpx2.MockTransport(respond))
    service = ConfiguredLLMService(
        build_settings(
            default_provider="hetzner",
            hetzner=LLMProviderSettings(
                enabled=True,
                api_key=SecretStr("test-token"),
                default_model="Qwen/Qwen3.6-35B-A3B-FP8",
                models=["Qwen/Qwen3.8-27B"],
            ),
        ),
        client,
    )
    try:
        result: ChatResponse = await service.complete(
            chat_request(model="Qwen/Qwen3.8-27B")
        )
        assert result.provider == "hetzner"
        assert result.model == "Qwen/Qwen3.8-27B"
        assert result.content == "Hello"
    finally:
        await client.aclose()
