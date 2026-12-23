from services import ToolError
from services.json_types import JsonObject, JsonValue

MAX_RECORD_IDS: int = 20
INVALID_RECORD_IDS: str = "record_ids must be a list of 1 to {max} non-empty record ids"

RECORD_IDS_SCHEMA: JsonObject = {
    "type": "array",
    "items": {"type": "string", "minLength": 1},
    "minItems": 1,
    "maxItems": MAX_RECORD_IDS,
    "description": "Record ids, copied exactly. A name is not an id.",
}


def parse_record_ids(arguments: JsonObject) -> list[str]:
    value: JsonValue = arguments.get("record_ids")
    if (
        not isinstance(value, list)
        or not 0 < len(value) <= MAX_RECORD_IDS
        or not all(isinstance(item, str) and item for item in value)
    ):
        raise ToolError(INVALID_RECORD_IDS.format(max=MAX_RECORD_IDS))
    return list(dict.fromkeys(item for item in value if isinstance(item, str)))
