from abc import abstractmethod
from collections.abc import AsyncGenerator
from typing import Annotated, Literal, Protocol

from pydantic import BaseModel, Field

from services.json_types import JsonObject
from services.llm_service import MessageContent, TokenUsage, ToolCall, ToolDefinition

INTERNAL_ERROR_CODE: str = "harness_failed"
INTERNAL_ERROR_DETAIL: str = "The answer could not be completed."
MAX_HISTORY_MESSAGES: int = 40


class HistoryMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: MessageContent


class HarnessRequest(BaseModel):
    message: Annotated[str, Field(min_length=1, max_length=32_000)]
    provider: Annotated[str, Field(min_length=1, max_length=40)]
    model: Annotated[str, Field(min_length=1, max_length=200)]
    history: Annotated[
        list[HistoryMessage],
        Field(default_factory=list, max_length=MAX_HISTORY_MESSAGES),
    ]


class TextEvent(BaseModel):
    type: Literal["text"] = "text"
    content: str


class HarnessReasoningEvent(BaseModel):
    type: Literal["harness_reasoning"] = "harness_reasoning"
    content: str


class ToolCallEvent(BaseModel):
    type: Literal["tool_call"] = "tool_call"
    call_id: str
    name: str
    arguments: JsonObject


class ToolResultEvent(BaseModel):
    type: Literal["tool_result"] = "tool_result"
    call_id: str
    content: str
    is_error: bool = False


class DoneEvent(BaseModel):
    type: Literal["done"] = "done"
    provider: str
    model: str
    finish_reason: str | None = None
    usage: TokenUsage | None = None


class ErrorEvent(BaseModel):
    type: Literal["error"] = "error"
    code: str
    detail: str


type HarnessEvent = Annotated[
    TextEvent
    | HarnessReasoningEvent
    | ToolCallEvent
    | ToolResultEvent
    | DoneEvent
    | ErrorEvent,
    Field(discriminator="type"),
]


class ToolError(Exception):
    """Expected tool failure that the registry can report to the model."""


class Tool(Protocol):
    @property
    @abstractmethod
    def definition(self) -> ToolDefinition: ...

    @property
    @abstractmethod
    def instructions(self) -> str | None: ...

    @abstractmethod
    async def run(self, arguments: JsonObject) -> str: ...


class ToolRegistry(Protocol):
    @abstractmethod
    def definitions(self) -> list[ToolDefinition]: ...

    @abstractmethod
    def instructions(self) -> dict[str, str]: ...

    @abstractmethod
    async def run(self, call: ToolCall) -> ToolResultEvent: ...


class HarnessService(Protocol):
    """Agent loop that answers a chat message with an LLM and tools."""

    @abstractmethod
    def run(self, request: HarnessRequest) -> AsyncGenerator[HarnessEvent]:
        """Validates the provider and model, then yields the events of the answer as they happen."""
        ...
