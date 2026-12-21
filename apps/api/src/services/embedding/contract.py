from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, Field

MODEL_NAME: str = "fastembed:{model_name}"
EMBED_PATH: str = "/embed"
HEALTH_PATH: str = "/health"
MAX_TEXTS_PER_REQUEST: int = 32


class EmbeddingKind(StrEnum):
    """What the texts are: stored passages, or a search query."""

    PASSAGE = "passage"
    QUERY = "query"


class EmbedRequest(BaseModel):
    texts: Annotated[list[str], Field(min_length=1, max_length=MAX_TEXTS_PER_REQUEST)]
    kind: EmbeddingKind


class EmbedResponse(BaseModel):
    vectors: list[list[float]]
