from typing import Annotated, Literal

from pydantic import BaseModel, Field

from services.json_types import JsonObject
from services.llm.models import TokenUsage


class HarnessRequest(BaseModel):
    message: Annotated[str, Field(min_length=1, max_length=32_000)]
    provider: Annotated[str, Field(min_length=1, max_length=40)]
    model: Annotated[str, Field(min_length=1, max_length=200)]


class ToolCall(BaseModel):
    id: str
    name: str
    arguments: JsonObject


class TextEvent(BaseModel):
    type: Literal["text"] = "text"
    content: str


class ToolCallEvent(BaseModel):
    type: Literal["tool_call"] = "tool_call"
    call: ToolCall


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
    TextEvent | ToolCallEvent | ToolResultEvent | DoneEvent | ErrorEvent,
    Field(discriminator="type"),
]
