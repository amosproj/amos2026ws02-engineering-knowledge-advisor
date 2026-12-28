import pytest
from helpers import add_record, needs_database, open_fresh_tables, run_async
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from db.session import create_sessionmaker
from services import QueueEntry
from services.postgres.index_queue import PgIndexQueue

pytestmark = needs_database

BATCH_SIZE: int = 50
RECORD_COUNT: int = 120
ITEM_ID: str = "KI-1"
GROUP_ID: str = "AG-1"
ERROR: str = "embedding failed"
ERROR_WRITE: str = "the record write failed"


async def enqueue_records(
    sessions: async_sessionmaker[AsyncSession],
    queue: PgIndexQueue,
    record_ids: list[str],
) -> None:
    async with sessions() as session, session.begin():
        await queue.enqueue_records(record_ids, session)


def test_enqueued_ids_are_claimed_in_order():
    async def check() -> None:
        async with open_fresh_tables() as engine:
            sessions: async_sessionmaker[AsyncSession] = create_sessionmaker(engine)
            queue = PgIndexQueue(sessions)
            await enqueue_records(sessions, queue, [ITEM_ID, GROUP_ID])
            await enqueue_records(sessions, queue, [ITEM_ID])
            claimed: list[QueueEntry] = await queue.claim_entries(10)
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
            claimed: list[QueueEntry] = await queue.claim_entries(10)
            await enqueue_records(sessions, queue, [ITEM_ID])
            await queue.remove_entries([entry.id for entry in claimed])
            remaining: list[QueueEntry] = await queue.claim_entries(10)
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
            claimed: list[QueueEntry] = await queue.claim_entries(BATCH_SIZE)
            assert len({entry.record_id for entry in claimed}) == BATCH_SIZE

    run_async(check)


def test_record_error_keeps_the_error_and_the_rows():
    async def check() -> None:
        async with open_fresh_tables() as engine:
            sessions: async_sessionmaker[AsyncSession] = create_sessionmaker(engine)
            queue = PgIndexQueue(sessions)
            await enqueue_records(sessions, queue, [ITEM_ID])
            claimed: list[QueueEntry] = await queue.claim_entries(10)
            await queue.record_error([entry.id for entry in claimed], ERROR, 0)
            assert await queue.claim_entries(10) == [
                QueueEntry(claimed[0].id, ITEM_ID, ERROR)
            ]
            assert not await queue.has_pending()

    run_async(check)


def test_failed_records_are_claimed_after_the_others():
    async def check() -> None:
        async with open_fresh_tables() as engine:
            sessions: async_sessionmaker[AsyncSession] = create_sessionmaker(engine)
            queue = PgIndexQueue(sessions)
            await enqueue_records(sessions, queue, [ITEM_ID])
            failed: list[QueueEntry] = await queue.claim_entries(10)
            await queue.record_error([entry.id for entry in failed], ERROR, 0)
            await enqueue_records(sessions, queue, [GROUP_ID])
            claimed: list[QueueEntry] = await queue.claim_entries(1)
            assert [entry.record_id for entry in claimed] == [GROUP_ID]

    run_async(check)


def test_a_failed_record_waits_until_saved_again_before_its_retry():
    async def check() -> None:
        async with open_fresh_tables() as engine:
            sessions: async_sessionmaker[AsyncSession] = create_sessionmaker(engine)
            queue = PgIndexQueue(sessions)
            await enqueue_records(sessions, queue, [ITEM_ID])
            failed: list[QueueEntry] = await queue.claim_entries(10)
            await queue.record_error([entry.id for entry in failed], ERROR, 3600)
            assert await queue.claim_entries(10) == []

            await enqueue_records(sessions, queue, [ITEM_ID])
            claimed: list[QueueEntry] = await queue.claim_entries(10)
            assert [entry.last_error for entry in claimed] == [ERROR, None]

    run_async(check)


def test_failed_records_take_turns():
    async def check() -> None:
        async with open_fresh_tables() as engine:
            sessions: async_sessionmaker[AsyncSession] = create_sessionmaker(engine)
            queue = PgIndexQueue(sessions)
            await enqueue_records(sessions, queue, [ITEM_ID, GROUP_ID])
            for entry in await queue.claim_entries(10):
                await queue.record_error([entry.id], ERROR, 0)

            first: list[QueueEntry] = await queue.claim_entries(1)
            await queue.record_error([entry.id for entry in first], ERROR, 0)
            second: list[QueueEntry] = await queue.claim_entries(1)

            assert [first[0].record_id, second[0].record_id] == [ITEM_ID, GROUP_ID]

    run_async(check)


def test_ensure_queued_adds_a_row_only_for_records_without_one():
    async def check() -> None:
        async with open_fresh_tables() as engine:
            sessions: async_sessionmaker[AsyncSession] = create_sessionmaker(engine)
            queue = PgIndexQueue(sessions)
            await enqueue_records(sessions, queue, [ITEM_ID])
            failed: list[QueueEntry] = await queue.claim_entries(10)
            await queue.record_error([entry.id for entry in failed], ERROR, 0)

            async with sessions() as session, session.begin():
                await queue.ensure_queued([ITEM_ID, GROUP_ID], session)

            claimed: list[QueueEntry] = await queue.claim_entries(10)
            assert [(entry.record_id, entry.last_error) for entry in claimed] == [
                (ITEM_ID, ERROR),
                (GROUP_ID, None),
            ]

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
            claimed: list[QueueEntry] = await queue.claim_entries(10)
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
