from pathlib import Path

import numpy as np
import pytest
from pydantic import SecretStr

import services.embedding.service as embedding_service
from config.settings import Settings
from services.embedding.service import FastEmbedService


def test_custom_onnx_model_comes_from_settings(monkeypatch: pytest.MonkeyPatch) -> None:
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

    settings = Settings(
        ontology_path=Path("unused.jsonld"),
        s3_endpoint_url="http://localhost:9000",
        s3_bucket="test",
        s3_access_key="test",
        s3_secret_key=SecretStr("test"),
        s3_region="us-east-1",
        s3_public_url="/storage",
        embedding_model="test/embedding-model",
    )
    monkeypatch.setattr(embedding_service, "TextEmbedding", FakeTextEmbedding)

    service = FastEmbedService(settings)

    assert service.name == "fastembed:test/embedding-model"
    assert initialized_models == ["test/embedding-model"]
    assert len(registered_models) == 1
    assert registered_models[0]["model"] == "test/embedding-model"


@pytest.mark.anyio
async def test_equivalent_german_and_english_sentences_have_similar_embeddings() -> (
    None
):
    settings = Settings(
        ontology_path=Path("unused.jsonld"),
        s3_endpoint_url="http://localhost:9000",
        s3_bucket="test",
        s3_access_key="test",
        s3_secret_key=SecretStr("test"),
        s3_region="us-east-1",
        s3_public_url="/storage",
        embedding_model="onnx-community/multilingual-e5-base-ONNX",
    )
    service = FastEmbedService(settings)

    embeddings = await service.embed_texts(
        [
            "Der Hund rennt durch den Park.",
            "The dog runs through the park.",
        ]
    )
    similarity = float(np.dot(embeddings[0], embeddings[1]))

    assert similarity > 0.9
