from sqlalchemy import CursorResult, insert
from sqlalchemy import text as sql
from sqlalchemy.ext.asyncio import AsyncConnection

from db import (
    CommonColumn,
    FactColumn,
    FactModel,
    ModelBase,
    RecordColumn,
    RecordModel,
    TableName,
)
from services import Lane

EXTENSIONS: tuple[str, ...] = ("vector", "pg_trgm")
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
