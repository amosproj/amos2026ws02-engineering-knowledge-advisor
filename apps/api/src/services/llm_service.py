from abc import abstractmethod
from typing import Annotated, Literal, Protocol, Self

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
    messages: Annotated[list[ChatMessage], Field(min_length=1, max_length=200)]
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


class LLMError(Exception):
    status_code: int = 502
    error_code: str = "llm_provider_error"
    detail: str = "The LLM provider could not complete the request."

    def __init__(self, detail: str | None = None) -> None:
        self.detail = detail or self.detail
        super().__init__(self.detail)


class InvalidProviderError(LLMError):
    status_code = 400
    error_code = "invalid_provider"
    detail = "The requested LLM provider is not supported."


class ProviderDisabledError(LLMError):
    status_code = 503
    error_code = "provider_disabled"
    detail = "The requested LLM provider is not enabled."


class UnsupportedModelError(LLMError):
    status_code = 400
    error_code = "unsupported_model"
    detail = "The requested model is not available from the selected provider."


class InvalidLLMRequestError(LLMError):
    status_code = 422
    error_code = "invalid_llm_request"
    detail = "The LLM provider rejected the request."


class ContextLengthError(LLMError):
    status_code = 413
    error_code = "context_length_exceeded"
    detail = "The request exceeds the model's context limit."


class ProviderAuthenticationError(LLMError):
    status_code = 502
    error_code = "provider_authentication_failed"
    detail = "The configured LLM provider credentials were rejected."


class ProviderRateLimitError(LLMError):
    status_code = 429
    error_code = "provider_rate_limited"
    detail = "The LLM provider rate limit was reached."


class ProviderTimeoutError(LLMError):
    status_code = 504
    error_code = "provider_timeout"
    detail = "The LLM provider request timed out."


class ProviderUnavailableError(LLMError):
    status_code = 503
    error_code = "provider_unavailable"
    detail = "The LLM provider is temporarily unavailable."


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
