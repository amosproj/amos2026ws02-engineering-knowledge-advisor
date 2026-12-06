"""The upload store on a scratch Postgres: what the API and the CAD file worker rely on."""

import asyncio
import os
from collections.abc import AsyncGenerator, Callable, Coroutine
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime, timedelta

import pytest
from helpers import recreate_tables
from sqlalchemy import Select, TextClause, insert, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from db import CommonColumn, RecordColumn, RecordModel, UploadModel
from db.names import UploadColumn
from services.postgres.upload_store import PgUploadStore
from services.uploads import LockTimeoutError, UpAxis, Upload, UploadStatus

URL: str = os.environ.get("API_TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(
    not URL,
    reason="set API_TEST_DATABASE_URL to a scratch Postgres",
)

FIRST_ID: str = "file-1"
MODEL_KEY: str = "files/file-1/model.glb"
PREVIEW_KEY: str = "files/file-1/preview.png"
SECOND_ID: str = "file-2"
MISSING_ID: str = "file-9"
SIZE: int = 300
SHA256: str = "a" * 64
FILE_MISMATCH: str = "file_mismatch"
SELECT_LOCK_WAITS: TextClause = text(
    "SELECT count(*) FROM pg_stat_activity"
    " WHERE datname = current_database() AND wait_event_type = 'Lock'"
)

type Sessions = async_sessionmaker[AsyncSession]


def run_async(check: Callable[[], Coroutine[object, object, None]]) -> None:
    asyncio.run(check(), loop_factory=asyncio.SelectorEventLoop)


@asynccontextmanager
async def open_store(*file_ids: str) -> AsyncGenerator[tuple[PgUploadStore, Sessions]]:
    """Fresh tables with one record per file id, each upload registered (``uploading``), in this order."""
    engine: AsyncEngine = create_async_engine(URL)
    store = PgUploadStore()
    sessions: Sessions = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with engine.begin() as conn:
            await recreate_tables(conn)
        for file_id in file_ids:
            async with sessions() as session, session.begin():
                await session.execute(
                    insert(RecordModel).values(
                        {
                            CommonColumn.ID: file_id,
                            RecordColumn.CLS: "CadFile",
                            RecordColumn.GRAPH: {},
                            RecordColumn.INPUT: {},
                            RecordColumn.ONTOLOGY_VERSION: "test",
                        }
                    )
                )
                await store.start_upload(
                    file_id, f"files/{file_id}/source.step", SIZE, session
                )
        yield store, sessions
    finally:
        await engine.dispose()


async def get_upload(store: PgUploadStore, sessions: Sessions, file_id: str) -> Upload:
    async with sessions() as session:
        return (await store.get_uploads([file_id], session))[file_id]


async def set_size(
    store: PgUploadStore, session: AsyncSession, file_id: str, size_bytes: int
) -> None:
    await session.execute(
        update(store.table)
        .where(UploadModel.file_id == file_id)
        .values({UploadColumn.SIZE_BYTES: size_bytes})
    )


async def finish(store: PgUploadStore, sessions: Sessions, *file_ids: str) -> None:
    """Moves the files to processing, one transaction each, so they queue in this order."""
    for file_id in file_ids:
        async with sessions() as session, session.begin():
            await store.finish_upload(file_id, None, session)


def test_an_upload_is_finished_once():
    async def run_check() -> None:
        async with open_store(FIRST_ID, SECOND_ID) as (store, sessions):
            async with sessions() as session, session.begin():
                finished: Upload | None = await store.finish_upload(
                    FIRST_ID, None, session
                )
                failed: Upload | None = await store.finish_upload(
                    SECOND_ID, FILE_MISMATCH, session
                )
                again: Upload | None = await store.finish_upload(
                    FIRST_ID, None, session
                )
            assert finished is not None and finished.status == UploadStatus.QUEUED
            assert failed is not None and failed.status == UploadStatus.FAILED
            assert failed.error_code == FILE_MISMATCH
            assert again is None

    run_async(run_check)


