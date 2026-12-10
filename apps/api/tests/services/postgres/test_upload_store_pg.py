"""The upload store on a scratch Postgres: what the API and the worker rely on."""

import asyncio
import os
from collections.abc import AsyncGenerator, Callable, Coroutine
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime, timedelta
from functools import partial

import pytest
from helpers import recreate_tables
from sqlalchemy import func, insert, select, update
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from db import CommonColumn, RecordColumn, RecordModel, UploadModel
from db.names import ActivityColumn, UploadColumn
from db.session import run_write
from services.postgres.owners import ACTIVITY
from services.postgres.upload_store import PgUploadStore
from services.uploads import UpAxis, Upload, UploadStatus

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

type Sessions = async_sessionmaker[AsyncSession]


def run_async(check: Callable[[], Coroutine[object, object, None]]) -> None:
    asyncio.run(check(), loop_factory=asyncio.SelectorEventLoop)


async def wait_until_gone(engine: AsyncEngine, pid: int) -> None:
    """Waits until the backend ``pid`` no longer runs. It is listed for a moment after its connection is dropped."""
    async with engine.connect() as connection:
        while await connection.scalar(
            select(ACTIVITY.c[ActivityColumn.PID]).where(
                ACTIVITY.c[ActivityColumn.PID] == pid
            )
        ):
            await asyncio.sleep(0.02)
            await connection.rollback()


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
                moved: dict[str, Upload] = await store.get_uploads([FIRST_ID], session)
                await set_size(store, session, SECOND_ID, SIZE + 1)
                found: dict[str, Upload] = await store.get_uploads([SECOND_ID], session)
                await set_size(store, session, SECOND_ID, SIZE + 2)
                abandoned: Upload | None = await store.get_abandoned(
                    SECOND_ID, timedelta(0), session
                )
            assert moved[FIRST_ID].updated_at != moved_from
            assert found[SECOND_ID].size_bytes == SIZE + 1
            assert abandoned is not None and abandoned.size_bytes == SIZE + 2

    run_async(run_check)


def test_a_file_moved_to_the_back_is_claimed_after_the_others():
    async def run_check() -> None:
        async with open_store(FIRST_ID, SECOND_ID) as (store, sessions):
            await finish(store, sessions, FIRST_ID, SECOND_ID)
            async with sessions() as session, session.begin():
                await store.move_to_back(FIRST_ID, session)
            async with sessions() as worker, worker.begin():
                claimed: Upload | None = await store.claim_next_to_process(1, worker)
            assert claimed is not None and claimed.file_id == SECOND_ID

    run_async(run_check)


def test_concurrent_workers_respect_the_global_limit_and_fifo_order():
    async def run_check() -> None:
        async with open_store(FIRST_ID, SECOND_ID, "file-3") as (store, sessions):
            await finish(store, sessions, FIRST_ID, SECOND_ID, "file-3")

            claimed: list[Upload | None] = await asyncio.gather(
                *(
                    run_write(sessions, partial(store.claim_next_to_process, 2))
                    for _ in range(3)
                )
            )
            assert {upload.file_id for upload in claimed if upload is not None} == {
                FIRST_ID,
                SECOND_ID,
            }

    run_async(run_check)


def test_a_crashed_worker_job_is_requeued_and_claimed_again():
    async def run_check() -> None:
        async with open_store(FIRST_ID, SECOND_ID) as (store, sessions):
            await finish(store, sessions, FIRST_ID, SECOND_ID)
            engine: AsyncEngine = sessions.kw["bind"]
            async with engine.connect() as connection:
                async with AsyncSession(bind=connection) as crashed_worker:
                    async with crashed_worker.begin():
                        claimed: Upload | None = await store.claim_next_to_process(
                            1, crashed_worker
                        )
                    assert claimed is not None and claimed.file_id == FIRST_ID
                async with sessions() as other_worker, other_worker.begin():
                    assert await store.claim_next_to_process(1, other_worker) is None
                pid: int = (
                    await connection.execute(select(func.pg_backend_pid()))
                ).scalar_one()
                await connection.invalidate()
            await wait_until_gone(engine, pid)

            async with sessions() as restarted_worker, restarted_worker.begin():
                recovered: Upload | None = await store.claim_next_to_process(
                    1, restarted_worker
                )
            assert recovered is not None and recovered.file_id == FIRST_ID

    run_async(run_check)


def test_a_processing_upload_without_a_worker_is_queued_again():
    async def run_check() -> None:
        async with open_store(FIRST_ID) as (store, sessions):
            await finish(store, sessions, FIRST_ID)
            async with sessions() as session, session.begin():
                await session.execute(
                    update(UploadModel).values(status=UploadStatus.PROCESSING)
                )
            async with sessions() as worker, worker.begin():
                claimed: Upload | None = await store.claim_next_to_process(1, worker)
            assert claimed is not None and claimed.file_id == FIRST_ID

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
                abandoned: Upload | None = await store.get_abandoned(
                    FIRST_ID, timedelta(0), session
                )
                not_abandoned: Upload | None = await store.get_abandoned(
                    SECOND_ID, timedelta(0), session
                )
            assert old_ids == [FIRST_ID]
            assert young_ids == []
            assert abandoned is not None and abandoned.source_key.endswith(
                "source.step"
            )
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
