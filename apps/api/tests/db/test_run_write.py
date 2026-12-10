import asyncio
import os
from collections.abc import AsyncGenerator, Awaitable, Callable, Coroutine
from contextlib import asynccontextmanager

import pytest
from helpers import SqlStateError, add_record, recreate_tables
from sqlalchemy import select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from db import RecordModel
from db.session import WRITE_ATTEMPTS, create_sessionmaker, run_write
from services import ConflictError
from services.catalog.errors import BusyError
from services.postgres.transaction import (
    DEADLOCK_DETECTED,
    FOREIGN_KEY_VIOLATION,
    SERIALIZATION_FAILURE,
)

URL: str = os.environ.get("API_TEST_DATABASE_URL", "")
needs_database = pytest.mark.skipif(
    not URL,
    reason="set API_TEST_DATABASE_URL to a scratch Postgres",
)

FIRST_ID: str = "AG-1"
SECOND_ID: str = "AG-2"
RESULT: str = "done"
# bound to no database, the work of these tests never queries
SESSIONS: async_sessionmaker[AsyncSession] = async_sessionmaker(expire_on_commit=False)


def create_database_error(sqlstate: str) -> DBAPIError:
    return DBAPIError("UPDATE", None, SqlStateError(sqlstate))


def create_conflict(sqlstate: str) -> ConflictError:
    """What the stores raise for a database error."""
    conflict = ConflictError("conflict")
    conflict.__cause__ = create_database_error(sqlstate)
    return conflict


def run_async(check: Callable[[], Coroutine[object, object, None]]) -> None:
    # Async psycopg refuses Windows' default ProactorEventLoop.
    asyncio.run(check(), loop_factory=asyncio.SelectorEventLoop)


@asynccontextmanager
async def open_sessions() -> AsyncGenerator[async_sessionmaker[AsyncSession]]:
    """Sessions on freshly created tables, the engine disposed afterwards."""
    engine: AsyncEngine = create_async_engine(URL)
    try:
        async with engine.begin() as conn:
            await recreate_tables(conn)
        yield create_sessionmaker(engine)
    finally:
        await engine.dispose()


async def get_record_ids(sessions: async_sessionmaker[AsyncSession]) -> list[str]:
    async with sessions() as session:
        return list(
            await session.scalars(select(RecordModel.id).order_by(RecordModel.id))
        )


async def insert_record(session: AsyncSession, record_id: str) -> None:
    connection = await session.connection()
    await add_record(connection, record_id)


async def mark(session: AsyncSession, record_id: str, mark: str) -> None:
    """Appends ``mark`` to the review of the record, locking its row."""
    await session.execute(
        update(RecordModel)
        .where(RecordModel.id == record_id)
        .values(review=RecordModel.review + mark)
    )


async def count_attempts_failing_with(error: Exception) -> int:
    """Runs a write that always raises ``error`` and returns how often it ran."""
    attempts: int = 0

    async def work(session: AsyncSession) -> str:
        nonlocal attempts
        attempts += 1
        raise error

    with pytest.raises(type(error)):
        await run_write(SESSIONS, work)
    return attempts


def test_a_deadlock_is_retried_in_a_fresh_session():
    async def check() -> None:
        sessions_seen: list[AsyncSession] = []

        async def work(session: AsyncSession) -> str:
            sessions_seen.append(session)
            if len(sessions_seen) == 1:
                raise create_database_error(DEADLOCK_DETECTED)
            return RESULT

        assert await run_write(SESSIONS, work) == RESULT
        assert len(sessions_seen) == 2
        assert sessions_seen[0] is not sessions_seen[1]

    asyncio.run(check())


def test_a_serialization_failure_wrapped_in_a_conflict_is_retried():
    async def check() -> None:
        attempts: int = 0

        async def work(session: AsyncSession) -> str:
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise create_conflict(SERIALIZATION_FAILURE)
            return RESULT

        assert await run_write(SESSIONS, work) == RESULT
        assert attempts == 2

    asyncio.run(check())


def test_a_write_failing_three_times_raises():
    async def check() -> None:
        assert (
            await count_attempts_failing_with(create_conflict(DEADLOCK_DETECTED))
            == WRITE_ATTEMPTS
            == 3
        )

    asyncio.run(check())


def test_a_database_error_on_every_attempt_becomes_a_conflict():
    async def check() -> None:
        attempts: int = 0

        async def work(session: AsyncSession) -> str:
            nonlocal attempts
            attempts += 1
            raise create_database_error(SERIALIZATION_FAILURE)

        with pytest.raises(ConflictError):
            await run_write(SESSIONS, work)
        assert attempts == WRITE_ATTEMPTS

    asyncio.run(check())


def test_busy_and_foreign_key_conflicts_are_not_retried():
    async def check() -> None:
        for error in [BusyError(), create_conflict(FOREIGN_KEY_VIOLATION)]:
            assert await count_attempts_failing_with(error) == 1

    asyncio.run(check())


@needs_database
def test_a_failed_attempt_leaves_nothing_behind():
    async def check() -> None:
        attempts: int = 0

        async def work(session: AsyncSession) -> str:
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                await insert_record(session, FIRST_ID)
                raise create_database_error(DEADLOCK_DETECTED)
            await insert_record(session, SECOND_ID)
            return RESULT

        async with open_sessions() as sessions:
            await run_write(sessions, work)
            assert await get_record_ids(sessions) == [SECOND_ID]

    run_async(check)


@needs_database
def test_two_writes_that_deadlock_both_commit_after_a_retry():
    async def check() -> None:
        both_hold_a_row = asyncio.Barrier(2)
        attempts: list[str] = []

        def create_work(
            first_id: str, second_id: str
        ) -> Callable[[AsyncSession], Awaitable[None]]:
            """A write marking both records, ``first_id`` first. Its first attempt waits until the other write holds its first row."""

            async def work(session: AsyncSession) -> None:
                attempts.append(first_id)
                await mark(session, first_id, first_id)
                if attempts.count(first_id) == 1:
                    await both_hold_a_row.wait()
                await mark(session, second_id, first_id)

            return work

        async with open_sessions() as sessions:
            async with sessions() as session, session.begin():
                await insert_record(session, FIRST_ID)
                await insert_record(session, SECOND_ID)
            await asyncio.wait_for(
                asyncio.gather(
                    run_write(sessions, create_work(FIRST_ID, SECOND_ID)),
                    run_write(sessions, create_work(SECOND_ID, FIRST_ID)),
                ),
                timeout=30,
            )
            async with sessions() as session:
                reviews: list[str] = list(
                    await session.scalars(select(RecordModel.review))
                )
        # Postgres aborted one write as the deadlock victim and it ran again
        assert len(attempts) == 3
        assert (
            sorted(sorted(review) for review in reviews)
            == [sorted(FIRST_ID + SECOND_ID)] * 2
        )

    run_async(check)