def test_reads_after_writes_in_one_session_return_written_uploads():
    async def run_check() -> None:
        async with open_store(FIRST_ID, SECOND_ID) as (store, sessions):
            await finish(store, sessions, FIRST_ID)
            async with sessions() as session, session.begin():
                first: UploadModel | None = await session.get(UploadModel, FIRST_ID)
                second: UploadModel | None = await session.get(UploadModel, SECOND_ID)
                assert first is not None and second is not None

                moved_from: datetime = first.updated_at
                await store.move_to_back(FIRST_ID, session)
                taken: Upload | None = await store.lock_next_to_process(session)
                await set_size(store, session, SECOND_ID, SIZE + 1)
                found: dict[str, Upload] = await store.get_uploads([SECOND_ID], session)
                await set_size(store, session, SECOND_ID, SIZE + 2)
                abandoned: Upload | None = await store.lock_abandoned(
                    SECOND_ID, timedelta(0), session
                )
            assert taken is not None and taken.updated_at != moved_from
            assert found[SECOND_ID].size_bytes == SIZE + 1
            assert abandoned is not None and abandoned.size_bytes == SIZE + 2

    run_async(run_check)


def test_the_worker_takes_the_oldest_waiting_file_and_skips_locked_ones():
    async def run_check() -> None:
        async with open_store(FIRST_ID, SECOND_ID) as (store, sessions):
            await finish(store, sessions, FIRST_ID, SECOND_ID)
            async with sessions() as first, first.begin():
                taken: Upload | None = await store.lock_next_to_process(first)
                async with sessions() as second, second.begin():
                    next_taken: Upload | None = await store.lock_next_to_process(second)
                    # a locked file is not moved
                    await store.move_to_back(FIRST_ID, second)
            assert taken is not None and taken.file_id == FIRST_ID
            assert next_taken is not None and next_taken.file_id == SECOND_ID

            async with sessions() as session, session.begin():
                await store.move_to_back(FIRST_ID, session)
            async with sessions() as session, session.begin():
                after_move: Upload | None = await store.lock_next_to_process(session)
            assert after_move is not None and after_move.file_id == SECOND_ID

    run_async(run_check)


def test_concurrent_workers_respect_the_global_limit_and_fifo_order():
    async def run_check() -> None:
        async with open_store(FIRST_ID, SECOND_ID, "file-3") as (store, sessions):
            await finish(store, sessions, FIRST_ID, SECOND_ID, "file-3")

            async def claim() -> tuple[AsyncSession, Upload | None]:
                session: AsyncSession = sessions()
                async with session.begin():
                    upload: Upload | None = await store.claim_next_to_process(
                        2, session
                    )
                return session, upload

            claimed: tuple[
                tuple[AsyncSession, Upload | None], ...
            ] = await asyncio.gather(claim(), claim(), claim())
            uploads: list[Upload] = [
                upload for _, upload in claimed if upload is not None
            ]
            assert {upload.file_id for upload in uploads} == {FIRST_ID, SECOND_ID}

            for session, upload in claimed:
                if upload is not None:
                    async with session.begin():
                        await store.release_job_lock(upload.file_id, session)
                await session.close()

    run_async(run_check)


def test_a_crashed_worker_job_is_requeued_and_claimed_again():
    async def run_check() -> None:
        async with open_store(FIRST_ID, SECOND_ID) as (store, sessions):
            await finish(store, sessions, FIRST_ID, SECOND_ID)
            crashed_worker: AsyncSession = sessions()
            async with crashed_worker.begin():
                claimed: Upload | None = await store.claim_next_to_process(
                    1, crashed_worker
                )
            assert claimed is not None and claimed.file_id == FIRST_ID

            async with crashed_worker.begin():
                await store.release_job_lock(claimed.file_id, crashed_worker)
            await crashed_worker.close()

            async with sessions() as restarted_worker, restarted_worker.begin():
                recovered: Upload | None = await store.claim_next_to_process(
                    1, restarted_worker
                )
                assert recovered is not None and recovered.file_id == FIRST_ID
                await store.release_job_lock(recovered.file_id, restarted_worker)

    run_async(run_check)


