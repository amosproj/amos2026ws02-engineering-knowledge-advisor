from collections.abc import AsyncGenerator

from pydantic import ValidationError

from logger import logger
from services import (
    INTERNAL_ERROR_CODE,
    INTERNAL_ERROR_DETAIL,
    AssistantMessage,
    ChatMessage,
    ChatRequest,
    ChatResponse,
    ContextLengthError,
    DoneEvent,
    ErrorEvent,
    HarnessEvent,
    HarnessReasoningEvent,
    HarnessRequest,
    HarnessService,
    HistoryMessage,
    LLMError,
    LLMService,
    SystemMessage,
    TextEvent,
    TokenUsage,
    ToolCallEvent,
    ToolMessage,
    ToolResultEvent,
    UserMessage,
)
from services.harness.registry import ToolRegistry
from services.harness.system_prompt import build_system_prompt

# The maximum number of steps the harness will take before giving up. A step is a tool call and its result, or a final answer.
MAX_STEPS: int = 8
LOG_HARNESS_FAILED: str = "The harness failed while answering"
MAX_STEPS_CODE: str = "max_steps_exceeded"
MAX_STEPS_DETAIL: str = "The answer needed too many tool calls."


class AgentHarness(HarnessService):
    def __init__(self, llm: LLMService, tools: ToolRegistry) -> None:
        self._llm = llm
        self._tools = tools

    def run(self, request: HarnessRequest) -> AsyncGenerator[HarnessEvent]:
        provider, model = self._llm.resolve(request.provider, request.model)
        messages: list[ChatMessage] = [
            SystemMessage(content=build_system_prompt(self._tools)),
            *[_history_message(message) for message in request.history],
            UserMessage(content=request.message),
        ]
        return self._loop(messages, provider, model)

    async def _loop(
        self, messages: list[ChatMessage], provider: str, model: str
    ) -> AsyncGenerator[HarnessEvent]:
        usages: list[TokenUsage | None] = []
        try:
            for _ in range(MAX_STEPS):
                response: ChatResponse = await self._llm.complete(
                    self._request(messages, provider, model)
                )
                usages.append(response.usage)
                if response.finish_reason != "tool_calls" or not response.tool_calls:
                    if response.content:
                        yield TextEvent(content=response.content)
                    yield DoneEvent(
                        provider=provider,
                        model=model,
                        finish_reason=response.finish_reason,
                        usage=_total_usage(usages),
                    )
                    return
                if response.content:
                    yield HarnessReasoningEvent(content=response.content)
                messages.append(
                    AssistantMessage(
                        content=response.content, tool_calls=response.tool_calls
                    )
                )
                for call in response.tool_calls:
                    yield ToolCallEvent(
                        call_id=call.id, name=call.name, arguments=call.arguments
                    )
                    result: ToolResultEvent = await self._tools.run(call)
                    yield result
                    messages.append(
                        ToolMessage(
                            call_id=call.id,
                            name=call.name,
                            content=result.content,
                            is_error=result.is_error,
                        )
                    )
        except LLMError as exc:
            yield ErrorEvent(code=exc.error_code, detail=exc.detail)
            return
        except ValidationError:
            error: ContextLengthError = ContextLengthError()
            yield ErrorEvent(code=error.error_code, detail=error.detail)
            return
        except Exception:  # noqa: BLE001
            logger.exception(LOG_HARNESS_FAILED)
            yield ErrorEvent(code=INTERNAL_ERROR_CODE, detail=INTERNAL_ERROR_DETAIL)
            return
        yield ErrorEvent(code=MAX_STEPS_CODE, detail=MAX_STEPS_DETAIL)

    def _request(
        self, messages: list[ChatMessage], provider: str, model: str
    ) -> ChatRequest:
        return ChatRequest.model_validate(
            {
                "provider": provider,
                "model": model,
                "messages": messages,
                "tools": self._tools.definitions(),
            }
        )


def _history_message(message: HistoryMessage) -> ChatMessage:
    if message.role == "user":
        return UserMessage(content=message.content)
    return AssistantMessage(content=message.content)


def _total_usage(usages: list[TokenUsage | None]) -> TokenUsage | None:
    if any(usage is None for usage in usages):
        return None
    return TokenUsage(
        prompt_tokens=_sum([usage.prompt_tokens for usage in usages if usage]),
        completion_tokens=_sum([usage.completion_tokens for usage in usages if usage]),
        total_tokens=_sum([usage.total_tokens for usage in usages if usage]),
    )


def _sum(counts: list[int | None]) -> int | None:
    if any(count is None for count in counts):
        return None
    return sum(count for count in counts if count is not None)
