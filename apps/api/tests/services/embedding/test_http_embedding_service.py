from collections.abc import AsyncIterator

import httpx2
import numpy as np
import pytest
from fastapi import FastAPI

from config.settings import get_schema_settings
from embedding_server.app import create_app
from services import EmbeddingError, EmbeddingService
from services.embedding.contract import MAX_TEXTS_PER_REQUEST
from services.embedding.http_service import HttpEmbeddingService

pytestmark = pytest.mark.anyio

BASE_URL: str = "http://embedding"
MODEL: str = "test/model"
PASSAGE_SIGN: float = 1.0
QUERY_SIGN: float = -1.0
DIMENSIONS: int = get_schema_settings().embedding_dimensions
MODEL_CRASHED: str = "model crashed"
CONNECTION_REFUSED: str = "refused"
QUERY: str = "gripper"


def make_vector(length: int, sign: float) -> list[float]:
    return [float(length), sign] + [0.0] * (DIMENSIONS - 2)


class FakeEmbeddings(EmbeddingService):
    """Embeds a text as ``[length, sign, 0, ...]``: passages positive, queries negative."""

    def __init__(self) -> None:
        self.name: str = "fake"
        self.batches: list[list[str]] = []

    async def embed_texts(self, texts: list[str]) -> np.ndarray:
        self.batches.append(texts)
        return np.array(
            [make_vector(len(text), PASSAGE_SIGN) for text in texts], dtype=np.float32
        )

    async def embed_query(self, query_text: str) -> np.ndarray:
        return np.array(make_vector(len(query_text), QUERY_SIGN), dtype=np.float32)


def make_service(transport: httpx2.AsyncBaseTransport) -> HttpEmbeddingService:
    return HttpEmbeddingService(
        MODEL,
        BASE_URL,
        httpx2.AsyncClient(transport=transport, base_url=BASE_URL),
    )


def answer_with(body: str) -> httpx2.MockTransport:
    def handle(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, text=body)

    return httpx2.MockTransport(handle)


@pytest.fixture
async def model() -> FakeEmbeddings:
    return FakeEmbeddings()


@pytest.fixture
async def service(model: FakeEmbeddings) -> AsyncIterator[HttpEmbeddingService]:
    service: HttpEmbeddingService = make_service(
        httpx2.ASGITransport(app=create_app(model))
    )
    yield service
    await service.close()


async def test_embed_texts_sends_batches_and_keeps_the_order(
    service: HttpEmbeddingService, model: FakeEmbeddings
) -> None:
    lengths: list[int] = list(range(1, 2 * MAX_TEXTS_PER_REQUEST + 2))
    vectors: np.ndarray = await service.embed_texts(
        ["a" * length for length in lengths]
    )

    assert [len(batch) for batch in model.batches] == [
        MAX_TEXTS_PER_REQUEST,
        MAX_TEXTS_PER_REQUEST,
        1,
    ]
    assert vectors.dtype == np.float32
    assert vectors[:, 0].tolist() == lengths
    assert (vectors[:, 1] == PASSAGE_SIGN).all()


async def test_embed_query_uses_the_query_embedding(
    service: HttpEmbeddingService,
) -> None:
    vector: np.ndarray = await service.embed_query(QUERY)

    assert vector.tolist() == make_vector(len(QUERY), QUERY_SIGN)


async def test_embed_texts_of_nothing_sends_no_request(
    service: HttpEmbeddingService, model: FakeEmbeddings
) -> None:
    vectors: np.ndarray = await service.embed_texts([])

    assert vectors.size == 0
    assert model.batches == []


async def test_failing_model_raises_an_embedding_error() -> None:
    class BrokenEmbeddings(FakeEmbeddings):
        async def embed_query(self, query_text: str) -> np.ndarray:
            raise RuntimeError(MODEL_CRASHED)

    app: FastAPI = create_app(BrokenEmbeddings())
    service: HttpEmbeddingService = make_service(
        httpx2.ASGITransport(app=app, raise_app_exceptions=False)
    )

    with pytest.raises(EmbeddingError, match="500"):
        await service.embed_query(QUERY)
    await service.close()


async def test_unreachable_service_raises_an_embedding_error() -> None:
    def refuse(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError(CONNECTION_REFUSED, request=request)

    service: HttpEmbeddingService = make_service(httpx2.MockTransport(refuse))

    with pytest.raises(EmbeddingError, match=CONNECTION_REFUSED):
        await service.embed_query(QUERY)
    await service.close()


@pytest.mark.parametrize(
    "body",
    [
        '{"vectors": []}',
        '{"vectors": [[1, 2]]}',
        '{"vectors": [[' + ", ".join(["NaN"] * DIMENSIONS) + "]]}",
    ],
)
async def test_malformed_response_raises_an_embedding_error(body: str) -> None:
    service: HttpEmbeddingService = make_service(answer_with(body))

    with pytest.raises(EmbeddingError):
        await service.embed_query(QUERY)
    await service.close()