def test_queue_positions_exclude_running_uploads():
    async def run_check() -> None:
        async with open_store(FIRST_ID, SECOND_ID, "file-3", "file-4") as (
            store,
            sessions,
        ):
            await finish(store, sessions, FIRST_ID, SECOND_ID, "file-3", "file-4")
            engine: AsyncEngine = sessions.kw["bind"]
            async with (
                engine.connect() as first_connection,
                engine.connect() as second_connection,
                AsyncSession(bind=first_connection) as first_worker,
                AsyncSession(bind=second_connection) as second_worker,
            ):
                async with first_worker.begin():
                    first: Upload | None = await store.claim_next_to_process(
                        2, first_worker
                    )
                async with second_worker.begin():
                    second: Upload | None = await store.claim_next_to_process(
                        2, second_worker
                    )
                assert first is not None and second is not None
                assert (first.file_id, second.file_id) == (FIRST_ID, SECOND_ID)

                async with sessions() as session:
                    positions: dict[str, int] = await store.get_queue_positions(
                        [FIRST_ID, SECOND_ID, "file-3", "file-4"], session
                    )
                assert positions == {"file-3": 1, "file-4": 2}

                for worker, upload in ((first_worker, first), (second_worker, second)):
                    async with worker.begin():
                        await store.release_job_lock(upload.file_id, worker)

    run_async(run_check)


def test_the_same_content_may_be_ready_twice():
    async def run_check() -> None:
        async with open_store(FIRST_ID, SECOND_ID) as (store, sessions):
            await finish(store, sessions, FIRST_ID, SECOND_ID)
            async with sessions() as session, session.begin():
                await store.set_ready(FIRST_ID, SHA256, MODEL_KEY, PREVIEW_KEY, session)
                await store.set_ready(SECOND_ID, SHA256, None, None, session)

            for file_id in (FIRST_ID, SECOND_ID):
                assert (await get_upload(store, sessions, file_id)).status == "ready"

    run_async(run_check)


def test_set_ready_stores_the_keys_or_none():
    async def run_check() -> None:
        async with open_store(FIRST_ID, SECOND_ID) as (store, sessions):
            await finish(store, sessions, FIRST_ID, SECOND_ID)
            async with sessions() as session, session.begin():
                await store.set_ready(FIRST_ID, SHA256, MODEL_KEY, PREVIEW_KEY, session)
                await store.set_ready(SECOND_ID, SHA256, None, None, session)

            first: Upload = await get_upload(store, sessions, FIRST_ID)
            second: Upload = await get_upload(store, sessions, SECOND_ID)
            assert (first.model_key, first.preview_key) == (MODEL_KEY, PREVIEW_KEY)
            assert (second.model_key, second.preview_key) == (None, None)

    run_async(run_check)


def test_the_up_axis_is_set_on_ready_files_only():
    async def run_check() -> None:
        async with open_store(FIRST_ID, SECOND_ID) as (store, sessions):
            await finish(store, sessions, FIRST_ID)
            async with sessions() as session, session.begin():
                await store.set_ready(FIRST_ID, SHA256, MODEL_KEY, PREVIEW_KEY, session)
            ready: Upload = await get_upload(store, sessions, FIRST_ID)
            assert ready.up_axis == UpAxis.Z

            async with sessions() as session, session.begin():
                refused: Upload | None = await store.set_up_axis(
                    SECOND_ID, UpAxis.Y, session
                )
                changed: Upload | None = await store.set_up_axis(
                    FIRST_ID, UpAxis.MINUS_Y, session
                )
            assert refused is None
            # nothing but the axis changes, updated_at included
            assert changed == replace(ready, up_axis=UpAxis.MINUS_Y)

    run_async(run_check)


def test_restarting_a_failed_upload_clears_the_keys():
    async def run_check() -> None:
        async with open_store(FIRST_ID) as (store, sessions):
            async with sessions() as session, session.begin():
                await store.finish_upload(FIRST_ID, FILE_MISMATCH, session)
                # a leftover key, e.g. written by an older worker
                await session.execute(
                    update(store.table).values(
                        {
                            UploadColumn.MODEL_KEY: MODEL_KEY,
                            UploadColumn.PREVIEW_KEY: PREVIEW_KEY,
                        }
                    )
                )
                restarted: Upload | None = await store.start_upload(
                    FIRST_ID, f"files/{FIRST_ID}/source.step", SIZE, session
                )
            assert restarted is not None
            assert (restarted.model_key, restarted.preview_key) == (None, None)

    run_async(run_check)


