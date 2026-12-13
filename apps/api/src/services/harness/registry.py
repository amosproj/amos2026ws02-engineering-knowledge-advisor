from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from services import MAX_MESSAGE_CHARACTERS, ToolCall, ToolDefinition, ToolResultEvent
from services.json_types import JsonObject

UNKNOWN_TOOL: str = "Unknown tool: {name}"
TOOL_FAILED: str = "Tool {name} failed: {error}"
EMPTY_RESULT: str = "No result."
TRUNCATED: str = "\n[truncated]"


class ToolError(Exception):
    pass


@dataclass(frozen=True)
class Tool:
    definition: ToolDefinition
    run: Callable[[JsonObject], Awaitable[str]]
    instructions: str | None = None


class ToolRegistry:
    def __init__(self, tools: list[Tool] | None = None) -> None:
        self._tools: dict[str, Tool] = {
            tool.definition.name: tool for tool in tools or []
        }

    def definitions(self) -> list[ToolDefinition]:
        return [tool.definition for tool in self._tools.values()]

    def instructions(self) -> dict[str, str]:
        return {
            name: tool.instructions
            for name, tool in self._tools.items()
            if tool.instructions
        }

    async def run(self, call: ToolCall) -> ToolResultEvent:
        tool: Tool | None = self._tools.get(call.name)
        if tool is None:
            return ToolResultEvent(
                call_id=call.id,
                content=_fit(UNKNOWN_TOOL.format(name=call.name)),
                is_error=True,
            )
        try:
            content: str = await tool.run(call.arguments)
        except ToolError as exc:
            return ToolResultEvent(
                call_id=call.id,
                content=_fit(TOOL_FAILED.format(name=call.name, error=exc)),
                is_error=True,
            )
        return ToolResultEvent(call_id=call.id, content=_fit(content))


def _fit(content: str) -> str:
    if not content:
        return EMPTY_RESULT
    if len(content) <= MAX_MESSAGE_CHARACTERS:
        return content
    return content[: MAX_MESSAGE_CHARACTERS - len(TRUNCATED)] + TRUNCATED
