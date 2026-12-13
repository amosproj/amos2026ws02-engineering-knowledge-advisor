from collections.abc import AsyncGenerator
from typing import Annotated

from fastapi import Depends, Request
from fastapi.responses import StreamingResponse
from pydantic_core import PydanticSerializationError

from api.router_builder import ApiRouterBuilder
from logger import logger
from model.problem import Problem
from services import (
    INTERNAL_ERROR_CODE,
    INTERNAL_ERROR_DETAIL,
    ErrorEvent,
    HarnessEvent,
    HarnessRequest,
    HarnessService,
    LLMService,
    ProviderInfo,
)

RESPONSE_DETAIL_422: str = "Request validation failed."
LOG_EVENT_NOT_SERIALIZABLE: str = "A harness event could not be serialized"
PROBLEM_CONTENT: dict[str, object] = {
    "application/json": {"schema": {"$ref": "#/components/schemas/Problem"}}
}

llm_router = ApiRouterBuilder().version("v1").add_tags(["llm"]).build()


class ServerSentEventResponse(StreamingResponse):
    media_type = "text/event-stream"


def get_llm_service(request: Request) -> LLMService:
    return request.app.state.llm


def get_harness_service(request: Request) -> HarnessService:
    return request.app.state.harness


LLM = Annotated[LLMService, Depends(get_llm_service)]
Harness = Annotated[HarnessService, Depends(get_harness_service)]


@llm_router.post(
    "/llm/answers",
    response_class=ServerSentEventResponse,
    responses={
        200: {
            "description": (
                "Server-sent events. Each event is named after its type:"
                " harness_reasoning, tool_call, tool_result, text, done or error."
            ),
        },
        400: {"description": "Invalid provider or model.", "content": PROBLEM_CONTENT},
        422: {"description": RESPONSE_DETAIL_422, "content": PROBLEM_CONTENT},
        503: {"description": "Provider is not enabled.", "content": PROBLEM_CONTENT},
    },
)
async def answers(body: HarnessRequest, harness: Harness) -> ServerSentEventResponse:
    """Answers a chat message with the agent harness and streams its events as server-sent events."""
    stream: AsyncGenerator[HarnessEvent] = harness.run(body)

    async def events() -> AsyncGenerator[str]:
        async for event in stream:
            try:
                line: str = _encode(event)
            except PydanticSerializationError:
                logger.exception(LOG_EVENT_NOT_SERIALIZABLE)
                await stream.aclose()
                yield _encode(
                    ErrorEvent(code=INTERNAL_ERROR_CODE, detail=INTERNAL_ERROR_DETAIL)
                )
                return
            yield line

    return ServerSentEventResponse(
        events(),
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


def _encode(event: HarnessEvent) -> str:
    return f"event: {event.type}\ndata: {event.model_dump_json()}\n\n"


@llm_router.get(
    "/llm/providers",
    responses={422: {"model": Problem, "description": RESPONSE_DETAIL_422}},
)
async def providers(llm: LLM) -> list[ProviderInfo]:
    """Lists enabled providers with a default model, enabled models, and default-provider status."""
    return await llm.list_providers()
