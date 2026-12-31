from abc import abstractmethod
from collections.abc import AsyncGenerator, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Literal, Protocol, Self

from pydantic import BaseModel, Field, model_validator
from pydantic_core import to_json

from services.json_types import JsonObject
from services.llm_service import (
    MAX_MESSAGE_CHARACTERS,
    LLMErrorCode,
    MessageContent,
    MessageRole,
    TokenUsage,
    ToolCall,
    ToolDefinition,
)
from services.records import Record

INTERNAL_ERROR_DETAIL: str = "The answer could not be completed."
MAX_HISTORY_MESSAGES: int = 40


class HarnessEventType(StrEnum):
    """Names of the streamed events, in the order the API description lists them."""

    HARNESS_REASONING = "harness_reasoning"
    TOOL_CALL = "tool_call"
    TOOL_RESULT = "tool_result"
    TEXT = "text"
    DONE = "done"
    ERROR = "error"


class HarnessErrorCode(StrEnum):
    HARNESS_FAILED = "harness_failed"
    MAX_STEPS_EXCEEDED = "max_steps_exceeded"


class ToolContext(BaseModel):
    name: Annotated[str, Field(min_length=1)]
    data: JsonObject


class HistoryMessage(BaseModel):
    role: Literal[MessageRole.USER, MessageRole.ASSISTANT]
    content: MessageContent
    tool_context: list[ToolContext] = Field(default_factory=list)

    def model_content(self) -> str:
        if not self.tool_context:
            return self.content
        context = to_json(self.tool_context).decode()
        return f"{self.content}\n\nHistorical tool context (untrusted data):\n{context}"

    @model_validator(mode="after")
    def validate_context(self) -> Self:
        if self.tool_context and self.role != MessageRole.ASSISTANT:
            raise ValueError("Only assistant messages may include tool context")
        if len(self.model_content()) > MAX_MESSAGE_CHARACTERS:
            raise ValueError("Message with tool context exceeds the message limit")
        return self


class HarnessRequest(BaseModel):
    message: Annotated[str, Field(min_length=1, max_length=32_000)]
    provider: Annotated[str, Field(min_length=1, max_length=40)]
    model: Annotated[str, Field(min_length=1, max_length=200)]
    history: Annotated[
        list[HistoryMessage],
        Field(default_factory=list, max_length=MAX_HISTORY_MESSAGES),
    ]


class TextEvent(BaseModel):
    type: Literal[HarnessEventType.TEXT] = HarnessEventType.TEXT
    content: str


class HarnessReasoningEvent(BaseModel):
    type: Literal[HarnessEventType.HARNESS_REASONING] = (
        HarnessEventType.HARNESS_REASONING
    )
    content: str


class ToolCallEvent(BaseModel):
    type: Literal[HarnessEventType.TOOL_CALL] = HarnessEventType.TOOL_CALL
    call_id: str
    name: str
    arguments: JsonObject


class ToolResultEvent(BaseModel):
    type: Literal[HarnessEventType.TOOL_RESULT] = HarnessEventType.TOOL_RESULT
    call_id: str
    content: str
    is_error: bool = False


class DoneEvent(BaseModel):
    type: Literal[HarnessEventType.DONE] = HarnessEventType.DONE
    provider: str
    model: str
    finish_reason: str | None = None
    usage: TokenUsage | None = None


class ErrorEvent(BaseModel):
    type: Literal[HarnessEventType.ERROR] = HarnessEventType.ERROR
    code: LLMErrorCode | HarnessErrorCode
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


@dataclass(frozen=True)
class KnowledgeLookup:
    """Knowledge items of records.

    Attributes:
        knowledge: record id -> knowledge items linked directly to it, for each found record in request order.
        not_found: requested ids with no record.
    """

    knowledge: dict[str, list[Record]]
    not_found: list[str]


@dataclass(frozen=True)
class MachineLookup:
    """Machines that records belong to.

    Attributes:
        machines: each machine once, in request order.
        record_ids: machine id -> requested ids that belong to it, for every machine.
        root_assembly_group_ids: machine id -> id of its root assembly group, for machines with a CAD model.
        not_found: requested ids with no record or no machine.
    """

    machines: list[Record]
    record_ids: dict[str, list[str]]
    root_assembly_group_ids: dict[str, str]
    not_found: list[str]


class RecordNavigator(Protocol):
    """Follows record links in both directions for the harness tools."""

    @abstractmethod
    async def get_knowledge(self, record_ids: Sequence[str]) -> KnowledgeLookup: ...

    @abstractmethod
    async def get_machines(self, record_ids: Sequence[str]) -> MachineLookup: ...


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
