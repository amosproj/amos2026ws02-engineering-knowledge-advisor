import asyncio
from collections.abc import Iterable

import numpy as np
from fastembed import TextEmbedding
from fastembed.common.model_description import ModelSource, PoolingType

from config.settings import get_schema_settings
from services import EmbeddingService
from services.embedding_service import MODEL_NAME_PATTERN

INFERENCE_BATCH_SIZE: int = 8


def _prefix_text(text: str, prefix: str) -> str:
    """Adds a prefix to the text if it doesn't already start with it."""
    return text if text.startswith(prefix) else f"{prefix}{text}"


class FastEmbedService(EmbeddingService):
    def __init__(self, model_name: str) -> None:
        if not any(
            model["model"].lower() == model_name.lower()
            for model in TextEmbedding.list_supported_models()
        ):
            TextEmbedding.add_custom_model(
                model=model_name,
                pooling=PoolingType.MEAN,
                normalization=True,
                sources=ModelSource(hf=model_name),
                dim=get_schema_settings().embedding_dimensions,
                model_file="onnx/model.onnx",
            )

        self.name: str = MODEL_NAME_PATTERN.format(model_name=model_name)
        self._model: TextEmbedding = TextEmbedding(model_name=model_name)

    async def embed_texts(self, texts: list[str]) -> np.ndarray:
        prefixed_texts: list[str] = [_prefix_text(t, "passage: ") for t in texts]

        def _compute() -> np.ndarray:
            embeddings_generator: Iterable[np.ndarray] = self._model.embed(
                prefixed_texts, batch_size=INFERENCE_BATCH_SIZE, normalize=True
            )
            return np.array(list(embeddings_generator), dtype=np.float32)

        return await asyncio.to_thread(_compute)

    async def embed_query(self, query_text: str) -> np.ndarray:
        prefixed_query: str = _prefix_text(query_text, "query: ")

        def _compute() -> np.ndarray:
            embeddings_generator: Iterable[np.ndarray] = self._model.embed(
                [prefixed_query], normalize=True
            )
            return np.array(next(iter(embeddings_generator)), dtype=np.float32)

        return await asyncio.to_thread(_compute)
