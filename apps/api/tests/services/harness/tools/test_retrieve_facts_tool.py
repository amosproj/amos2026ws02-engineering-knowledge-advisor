import pytest

from services import EmbeddingError, Retrieval, ToolCall, ToolRegistry, ToolResultEvent
from services.harness.registry import DefaultToolRegistry
from services.harness.tools.retrieve_facts_tool import (
    SEARCH_UNAVAILABLE,
    RetrieveFactsTool,
)

EMBEDDING_DOWN: str = "embedding service is unreachable"


async def retrieve_without_embeddings(query: str) -> Retrieval:
    raise EmbeddingError(EMBEDDING_DOWN)


async def is_index_complete() -> bool:
    return True


@pytest.mark.anyio
async def test_an_unavailable_embedding_service_is_a_tool_error() -> None:
    registry: ToolRegistry = DefaultToolRegistry(
        [RetrieveFactsTool(retrieve_without_embeddings, is_index_complete)]
    )

    result: ToolResultEvent = await registry.run(
        ToolCall(id="call-1", name="retrieve_facts", arguments={"query": "gripper"})
    )

    assert result.is_error
    assert SEARCH_UNAVAILABLE in result.content
