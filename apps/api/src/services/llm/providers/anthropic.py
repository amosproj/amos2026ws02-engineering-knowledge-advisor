from uuid import uuid4

from config.settings import LLMProviderName
from services import (
    AssistantMessage,
    ChatMessage,
    ChatRequest,
    ChatResponse,
    MessageRole,
    ResponseFormat,
    SystemMessage,
    ToolCall,
    ToolMessage,
)
from services.llm.providers.base import HTTPProvider


class AnthropicProvider(HTTPProvider):
    name = LLMProviderName.ANTHROPIC
    default_base_url = "https://api.anthropic.com/v1"

    def completions_url(self, model: str) -> str:
        del model
        return f"{self._base_url(self.default_base_url)}/messages"

    def completion_headers(self) -> dict[str, str]:
        headers: dict[str, str] = {"anthropic-version": "2023-06-01"}
        if self.config.api_key is not None:
            headers["x-api-key"] = self.config.api_key.get_secret_value()
        return headers

    def _request_payload(self, request: ChatRequest, model: str) -> dict[str, object]:
        messages: list[dict[str, object]] = []
        blocks: list[dict[str, object]] = []
        system: list[str] = []
        for message in request.messages:
            if isinstance(message, SystemMessage):
                system.append(message.content)
                continue
            role: MessageRole = (
                MessageRole.ASSISTANT
                if message.role == MessageRole.ASSISTANT
                else MessageRole.USER
            )
            if not messages or messages[-1]["role"] != role:
                blocks = []
                messages.append({"role": role, "content": blocks})
            blocks.extend(self._blocks(message))
            blocks.sort(key=lambda block: block["type"] != "tool_result")
        payload: dict[str, object] = {
            "model": model,
            "messages": messages,
            "max_tokens": request.max_tokens,
            "stream": False,
            **self._options(),
        }
        if system:
            payload["system"] = "\n\n".join(system)
        if request.temperature is not None:
            payload["temperature"] = request.temperature
        if request.top_p is not None:
            payload["top_p"] = request.top_p
        if request.response_format == ResponseFormat.JSON_OBJECT:
            payload["output_config"] = {"format": {"type": "json"}}
        if request.tools:
            payload["tools"] = [
                {
                    "name": tool.name,
                    "description": tool.description,
                    "input_schema": tool.input_schema,
                }
                for tool in request.tools
            ]
        return payload

    @staticmethod
    def _blocks(message: ChatMessage) -> list[dict[str, object]]:
        if isinstance(message, ToolMessage):
            return [
                {
                    "type": "tool_result",
                    "tool_use_id": message.call_id,
                    "content": message.content,
                    "is_error": message.is_error,
                }
            ]
        blocks: list[dict[str, object]] = (
            [{"type": "text", "text": message.content}] if message.content else []
        )
        if isinstance(message, AssistantMessage):
            blocks.extend(
                {
                    "type": "tool_use",
                    "id": call.id,
                    "name": call.name,
                    "input": call.arguments,
                }
                for call in message.tool_calls
            )
        return blocks

    def _normalized_response(self, data: dict[str, object], model: str) -> ChatResponse:
        content: object = data.get("content")
        tool_calls: list[ToolCall] = (
            [
                self._tool_call(block.get("id"), block.get("name"), block.get("input"))
                for block in content
                if isinstance(block, dict) and block.get("type") == "tool_use"
            ]
            if isinstance(content, list)
            else []
        )
        return ChatResponse(
            provider=self.name,
            model=model,
            content=self._content(content),
            tool_calls=tool_calls,
            finish_reason=self._call_finish_reason(data.get("stop_reason"), tool_calls),
            usage=self._usage(data.get("usage")),
            request_id=self._string(data.get("id")) or uuid4().hex,
        )

    async def list_models(self) -> list[str]:
        data: dict[str, object] = self._json(
            await self._get(
                f"{self._base_url(self.default_base_url)}/models",
                self.completion_headers(),
                {"limit": "100"},
            )
        )
        models: object = data.get("data")
        return (
            sorted(
                item["id"]
                for item in models
                if isinstance(item, dict) and isinstance(item.get("id"), str)
            )
            if isinstance(models, list)
            else []
        )
