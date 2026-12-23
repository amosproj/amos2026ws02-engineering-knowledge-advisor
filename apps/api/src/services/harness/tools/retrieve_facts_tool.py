from collections.abc import Awaitable, Callable

from pydantic_core import to_json

from services import (
    Confidence,
    EmbeddingError,
    Retrieval,
    Tool,
    ToolDefinition,
    ToolError,
)
from services.json_types import JsonObject, JsonValue

RETRIEVE_FACTS_INSTRUCTIONS: str = (
    "Cite every fact from retrieve_facts you use with <fact-cite>id</fact-cite>"
    " right after the sentence that uses it, one tag per fact. Only cite fact ids"
    " returned by retrieve_facts, never record ids."
)
INVALID_QUERY: str = "query must be a non-empty string"
SEARCH_UNAVAILABLE: str = (
    "Search is unavailable right now, try again later. Answer without stored"
    " knowledge and say so."
)

RETRIEVE_FACTS: ToolDefinition = ToolDefinition(
    name="retrieve_facts",
    description=(
        "Searches the stored knowledge about machines, assembly groups, parts and"
        " knowledge items by meaning and by spelling. Returns facts, each with its"
        " id and the id of the record it comes from, its confidence (confident: a"
        " close match, partial: only related to the query), and whether the index"
        " is complete. An empty list means no indexed fact"
        " is close to the query. With index_complete false, relevant knowledge may"
        " not be indexed yet. Use it to search stored knowledge by meaning. For a"
        " known record id use get_record instead."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "What to search for, in the words of the question.",
            }
        },
        "required": ["query"],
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
    def instructions(self) -> str:
        return RETRIEVE_FACTS_INSTRUCTIONS

    async def run(self, arguments: JsonObject) -> str:
        query: JsonValue = arguments.get("query")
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
                        "id": fact.id,
                        "record_id": fact.record_id,
                        "text": fact.text,
                        "confidence": retrieval.confidence.get(
                            fact.id, Confidence.PARTIAL
                        ),
                    }
                    for fact in retrieval.facts
                ],
            },
            fallback=str,
        ).decode()
