# LLM integration

The backend talks to LLM providers through one provider-independent internal
service, `LLMService`. It is not exposed as a chat endpoint: the agent harness
(`services/harness`) uses it in process and streams its answers at
`/api/v1/llm/answers`. Application code uses `LLMService` and normalized Pydantic
models; provider SDK types are not part of the API. Provider communication uses the provider HTTP APIs
through the backend's shared async HTTP client.

## Architecture

- `services/llm/models.py` defines validated chat, usage, response, and provider
  metadata models.
- `services/llm/providers.py` adapts OpenAI, Anthropic, Google Gemini, Mistral,
  Ollama, Azure OpenAI, and Hetzner Inference HTTP APIs to the `LLMProvider`
  protocol.
- `services/llm/service.py` resolves enabled providers and models and provides
  resolve, completion, and model-list operations. Provider requests are not
  streamed: the harness streams its own events instead.
- `services/harness` is the agent harness: it builds the conversation, calls
  `LLMService`, and yields typed events. Its `ToolRegistry` holds the tools the
  model will be able to call; tool calling is not wired to the providers yet, so
  the harness does not emit `tool_call` or `tool_result` events yet.
- `api/router_llm.py` exposes the harness and the provider list through FastAPI
  and encodes harness events as Server-Sent Events (SSE).
- Provider settings use `SecretStr`, and credentials are only used by the backend.
  Prompts and credentials are not logged.
- Docker Compose passes LLM credentials only to the API service, not migration or
  CAD-worker containers.

Provider adapters are enabled individually and can be used simultaneously. The
answers endpoint always takes the provider and the model from the request.
`LLM_DEFAULT_PROVIDER` is optional.

## Configuration

All settings use the existing `API_` environment prefix. Provider-specific values
are nested with `__`:

| Provider          | Environment variables                                                                                                                                                                                               |
| ----------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| OpenAI            | `API_LLM_OPENAI__ENABLED`, `API_LLM_OPENAI__API_KEY`, `API_LLM_OPENAI__BASE_URL`, `API_LLM_OPENAI__DEFAULT_MODEL`, `API_LLM_OPENAI__MODELS`, `API_LLM_OPENAI__TIMEOUT_SECONDS`, `API_LLM_OPENAI__OPTIONS`                                     |
| Anthropic         | `API_LLM_ANTHROPIC__ENABLED`, `API_LLM_ANTHROPIC__API_KEY`, `API_LLM_ANTHROPIC__BASE_URL`, `API_LLM_ANTHROPIC__DEFAULT_MODEL`, `API_LLM_ANTHROPIC__MODELS`, `API_LLM_ANTHROPIC__TIMEOUT_SECONDS`, `API_LLM_ANTHROPIC__OPTIONS`                   |
| Google Gemini     | `API_LLM_GOOGLE__ENABLED`, `API_LLM_GOOGLE__API_KEY`, `API_LLM_GOOGLE__BASE_URL`, `API_LLM_GOOGLE__DEFAULT_MODEL`, `API_LLM_GOOGLE__MODELS`, `API_LLM_GOOGLE__TIMEOUT_SECONDS`, `API_LLM_GOOGLE__OPTIONS`                                     |
| Mistral           | `API_LLM_MISTRAL__ENABLED`, `API_LLM_MISTRAL__API_KEY`, `API_LLM_MISTRAL__BASE_URL`, `API_LLM_MISTRAL__DEFAULT_MODEL`, `API_LLM_MISTRAL__MODELS`, `API_LLM_MISTRAL__TIMEOUT_SECONDS`, `API_LLM_MISTRAL__OPTIONS`                               |
| Ollama            | `API_LLM_OLLAMA__ENABLED`, `API_LLM_OLLAMA__BASE_URL`, `API_LLM_OLLAMA__DEFAULT_MODEL`, `API_LLM_OLLAMA__MODELS`, `API_LLM_OLLAMA__TIMEOUT_SECONDS`, `API_LLM_OLLAMA__OPTIONS`                                                                |
| Azure OpenAI      | `API_LLM_AZURE_OPENAI__ENABLED`, `API_LLM_AZURE_OPENAI__API_KEY`, `API_LLM_AZURE_OPENAI__BASE_URL`, `API_LLM_AZURE_OPENAI__DEFAULT_MODEL`, `API_LLM_AZURE_OPENAI__MODELS`, `API_LLM_AZURE_OPENAI__TIMEOUT_SECONDS`, `API_LLM_AZURE_OPENAI__OPTIONS` |
| Hetzner Inference | `API_LLM_HETZNER__ENABLED`, `API_LLM_HETZNER__API_KEY`, `API_LLM_HETZNER__BASE_URL`, `API_LLM_HETZNER__DEFAULT_MODEL`, `API_LLM_HETZNER__MODELS`, `API_LLM_HETZNER__TIMEOUT_SECONDS`, `API_LLM_HETZNER__OPTIONS`                               |

Set `API_LLM_DEFAULT_PROVIDER` to a supported, enabled provider to use it when
internal code calls `LLMService` without a provider. The provider
`DEFAULT_MODEL` is the fallback when internal code omits the model, and it marks
the default in `GET /llm/providers`. Standard provider base URLs are used if `BASE_URL` is
omitted, except Azure OpenAI, which requires its resource URL. Ollama does not
require an API key. `OPTIONS` accepts a JSON object of provider-specific options;
Azure's `api_version` option defaults to `2024-10-21`.
`MODELS` accepts a JSON array of additional model identifiers. Chat requests may
use only the provider's `DEFAULT_MODEL` or a model listed in `MODELS`. For example:

```dotenv
API_LLM_HETZNER__DEFAULT_MODEL=Qwen/Qwen3.6-35B-A3B-FP8
API_LLM_HETZNER__MODELS=["Qwen3.8-27B"]
```

