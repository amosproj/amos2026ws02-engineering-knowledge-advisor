from collections.abc import AsyncGenerator

from logger import logger
from services import HarnessService, LLMService
from services.harness.models import (
    DoneEvent,
    ErrorEvent,
    HarnessEvent,
    HarnessRequest,
    TextEvent,
)
from services.harness.tools import ToolRegistry
from services.llm.errors import LLMError
from services.llm.models import (
    ChatMessage,
    ChatRequest,
    ChatResponse,
    SystemMessage,
    UserMessage,
)

SYSTEM_PROMPT: str = (
    "You are the Engineering Knowledge Advisor. You help engineers with questions"
    " about machines, their assembly groups and parts, and the knowledge recorded"
    " about them. Answer concisely."
)
LOG_HARNESS_FAILED: str = "The harness failed while answering"
INTERNAL_ERROR_CODE: str = "harness_failed"
INTERNAL_ERROR_DETAIL: str = "The answer could not be completed."


class AgentHarness(HarnessService):
    def __init__(self, llm: LLMService, tools: ToolRegistry) -> None:
        self._llm = llm
        self._tools = tools

    def run(self, request: HarnessRequest) -> AsyncGenerator[HarnessEvent]:
        provider, model = self._llm.resolve(request.provider, request.model)
        messages: list[ChatMessage] = [
            SystemMessage(content=SYSTEM_PROMPT),
            UserMessage(content=request.message),
        ]
        return self._loop(messages, provider, model)

    async def _loop(
        self, messages: list[ChatMessage], provider: str, model: str
    ) -> AsyncGenerator[HarnessEvent]:
        try:
            response: ChatResponse = await self._llm.complete(
                ChatRequest.model_validate(
                    {"provider": provider, "model": model, "messages": messages}
                )
            )
        except LLMError as exc:
            yield ErrorEvent(code=exc.error_code, detail=exc.detail)
            return
        except Exception:  # noqa: BLE001
            logger.exception(LOG_HARNESS_FAILED)
            yield ErrorEvent(code=INTERNAL_ERROR_CODE, detail=INTERNAL_ERROR_DETAIL)
            return
        if response.content:
            yield TextEvent(content=response.content)
        yield DoneEvent(
            provider=provider,
            model=model,
            finish_reason=response.finish_reason,
            usage=response.usage,
        )
