from collections.abc import Awaitable, Callable

from pydantic_core import to_json

from services import EmbeddingError, Retrieval, Tool, ToolDefinition, ToolError
from services.harness.tools.common.names import ToolArgument, ToolName
from services.json_types import JsonObject, JsonValue

INVALID_QUERY: str = f"{ToolArgument.QUERY} must be a non-empty string"
SEARCH_UNAVAILABLE: str = (
    "Search is unavailable right now, try again later. Answer without stored"
    " knowledge and say so."
)

RETRIEVE_FACTS: ToolDefinition = ToolDefinition(
    name=ToolName.RETRIEVE_FACTS,
    description=(
        "Finds matching records across the knowledge base by meaning or spelling."
        " Skip for known IDs and duplicate checks. Each fact includes its"
        " record_id. Empty results mean no indexed match."
        " If index_complete is false, some records may be missing."
    ),
    input_schema={
        "type": "object",
        "properties": {
            ToolArgument.QUERY: {
                "type": "string",
                "description": "What to search for, in the words of the question.",
            }
        },
        "required": [ToolArgument.QUERY],
        "additionalProperties": False,
    },
)


class RetrieveFactsTool(Tool):
    def __init__(
        self,
        retrieve: Callable[[str], Awaitable[Retrieval]],
        is_index_complete: Callable[[], Awaitable[bool]],
    ) -> None:
        self._retrieve: Callable[[str], Awaitable[Retrieval]] = retrieve
        self._is_index_complete: Callable[[], Awaitable[bool]] = is_index_complete

    @property
    def definition(self) -> ToolDefinition:
        return RETRIEVE_FACTS

    @property
    def instructions(self) -> str | None:
        return None

    async def run(self, arguments: JsonObject) -> str:
        query: JsonValue = arguments.get(ToolArgument.QUERY)
        if not isinstance(query, str) or not query.strip():
            raise ToolError(INVALID_QUERY)
        index_complete: bool = await self._is_index_complete()
        try:
            retrieval: Retrieval = await self._retrieve(query)
        except EmbeddingError as error:
            raise ToolError(SEARCH_UNAVAILABLE) from error
        return to_json(
            {
                "index_complete": index_complete,
                "facts": [
                    {
                        "record_id": fact.record_id,
                        "text": fact.text,
                    }
                    for fact in retrieval.facts
                ],
            },
            fallback=str,
        ).decode()
