from __future__ import annotations

from collections.abc import Collection, Sequence
from typing import cast, override
from uuid import UUID

import numpy as np
from sqlalchemy import (
    ColumnElement,
    CursorResult,
    Select,
    delete,
    exists,
    func,
    literal,
    select,
    text,
)
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import InstrumentedAttribute

from db.models import HypernodeModel, VectorModel
from db.names import CommonColumn, TableName, VectorColumn
from services import Tx
from services.postgres.shared import Conditions
from services.postgres.transaction import BATCH_SIZE, get_transaction
from services.vectors import (
    ERROR_LENGTH_MISMATCH,
    VectorCountMismatchError,
    VectorKind,
    VectorStore,
)

# Rows per upsert statement: 10,000 rows of 768-dim lists peaked near 1 GB RSS, and 4 binds per row
# would overflow Postgres's 65,535 bind limit if the shared ``BATCH_SIZE`` grew.
VECTOR_BATCH_SIZE: int = 1_000
MIN_EF_SEARCH: int = 40
# pgvector rejects hnsw.ef_search above 1000.
MAX_EF_SEARCH: int = 1000
EF_SEARCH_SETTING: str = "hnsw.ef_search"
SIMILARITY_LABEL: str = "similarity"
# pgvector keeps the dimensions of a vector column as its type modifier
GET_DIMENSIONS_SQL: str = (
    "SELECT atttypmod FROM pg_attribute"
    " WHERE attrelid = CAST(:table AS regclass) AND attname = :column"
)
SET_DIMENSIONS_SQL: str = (
    f"ALTER TABLE {TableName.VECTORS} ALTER COLUMN {VectorColumn.EMBEDDING}"
    " TYPE vector({dimensions})"
)
# Hypernode column that references each kind of vector. A new ``VectorKind`` raises ``KeyError`` in prune.
HYPERNODE_VECTOR_COLUMNS: dict[VectorKind, InstrumentedAttribute[UUID | None]] = {
    VectorKind.KEY: HypernodeModel.key_vid,
    VectorKind.VALUE: HypernodeModel.value_vid,
}


def _kind_is(kind: VectorKind) -> ColumnElement[bool]:
    """Kind as an inline SQL literal, so the per-kind partial HNSW index matches. A bind parameter would not."""
    return VectorModel.kind == literal(kind.value, literal_execute=True)


