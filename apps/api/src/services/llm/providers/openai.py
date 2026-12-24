import json
import re
from uuid import uuid4

from config.settings import LLMProviderName
from services import (
    AssistantMessage,
    ChatMessage,
    ChatRequest,
    ChatResponse,
    MessageRole,
    ProviderUnavailableError,
    ResponseFormat,
    ToolCall,
    ToolMessage,
)
from services.llm.providers.base import INVALID_RESPONSE, HTTPProvider

# These models reject function tools on chat completions unless reasoning is off.
_NO_REASONING_FOR_TOOLS: re.Pattern[str] = re.compile(r"gpt-(5\.\d|[6-9])")


class OpenAIProvider(HTTPProvider):
    name = LLMProviderName.OPENAI
    default_base_url = "https://api.openai.com/v1"

    def completions_url(self, model: str) -> str:
        del model
        return f"{self._base_url(self.default_base_url)}/chat/completions"

    def _request_payload(self, request: ChatRequest, model: str) -> dict[str, object]:
        max_tokens: int = (
            request.max_tokens
            if "max_tokens" in request.model_fields_set
            else self.default_max_tokens
        )
        payload: dict[str, object] = {
            "model": model,
            "messages": [self._message(message) for message in request.messages],
            "stream": False,
            "max_tokens": max_tokens,
            **self._options(),
        }
        if request.temperature is not None:
            payload["temperature"] = request.temperature
        if request.top_p is not None:
            payload["top_p"] = request.top_p
        if request.response_format == ResponseFormat.JSON_OBJECT:
            payload["response_format"] = {"type": "json_object"}
        if self.name == LLMProviderName.OPENAI:
            payload["max_completion_tokens"] = payload.pop("max_tokens")
        if request.tools:
            payload["tools"] = self._function_tools(request.tools)
            if self.name == LLMProviderName.OPENAI and _NO_REASONING_FOR_TOOLS.match(
                model
            ):
                payload["reasoning_effort"] = "none"
        return payload

    def _message(self, message: ChatMessage) -> dict[str, object]:
        if isinstance(message, ToolMessage):
            return {
                "role": MessageRole.TOOL,
                "tool_call_id": message.call_id,
                "content": message.content,
            }
        if isinstance(message, AssistantMessage) and message.tool_calls:
            return {
                "role": MessageRole.ASSISTANT,
                "content": message.content or None,
                "tool_calls": [
                    {
                        "id": call.id,
                        "type": "function",
                        "function": {
                            "name": call.name,
                            "arguments": json.dumps(call.arguments),
                        },
                    }
                    for call in message.tool_calls
                ],
            }
        return {"role": message.role, "content": message.content}

    def _normalized_response(self, data: dict[str, object], model: str) -> ChatResponse:
        choices: object = data.get("choices")
        choice: object = choices[0] if isinstance(choices, list) and choices else None
        if not isinstance(choice, dict) or not isinstance(choice.get("message"), dict):
            raise ProviderUnavailableError(INVALID_RESPONSE)
        message: dict[str, object] = choice["message"]
        tool_calls: list[ToolCall] = self._function_calls(message.get("tool_calls"))
        return ChatResponse(
            provider=self.name,
            model=model,
            content=self._content(message.get("content")),
            tool_calls=tool_calls,
            finish_reason=self._call_finish_reason(
                choice.get("finish_reason"), tool_calls
            ),
            usage=self._usage(data.get("usage")),
            request_id=self._string(data.get("id")) or uuid4().hex,
        )

    async def list_models(self) -> list[str]:
        data: dict[str, object] = self._json(
            await self._get(
                f"{self._base_url(self.default_base_url)}/models",
                self._auth_headers(),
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
