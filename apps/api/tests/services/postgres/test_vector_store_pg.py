from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from uuid import NAMESPACE_URL, UUID, uuid5

import numpy as np
import pytest
from helpers import add_fact, add_record
from sqlalchemy import (
    ColumnElement,
    Compiled,
    CursorResult,
    Row,
    Select,
    delete,
    func,
    insert,
    select,
    text,
)
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine
from test_pg import URL, create_fresh_tables, run_async

from config.settings import get_schema_settings
from db import (
    CommonColumn,
    FactNodeColumn,
    FactNodeModel,
    HypernodeColumn,
    HypernodeModel,
    RecordModel,
    TableName,
    VectorColumn,
    VectorModel,
)
from db.session import create_sessionmaker
from services import Lane, UnstorableValueError, VectorCountMismatchError, VectorKind
from services.postgres.vector_store import PgVectorStore

pytestmark = pytest.mark.skipif(
    not URL,
    reason="set API_TEST_DATABASE_URL to a scratch Postgres",
)

MODEL: str = "fastembed:intfloat/multilingual-e5-base"
DIMS: int = get_schema_settings().embedding_dimensions
RECORD_ID: str = "AG-1"
OTHER_RECORD_ID: str = "AG-2"
VALUE_INDEX: str = f"{TableName.VECTORS}_{VectorKind.VALUE}_hnsw"
INLINE_VALUE_KIND: str = f"= '{VectorKind.VALUE}'"
KIND_BIND_PREFIX: str = f"{VectorColumn.KIND}_"


def to_id(text: str) -> UUID:
    return uuid5(NAMESPACE_URL, text)


def unit(i: int) -> np.ndarray:
    vector: np.ndarray = np.zeros(DIMS, dtype=np.float32)
    vector[i] = 1.0
    return vector


def normalize(vector: np.ndarray) -> np.ndarray:
    return (vector / np.linalg.norm(vector)).astype(np.float32)


@asynccontextmanager
async def open_fresh_tables() -> AsyncGenerator[AsyncEngine]:
    engine: AsyncEngine = create_async_engine(URL)
    try:
        await create_fresh_tables(engine)
        yield engine
    finally:
        await engine.dispose()


async def count_rows(engine: AsyncEngine) -> int:
    async with engine.connect() as conn:
        return (
            await conn.execute(select(func.count()).select_from(VectorModel))
        ).scalar_one()


def test_search_returns_nearest_with_similarity() -> None:
    async def check() -> None:
        async with open_fresh_tables() as engine:
            store = PgVectorStore(create_sessionmaker(engine))
            ids: list[UUID] = [to_id(f"t{i}") for i in range(3)]
            await store.upsert_vectors(
                VectorKind.VALUE, MODEL, ids, np.stack([unit(0), unit(1), unit(2)])
            )
            query: np.ndarray = normalize(unit(0) + 0.5 * unit(1))
            found: list[tuple[UUID, float]] = await store.search_vectors(
                VectorKind.VALUE, query, 2
            )
            assert [i for i, _ in found] == [ids[0], ids[1]]
            assert found[0][1] == pytest.approx(0.894, abs=1e-3)
            assert found[1][1] == pytest.approx(0.447, abs=1e-3)

    run_async(check)


def test_exact_match_similarity_is_one() -> None:
    async def check() -> None:
        async with open_fresh_tables() as engine:
            store = PgVectorStore(create_sessionmaker(engine))
            ids: list[UUID] = [to_id(f"t{i}") for i in range(3)]
            await store.upsert_vectors(
                VectorKind.VALUE, MODEL, ids, np.stack([unit(0), unit(1), unit(2)])
            )
            found: list[tuple[UUID, float]] = await store.search_vectors(
                VectorKind.VALUE, unit(0), 1
            )
            assert found == [(ids[0], pytest.approx(1.0))]

    run_async(check)


def test_upsert_keeps_first_vector() -> None:
    async def check() -> None:
        async with open_fresh_tables() as engine:
            store = PgVectorStore(create_sessionmaker(engine))
            id0: UUID = to_id("t0")
            await store.upsert_vectors(VectorKind.VALUE, MODEL, [id0], unit(0)[None])
            await store.upsert_vectors(VectorKind.VALUE, MODEL, [id0], unit(1)[None])
            found: list[tuple[UUID, float]] = await store.search_vectors(
                VectorKind.VALUE, unit(0), 1
            )
            assert found == [(id0, pytest.approx(1.0))]

    run_async(check)


def test_duplicate_id_in_one_call() -> None:
    async def check() -> None:
        async with open_fresh_tables() as engine:
            store = PgVectorStore(create_sessionmaker(engine))
            id0: UUID = to_id("t0")
            await store.upsert_vectors(
                VectorKind.VALUE, MODEL, [id0, id0], np.stack([unit(0), unit(0)])
            )
            assert await count_rows(engine) == 1

    run_async(check)


