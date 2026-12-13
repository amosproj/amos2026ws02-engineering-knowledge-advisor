import pytest

from services.harness.models import ToolCall, ToolResultEvent
from services.harness.tools import Tool, ToolError, ToolRegistry
from services.json_types import JsonObject


async def echo(arguments: JsonObject) -> str:
    return str(arguments["text"])


async def fail(arguments: JsonObject) -> str:
    raise ToolError("broken")


async def crash(arguments: JsonObject) -> str:
    raise RuntimeError("bug")


REGISTRY: ToolRegistry = ToolRegistry(
    [
        Tool("echo", "Repeats the text.", {"type": "object"}, echo),
        Tool("fail", "Always fails.", {"type": "object"}, fail),
        Tool("crash", "Crashes.", {"type": "object"}, crash),
    ]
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
