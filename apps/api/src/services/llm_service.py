from __future__ import annotations

from abc import abstractmethod
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from services.llm.models import (
        ChatRequest,
        ChatResponse,
        ProviderInfo,
    )


class LLMService(Protocol):
    """Inference service for configured LLM providers."""

    @abstractmethod
    async def close(self) -> None:
        """Releases the HTTP client if the service created it."""
        ...

    @abstractmethod
    def resolve(self, provider: str | None, model: str | None) -> tuple[str, str]:
        """Returns the enabled provider and model to use. Falls back to the defaults when ``provider`` or ``model`` is ``None``."""
        ...

    @abstractmethod
    async def complete(self, request: ChatRequest) -> ChatResponse:
        """Returns the whole answer. Uses the default provider and model when the ``request`` names none."""
        ...

    @abstractmethod
    async def list_providers(self) -> list[ProviderInfo]:
        """Returns enabled providers with their configured models and default status."""
        ...
