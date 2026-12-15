import asyncio
import os
from collections.abc import AsyncGenerator, Awaitable, Callable, Coroutine
from contextlib import asynccontextmanager
from uuid import NAMESPACE_URL, UUID, uuid5

import pytest
from sqlalchemy import Connection, CursorResult, insert, select
from sqlalchemy import text as sql
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import (
    AsyncConnection,
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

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
from db.session import ISOLATION_LEVEL, create_sessionmaker, run_write
from services import Lane

URL: str = os.environ.get("API_TEST_DATABASE_URL", "")
needs_database: pytest.MarkDecorator = pytest.mark.skipif(
    not URL,
    reason="set API_TEST_DATABASE_URL to a scratch Postgres",
)
# Async psycopg refuses Windows' default ProactorEventLoop.
SELECTOR_LOOP: dict[str, object] = {"loop_factory": asyncio.SelectorEventLoop}
EXTENSIONS: tuple[str, ...] = ("vector", "pg_trgm")
# longer than a write
OVERLAP_SECONDS: float = 0.5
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


def assert_one_refused(results: list[object], error: type[Exception]) -> None:
    """Asserts that of writes run together, exactly one was refused with ``error`` and the others succeeded."""
    assert sum(isinstance(result, error) for result in results) == 1
    assert sum(isinstance(result, Exception) for result in results) == 1


def to_id(text: str) -> UUID:
    return uuid5(NAMESPACE_URL, text)


def run_async(check: Callable[[], Coroutine[object, object, None]]) -> None:
    asyncio.run(check(), loop_factory=asyncio.SelectorEventLoop)


def recreate_tables(conn: Connection) -> None:
    """Drops all tables of ``TableName`` and creates ``ModelBase`` tables with all extensions."""
    for name in TableName:
        conn.execute(sql(f'DROP TABLE IF EXISTS "{name}" CASCADE'))
    for extension in EXTENSIONS:
        conn.execute(sql(f"CREATE EXTENSION IF NOT EXISTS {extension}"))
    ModelBase.metadata.create_all(conn)


def create_test_engine() -> AsyncEngine:
    """Engine on ``URL`` in the isolation level of production."""
    return create_async_engine(URL, isolation_level=ISOLATION_LEVEL)


@asynccontextmanager
async def open_fresh_tables() -> AsyncGenerator[AsyncEngine]:
    """Engine on ``URL`` with freshly created tables, disposed afterwards."""
    engine: AsyncEngine = create_test_engine()
    try:
        async with engine.begin() as conn:
            await conn.run_sync(recreate_tables)
        yield engine
    finally:
        await engine.dispose()


class SqlStateError(Exception):
    """Stands in for the driver's error, which carries the SQLSTATE."""

    def __init__(self, sqlstate: str) -> None:
        super().__init__(sqlstate)
        self.sqlstate: str = sqlstate


def create_database_error(sqlstate: str) -> DBAPIError:
    return DBAPIError("UPDATE", None, SqlStateError(sqlstate))


async def get_fact_text(
    sessions: async_sessionmaker[AsyncSession], record_id: str
) -> str:
    """The fact texts of ``record_id``, one per line. Fails if it has none."""
    async with sessions() as session:
        texts = list(
            await session.scalars(
                select(FactModel.text).where(FactModel.record_id == record_id)
            )
        )
    assert texts, f"no facts of {record_id}"
    return "\n".join(texts)


async def get_fact_record_ids(sessions: async_sessionmaker[AsyncSession]) -> set[str]:
    async with sessions() as session:
        return set(await session.scalars(select(FactModel.record_id)))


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


async def run_together(
    engine: AsyncEngine, *writes: Callable[[AsyncSession], Awaitable[object]]
) -> list[object]:
    """Runs each write through ``run_write`` at once. Each first attempt waits before it commits, so they overlap.

    Returns each write's result or error.
    """
    sessions: async_sessionmaker[AsyncSession] = create_sessionmaker(engine)

    def overlap(
        write: Callable[[AsyncSession], Awaitable[object]],
    ) -> Callable[[AsyncSession], Awaitable[object]]:
        attempts: int = 0

        async def run(session: AsyncSession) -> object:
            nonlocal attempts
            attempts += 1
            result: object = await write(session)
            if attempts == 1:
                await asyncio.sleep(OVERLAP_SECONDS)
            return result

        return run

    return await asyncio.gather(
        *(run_write(sessions, overlap(write)) for write in writes),
        return_exceptions=True,
    )
