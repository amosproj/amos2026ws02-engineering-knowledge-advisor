import numpy as np
import pytest

import services.embedding.service as embedding_service
from services.embedding.service import FastEmbedService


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

        def __init__(self, *, model_name: str) -> None:
            initialized_models.append(model_name)

    monkeypatch.setattr(embedding_service, "TextEmbedding", FakeTextEmbedding)

    service: FastEmbedService = FastEmbedService("test/embedding-model")

    assert service.name == "fastembed:test/embedding-model"
    assert initialized_models == ["test/embedding-model"]
    assert len(registered_models) == 1
    assert registered_models[0]["model"] == "test/embedding-model"


@pytest.mark.anyio
async def test_equivalent_german_and_english_sentences_have_similar_embeddings() -> (
    None
):
    service: FastEmbedService = FastEmbedService(
        "onnx-community/multilingual-e5-base-ONNX"
    )

    embeddings = await service.embed_texts(
        [
            "Der Hund rennt durch den Park.",
            "The dog runs through the park.",
        ]
    )
    similarity = float(np.dot(embeddings[0], embeddings[1]))

    assert similarity > 0.9