class PgVectorStore(VectorStore):
    """Postgres-based ``VectorStore`` on pgvector, one partial HNSW cosine index per kind."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession]):
        """
        Args:
            sessions: opens a session for calls without ``tx``.
        """
        self.sessions: async_sessionmaker[AsyncSession] = sessions

    @override
    async def upsert_vectors(
        self,
        kind: VectorKind,
        model: str,
        ids: list[UUID],
        vectors: np.ndarray,
        tx: Tx | None = None,
    ) -> None:
        if len(ids) != len(vectors):
            raise VectorCountMismatchError(
                ERROR_LENGTH_MISMATCH.format(ids=len(ids), vectors=len(vectors))
            )
        if not ids:
            return
        # Insert in id order, so concurrent upserts lock rows in the same order and can't deadlock.
        # Stable sort: of duplicate ids the first vector is inserted, the rest conflict.
        order: list[int] = sorted(range(len(ids)), key=ids.__getitem__)
        sorted_ids: list[UUID] = [ids[i] for i in order]
        sorted_vectors: np.ndarray = vectors[order]
        async with get_transaction(self.sessions, tx) as session:
            for start in range(0, len(sorted_ids), VECTOR_BATCH_SIZE):
                rows: list[dict[str, object]] = [
                    {
                        VectorColumn.KIND: kind.value,
                        CommonColumn.ID: vid,
                        VectorColumn.MODEL: model,
                        VectorColumn.EMBEDDING: row.tolist(),
                    }
                    for vid, row in zip(
                        sorted_ids[start : start + VECTOR_BATCH_SIZE],
                        sorted_vectors[start : start + VECTOR_BATCH_SIZE],
                        strict=True,
                    )
                ]
                # Multi-row VALUES: ARRAY(Vector) does not bind, so build_unnest_insert fails.
                await session.execute(
                    insert(VectorModel)
                    .values(rows)
                    .on_conflict_do_nothing(
                        index_elements=[VectorColumn.KIND, CommonColumn.ID]
                    )
                )

    @override
    async def get_stored_vector_ids(
        self, kind: VectorKind, ids: Collection[UUID], tx: Tx | None = None
    ) -> set[UUID]:
        if not ids:
            return set()
        stored: set[UUID] = set()
        sorted_ids: list[UUID] = sorted(set(ids))
        async with get_transaction(self.sessions, tx) as session:
            for start in range(0, len(sorted_ids), BATCH_SIZE):
                stored.update(
                    await session.scalars(
                        select(VectorModel.id).where(
                            _kind_is(kind),
                            Conditions.match_any(
                                VectorModel.id, sorted_ids[start : start + BATCH_SIZE]
                            ),
                        )
                    )
                )
        return stored

    @staticmethod
    def build_search(
        kind: VectorKind, vector: np.ndarray, k: int
    ) -> Select[UUID, float]:
        """The nearest-neighbour statement of ``search_vectors``. Kind is inlined, so the partial index matches."""
        distance: ColumnElement[float] = VectorModel.embedding.cosine_distance(
            vector.tolist()
        )
        return (
            select(VectorModel.id, (1 - distance).label(SIMILARITY_LABEL))
            .where(_kind_is(kind))
            .order_by(distance)
            .limit(k)
        )

    @override
    async def search_vectors(
        self, kind: VectorKind, vector: np.ndarray, k: int
    ) -> list[tuple[UUID, float]]:
        """Nearest vectors of ``kind`` by cosine similarity. Results are capped at ``MAX_EF_SEARCH`` (1000)."""
        if k <= 0:
            return []
        stmt: Select[UUID, float] = self.build_search(kind, vector, k)
        async with get_transaction(self.sessions, None) as session:
            # Transaction-local (is_local=true). HNSW returns at most ef_search rows.
            ef_search: int = min(MAX_EF_SEARCH, max(MIN_EF_SEARCH, k))
            await session.execute(
                select(func.set_config(EF_SEARCH_SETTING, str(ef_search), True))
            )
            found: Sequence[tuple[UUID, float]] = (
                (await session.execute(stmt)).tuples().all()
            )
        return [(vector_id, float(similarity)) for vector_id, similarity in found]

    @override
    async def delete_vectors(self, kind: VectorKind, ids: list[UUID]) -> None:
        """Only the indexer may call this."""
        if not ids:
            return
        # Delete in id order, so concurrent deletes lock rows in the same order and can't deadlock.
        sorted_ids: list[UUID] = sorted(set(ids))
        async with get_transaction(self.sessions, None) as session:
            for start in range(0, len(sorted_ids), BATCH_SIZE):
                batch: list[UUID] = sorted_ids[start : start + BATCH_SIZE]
                await session.execute(
                    delete(VectorModel).where(
                        _kind_is(kind),
                        Conditions.match_any(VectorModel.id, batch),
                    )
                )

    async def get_stored_model(self, tx: Tx) -> str | None:
        """Returns the embedding model of a stored vector, ``None`` without vectors. All vectors share one model."""
        return await tx.scalar(select(VectorModel.model).limit(1))

    async def get_dimensions(self, tx: Tx) -> int:
        return (
            await tx.execute(
                text(GET_DIMENSIONS_SQL),
                {
                    "table": TableName.VECTORS.value,
                    "column": VectorColumn.EMBEDDING.value,
                },
            )
        ).scalar_one()

    async def delete_all_vectors(self, tx: Tx) -> None:
        """Only the indexer may call this, after its lead check."""
        await tx.execute(delete(VectorModel))

    async def set_dimensions(self, dimensions: int, tx: Tx) -> None:
        """Changes the vector size of the vector column, which must hold no vectors. Its indexes are rebuilt."""
        await tx.execute(text(SET_DIMENSIONS_SQL.format(dimensions=dimensions)))

    @override
    async def prune_vectors(self, tx: Tx | None = None) -> int:
        """Deletes vectors no hypernode references and returns the delete count."""
        removed: int = 0
        async with get_transaction(self.sessions, tx) as session:
            for kind in VectorKind:
                column: InstrumentedAttribute[UUID | None] = HYPERNODE_VECTOR_COLUMNS[
                    kind
                ]
                result: CursorResult = cast(
                    CursorResult,
                    await session.execute(
                        delete(VectorModel).where(
                            _kind_is(kind),
                            ~exists().where(column == VectorModel.id),
                        )
                    ),
                )
                removed += result.rowcount
        return removed
