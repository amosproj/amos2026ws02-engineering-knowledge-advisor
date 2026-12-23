from config.settings import LLMProviderName
from services.llm.providers.openai import OpenAIProvider


class MistralProvider(OpenAIProvider):
    name = LLMProviderName.MISTRAL
    default_base_url = "https://api.mistral.ai/v1"
