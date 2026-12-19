import json
from typing import cast

import pytest

from services import ToolCall, ToolRegistry
from services.harness.registry import DefaultToolRegistry
from services.harness.tools.get_record_tool import GetRecordTool
from services.json_types import JsonValue
from services.records import Record

RECORD: Record = Record(
    id="AG-IT-003",
    cls="AssemblyGroup",
    graph={"@type": "AssemblyGroup", "name": "Input tray", "definedIn": "M-1"},
    input={"name": "Input tray"},
    ontology_version="1",
)


async def get_record(record_id: str) -> Record | None:
    return RECORD if record_id == RECORD.id else None


REGISTRY: ToolRegistry = DefaultToolRegistry([GetRecordTool(get_record)])


@pytest.mark.anyio
async def test_get_record_returns_the_record_graph_with_its_id() -> None:
    result = await REGISTRY.run(
        ToolCall(id="call-1", name="get_record", arguments={"record_id": "AG-IT-003"})
    )

    assert not result.is_error
    assert json.loads(result.content) == {
        "@type": "AssemblyGroup",
        "name": "Input tray",
        "definedIn": "M-1",
        "@id": "AG-IT-003",
    }


@pytest.mark.anyio
async def test_get_record_serializes_unknown_values_with_the_fallback() -> None:
    class Unknown:
        def __str__(self) -> str:
            return "unknown-value"

    record: Record = Record(
        id="AG-IT-003",
        cls="AssemblyGroup",
        graph={"@type": "AssemblyGroup", "value": cast(JsonValue, Unknown())},
        input={},
        ontology_version="1",
    )

    async def get_record(record_id: str) -> Record | None:
        return record if record_id == record.id else None

    result: str = await GetRecordTool(get_record).run({"record_id": record.id})

    assert json.loads(result)["value"] == "unknown-value"


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("arguments", "content"),
    [
        ({"record_id": "AG-404"}, "Tool get_record failed: Record AG-404 not found"),
        ({}, "Tool get_record failed: record_id must be a non-empty string"),
        (
            {"record_id": 3},
            "Tool get_record failed: record_id must be a non-empty string",
        ),
    ],
)
async def test_get_record_reports_bad_ids_to_the_model(
    arguments: dict[str, object], content: str
) -> None:
    result = await REGISTRY.run(
        ToolCall.model_validate(
            {"id": "call-1", "name": "get_record", "arguments": arguments}
        )
    )

    assert result.is_error
    assert result.content == content


def test_get_record_is_registered() -> None:
    assert [tool.name for tool in REGISTRY.definitions()] == ["get_record"]
