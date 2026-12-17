import pytest

from services import (
    Tool,
    ToolCall,
    ToolDefinition,
    ToolError,
    ToolRegistry,
    ToolResultEvent,
)
from services.harness.registry import DefaultToolRegistry
from services.json_types import JsonObject

SCHEMA: JsonObject = {"type": "object"}


class RegistryTestTool(Tool):
    _definition: ToolDefinition

    @property
    def definition(self) -> ToolDefinition:
        return self._definition

    @property
    def instructions(self) -> None:
        return None


class EchoTool(RegistryTestTool):
    _definition: ToolDefinition = ToolDefinition(
        name="echo", description="Repeats the text.", input_schema=SCHEMA
    )

    async def run(self, arguments: JsonObject) -> str:
        return str(arguments["text"])


class FailTool(RegistryTestTool):
    _definition: ToolDefinition = ToolDefinition(
        name="fail", description="Always fails.", input_schema=SCHEMA
    )

    async def run(self, arguments: JsonObject) -> str:
        raise ToolError("broken")


class CrashTool(RegistryTestTool):
    _definition: ToolDefinition = ToolDefinition(
        name="crash", description="Crashes.", input_schema=SCHEMA
    )

    async def run(self, arguments: JsonObject) -> str:
        raise RuntimeError("bug")


class HugeTool(RegistryTestTool):
    _definition: ToolDefinition = ToolDefinition(
        name="huge", description="Too long.", input_schema=SCHEMA
    )

    async def run(self, arguments: JsonObject) -> str:
        if arguments.get("fail"):
            raise ToolError("x" * 40_000)
        return "x" * 40_000


REGISTRY: ToolRegistry = DefaultToolRegistry(
    [EchoTool(), FailTool(), CrashTool(), HugeTool()]
)


@pytest.mark.anyio
async def test_registry_runs_tool_by_name() -> None:
    result: ToolResultEvent = await REGISTRY.run(
        ToolCall(id="call-1", name="echo", arguments={"text": "hello"})
    )

    assert result == ToolResultEvent(call_id="call-1", content="hello")


@pytest.mark.anyio
async def test_registry_returns_unknown_tool_as_error_result() -> None:
    result: ToolResultEvent = await REGISTRY.run(
        ToolCall(id="call-1", name="missing", arguments={})
    )

    assert result.is_error
    assert result.content == "Unknown tool: missing"


@pytest.mark.anyio
async def test_registry_returns_tool_failure_as_error_result() -> None:
    result: ToolResultEvent = await REGISTRY.run(
        ToolCall(id="call-1", name="fail", arguments={})
    )

    assert result.is_error
    assert result.content == "Tool fail failed: broken"


@pytest.mark.anyio
async def test_registry_lets_unexpected_failures_propagate() -> None:
    with pytest.raises(RuntimeError):
        await REGISTRY.run(ToolCall(id="call-1", name="crash", arguments={}))


def test_registry_lists_tool_definitions() -> None:
    assert [definition.name for definition in REGISTRY.definitions()] == [
        "echo",
        "fail",
        "crash",
        "huge",
    ]


@pytest.mark.anyio
@pytest.mark.parametrize("fail", [False, True])
async def test_registry_truncates_long_results_and_errors(fail: bool) -> None:
    result: ToolResultEvent = await REGISTRY.run(
        ToolCall(id="call-1", name="huge", arguments={"fail": fail})
    )

    assert result.is_error == fail
    assert len(result.content) == 32_000
    assert result.content.endswith("[truncated]")