def test_kinds_are_kept_apart() -> None:
    async def check() -> None:
        async with open_fresh_tables() as engine:
            store = PgVectorStore(create_sessionmaker(engine))
            await store.upsert_vectors(
                VectorKind.KEY, MODEL, [to_id("t0")], unit(0)[None]
            )
            assert await store.search_vectors(VectorKind.VALUE, unit(0), 5) == []
            assert len(await store.search_vectors(VectorKind.KEY, unit(0), 5)) == 1

    run_async(check)


def test_k_above_default_ef_search() -> None:
    async def check() -> None:
        async with open_fresh_tables() as engine:
            store = PgVectorStore(create_sessionmaker(engine))
            rng: np.random.Generator = np.random.default_rng(0)
            raw: np.ndarray = rng.normal(size=(100, DIMS)).astype(np.float32)
            vectors: np.ndarray = raw / np.linalg.norm(raw, axis=1, keepdims=True)
            ids: list[UUID] = [to_id(f"r{i}") for i in range(100)]
            await store.upsert_vectors(VectorKind.VALUE, MODEL, ids, vectors)
            found: list[tuple[UUID, float]] = await store.search_vectors(
                VectorKind.VALUE, vectors[0], 100
            )
            assert len(found) == 100

    run_async(check)


def test_empty_inputs() -> None:
    async def check() -> None:
        async with open_fresh_tables() as engine:
            store = PgVectorStore(create_sessionmaker(engine))
            await store.upsert_vectors(
                VectorKind.VALUE, MODEL, [], np.empty((0, DIMS), dtype=np.float32)
            )
            assert await count_rows(engine) == 0
            assert await store.search_vectors(VectorKind.VALUE, unit(0), 0) == []

    run_async(check)


def test_mismatched_lengths_raise_value_error() -> None:
    async def check() -> None:
        async with open_fresh_tables() as engine:
            store = PgVectorStore(create_sessionmaker(engine))
            with pytest.raises(VectorCountMismatchError):
                await store.upsert_vectors(
                    VectorKind.VALUE, MODEL, [to_id("a"), to_id("b")], unit(0)[None]
                )

    run_async(check)


def test_wrong_dimension_is_unstorable() -> None:
    async def check() -> None:
        async with open_fresh_tables() as engine:
            store = PgVectorStore(create_sessionmaker(engine))
            with pytest.raises(UnstorableValueError):
                await store.upsert_vectors(
                    VectorKind.VALUE,
                    MODEL,
                    [to_id("a")],
                    np.ones((1, DIMS - 1), dtype=np.float32),
                )

    run_async(check)


def test_nan_is_unstorable() -> None:
    async def check() -> None:
        async with open_fresh_tables() as engine:
            store = PgVectorStore(create_sessionmaker(engine))
            bad: np.ndarray = unit(0)
            bad[1] = np.nan
            with pytest.raises(UnstorableValueError):
                await store.upsert_vectors(
                    VectorKind.VALUE, MODEL, [to_id("a")], bad[None]
                )

    run_async(check)


def test_delete_removes_given_ids_only() -> None:
    async def check() -> None:
        async with open_fresh_tables() as engine:
            store = PgVectorStore(create_sessionmaker(engine))
            id0: UUID = to_id("t0")
            id1: UUID = to_id("t1")
            await store.upsert_vectors(
                VectorKind.VALUE, MODEL, [id0, id1], np.stack([unit(0), unit(1)])
            )
            await store.delete_vectors(VectorKind.VALUE, [id0, to_id("unknown")])
            found: list[tuple[UUID, float]] = await store.search_vectors(
                VectorKind.VALUE, unit(0), 5
            )
            assert [i for i, _ in found] == [id1]
            await store.delete_vectors(VectorKind.VALUE, [])
            assert await count_rows(engine) == 1

    run_async(check)


def test_delete_scoped_to_kind() -> None:
    async def check() -> None:
        async with open_fresh_tables() as engine:
            store = PgVectorStore(create_sessionmaker(engine))
            id0: UUID = to_id("t0")
            for kind in VectorKind:
                await store.upsert_vectors(kind, MODEL, [id0], unit(0)[None])
            await store.delete_vectors(VectorKind.KEY, [id0])
            found: list[tuple[UUID, float]] = await store.search_vectors(
                VectorKind.VALUE, unit(0), 5
            )
            assert [i for i, _ in found] == [id0]
            assert await store.search_vectors(VectorKind.KEY, unit(0), 5) == []

    run_async(check)


def test_k_above_max_ef_search_does_not_fail() -> None:
    async def check() -> None:
        async with open_fresh_tables() as engine:
            store = PgVectorStore(create_sessionmaker(engine))
            ids: list[UUID] = [to_id(f"t{i}") for i in range(3)]
            await store.upsert_vectors(
                VectorKind.VALUE, MODEL, ids, np.stack([unit(0), unit(1), unit(2)])
            )
            found: list[tuple[UUID, float]] = await store.search_vectors(
                VectorKind.VALUE, unit(0), 1500
            )
            assert {i for i, _ in found} == set(ids)

    run_async(check)


