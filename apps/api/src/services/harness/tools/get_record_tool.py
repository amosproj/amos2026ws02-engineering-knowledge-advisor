from collections.abc import Awaitable, Callable

from pydantic_core import to_json

from services import Tool, ToolDefinition, ToolError
from services.json_types import JsonObject, JsonValue
from services.ograg.ontology.names import JSONLD_ID
from services.records import Record

GET_RECORD_INSTRUCTIONS: str = (
    "Follow the ids of linked records when they matter to the question."
)
INVALID_RECORD_ID: str = "record_id must be a non-empty string"
RECORD_NOT_FOUND: str = "Record {record_id} not found"

GET_RECORD: ToolDefinition = ToolDefinition(
    name="get_record",
    description=(
        "Returns a stored record as JSON-LD by its exact id: a machine, an assembly"
        " group, a part or a knowledge item, with the ids of the records it links"
        " to. Use ids the user mentions or ids linked from another record. It does"
        " not return the knowledge about a record, use get_knowledge for that."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "record_id": {
                "type": "string",
                "description": "Record id, copied exactly. A name is not an id.",
            }
        },
        "required": ["record_id"],
        "additionalProperties": False,
    },
)


class GetRecordTool(Tool):
    def __init__(self, get_record: Callable[[str], Awaitable[Record | None]]) -> None:
        self._get_record = get_record

    @property
    def definition(self) -> ToolDefinition:
        return GET_RECORD

    @property
    def instructions(self) -> str:
        return GET_RECORD_INSTRUCTIONS

    async def run(self, arguments: JsonObject) -> str:
        record_id: JsonValue = arguments.get("record_id")
        if not isinstance(record_id, str) or not record_id:
            raise ToolError(INVALID_RECORD_ID)
        record: Record | None = await self._get_record(record_id)
        if record is None:
            raise ToolError(RECORD_NOT_FOUND.format(record_id=record_id))
        return to_json({**record.graph, JSONLD_ID: record.id}, fallback=str).decode()
