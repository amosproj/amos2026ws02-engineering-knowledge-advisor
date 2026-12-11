"""CAD file worker: checks uploaded STEP files and cleans up abandoned uploads and orphan objects.

Run with `python -m cad_file_worker`. See the "Storage and background jobs" section of the api/README.
"""

import asyncio
import logging
import signal
import threading
import time
from collections.abc import Callable
from functools import partial
from pathlib import Path

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from cad_file_worker.cleanup import delete_orphan_objects, expire_abandoned_uploads
from cad_file_worker.errors import StopRequested
from cad_file_worker.processing import process_next_cad_upload
from config.settings import Settings, get_settings
from db.session import (
    create_catalog_service,
    create_engine,
    create_ograg_service,
    create_sessionmaker,
)
from logger import logger
from services import ConflictError
from services.catalog import CatalogService
from services.object_storage import ObjectStorageError
from services.postgres.vector_store import PgVectorStore

PROCESSING_POLL_SECONDS: int = 2
RETRY_PAUSE_SECONDS: int = 30
CLEANUP_INTERVAL_SECONDS: int = 60 * 60

HEARTBEAT_FILE: Path = Path("/tmp/cad-file-worker-heartbeat")
HEARTBEAT_INTERVAL_SECONDS: int = 10
HEARTBEAT_STALE_SECONDS: int = 45

TRANSIENT_ERRORS: tuple[type[Exception], ...] = (
    ObjectStorageError,
    SQLAlchemyError,
    ConflictError,
    OSError,
)

# set on SIGTERM; the file scan checks it between chunks, as a thread cannot be cancelled
stopping = threading.Event()


class Heartbeat:
    """Touch a file regularly so the container healthcheck can tell every loop is alive."""

    def __init__(self, path: Path, loops: int) -> None:
        self._path = path
        self._last = 0.0
        self._last_seen: list[float] = [time.monotonic()] * loops

    def beat(self, loop: int) -> None:
        now: float = time.monotonic()
        self._last_seen[loop] = now
        if now - self._last >= HEARTBEAT_INTERVAL_SECONDS and all(
            now - seen < HEARTBEAT_STALE_SECONDS for seen in self._last_seen
        ):
            self._path.touch()
            self._last = now


async def run() -> None:
    settings: Settings = get_settings()
    engine: AsyncEngine = create_engine(settings)
    sessions: async_sessionmaker[AsyncSession] = create_sessionmaker(engine)
    catalog: CatalogService = create_catalog_service(
        settings, create_ograg_service(settings, sessions, PgVectorStore(sessions))
    )
    jobs: int = settings.cad_queue.max_concurrent_jobs
    heartbeat: Heartbeat = Heartbeat(HEARTBEAT_FILE, jobs + 1)
    try:
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(
                _run_cleanup_loop(sessions, catalog, partial(heartbeat.beat, jobs))
            )
            for job in range(jobs):
                tasks.create_task(
                    _run_jobs(
                        engine,
                        sessions,
                        catalog,
                        settings,
                        stopping,
                        partial(heartbeat.beat, job),
                    )
                )
    finally:
        await engine.dispose()
    logger.info("CAD file worker stopped")


async def _run_jobs(
    engine: AsyncEngine,
    sessions: async_sessionmaker[AsyncSession],
    catalog: CatalogService,
    settings: Settings,
    stopping: threading.Event,
    beat: Callable[[], None],
) -> None:
    while not stopping.is_set():
        beat()
        try:
            processed: bool = await process_next_cad_upload(
                engine,
                sessions,
                catalog,
                stopping,
                beat,
                settings.cad_queue.max_concurrent_jobs,
            )
        except StopRequested:
            return
        except TRANSIENT_ERRORS:
            logger.exception(f"Processing failed, retrying in {RETRY_PAUSE_SECONDS} s")
            await _pause(RETRY_PAUSE_SECONDS)
            continue
        if not processed:
            await _pause(PROCESSING_POLL_SECONDS)


async def _run_cleanup_loop(
    sessions: async_sessionmaker[AsyncSession],
    catalog: CatalogService,
    beat: Callable[[], None],
) -> None:
    next_cleanup: float = 0.0
    while not stopping.is_set():
        beat()
        if time.monotonic() >= next_cleanup:
            await _run_cleanup(sessions, catalog, beat)
            next_cleanup = time.monotonic() + CLEANUP_INTERVAL_SECONDS
        await _pause(min(PROCESSING_POLL_SECONDS, next_cleanup - time.monotonic()))


async def _run_cleanup(
    sessions: async_sessionmaker[AsyncSession],
    catalog: CatalogService,
    beat: Callable[[], None],
) -> None:
    try:
        await expire_abandoned_uploads(sessions, catalog, stopping, beat)
        await delete_orphan_objects(sessions, catalog, stopping, beat)
    except TRANSIENT_ERRORS:
        logger.exception("Cleanup failed, retrying at the next interval")


async def _pause(seconds: float) -> None:
    """Sleep, but wake up as soon as the worker is asked to stop."""
    await asyncio.to_thread(stopping.wait, seconds)


def _stop(*_: object) -> None:
    stopping.set()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    signal.signal(signal.SIGTERM, _stop)
    logger.info("CAD file worker started")
    asyncio.run(run())
