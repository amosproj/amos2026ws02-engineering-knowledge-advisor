from typing import Annotated, Literal, Self

from pydantic import BaseModel, Field, model_validator

from services.json_types import JsonObject

ResponseFormat = Literal["text", "json_object"]
MAX_PROMPT_CHARACTERS: int = 128_000
MAX_MESSAGE_CHARACTERS: int = 32_000

type MessageContent = Annotated[
    str, Field(min_length=1, max_length=MAX_MESSAGE_CHARACTERS)
]


class ToolDefinition(BaseModel):
    name: Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")]
    description: Annotated[str, Field(min_length=1, max_length=1_024)]
    input_schema: JsonObject


class ToolCall(BaseModel):
    id: Annotated[str, Field(min_length=1)]
    name: Annotated[str, Field(min_length=1)]
    arguments: JsonObject
    signature: str | None = None


class SystemMessage(BaseModel):
    role: Literal["system"] = "system"
    content: MessageContent


class UserMessage(BaseModel):
    role: Literal["user"] = "user"
    content: MessageContent


class AssistantMessage(BaseModel):
    role: Literal["assistant"] = "assistant"
    content: Annotated[str, Field(max_length=MAX_MESSAGE_CHARACTERS)] = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_reply(self) -> Self:
        if not self.content and not self.tool_calls:
            raise ValueError("An assistant message needs content or tool calls")
        return self


class ToolMessage(BaseModel):
    role: Literal["tool"] = "tool"
    call_id: Annotated[str, Field(min_length=1)]
    name: Annotated[str, Field(min_length=1)]
    content: MessageContent
    is_error: bool = False


type ChatMessage = Annotated[
    SystemMessage | UserMessage | AssistantMessage | ToolMessage,
    Field(discriminator="role"),
]


class ChatRequest(BaseModel):
    provider: Annotated[str | None, Field(default=None, min_length=1, max_length=40)]
    model: Annotated[str | None, Field(default=None, min_length=1, max_length=200)]
    messages: Annotated[list[ChatMessage], Field(min_length=1, max_length=100)]
    temperature: Annotated[float | None, Field(default=None, ge=0, le=2)]
    max_tokens: Annotated[int, Field(default=1024, ge=1, le=32_768)]
    top_p: Annotated[float | None, Field(default=None, ge=0, le=1)]
    response_format: ResponseFormat = "text"
    tools: list[ToolDefinition] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_prompt(self) -> Self:
        if not any(message.role == "user" for message in self.messages):
            raise ValueError("At least one user message is required")
        conversation_started: bool = False
        for message in self.messages:
            if message.role == "system" and conversation_started:
                raise ValueError("System messages must precede conversation messages")
            conversation_started = conversation_started or message.role != "system"
        if (
            sum(len(message.content) for message in self.messages)
            > MAX_PROMPT_CHARACTERS
        ):
            raise ValueError("The combined message content is too large")
        return self


class TokenUsage(BaseModel):
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None


class ChatResponse(BaseModel):
    provider: str
    model: str
    content: str
    tool_calls: list[ToolCall] = Field(default_factory=list)
    finish_reason: str | None = None
    usage: TokenUsage | None = None
    request_id: str


class ProviderInfo(BaseModel):
    provider: str
    default_model: str
    is_default_provider: bool
    enabled_models: list[str]
