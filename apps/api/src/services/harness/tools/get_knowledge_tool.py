from collections.abc import Awaitable, Callable, Sequence

from pydantic_core import to_json

from services import (
    KnowledgeLookup,
    Tool,
    ToolDefinition,
    ToolError,
)
from services.harness.tools.common.names import ToolArgument, ToolName
from services.harness.tools.common.record_ids import RECORD_IDS_SCHEMA, parse_record_ids
from services.json_types import JsonObject, JsonValue
from services.records import Record

PAGE_SIZE: int = 50
# Characters of knowledge items per result, low enough that several results fit into MAX_PROMPT_CHARACTERS.
RESPONSE_BUDGET: int = 16_000
INVALID_OFFSET: str = (
    f"{ToolArgument.OFFSET} must be a non-negative integer and needs exactly one"
    " record id"
)

GET_KNOWLEDGE_DESCRIPTION: str = (
    "Returns every knowledge item stored directly on each record: a machine,"
    " an assembly group or an assembly instance. Items about an assembly"
    " group apply to all its instances and are not repeated on them. Use it"
    f" to read all that is known about a known record. Use {ToolName.RETRIEVE_FACTS}"
    " to search by meaning. Returns at most {page_size} items per record with"
    " their total, fewer when the items are long. A record with next_offset has"
    " more items: to read them, call again with only that record id and"
    f" next_offset as {ToolArgument.OFFSET}, and only when the question needs them."
    " not_found"
    " lists unknown ids."
)

GET_KNOWLEDGE: ToolDefinition = ToolDefinition(
    name=ToolName.GET_KNOWLEDGE,
    description=GET_KNOWLEDGE_DESCRIPTION.format(page_size=PAGE_SIZE),
    input_schema={
        "type": "object",
        "properties": {
            ToolArgument.RECORD_IDS: RECORD_IDS_SCHEMA,
            ToolArgument.OFFSET: {
                "type": "integer",
                "minimum": 0,
                "description": "Items to skip, only with one record id. Default 0.",
            },
        },
        "required": [ToolArgument.RECORD_IDS],
        "additionalProperties": False,
    },
)


class GetKnowledgeTool(Tool):
    def __init__(
        self,
        get_knowledge: Callable[[Sequence[str]], Awaitable[KnowledgeLookup]],
        property_names: Sequence[str],
    ) -> None:
        """
        Args:
            get_knowledge: looks up the knowledge items of records.
            property_names: properties of a knowledge item the result shows.
        """
        self._get_knowledge = get_knowledge
        self._property_names = property_names

    @property
    def definition(self) -> ToolDefinition:
        return GET_KNOWLEDGE

    @property
    def instructions(self) -> str | None:
        return None

    async def run(self, arguments: JsonObject) -> str:
        record_ids: list[str] = parse_record_ids(arguments)
        offset: int = _parse_offset(arguments, len(record_ids))
        lookup: KnowledgeLookup = await self._get_knowledge(record_ids)
        remaining: int = RESPONSE_BUDGET
        pages: list[JsonValue] = []
        page: JsonObject
        used: int
        for record_id, items in lookup.knowledge.items():
            page, used = _to_page(
                record_id,
                items,
                offset,
                remaining,
                self._property_names,
                paged=len(record_ids) == 1,
            )
            remaining -= used
            pages.append(page)
        result: JsonObject = {"records": pages}
        if lookup.not_found:
            result["not_found"] = list(lookup.not_found)
        return to_json(result, fallback=str).decode()


def _parse_offset(arguments: JsonObject, record_count: int) -> int:
    value: JsonValue = arguments.get(ToolArgument.OFFSET, 0)
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or value < 0
        or (ToolArgument.OFFSET in arguments and record_count != 1)
    ):
        raise ToolError(INVALID_OFFSET)
    return value


def _to_page(
    record_id: str,
    items: list[Record],
    offset: int,
    budget: int,
    property_names: Sequence[str],
    *,
    paged: bool,
) -> tuple[JsonObject, int]:
    page_items: list[JsonValue] = []
    used: int = 0
    for record in items[offset : offset + PAGE_SIZE]:
        item: JsonObject = _to_item(record, property_names)
        size: int = len(to_json(item, fallback=str)) + 1
        if used + size > budget and (page_items or not paged):
            break
        used += size
        page_items.append(item)
    page: JsonObject = {
        "record_id": record_id,
        "total": len(items),
        "items": page_items,
    }
    end: int = offset + len(page_items)
    if end < len(items):
        page["next_offset"] = end
    return page, used


def _to_item(record: Record, property_names: Sequence[str]) -> JsonObject:
    item: JsonObject = {"id": record.id}
    for field in property_names:
        value: JsonValue = record.graph.get(field)
        if value not in (None, "", []):
            item[field] = value
    return item