def test_abandoned_uploads_are_found_by_age():
    async def run_check() -> None:
        async with open_store(FIRST_ID, SECOND_ID) as (store, sessions):
            await finish(store, sessions, SECOND_ID)
            async with sessions() as session, session.begin():
                old_ids: list[str] = await store.get_abandoned_ids(
                    timedelta(0), session
                )
                young_ids: list[str] = await store.get_abandoned_ids(
                    timedelta(hours=1), session
                )
                locked: Upload | None = await store.lock_abandoned(
                    FIRST_ID, timedelta(0), session
                )
                not_abandoned: Upload | None = await store.lock_abandoned(
                    SECOND_ID, timedelta(0), session
                )
            assert old_ids == [FIRST_ID]
            assert young_ids == []
            assert locked is not None and locked.source_key.endswith("source.step")
            assert not_abandoned is None

    run_async(run_check)


def test_failed_and_missing_files_are_not_kept():
    async def run_check() -> None:
        async with open_store(FIRST_ID, SECOND_ID) as (store, sessions):
            async with sessions() as session, session.begin():
                await store.finish_upload(SECOND_ID, FILE_MISMATCH, session)
                kept_ids: set[str] = await store.get_kept_ids(
                    [FIRST_ID, SECOND_ID, MISSING_ID], session
                )
            assert kept_ids == {FIRST_ID}

    run_async(run_check)


def test_an_upload_restarts_until_its_file_is_processed():
    async def run_check() -> None:
        async with open_store(FIRST_ID, SECOND_ID) as (store, sessions):
            await finish(store, sessions, SECOND_ID)
            async with sessions() as session, session.begin():
                await store.finish_upload(FIRST_ID, FILE_MISMATCH, session)
                restarted: Upload | None = await store.start_upload(
                    FIRST_ID, f"files/{FIRST_ID}/source.step", SIZE + 1, session
                )
                kept: Upload | None = await store.start_upload(
                    SECOND_ID, f"files/{SECOND_ID}/source.step", SIZE + 1, session
                )
            assert restarted is not None
            assert (restarted.status, restarted.error_code, restarted.size_bytes) == (
                "uploading",
                None,
                SIZE + 1,
            )
            assert kept is None
            assert (await get_upload(store, sessions, SECOND_ID)).size_bytes == SIZE

            async with sessions() as session, session.begin():
                await store.delete_upload(FIRST_ID, session)
                remaining: dict[str, Upload] = await store.get_uploads(
                    [FIRST_ID, SECOND_ID], session
                )
            assert list(remaining) == [SECOND_ID]

    run_async(run_check)


async def wait_for_a_lock_wait(sessions: Sessions) -> None:
    while True:
        async with sessions() as session:
            waiting: int = (await session.execute(SELECT_LOCK_WAITS)).scalar_one()
        if waiting:
            return
        await asyncio.sleep(0.05)


def test_a_deadlock_in_a_limited_wait_is_a_lock_timeout():
    """The worker holds the upload and waits for the record a new upload form holds while waiting for the upload."""

    async def run_check() -> None:
        async with open_store(FIRST_ID) as (store, sessions):
            await finish(store, sessions, FIRST_ID)
            lock_record: Select[RecordModel] = (
                select(RecordModel).where(RecordModel.id == FIRST_ID).with_for_update()
            )

            async def request_upload_form() -> None:
                async with sessions() as session, session.begin():
                    await session.execute(lock_record)
                    async with store.limit_lock_wait(session):
                        await store.start_upload(
                            FIRST_ID, f"files/{FIRST_ID}/source.step", SIZE, session
                        )

            async with sessions() as worker, worker.begin():
                assert await store.lock_next_to_process(worker) is not None
                request: asyncio.Task[None] = asyncio.create_task(request_upload_form())
                await wait_for_a_lock_wait(sessions)
                # Postgres breaks the deadlock in the request, which waited first
                await worker.execute(lock_record)
                with pytest.raises(LockTimeoutError) as raised:
                    await request
            cause: BaseException | None = raised.value.__cause__
            assert isinstance(cause, DBAPIError)
            assert getattr(cause.orig, "sqlstate", None) == "40P01"

    run_async(run_check)
