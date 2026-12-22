import numpy as np
import pytest

from config.embedding import EMBEDDING_MODEL
from services.embedding import fastembed_model
from services.embedding.service import FastEmbedService
from services.embedding_service import MODEL_NAME


def test_custom_onnx_model_is_registered_by_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registered_models: list[dict[str, object]] = []
    initialized_models: list[str] = []

    class FakeTextEmbedding:
        @classmethod
        def list_supported_models(cls) -> list[dict[str, str]]:
            return []

        @classmethod
        def add_custom_model(cls, **model: object) -> None:
            registered_models.append(model)

        def __init__(self, *, model_name: str, lazy_load: bool) -> None:
            initialized_models.append(model_name)

    monkeypatch.setattr(fastembed_model, "TextEmbedding", FakeTextEmbedding)

    service: FastEmbedService = FastEmbedService()

    assert service.name == MODEL_NAME
    assert initialized_models == [EMBEDDING_MODEL]
    assert len(registered_models) == 1
    assert registered_models[0]["model"] == EMBEDDING_MODEL


@pytest.mark.anyio
async def test_equivalent_german_and_english_sentences_have_similar_embeddings() -> (
    None
):
    service: FastEmbedService = FastEmbedService()

    embeddings: np.ndarray = await service.embed_texts(
        [
            "Der Hund rennt durch den Park.",
            "The dog runs through the park.",
        ]
    )
    similarity: float = float(np.dot(embeddings[0], embeddings[1]))

    assert similarity > 0.9
