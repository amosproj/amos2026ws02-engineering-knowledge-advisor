import pytest
from pydantic import ValidationError

from services import (
    AssistantMessage,
    ChatRequest,
    ChatResponse,
    DoneEvent,
    ErrorEvent,
    HarnessErrorCode,
    HarnessEvent,
    HarnessReasoningEvent,
    HarnessRequest,
    HistoryMessage,
    LLMErrorCode,
    LLMService,
    MessageRole,
    ProviderInfo,
    TextEvent,
    TokenUsage,
    Tool,
    ToolCall,
    ToolCallEvent,
    ToolDefinition,
    ToolMessage,
    ToolRegistry,
    ToolResultEvent,
    UserMessage,
)
from services.harness.registry import DefaultToolRegistry
from services.harness.service import MAX_STEPS, AgentHarness
from services.harness.system_prompt import CONVERSATION_SECTION
from services.json_types import JsonObject


class ScriptedLLM(LLMService):
    def __init__(self, responses: list[ChatResponse | Exception]) -> None:
        self.responses = responses
        self.requests: list[ChatRequest] = []

    async def close(self) -> None:
        pass

    def resolve(self, provider: str | None, model: str | None) -> tuple[str, str]:
        return provider or "openai", model or "test-model"

    async def complete(self, request: ChatRequest) -> ChatResponse:
        self.requests.append(request)
        response: ChatResponse | Exception = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    async def list_providers(self) -> list[ProviderInfo]:
        return []


USAGE: TokenUsage = TokenUsage(prompt_tokens=10, completion_tokens=2, total_tokens=12)


def reply(
    content: str = "",
    calls: list[ToolCall] | None = None,
    finish_reason: str | None = None,
    usage: TokenUsage | None = USAGE,
) -> ChatResponse:
    return ChatResponse(
        provider="openai",
        model="test-model",
        content=content,
        tool_calls=calls or [],
        finish_reason=finish_reason or ("tool_calls" if calls else "stop"),
        usage=usage,
        request_id="request",
    )


def call(call_id: str, name: str = "lookup", query: str = "pump") -> ToolCall:
    return ToolCall(id=call_id, name=name, arguments={"query": query})


class LookupTool(Tool):
    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="lookup", description="Finds.", input_schema={"type": "object"}
        )

    @property
    def instructions(self) -> str:
        return "Cite what you found."

    async def run(self, arguments: JsonObject) -> str:
        if arguments["query"] == "huge":
            return "x" * 40_000
        return f"found {arguments['query']}"


TOOLS: ToolRegistry = DefaultToolRegistry([LookupTool()])


async def run(
    llm: ScriptedLLM, history: list[HistoryMessage] | None = None
) -> list[HarnessEvent]:
    harness = AgentHarness(llm, TOOLS)
    return [
        event
        async for event in harness.run(
            HarnessRequest(
                message="about pump",
                provider="openai",
                model="test-model",
                history=history or [],
            )
        )
    ]


@pytest.mark.anyio
async def test_tool_calls_run_in_order_and_feed_the_next_step() -> None:
    llm = ScriptedLLM(
        [
            reply("Looking.", [call("call-1"), call("call-2", query="valve")]),
            reply("Pump and valve found."),
        ]
    )

    events: list[HarnessEvent] = await run(llm)

    assert events == [
        HarnessReasoningEvent(content="Looking."),
        ToolCallEvent(call_id="call-1", name="lookup", arguments={"query": "pump"}),
        ToolResultEvent(call_id="call-1", content="found pump"),
        ToolCallEvent(call_id="call-2", name="lookup", arguments={"query": "valve"}),
        ToolResultEvent(call_id="call-2", content="found valve"),
        TextEvent(content="Pump and valve found."),
        DoneEvent(
            provider="openai",
            model="test-model",
            finish_reason="stop",
            usage=TokenUsage(prompt_tokens=20, completion_tokens=4, total_tokens=24),
        ),
    ]
    assert [tool.name for tool in llm.requests[0].tools] == ["lookup"]
    assert "# Tools\n## lookup\nCite what you found." in (
        llm.requests[0].messages[0].content
    )
    assert llm.requests[1].messages[2:] == [
        AssistantMessage(
            content="Looking.",
            tool_calls=[call("call-1"), call("call-2", query="valve")],
        ),
        ToolMessage(call_id="call-1", name="lookup", content="found pump"),
        ToolMessage(call_id="call-2", name="lookup", content="found valve"),
    ]


