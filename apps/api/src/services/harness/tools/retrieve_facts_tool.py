from collections.abc import Awaitable, Callable

from pydantic_core import to_json

from services import Retrieval, Tool, ToolDefinition, ToolError
from services.json_types import JsonObject, JsonValue

RETRIEVE_FACTS_INSTRUCTIONS: str = (
    "Cite every fact you use with <fact-cite>id</fact-cite> right after the"
    " sentence that uses it, one tag per fact. Only cite ids returned by"
    " retrieve_facts."
)
INVALID_QUERY: str = "query must be a non-empty string"

RETRIEVE_FACTS: ToolDefinition = ToolDefinition(
    name="retrieve_facts",
    description=(
        "Searches the stored knowledge about machines, assembly groups, parts and"
        " knowledge items by meaning and by spelling. Returns facts, each with its"
        " id, the id of the record it comes from and of the record it is about,"
        " and whether the index is complete. An empty list means nothing stored"
        " is close to the query. Use it for any question about stored knowledge,"
        " then get_record for the details of a record."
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


# TODO: register in create_harness_service once PgKnowledgeIndex.retrieve_facts is implemented and the API creates a KnowledgeIndex, then set index_complete from KnowledgeIndex.is_index_complete
# TODO: the harness could emit a citations event with the facts cited by <fact-cite> tags, keeping only ids a tool returned, I'm not sure about this r.n.
class RetrieveFactsTool(Tool):
    def __init__(self, retrieve: Callable[[str], Awaitable[Retrieval]]) -> None:
        self._retrieve = retrieve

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
        retrieval: Retrieval = await self._retrieve(query)
        return to_json(
            {
                "index_complete": None,
                "facts": [
                    {
                        "id": fact.id,
                        "record_id": fact.record_id,
                        "anchor_id": fact.anchor_id,
                        "text": fact.text,
                    }
                    for fact in retrieval.facts
                ],
            },
            fallback=str,
        ).decode()
