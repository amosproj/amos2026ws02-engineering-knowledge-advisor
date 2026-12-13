import pytest
from pydantic import ValidationError

from services.llm.models import (
    AssistantMessage,
    ChatRequest,
    ToolCall,
    ToolMessage,
    UserMessage,
)


def test_assistant_message_needs_content_or_tool_calls() -> None:
    with pytest.raises(ValidationError):
        AssistantMessage()


def test_assistant_message_accepts_tool_calls_without_content() -> None:
    message = AssistantMessage(
        tool_calls=[ToolCall(id="call-1", name="lookup", arguments={})]
    )

    assert message.content == ""


def test_chat_request_parses_messages_by_role() -> None:
    request: ChatRequest = ChatRequest.model_validate(
        {
            "messages": [
                {"role": "user", "content": "find pump"},
                {
                    "role": "assistant",
                    "tool_calls": [{"id": "call-1", "name": "lookup", "arguments": {}}],
                },
                {
                    "role": "tool",
                    "call_id": "call-1",
                    "name": "lookup",
                    "content": "pump P-100",
                },
            ]
        }
    )

    assert [type(message) for message in request.messages] == [
        UserMessage,
        AssistantMessage,
        ToolMessage,
    ]


def test_tool_message_needs_content() -> None:
    with pytest.raises(ValidationError):
        ToolMessage(call_id="call-1", name="lookup", content="")
