from collections.abc import AsyncGenerator
from typing import Annotated

from fastapi import Depends, Request
from fastapi.responses import StreamingResponse
from pydantic_core import PydanticSerializationError

from api.router_builder import ApiRouterBuilder
from logger import logger
from model.problem import Problem
from services import (
    INTERNAL_ERROR_DETAIL,
    ErrorEvent,
    HarnessErrorCode,
    HarnessEvent,
    HarnessEventType,
    HarnessRequest,
    HarnessService,
    LLMService,
    ProviderInfo,
)

EVENT_NAMES: list[str] = list(HarnessEventType)
RESPONSE_DETAIL_200: str = f"Server-sent events. Each event is named after its type: {', '.join(EVENT_NAMES[:-1])} or {EVENT_NAMES[-1]}."
RESPONSE_DETAIL_400: str = "Invalid provider or model."
RESPONSE_DETAIL_422: str = "Request validation failed."
RESPONSE_DETAIL_503: str = "Provider is not enabled."
LOG_EVENT_NOT_SERIALIZABLE: str = "A harness event could not be serialized"
SSE_FORMAT: str = "event: {event_type}\ndata: {json}\n\n"
SSE_MEDIA_TYPE: str = "text/event-stream"

llm_router = ApiRouterBuilder().version("v1").add_tags(["llm"]).build()


def get_llm_service(request: Request) -> LLMService:
    return request.app.state.llm


def get_harness_service(request: Request) -> HarnessService:
    return request.app.state.harness


LLM = Annotated[LLMService, Depends(get_llm_service)]
Harness = Annotated[HarnessService, Depends(get_harness_service)]


@llm_router.post(
    "/llm/answers",
    response_class=StreamingResponse,
    responses={
        200: {
            "description": RESPONSE_DETAIL_200,
            "content": {SSE_MEDIA_TYPE: {"schema": {"type": "string"}}},
        },
        400: {"model": Problem, "description": RESPONSE_DETAIL_400},
        422: {"model": Problem, "description": RESPONSE_DETAIL_422},
        503: {"model": Problem, "description": RESPONSE_DETAIL_503},
    },
)
async def answers(body: HarnessRequest, harness: Harness) -> StreamingResponse:
    """Answers a chat message with the agent harness and streams its events as server-sent events."""
    stream: AsyncGenerator[HarnessEvent] = harness.run(body)

    async def events() -> AsyncGenerator[str]:
        async for event in stream:
            try:
                line: str = SSE_FORMAT.format(
                    event_type=event.type, json=event.model_dump_json()
                )
            except PydanticSerializationError:
                logger.exception(LOG_EVENT_NOT_SERIALIZABLE)
                await stream.aclose()
                error: ErrorEvent = ErrorEvent(
                    code=HarnessErrorCode.HARNESS_FAILED, detail=INTERNAL_ERROR_DETAIL
                )
                yield SSE_FORMAT.format(
                    event_type=error.type, json=error.model_dump_json()
                )
                return
            yield line

    return StreamingResponse(
        events(),
        media_type=SSE_MEDIA_TYPE,
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@llm_router.get(
    "/llm/providers",
    responses={422: {"model": Problem, "description": RESPONSE_DETAIL_422}},
)
async def providers(llm: LLM) -> list[ProviderInfo]:
    """Lists enabled providers with a default model, enabled models, and default-provider status."""
    return await llm.list_providers()
