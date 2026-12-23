from collections.abc import Awaitable, Callable, Sequence

from pydantic_core import to_json

from services import MachineLookup, Tool, ToolDefinition
from services.harness.tools.common.names import (
    MACHINE_CARD_BLOCK,
    ToolArgument,
    ToolName,
)
from services.harness.tools.common.record_ids import RECORD_IDS_SCHEMA, parse_record_ids
from services.json_types import JsonObject, JsonValue
from services.records import Record

GET_MACHINES_INSTRUCTIONS: str = (
    "Present a machine with this fenced code block, one per machine:\n"
    f"```{MACHINE_CARD_BLOCK}\n"
    '{"id": "<machine id>", "summary": "Hydraulic press for deep-drawing sheet metal"}\n'
    "```\n"
    "The user sees a card instead of the block. It needs only the id and summary"
    " and loads the image, name, identifier and customer by itself, so do NOT"
    " mention these details in your text. Users do not know cards exist, so show"
    " one whenever seeing the machine helps.\n"
    "- summary: optional, at most 25 words in the user's language, what the machine"
    " does or why it fits, based only on tool results.\n"
    "When the user describes what a machine must fulfil:\n"
    f"1. Search each requirement with {ToolName.RETRIEVE_FACTS}, then pass the"
    f" record_id of the facts to {ToolName.GET_MACHINES} to see which machine each"
    " fact supports.\n"
    "2. Below each card, list every requirement as met, partly met, not met or"
    " unknown (no fact), with the stored value and its citation.\n"
    "3. Best match first, no match percentage. If none fits, say that no"
    " sufficiently similar machine is stored."
)

GET_MACHINES: ToolDefinition = ToolDefinition(
    name=ToolName.GET_MACHINES,
    description=(
        "Finds the machines that records of any kind belong to: machines,"
        " assembly groups, assembly instances, CAD files or knowledge items."
        " Returns each machine once with its id, name, identifier (project or"
        " serial number), customer, description, root_assembly_group_id when it"
        " has a CAD model, and record_ids, the requested ids that belong to it."
        " not_found lists ids that are unknown or belong to no machine. Use it to"
        " link facts to machines and before showing machine cards."
    ),
    input_schema={
        "type": "object",
        "properties": {ToolArgument.RECORD_IDS: RECORD_IDS_SCHEMA},
        "required": [ToolArgument.RECORD_IDS],
        "additionalProperties": False,
    },
)


class GetMachinesTool(Tool):
    def __init__(
        self,
        get_machines: Callable[[Sequence[str]], Awaitable[MachineLookup]],
        property_names: Sequence[str],
    ) -> None:
        """
        Args:
            get_machines: finds the machines of records.
            property_names: properties of a machine the result shows.
        """
        self._get_machines = get_machines
        self._property_names = property_names

    @property
    def definition(self) -> ToolDefinition:
        return GET_MACHINES

    @property
    def instructions(self) -> str:
        return GET_MACHINES_INSTRUCTIONS

    async def run(self, arguments: JsonObject) -> str:
        lookup: MachineLookup = await self._get_machines(parse_record_ids(arguments))
        result: JsonObject = {
            "machines": [
                _to_machine(
                    machine,
                    lookup.record_ids[machine.id],
                    lookup.root_assembly_group_ids.get(machine.id),
                    self._property_names,
                )
                for machine in lookup.machines
            ]
        }
        if lookup.not_found:
            result["not_found"] = list(lookup.not_found)
        return to_json(result, fallback=str).decode()


def _to_machine(
    record: Record,
    record_ids: Sequence[str],
    root_assembly_group_id: str | None,
    property_names: Sequence[str],
) -> JsonObject:
    machine: JsonObject = {"id": record.id}
    for field in property_names:
        value: JsonValue = record.graph.get(field)
        if value not in (None, ""):
            machine[field] = value
    if root_assembly_group_id is not None:
        machine["root_assembly_group_id"] = root_assembly_group_id
    machine["record_ids"] = list(record_ids)
    return machine
