import asyncio

import numpy as np
from fastapi import FastAPI

from services import EmbeddingService
from services.embedding.contract import (
    EMBED_PATH,
    HEALTH_PATH,
    EmbeddingKind,
    EmbedRequest,
    EmbedResponse,
)

TITLE: str = "Embedding service"


def create_app(embeddings: EmbeddingService) -> FastAPI:
    """The embedding service on a loaded model. Requests run one at a time, in order of arrival."""
    app: FastAPI = FastAPI(title=TITLE, docs_url=None, redoc_url=None, openapi_url=None)
    lock: asyncio.Lock = asyncio.Lock()

    @app.get(HEALTH_PATH)
    async def health() -> dict[str, str]:
        return {"model": embeddings.name}

    @app.post(EMBED_PATH)
    async def embed(request: EmbedRequest) -> EmbedResponse:
        async with lock:
            vectors: np.ndarray = (
                await embeddings.embed_texts(request.texts)
                if request.kind == EmbeddingKind.PASSAGE
                else np.stack(
                    [await embeddings.embed_query(text) for text in request.texts]
                )
            )
        return EmbedResponse(vectors=vectors.tolist())

    return app
