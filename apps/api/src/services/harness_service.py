from __future__ import annotations

from abc import abstractmethod
from collections.abc import AsyncGenerator
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from services.harness.models import HarnessEvent, HarnessRequest


class HarnessService(Protocol):
    """Agent loop that answers a chat message with an LLM and tools."""

    @abstractmethod
    def run(self, request: HarnessRequest) -> AsyncGenerator[HarnessEvent]:
        """Validates the provider and model, then yields the events of the answer as they happen."""
        ...
