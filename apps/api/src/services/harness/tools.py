from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from services.harness.models import ToolCall, ToolResultEvent
from services.json_types import JsonObject

UNKNOWN_TOOL: str = "Unknown tool: {name}"
TOOL_FAILED: str = "Tool {name} failed: {error}"


class ToolError(Exception):
    pass


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    input_schema: JsonObject
    run: Callable[[JsonObject], Awaitable[str]]


class ToolRegistry:
    def __init__(self, tools: list[Tool] | None = None) -> None:
        self._tools: dict[str, Tool] = {tool.name: tool for tool in tools or []}

    def definitions(self) -> list[Tool]:
        return list(self._tools.values())

    async def run(self, call: ToolCall) -> ToolResultEvent:
        tool: Tool | None = self._tools.get(call.name)
        if tool is None:
            return ToolResultEvent(
                call_id=call.id,
                content=UNKNOWN_TOOL.format(name=call.name),
                is_error=True,
            )
        try:
            content: str = await tool.run(call.arguments)
        except ToolError as exc:
            return ToolResultEvent(
                call_id=call.id,
                content=TOOL_FAILED.format(name=call.name, error=exc),
                is_error=True,
            )
        return ToolResultEvent(call_id=call.id, content=content)
