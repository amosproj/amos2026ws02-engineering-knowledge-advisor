from collections.abc import AsyncGenerator

import httpx2

from config.settings import LLMProviderSettings, Settings
from services import LLMService as LLMServiceProtocol
from services.llm.errors import (
    InvalidLLMRequestError,
    InvalidProviderError,
    ProviderDisabledError,
    UnsupportedModelError,
)
from services.llm.models import (
    ChatRequest,
    ChatResponse,
    ChatStreamChunk,
    ProviderInfo,
)
from services.llm.providers import (
    AnthropicProvider,
    AzureOpenAIProvider,
    GoogleProvider,
    HetznerProvider,
    HTTPProvider,
    LLMProvider,
    MistralProvider,
    OllamaProvider,
    OpenAIProvider,
)

_PROVIDER_TYPES: dict[str, type[HTTPProvider]] = {
    "openai": OpenAIProvider,
    "anthropic": AnthropicProvider,
    "google": GoogleProvider,
    "mistral": MistralProvider,
    "ollama": OllamaProvider,
    "azure_openai": AzureOpenAIProvider,
    "hetzner": HetznerProvider,
}


class ConfiguredLLMService(LLMServiceProtocol):
    def __init__(
        self,
        settings: Settings,
        client: httpx2.AsyncClient | None = None,
    ) -> None:
        self._settings = settings
        self._owns_client = client is None
        self._client = client or httpx2.AsyncClient()
        configs: dict[str, LLMProviderSettings] = settings.llm_provider_settings()
        self._providers: dict[str, LLMProvider] = {
            name: _PROVIDER_TYPES[name](config, self._client)
            for name, config in configs.items()
            if config.enabled
        }

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def list_providers(self) -> list[ProviderInfo]:
        configs: dict[str, LLMProviderSettings] = self._settings.llm_provider_settings()
        providers: list[ProviderInfo] = []
        for name, config in configs.items():
            if name not in self._providers:
                continue
            default_model: str | None = config.default_model
            if default_model is None:
                continue
            enabled_models: list[str] = list(
                dict.fromkeys([default_model, *config.models])
            )
            if not enabled_models:
                continue
            providers.append(
                ProviderInfo(
                    provider=name,
                    default_model=default_model,
                    is_default_provider=(name == self._settings.llm_default_provider),
                    enabled_models=enabled_models,
                )
            )
        return providers

    async def complete(self, request: ChatRequest) -> ChatResponse:
        provider_name: str = self._resolve_provider_name(request.provider)
        provider: LLMProvider = self._get_provider(provider_name)
        model: str = self._resolve_model(request.model, provider_name)
        return await provider.complete(request, model)

    def stream(self, request: ChatRequest) -> AsyncGenerator[ChatStreamChunk]:
        provider_name: str = self._resolve_provider_name(request.provider)
        provider: LLMProvider = self._get_provider(provider_name)
        model: str = self._resolve_model(request.model, provider_name)
        return provider.stream(request, model)

    def _resolve_provider_name(self, requested: str | None) -> str:
        provider: str | None = requested or self._settings.llm_default_provider
        if provider is None:
            raise InvalidLLMRequestError(
                "A provider must be selected or configured as the default."
            )
        if provider not in _PROVIDER_TYPES:
            raise InvalidProviderError()
        return provider

    def _get_provider(self, name: str) -> LLMProvider:
        provider: LLMProvider | None = self._providers.get(name)
        if provider is None:
            if name not in _PROVIDER_TYPES:
                raise InvalidProviderError()
            raise ProviderDisabledError()
        return provider

    def _resolve_model(self, requested: str | None, provider: str) -> str:
        config: LLMProviderSettings = self._settings.llm_provider_settings()[provider]
        model: str | None = requested or config.default_model
        if model is None:
            raise InvalidLLMRequestError(
                "A model must be selected or configured as the provider default."
            )
        enabled_models: list[str] = [
            configured_model
            for configured_model in [config.default_model, *config.models]
            if configured_model is not None
        ]
        if model not in enabled_models:
            raise UnsupportedModelError()
        return model
