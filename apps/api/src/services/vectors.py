from __future__ import annotations

from abc import abstractmethod
from collections.abc import Collection
from enum import StrEnum
from typing import Protocol
from uuid import UUID

import numpy as np

from services.database import Tx

ERROR_LENGTH_MISMATCH: str = "ids and vectors differ in length: {ids} vs {vectors}"


class VectorCountMismatchError(ValueError):
    """``upsert_vectors`` got a different number of ids than vector rows."""


class VectorKind(StrEnum):
    """The vector kinds a ``VectorStore`` holds. Members are plain strings."""

    KEY = "key"
    """Keys of hypernodes, e.g. ``"AssemblyGroup name"``."""
    VALUE = "value"
    """Values of hypernodes, e.g. ``"Input tray"``."""


class VectorStore(Protocol):
    """Store that writes and reads vectors / embeddings.

    Vectors are grouped by ``kind``. Keep the kinds apart, e.g. one index per kind.
    An existing id never needs to be overwritten. Each vector keeps the name of the embedding model that made it.
    """

    @abstractmethod
    async def upsert_vectors(
        self,
        kind: VectorKind,
        model: str,
        ids: list[UUID],
        vectors: np.ndarray,
        tx: Tx | None = None,
    ) -> None:
        """Stores ``vectors`` by id. An id that is already stored may be left as it is.

        Args:
            kind: see ``VectorKind``.
            model: name of the embedding model that made ``vectors`` (``EmbeddingService.name``).
            ids: one id per vector.
            vectors: ``len(ids)``-many L2-normalised float32 rows / embeddings.
            tx: transaction, or ``None``.

        Raises:
            ConflictError: detected concurrent write.
        """
        ...

    @abstractmethod
    async def get_stored_vector_ids(
        self, kind: VectorKind, ids: Collection[UUID], tx: Tx | None = None
    ) -> set[UUID]:
        """Returns elements from ``ids`` that are already stored."""
        ...

    @abstractmethod
    async def delete_vectors(self, kind: VectorKind, ids: list[UUID]) -> None:
        """Deletes vectors by id. Ids that are not stored are ignored. Only the indexer may call it, after its lead check."""
        ...

    @abstractmethod
    async def search_vectors(
        self, kind: VectorKind, vector: np.ndarray, k: int
    ) -> list[tuple[UUID, float]]:
        """Returns the nearest vectors of ``kind``.

        Args:
            kind: see ``VectorKind``.
            vector: L2-normalised query embedding.
            k: how many to return.

        Returns:
            Up to ``k`` (id, cosine similarity) tuples, best first. Approximate search (HNSW) is fine.
        """
        ...

    @abstractmethod
    async def prune_vectors(self, tx: Tx | None = None) -> int:
        """Deletes vectors that no hypernode references (``key_vid`` for kind ``key``, ``value_vid`` for kind ``value``) and returns the delete count.

        Run after ``GraphStore.prune_nodes()`` when records were deleted, so their now unused vectors go too.
        Must not run concurrently with indexing writes: it can delete a vector that a not-yet-committed write just
        referenced. Only the indexer writes and prunes the index, so it runs the prune between its writes.
        """
        ...
