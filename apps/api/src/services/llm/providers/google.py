from uuid import uuid4

import httpx2

from services.llm.models import (
    AssistantMessage,
    ChatMessage,
    ChatRequest,
    ChatResponse,
    SystemMessage,
    TokenUsage,
    ToolCall,
    ToolMessage,
)
from services.llm.providers.base import HTTPProvider
from services.llm.providers.utils import model_path, supports_google_generate


class GoogleProvider(HTTPProvider):
    name = "google"
    default_base_url = "https://generativelanguage.googleapis.com/v1beta"

    def _url(self, model: str, action: str) -> str:
        return (
            f"{self._base_url(self.default_base_url)}/models/"
            f"{model_path(model)}:{action}"
        )

    def completions_url(self, model: str) -> str:
        del model
        raise NotImplementedError

    def _request_payload(self, request: ChatRequest, model: str) -> dict[str, object]:
        del model
        contents: list[dict[str, object]] = []
        system: list[str] = []
        parts: list[dict[str, object]] = []
        for message in request.messages:
            if isinstance(message, SystemMessage):
                system.append(message.content)
                continue
            role: str = "model" if message.role == "assistant" else "user"
            if not contents or contents[-1]["role"] != role:
                parts = []
                contents.append({"role": role, "parts": parts})
            parts.extend(self._parts(message))
        generation: dict[str, object] = {
            "maxOutputTokens": request.max_tokens,
            **self._options(
                frozenset(
                    {
                        "model",
                        "messages",
                        "stream",
                        "temperature",
                        "max_tokens",
                        "top_p",
                        "response_format",
                        "tools",
                    }
                )
            ),
        }
        if request.temperature is not None:
            generation["temperature"] = request.temperature
        if request.top_p is not None:
            generation["topP"] = request.top_p
        if request.response_format == "json_object":
            generation["responseMimeType"] = "application/json"
        payload: dict[str, object] = {
            "contents": contents,
            "generationConfig": generation,
        }
        if system:
            payload["systemInstruction"] = {"parts": [{"text": "\n\n".join(system)}]}
        if request.tools:
            payload["tools"] = [
                {
                    "functionDeclarations": [
                        {
                            "name": tool.name,
                            "description": tool.description,
                            "parametersJsonSchema": tool.input_schema,
                        }
                        for tool in request.tools
                    ]
                }
            ]
        return payload

    @staticmethod
    def _parts(message: ChatMessage) -> list[dict[str, object]]:
        if isinstance(message, ToolMessage):
            return [
                {
                    "functionResponse": {
                        "id": message.call_id,
                        "name": message.name,
                        "response": {
                            "error" if message.is_error else "result": message.content
                        },
                    }
                }
            ]
        parts: list[dict[str, object]] = (
            [{"text": message.content}] if message.content else []
        )
        if isinstance(message, AssistantMessage):
            for call in message.tool_calls:
                part: dict[str, object] = {
                    "functionCall": {
                        "id": call.id,
                        "name": call.name,
                        "args": call.arguments,
                    }
                }
                if call.signature is not None:
                    part["thoughtSignature"] = call.signature
                parts.append(part)
        return parts

    def completion_headers(self) -> dict[str, str]:
        return {}

    async def complete(self, request: ChatRequest, model: str) -> ChatResponse:
        response: httpx2.Response = await self._post(
            self._url(model, "generateContent"),
            request,
            model,
            params=self._api_key_params(),
        )
        return self._normalized_response(self._json(response), request, model)

    def _api_key_params(self) -> dict[str, str]:
        if self.config.api_key is None:
            return {}
        return {"key": self.config.api_key.get_secret_value()}

    def _normalized_response(
        self, data: dict[str, object], request: ChatRequest, model: str
    ) -> ChatResponse:
        del request
        candidates: object = data.get("candidates")
        candidate: object = (
            candidates[0] if isinstance(candidates, list) and candidates else None
        )
        content: object = (
            candidate.get("content") if isinstance(candidate, dict) else None
        )
        parts: object = content.get("parts") if isinstance(content, dict) else None
        tool_calls: list[ToolCall] = (
            [
                self._tool_call(
                    part["functionCall"].get("id"),
                    part["functionCall"].get("name"),
                    part["functionCall"].get("args", {}),
                    part.get("thoughtSignature"),
                )
                for part in parts
                if isinstance(part, dict) and isinstance(part.get("functionCall"), dict)
            ]
            if isinstance(parts, list)
            else []
        )
        return ChatResponse(
            provider=self.name,
            model=model,
            content=self._content(parts),
            tool_calls=tool_calls,
            finish_reason=self._call_finish_reason(
                candidate.get("finishReason") if isinstance(candidate, dict) else None,
                tool_calls,
            ),
            usage=self._google_usage(data.get("usageMetadata")),
            request_id=uuid4().hex,
        )

    @staticmethod
    def _google_usage(value: object) -> TokenUsage | None:
        if not isinstance(value, dict):
            return None
        prompt: object = value.get("promptTokenCount")
        completion: object = value.get("candidatesTokenCount")
        total: object = value.get("totalTokenCount")
        return TokenUsage(
            prompt_tokens=prompt if isinstance(prompt, int) else None,
            completion_tokens=completion if isinstance(completion, int) else None,
            total_tokens=total if isinstance(total, int) else None,
        )

    async def list_models(self) -> list[str]:
        response: httpx2.Response = await self._get(
            f"{self._base_url(self.default_base_url)}/models",
            params=self._api_key_params(),
        )
        data: dict[str, object] = self._json(response)
        models: object = data.get("models")
        return (
            sorted(
                item["name"].removeprefix("models/")
                for item in models
                if isinstance(item, dict)
                and isinstance(item.get("name"), str)
                and supports_google_generate(item)
            )
            if isinstance(models, list)
            else []
        )