Hetzner defaults to `https://inference.hetzner.com/api/v1` and uses a bearer
token. Its model list is queried from the provider's `/models` endpoint.

Hetzner describes Inference as experimental and does not guarantee availability
or performance; it is not intended for production environments. Review
[Hetzner's Inference documentation](https://docs.hetzner.com/general/company-and-policy/experiments/inference/)
and applicable model licenses before use. The provider currently documents
`Qwen/Qwen3.6-35B-A3B-FP8` and `Qwen3.8-27B`, but the live `/models` response is
the definitive list and can change.

When the API runs in Docker Desktop on Windows or macOS and Ollama runs directly
on the host, set `API_LLM_OLLAMA__BASE_URL=http://host.docker.internal:11434`.
`localhost` inside the API container refers to that container, not the host. On
Linux, use a reachable Ollama service/container hostname or configure a host
gateway explicitly.

For example, configure OpenAI with:

```dotenv
API_LLM_DEFAULT_PROVIDER=openai
API_LLM_OPENAI__ENABLED=true
API_LLM_OPENAI__API_KEY=<secret-from-your-secret-store>
API_LLM_OPENAI__DEFAULT_MODEL=gpt-4o-mini
```

To configure Google Gemini instead, set its API key, model, and optionally make
it the default provider:

```dotenv
API_LLM_DEFAULT_PROVIDER=google
API_LLM_GOOGLE__ENABLED=true
API_LLM_GOOGLE__API_KEY=<secret-from-your-secret-store>
API_LLM_GOOGLE__DEFAULT_MODEL=gemini-2.0-flash
```

To use Hetzner instead, set its token and model and select it as the default:

```dotenv
API_LLM_DEFAULT_PROVIDER=hetzner
API_LLM_HETZNER__ENABLED=true
API_LLM_HETZNER__API_KEY=<secret-from-your-secret-store>
API_LLM_HETZNER__DEFAULT_MODEL=Qwen/Qwen3.6-35B-A3B-FP8
```

Never put production API keys in `.env.example`, source control, or client-side
configuration. Use deployment secrets and inject them as environment variables.

## Endpoints

All routes are under `/api/v1`:

| Method and path      | Behavior                                                                                |
| -------------------- | --------------------------------------------------------------------------------------- |
| `POST /llm/answers`  | Answer a chat message with the agent harness and stream its events as SSE               |
| `GET /llm/providers` | Return enabled providers with default and enabled models, plus default-provider status |

The providers endpoint only lists providers that have a configured
`DEFAULT_MODEL` and at least one enabled model. It returns models configured
through `DEFAULT_MODEL` and `MODELS` without querying provider catalogs. Each
entry includes `default_model` and `is_default_provider`.

```json
[
  {
    "provider": "google",
    "default_model": "gemini-3.6-flash",
    "is_default_provider": true,
    "enabled_models": ["gemini-3.6-flash", "gemini-3.8-flash"]
  }
]
```

An answer request has a `message` (up to 32,000 characters), a `provider` and a
`model`. All three are required. The provider must be enabled and the model must
be one of its enabled models: otherwise the request fails with a problem response
before the stream starts.

```sh
curl -N http://localhost:8080/api/v1/llm/answers \
  -H "Content-Type: application/json" \
  -d '{
    "message": "Explain a gear train.",
    "provider": "ollama",
    "model": "llama3.1:latest"
  }'
```

For Ollama, make sure the model is installed first, for example with
`ollama pull llama3.1`.

Each stream event is named after its type, and its data is a JSON object with
the same `type`:

| Event         | Data                                                                    |
| ------------- | ----------------------------------------------------------------------- |
| `text`        | `content`: the text the model answered in one step                      |
| `tool_call`   | `call`: `id`, `name` and `arguments` of a tool the model runs           |
| `tool_result` | `call_id`, `content` and `is_error` of a finished tool call             |
| `done`        | `provider`, `model`, `finish_reason` and `usage`: the answer is complete |
| `error`       | `code` and `detail`: the answer failed after the stream started         |

A stream ends with exactly one `done` or `error` event. Disconnecting the client
cancels the running provider request. Finish reasons are normalized to `stop`, `length`,
`content_filter`, or `tool_calls` when recognized; unknown values are lowercased
and preserved.

## Errors and reliability

Errors before the stream starts follow the application's RFC 9457
`application/problem+json` format and include an `errorCode` extension:
`invalid_provider`, `provider_disabled`, `unsupported_model`, or a request
validation error.

Failures after the stream starts are sent as an `error` event. Its `code` is one
of `provider_authentication_failed`, `provider_rate_limited`, `provider_timeout`,
`provider_unavailable`, `invalid_llm_request`,
`context_length_exceeded`, or `harness_failed` for an unexpected failure, which is
logged. Upstream messages and credentials are not returned.

Provider timeouts are configurable. Automatic retries are intentionally not
performed for generation requests: replaying a timed-out request can generate
duplicate work and charges. The application currently has no authentication or
rate-limiting middleware; the LLM routes inherit that existing API behavior.
Deploy behind the application's trusted access boundary and apply rate limits
before exposing these routes to untrusted clients.

## Adding a provider

1. Implement `LLMProvider` in `services/llm/providers.py`, normalizing completion,
   model-list, and upstream errors to the existing LLM models.
2. Add its `LLMProviderSettings` field and name mapping in `Settings`.
3. Register its adapter in `_PROVIDER_TYPES` in `services/llm/service.py`.
4. Add mocked HTTP tests for request mapping, normalization, errors,
   and model listing. Do not call provider services in automated tests.

The application depends only on `LLMService` and normalized model types; endpoint
and business logic do not depend on provider-specific APIs.
