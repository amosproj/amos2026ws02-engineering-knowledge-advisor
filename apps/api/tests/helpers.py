from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy import CursorResult, insert
from sqlalchemy import text as sql
from sqlalchemy.ext.asyncio import AsyncConnection

from db import (
    CommonColumn,
    FactColumn,
    FactModel,
    FactNodeColumn,
    FactNodeModel,
    HypernodeColumn,
    HypernodeModel,
    ModelBase,
    RecordColumn,
    RecordModel,
    TableName,
)
from services import Lane

EXTENSIONS: tuple[str, ...] = ("vector", "pg_trgm")
NAME_KEY: str = "AssemblyGroup name"
S3_ENV: dict[str, str] = {
    "API_S3_ENDPOINT_URL": "http://localhost:9000",
    "API_S3_BUCKET": "test",
    "API_S3_ACCESS_KEY": "test",
    "API_S3_SECRET_KEY": "test",
    "API_S3_REGION": "us-east-1",
    "API_S3_PUBLIC_URL": "/storage",
}


def assert_mentions(text: str, *words: str) -> None:
    """Asserts that ``text`` contains each of ``words`` (case ignore)."""
    missing: list[str] = [
        word for word in words if word.casefold() not in text.casefold()
    ]
    assert not missing, f"{missing} not in {text!r}"


def to_id(text: str) -> UUID:
    return uuid5(NAMESPACE_URL, text)


async def recreate_tables(conn: AsyncConnection) -> None:
    """Drops all tables of ``TableName`` and creates ``ModelBase`` tables with all extensions."""
    for name in TableName:
        await conn.execute(sql(f'DROP TABLE IF EXISTS "{name}" CASCADE'))
    for extension in EXTENSIONS:
        await conn.execute(sql(f"CREATE EXTENSION IF NOT EXISTS {extension}"))
    await conn.run_sync(ModelBase.metadata.create_all)


async def add_record(conn: AsyncConnection, record_id: str) -> None:
    await conn.execute(
        insert(RecordModel).values(
            {
                CommonColumn.ID: record_id,
                RecordColumn.CLS: "AssemblyGroup",
                RecordColumn.GRAPH: {},
                RecordColumn.INPUT: {},
                RecordColumn.ONTOLOGY_VERSION: "v0",
            }
        )
    )


async def add_fact(conn: AsyncConnection, record_id: str) -> int:
    inserted: CursorResult = await conn.execute(
        insert(FactModel)
        .values(
            {
                CommonColumn.RECORD_ID: record_id,
                CommonColumn.ANCHOR_ID: record_id,
                CommonColumn.LANE: Lane.FACT,
                FactColumn.SORT_KEY: "123",
                FactColumn.TEXT: "asdf",
            }
        )
        .returning(FactModel.id)
    )
    return inserted.scalar_one()


async def add_hypernode(
    conn: AsyncConnection,
    value: str,
    key_vid: UUID | None = None,
    value_vid: UUID | None = None,
) -> UUID:
    """Adds a ``NAME_KEY`` hypernode, its id is ``uuid5`` of key and ``value``. ``key_vid`` defaults to ``uuid5`` of the key."""
    node_id: UUID = to_id(f"{NAME_KEY}\x00{value}")
    await conn.execute(
        insert(HypernodeModel).values(
            {
                CommonColumn.ID: node_id,
                HypernodeColumn.KEY: NAME_KEY,
                CommonColumn.VALUE: value,
                HypernodeColumn.KEY_VID: key_vid or to_id(NAME_KEY),
                HypernodeColumn.VALUE_VID: value_vid,
                HypernodeColumn.LEXICAL: False,
            }
        )
    )
    return node_id


async def add_membership(
    conn: AsyncConnection, fact_id: int, node_id: UUID, position: int = 0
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