def test_search_uses_partial_hnsw_index() -> None:
    async def check() -> None:
        async with open_fresh_tables() as engine:
            store = PgVectorStore(create_sessionmaker(engine))
            rng: np.random.Generator = np.random.default_rng(0)
            for kind in VectorKind:
                ids: list[UUID] = [to_id(f"{kind.value}{i}") for i in range(200)]
                vectors: np.ndarray = rng.normal(size=(200, DIMS)).astype(np.float32)
                await store.upsert_vectors(kind, MODEL, ids, vectors)
            query: np.ndarray = normalize(rng.normal(size=DIMS).astype(np.float32))
            stmt: Select = PgVectorStore.build_search(VectorKind.VALUE, query, 5)
            compiled: Compiled = stmt.compile(
                dialect=engine.dialect, compile_kwargs={"literal_binds": True}
            )
            # Only the kind is inlined (literal_execute), so the partial index predicate
            # matches; the embedding stays a bind parameter.
            default_sql: Compiled = stmt.compile(
                dialect=engine.dialect, compile_kwargs={"render_postcompile": True}
            )
            assert INLINE_VALUE_KIND in str(default_sql)
            assert any(
                isinstance(v, list | np.ndarray) and len(v) == DIMS
                for v in default_sql.params.values()
            )
            assert KIND_BIND_PREFIX not in str(default_sql)
            async with engine.begin() as conn:
                # A tiny table would seq-scan or sort: switch both off to check the index is usable.
                await conn.execute(text(f"ANALYZE {TableName.VECTORS}"))
                await conn.execute(text("SET LOCAL enable_seqscan = off"))
                await conn.execute(text("SET LOCAL enable_sort = off"))
                result: CursorResult = await conn.exec_driver_sql(
                    "EXPLAIN " + str(compiled)
                )
                plan: Sequence[str] = result.scalars().all()
                assert VALUE_INDEX in "\n".join(plan), plan

    run_async(check)


async def add_hypernode(
    conn: AsyncConnection, name: str, key_vid: UUID, value_vid: UUID
) -> UUID:
    node_id: UUID = to_id(f"hypernode {name}")
    await conn.execute(
        insert(HypernodeModel).values(
            {
                CommonColumn.ID: node_id,
                HypernodeColumn.KEY: "key",
                CommonColumn.VALUE: name,
                HypernodeColumn.KEY_VID: key_vid,
                HypernodeColumn.VALUE_VID: value_vid,
                HypernodeColumn.LEXICAL: False,
            }
        )
    )
    return node_id


async def add_membership(
    conn: AsyncConnection, fact_id: int, node_id: UUID, position: int
) -> None:
    await conn.execute(
        insert(FactNodeModel).values(
            {
                CommonColumn.LANE: Lane.FACT,
                CommonColumn.NODE_ID: node_id,
                FactNodeColumn.FACT_ID: fact_id,
                CommonColumn.POSITION: position,
            }
        )
    )


def test_record_delete_then_prune_keeps_shared_vectors() -> None:
    async def check() -> None:
        async with open_fresh_tables() as engine:
            store = PgVectorStore(create_sessionmaker(engine))
            k: UUID = to_id("k")
            v_shared: UUID = to_id("v_shared")
            v_own: UUID = to_id("v_own")
            v_stray: UUID = to_id("v_stray")
            await store.upsert_vectors(VectorKind.KEY, MODEL, [k], unit(0)[None])
            await store.upsert_vectors(
                VectorKind.VALUE,
                MODEL,
                [v_shared, v_own, v_stray],
                np.stack([unit(1), unit(2), unit(3)]),
            )
            async with engine.begin() as conn:
                await add_record(conn, RECORD_ID)
                await add_record(conn, OTHER_RECORD_ID)
                fact1: int = await add_fact(conn, RECORD_ID)
                fact2: int = await add_fact(conn, OTHER_RECORD_ID)
                node_a: UUID = await add_hypernode(conn, "A", k, v_shared)
                node_b: UUID = await add_hypernode(conn, "B", k, v_own)
                await add_membership(conn, fact1, node_a, 0)
                await add_membership(conn, fact2, node_a, 0)
                await add_membership(conn, fact1, node_b, 1)
            async with engine.begin() as conn:
                await conn.execute(
                    delete(RecordModel).where(RecordModel.id == RECORD_ID)
                )
                # stand-in for GraphStore.prune_nodes()
                unused: ColumnElement[bool] = (
                    ~select(FactNodeModel)
                    .where(FactNodeModel.node_id == HypernodeModel.id)
                    .exists()
                )
                await conn.execute(delete(HypernodeModel).where(unused))

            assert await store.prune_vectors() == 2

            async with engine.connect() as conn:
                left: Sequence[Row] = (
                    await conn.execute(select(VectorModel.kind, VectorModel.id))
                ).all()
            assert {(row.kind, row.id) for row in left} == {
                (VectorKind.KEY, k),
                (VectorKind.VALUE, v_shared),
            }

    run_async(check)


def test_prune_on_empty_tables_returns_zero() -> None:
    async def check() -> None:
        async with open_fresh_tables() as engine:
            store = PgVectorStore(create_sessionmaker(engine))
            assert await store.prune_vectors() == 0

    run_async(check)