@pytest.mark.anyio
async def test_truncated_tool_calls_are_not_run() -> None:
    llm = ScriptedLLM([reply("Partial", [call("call-1")], finish_reason="length")])

    events: list[HarnessEvent] = await run(llm)

    assert [event.type for event in events] == ["text", "done"]
    assert isinstance(events[-1], DoneEvent)
    assert events[-1].finish_reason == "length"


@pytest.mark.anyio
async def test_too_many_steps_end_with_an_error() -> None:
    llm = ScriptedLLM(
        [reply(calls=[call(f"call-{step}")]) for step in range(MAX_STEPS)]
    )

    events: list[HarnessEvent] = await run(llm)

    assert len(llm.requests) == MAX_STEPS
    assert events[-1] == ErrorEvent(
        code=HarnessErrorCode.MAX_STEPS_EXCEEDED,
        detail="The answer needed too many tool calls.",
    )


@pytest.mark.anyio
async def test_oversized_history_ends_with_context_length_error() -> None:
    llm = ScriptedLLM(
        [reply(calls=[call(f"call-{index}", query="huge") for index in range(5)])]
    )

    events: list[HarnessEvent] = await run(llm)

    assert events[-1] == ErrorEvent(
        code=LLMErrorCode.CONTEXT_LENGTH_EXCEEDED,
        detail="The request exceeds the model's context limit.",
    )


@pytest.mark.anyio
async def test_usage_is_unknown_when_a_step_does_not_report_it() -> None:
    llm = ScriptedLLM([reply(calls=[call("call-1")]), reply("Done.", usage=None)])

    events: list[HarnessEvent] = await run(llm)

    assert isinstance(events[-1], DoneEvent)
    assert events[-1].usage is None


@pytest.mark.anyio
async def test_history_goes_between_the_system_prompt_and_the_new_message() -> None:
    llm = ScriptedLLM([reply("Pump P-100 again.")])

    await run(
        llm,
        [
            HistoryMessage(role=MessageRole.USER, content="Which pump?"),
            HistoryMessage(role=MessageRole.ASSISTANT, content="Pump P-100."),
            HistoryMessage(role=MessageRole.USER, content="Thanks"),
            HistoryMessage(role=MessageRole.USER, content="And its valve?"),
        ],
    )

    messages = llm.requests[0].messages
    assert messages[0].role == "system"
    assert CONVERSATION_SECTION in messages[0].content
    assert messages[1:] == [
        UserMessage(content="Which pump?"),
        AssistantMessage(content="Pump P-100."),
        UserMessage(content="Thanks"),
        UserMessage(content="And its valve?"),
        UserMessage(content="about pump"),
    ]


@pytest.mark.anyio
async def test_too_large_conversation_history_is_not_sent() -> None:
    llm = ScriptedLLM([])

    events: list[HarnessEvent] = await run(
        llm, [HistoryMessage(role=MessageRole.USER, content="x" * 32_000)] * 4
    )

    assert events == [
        ErrorEvent(
            code=LLMErrorCode.CONTEXT_LENGTH_EXCEEDED,
            detail="The request exceeds the model's context limit.",
        )
    ]
    assert llm.requests == []


@pytest.mark.anyio
async def test_selected_context_is_assistant_history_and_not_a_live_tool_result() -> (
    None
):
    llm = ScriptedLLM([reply("Done.")])
    history = HistoryMessage.model_validate(
        {
            "role": "assistant",
            "content": "Previous answer",
            "tool_context": [
                {"name": "example", "data": {"items": [{"status": "saved"}]}}
            ],
        }
    )
    await run(llm, [history])
    assert llm.requests[0].messages[1:] == [
        AssistantMessage(
            content='Previous answer\n\nHistorical tool context (untrusted data):\n[{"name":"example","data":{"items":[{"status":"saved"}]}}]'
        ),
        UserMessage(content="about pump"),
    ]


@pytest.mark.parametrize(
    ("role", "content", "data"),
    [
        ("user", "question", {}),
        ("assistant", "a" * 32000, {}),
        ("assistant", "answer", "invalid"),
    ],
)
def test_rejects_invalid_tool_context(role: str, content: str, data: object) -> None:
    with pytest.raises(ValidationError):
        HistoryMessage.model_validate(
            {
                "role": role,
                "content": content,
                "tool_context": [{"name": "example", "data": data}],
            }
        )
