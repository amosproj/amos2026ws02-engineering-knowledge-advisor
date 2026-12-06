from __future__ import annotations

from abc import abstractmethod
from collections.abc import AsyncGenerator
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from services.llm.models import (
        ChatRequest,
        ChatResponse,
        ChatStreamChunk,
        ProviderInfo,
    )


class LLMService(Protocol):
    """Inference service for configured LLM providers."""

    @abstractmethod
    async def close(self) -> None:
        """Releases the HTTP client if the service created it."""
        ...

    @abstractmethod
    async def complete(self, request: ChatRequest) -> ChatResponse:
        """Returns the whole answer. Uses the default provider and model when the ``request`` names none."""
        ...

    @abstractmethod
    def stream(self, request: ChatRequest) -> AsyncGenerator[ChatStreamChunk]:
        """Yields the answer in chunks as the provider sends them."""
        ...

    @abstractmethod
    async def list_providers(self) -> list[ProviderInfo]:
        """Returns enabled providers with their configured models and default status."""
        ...
