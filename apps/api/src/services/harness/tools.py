from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from services.harness.models import ToolResultEvent
from services.json_types import JsonObject
from services.llm.models import ToolCall, ToolDefinition

UNKNOWN_TOOL: str = "Unknown tool: {name}"
TOOL_FAILED: str = "Tool {name} failed: {error}"


class ToolError(Exception):
    pass


@dataclass(frozen=True)
class Tool:
    definition: ToolDefinition
    run: Callable[[JsonObject], Awaitable[str]]


class ToolRegistry:
    def __init__(self, tools: list[Tool] | None = None) -> None:
        self._tools: dict[str, Tool] = {
            tool.definition.name: tool for tool in tools or []
        }

    def definitions(self) -> list[ToolDefinition]:
        return [tool.definition for tool in self._tools.values()]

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
