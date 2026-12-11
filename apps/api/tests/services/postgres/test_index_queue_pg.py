from datetime import UTC, datetime, timedelta

import pytest
from helpers import add_record, needs_database, open_fresh_tables, run_async
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from db import IndexQueueModel
from db.session import create_sessionmaker
from services.index_queue import QueueEntry
from services.postgres.index_queue import PgIndexQueue

pytestmark = needs_database

BATCH_SIZE: int = 50
RECORD_COUNT: int = 120
ITEM_ID: str = "KI-1"
GROUP_ID: str = "AG-1"
ERROR: str = "embedding failed"
ERROR_WRITE: str = "the record write failed"
LONG_AGO: datetime = datetime(2000, 1, 1, tzinfo=UTC)


async def enqueue_records(
    sessions: async_sessionmaker[AsyncSession],
    queue: PgIndexQueue,
    record_ids: list[str],
) -> None:
    async with sessions() as session, session.begin():
        await queue.enqueue_records(record_ids, session)


async def get_parked_at(sessions: async_sessionmaker[AsyncSession]) -> datetime:
    async with sessions() as session:
        parked_at: datetime | None = await session.scalar(
            select(IndexQueueModel.parked_at).where(
                IndexQueueModel.parked_at.is_not(None)
            )
        )
    assert parked_at is not None
    return parked_at


def test_enqueued_ids_are_claimed_in_order():
    async def check() -> None:
        async with open_fresh_tables() as engine:
            sessions: async_sessionmaker[AsyncSession] = create_sessionmaker(engine)
            queue = PgIndexQueue(sessions)
            await enqueue_records(sessions, queue, [ITEM_ID, GROUP_ID])
            await enqueue_records(sessions, queue, [ITEM_ID])
            claimed: list[QueueEntry] = await queue.claim_entries(10, datetime.now(UTC))
            assert {entry.record_id for entry in claimed} == {ITEM_ID, GROUP_ID}
            assert len(claimed) == 3
            assert claimed[0].record_id == ITEM_ID

    run_async(check)


def test_remove_deletes_only_the_given_rows():
    async def check() -> None:
        async with open_fresh_tables() as engine:
            sessions: async_sessionmaker[AsyncSession] = create_sessionmaker(engine)
            queue = PgIndexQueue(sessions)
            await enqueue_records(sessions, queue, [ITEM_ID])
            claimed: list[QueueEntry] = await queue.claim_entries(10, datetime.now(UTC))
            await enqueue_records(sessions, queue, [ITEM_ID])
            await queue.remove_entries([entry.id for entry in claimed])
            remaining: list[QueueEntry] = await queue.claim_entries(
                10, datetime.now(UTC)
            )
            assert len(remaining) == 1
            assert remaining[0].id not in {entry.id for entry in claimed}

    run_async(check)


def test_claim_takes_at_most_the_batch_size_of_records():
    async def check() -> None:
        async with open_fresh_tables() as engine:
            sessions: async_sessionmaker[AsyncSession] = create_sessionmaker(engine)
            queue = PgIndexQueue(sessions)
            await enqueue_records(
                sessions, queue, [f"KI-{number}" for number in range(RECORD_COUNT)]
            )
            claimed: list[QueueEntry] = await queue.claim_entries(
                BATCH_SIZE, datetime.now(UTC)
            )
            assert len({entry.record_id for entry in claimed}) == BATCH_SIZE

    run_async(check)


def test_parked_rows_wait_until_their_retry_time():
    async def check() -> None:
        async with open_fresh_tables() as engine:
            sessions: async_sessionmaker[AsyncSession] = create_sessionmaker(engine)
            queue = PgIndexQueue(sessions)
            await enqueue_records(sessions, queue, [ITEM_ID])
            claimed: list[QueueEntry] = await queue.claim_entries(10, datetime.now(UTC))
            await queue.park_entries([entry.id for entry in claimed], ERROR)
            parked_at: datetime = await get_parked_at(sessions)
            assert await queue.claim_entries(10, parked_at - timedelta(seconds=1)) == []
            assert not await queue.has_pending()
            assert await queue.get_parked_record_ids() == [ITEM_ID]
            due: list[QueueEntry] = await queue.claim_entries(
                10, parked_at + timedelta(seconds=1)
            )
            assert [(entry.record_id, entry.parked) for entry in due] == [
                (ITEM_ID, True)
            ]

    run_async(check)


def test_a_new_save_makes_a_parked_record_due():
    async def check() -> None:
        async with open_fresh_tables() as engine:
            sessions: async_sessionmaker[AsyncSession] = create_sessionmaker(engine)
            queue = PgIndexQueue(sessions)
            await enqueue_records(sessions, queue, [ITEM_ID])
            claimed: list[QueueEntry] = await queue.claim_entries(10, datetime.now(UTC))
            await queue.park_entries([entry.id for entry in claimed], ERROR)
            await enqueue_records(sessions, queue, [ITEM_ID])
            due: list[QueueEntry] = await queue.claim_entries(10, LONG_AGO)
            assert [entry.parked for entry in due] == [True, False]
            assert {entry.record_id for entry in due} == {ITEM_ID}

    run_async(check)


def test_record_failure_counts_attempts_and_keeps_the_error():
    async def check() -> None:
        async with open_fresh_tables() as engine:
            sessions: async_sessionmaker[AsyncSession] = create_sessionmaker(engine)
            queue = PgIndexQueue(sessions)
            await enqueue_records(sessions, queue, [ITEM_ID])
            claimed: list[QueueEntry] = await queue.claim_entries(10, datetime.now(UTC))
            ids: list[int] = [entry.id for entry in claimed]
            assert await queue.record_failure(ids, ERROR) == 1
            assert await queue.record_failure(ids, ERROR) == 2
            async with sessions() as session:
                error: str | None = await session.scalar(
                    select(IndexQueueModel.last_error)
                )
            assert error == ERROR
            again: list[QueueEntry] = await queue.claim_entries(10, datetime.now(UTC))
            assert [entry.attempts for entry in again] == [2]

    run_async(check)


def test_enqueue_all_adds_a_row_per_stored_record():
    async def check() -> None:
        async with open_fresh_tables() as engine:
            sessions: async_sessionmaker[AsyncSession] = create_sessionmaker(engine)
            queue = PgIndexQueue(sessions)
            async with engine.begin() as conn:
                for record_id in (ITEM_ID, GROUP_ID):
                    await add_record(conn, record_id)
            async with sessions() as session, session.begin():
                assert await queue.enqueue_all_records(session) == 2
            claimed: list[QueueEntry] = await queue.claim_entries(10, datetime.now(UTC))
            assert {entry.record_id for entry in claimed} == {ITEM_ID, GROUP_ID}

    run_async(check)


def test_enqueue_without_ids_does_nothing():
    async def check() -> None:
        async with open_fresh_tables() as engine:
            sessions: async_sessionmaker[AsyncSession] = create_sessionmaker(engine)
            queue = PgIndexQueue(sessions)
            await enqueue_records(sessions, queue, [])
            assert not await queue.has_pending()

    run_async(check)


def test_an_enqueue_rolled_back_with_its_write_leaves_no_row():
    async def check() -> None:
        async with open_fresh_tables() as engine:
            sessions: async_sessionmaker[AsyncSession] = create_sessionmaker(engine)
            queue = PgIndexQueue(sessions)
            with pytest.raises(RuntimeError):
                async with sessions() as session, session.begin():
                    await queue.enqueue_records([ITEM_ID], session)
                    raise RuntimeError(ERROR_WRITE)
            assert not await queue.has_pending()

    run_async(check)
