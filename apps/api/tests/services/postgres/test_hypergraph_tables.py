from uuid import UUID

import pytest
from helpers import add_fact, add_hypernode, add_membership, add_record, to_id
from sqlalchemy import CursorResult, delete, func, insert, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection
from test_pg import URL, open_fresh_tables, run_async

from config.settings import get_schema_settings
from db import (
    CommonColumn,
    FactModel,
    FactNodeModel,
    HypernodeModel,
    ModelBase,
    RecordModel,
    TableName,
    VectorColumn,
    VectorModel,
)
from services import VectorKind

pytestmark = pytest.mark.skipif(
    not URL,
    reason="set API_TEST_DATABASE_URL to a scratch Postgres",
)

RECORD_ID: str = "AG-1"
OTHER_RECORD_ID: str = "AG-2"
MODEL: str = "fastembed:intfloat/multilingual-e5-base"


async def add_vector(conn: AsyncConnection, dimensions: int) -> None:
    await conn.execute(
        insert(VectorModel).values(
            {
                VectorColumn.KIND: VectorKind.VALUE,
                CommonColumn.ID: to_id(f"vector {dimensions}"),
                VectorColumn.MODEL: MODEL,
                # vec [1.0, 0.0, 0.0, ..., 0.0]
                VectorColumn.EMBEDDING: [1.0] + [0.0] * (dimensions - 1),
            }
        )
    )


async def count_rows(conn: AsyncConnection, model: type[ModelBase]) -> int:
    counted: CursorResult = await conn.execute(select(func.count()).select_from(model))
    return counted.scalar_one()


async def get_index_definition(conn: AsyncConnection, name: str) -> str:
    definition: str | None = await conn.scalar(
        text("SELECT indexdef FROM pg_indexes WHERE indexname = :name"),
        {"name": name},
    )
    assert definition is not None, f"no index {name}"
    return definition.lower()


def test_deleting_record_cascades_bound_facts_and_memberships():
    async def run_check() -> None:
        async with open_fresh_tables() as engine, engine.begin() as conn:
            # add two records
            for record_id in (RECORD_ID, OTHER_RECORD_ID):
                await add_record(conn, record_id)

            # add two facts cut from both records
            fact_id: int = await add_fact(conn, RECORD_ID)
            other_fact_id: int = await add_fact(conn, OTHER_RECORD_ID)

            # add shared hypernode
            node_id: UUID = await add_hypernode(conn, "Input tray")

            # connect hypernode with facts
            await add_membership(conn, fact_id, node_id)
            await add_membership(conn, other_fact_id, node_id)

            await conn.execute(delete(RecordModel).where(RecordModel.id == RECORD_ID))

            assert await count_rows(conn, FactModel) == 1
            # only shared hypernode remains
            assert await count_rows(conn, FactNodeModel) == 1
            assert await count_rows(conn, HypernodeModel) == 1

    run_async(run_check)


def test_cannot_delete_hypernode_in_use():
    async def run_check() -> None:
        async with open_fresh_tables() as engine:
            async with engine.begin() as conn:
                await add_record(conn, RECORD_ID)
                fact_id: int = await add_fact(conn, RECORD_ID)
                node_id: UUID = await add_hypernode(conn, "Input tray")
                await add_membership(conn, fact_id, node_id)

            with pytest.raises(IntegrityError):
                async with engine.begin() as conn:
                    await conn.execute(
                        delete(HypernodeModel).where(HypernodeModel.id == node_id)
                    )

    run_async(run_check)


def test_vectors_embedding_size():
    async def run_check() -> None:
        dimensions: int = get_schema_settings().embedding_dimensions
        async with open_fresh_tables() as engine:
            async with engine.begin() as conn:
                await add_vector(conn, dimensions)

            with pytest.raises(DBAPIError):
                async with engine.begin() as conn:
                    await add_vector(conn, dimensions - 1)

    run_async(run_check)


def test_all_vector_kinds_have_cosine_hnsw_index():
    async def run_check() -> None:
        async with open_fresh_tables() as engine, engine.connect() as conn:
            for kind in VectorKind:
                definition: str = await get_index_definition(
                    conn, f"{TableName.VECTORS}_{kind}_hnsw"
                )
                assert "using hnsw" in definition
                assert "vector_cosine_ops" in definition
                assert f"'{kind}'" in definition

    run_async(run_check)


def test_only_lexical_hypernode_values_have_trigram_index():
    async def run_check() -> None:
        async with open_fresh_tables() as engine, engine.connect() as conn:
            definition: str = await get_index_definition(
                conn, f"{TableName.HYPERNODES}_value_trgm"
            )
            assert "using gin" in definition
            assert "gin_trgm_ops" in definition
            assert "where lexical" in definition

    run_async(run_check)
