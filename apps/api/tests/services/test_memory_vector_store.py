from uuid import UUID, uuid4

import numpy as np
import pytest
from fakes import MemoryVectorStore

from services import VectorCountMismatchError, VectorKind

pytestmark = pytest.mark.anyio

MODEL: str = "test-model"


def _unit(*values: float) -> np.ndarray:
    vec = np.array(values, dtype=np.float32)
    return vec / np.linalg.norm(vec)


def _basis(i: int, dim: int = 4) -> np.ndarray:
    vec = np.zeros(dim, dtype=np.float32)
    vec[i] = 1.0
    return vec


async def test_search_returns_nearest_first():
    store = MemoryVectorStore()
    id0, id1 = uuid4(), uuid4()
    await store.upsert_vectors(
        VectorKind.VALUE, MODEL, [id0, id1], np.stack([_basis(0), _basis(1)])
    )

    hits = await store.search_vectors(VectorKind.VALUE, _unit(1.0, 0.5, 0.0, 0.0), k=2)

    assert [i for i, _ in hits] == [id0, id1]
    assert hits[0][1] > hits[1][1]


async def test_upsert_keeps_existing_id():
    store = MemoryVectorStore()
    id0: UUID = uuid4()
    await store.upsert_vectors(VectorKind.VALUE, MODEL, [id0], _basis(0)[None, :])
    await store.upsert_vectors(VectorKind.VALUE, MODEL, [id0], _basis(1)[None, :])

    hits = await store.search_vectors(VectorKind.VALUE, _basis(0), k=1)

    assert hits[0][0] == id0
    assert hits[0][1] == pytest.approx(1.0)


async def test_search_with_non_positive_k_returns_nothing():
    store = MemoryVectorStore()
    await store.upsert_vectors(VectorKind.VALUE, MODEL, [uuid4()], _basis(0)[None, :])

    assert await store.search_vectors(VectorKind.VALUE, _basis(0), k=0) == []
    assert await store.search_vectors(VectorKind.VALUE, _basis(0), k=-1) == []


async def test_mismatched_lengths_raise_vector_count_mismatch():
    store = MemoryVectorStore()

    with pytest.raises(VectorCountMismatchError):
        await store.upsert_vectors(
            VectorKind.VALUE, MODEL, [uuid4(), uuid4()], _basis(0)[None, :]
        )
