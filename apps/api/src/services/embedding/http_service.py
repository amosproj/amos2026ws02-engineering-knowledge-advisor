import httpx2
import numpy as np
from pydantic import ValidationError

from config.settings import get_schema_settings
from services import EmbeddingError, EmbeddingService
from services.embedding.contract import (
    EMBED_PATH,
    MAX_TEXTS_PER_REQUEST,
    EmbeddingKind,
    EmbedRequest,
    EmbedResponse,
)
from services.embedding_service import MODEL_NAME_PATTERN

ERROR_UNREACHABLE: str = "Embedding service at {url} is unreachable: {error}"
ERROR_STATUS: str = "Embedding service answered {status}: {body}"
ERROR_RESPONSE: str = (
    "Embedding service sent vectors of shape {shape} for {count} texts of"
    " {dimensions} dimensions"
)
ERROR_NOT_FINITE: str = "Embedding service sent vectors with values that are not finite"
MAX_ERROR_BODY_CHARACTERS: int = 200
TIMEOUT_SECONDS: float = 60


class HttpEmbeddingService(EmbeddingService):
    """Embeds texts with the embedding service, which holds the only loaded model."""

    def __init__(
        self,
        model_name: str,
        url: str,
        client: httpx2.AsyncClient | None = None,
    ) -> None:
        self.name: str = MODEL_NAME_PATTERN.format(model_name=model_name)
        self._url: str = url
        self._client: httpx2.AsyncClient = client or httpx2.AsyncClient(
            base_url=url, timeout=TIMEOUT_SECONDS
        )

    async def embed_texts(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.array([], dtype=np.float32)
        batches: list[np.ndarray] = [
            await self._embed(
                texts[start : start + MAX_TEXTS_PER_REQUEST], EmbeddingKind.PASSAGE
            )
            for start in range(0, len(texts), MAX_TEXTS_PER_REQUEST)
        ]
        return np.concatenate(batches)

    async def embed_query(self, query_text: str) -> np.ndarray:
        vectors: np.ndarray = await self._embed([query_text], EmbeddingKind.QUERY)
        return vectors[0]

    async def close(self) -> None:
        await self._client.aclose()

    async def _embed(self, texts: list[str], kind: EmbeddingKind) -> np.ndarray:
        request: EmbedRequest = EmbedRequest(texts=texts, kind=kind)
        try:
            response: httpx2.Response = await self._client.post(
                EMBED_PATH, json=request.model_dump(mode="json")
            )
        except httpx2.HTTPError as error:
            raise EmbeddingError(
                ERROR_UNREACHABLE.format(url=self._url, error=error)
            ) from error
        if response.is_error:
            raise EmbeddingError(
                ERROR_STATUS.format(
                    status=response.status_code,
                    body=response.text[:MAX_ERROR_BODY_CHARACTERS],
                )
            )
        try:
            embedded: EmbedResponse = EmbedResponse.model_validate_json(
                response.content
            )
        except ValidationError as error:
            raise EmbeddingError(str(error)) from error
        dimensions: int = get_schema_settings().embedding_dimensions
        try:
            vectors: np.ndarray = np.array(embedded.vectors, dtype=np.float32)
        except ValueError as error:
            raise EmbeddingError(str(error)) from error
        if vectors.shape != (len(texts), dimensions):
            raise EmbeddingError(
                ERROR_RESPONSE.format(
                    shape=vectors.shape, count=len(texts), dimensions=dimensions
                )
            )
        if not np.isfinite(vectors).all():
            raise EmbeddingError(ERROR_NOT_FINITE)
        return vectors
