"""Worker: checks uploaded STEP files, cleans up abandoned uploads and orphan objects, and indexes saved records.

Run with `python -m worker`. See the "Storage and background jobs" section of the api/README.
"""

import asyncio
import logging
import signal
import tempfile
import threading
import time
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import IO

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from config.settings import Settings, get_settings
from db.session import (
    create_catalog_service,
    create_engine,
    create_knowledge_index,
    create_ograg_service,
    create_read_committed_sessionmaker,
    create_read_only_sessionmaker,
    create_sessionmaker,
)
from logger import logger
from services import ConflictError
from services.catalog import CatalogService
from services.graph.graph_store import PgGraphStore
from services.object_storage import ObjectStorageError
from services.ograg.service import OgRagService
from services.postgres.index_queue import PgIndexQueue
from services.postgres.record_store import PgRecordStore
from services.postgres.vector_store import PgVectorStore
from worker import pause_worker
from worker.cad.cleanup import delete_orphan_objects, expire_abandoned_uploads
from worker.cad.errors import StopRequested
from worker.cad.processing import process_next_cad_upload
from worker.indexing.indexer import Indexer, run_indexer

LOG_WORKER_STARTED: str = "Worker started"
LOG_WORKER_STOPPED: str = "Worker stopped"
PROCESSING_POLL_SECONDS: int = 2
RETRY_PAUSE_SECONDS: int = 30
CLEANUP_INTERVAL_SECONDS: int = 60 * 60

HEARTBEAT_DIR: Path = Path("/tmp/worker-heartbeats")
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

    def __init__(self, file: IO[str], loops: int) -> None:
        self._file = file
        self._last = 0.0
        self._last_seen: list[float] = [time.monotonic()] * loops

    def beat(self, loop: int) -> None:
        now: float = time.monotonic()
        self._last_seen[loop] = now
        if now - self._last >= HEARTBEAT_INTERVAL_SECONDS and all(
            now - seen < HEARTBEAT_STALE_SECONDS for seen in self._last_seen
        ):
            self._file.seek(0)
            self._file.write("alive")
            self._file.flush()
            self._last = now


async def run() -> None:
    settings: Settings = get_settings()
    engine: AsyncEngine = create_engine(settings)
    sessions: async_sessionmaker[AsyncSession] = create_sessionmaker(engine)
    ograg: OgRagService = create_ograg_service(settings, sessions)
    catalog: CatalogService = create_catalog_service(settings, ograg)
    jobs: int = settings.cad_queue.max_concurrent_jobs
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", prefix="heartbeat-", dir=HEARTBEAT_DIR
        ) as heartbeat_file:
            heartbeat = Heartbeat(heartbeat_file.file, jobs + 2)
            indexer: Indexer = _create_indexer(
                settings,
                create_read_committed_sessionmaker(engine),
                ograg,
                partial(heartbeat.beat, jobs + 1),
            )
            async with asyncio.TaskGroup() as tasks:
                tasks.create_task(
                    _run_cleanup_loop(
                        sessions,
                        create_read_only_sessionmaker(engine),
                        catalog,
                        partial(heartbeat.beat, jobs),
                    )
                )
                tasks.create_task(run_indexer(engine, indexer, stopping))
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
    logger.info(LOG_WORKER_STOPPED)


def _create_indexer(
    settings: Settings,
    sessions: async_sessionmaker[AsyncSession],
    ograg: OgRagService,
    beat: Callable[[], None],
) -> Indexer:
    records = PgRecordStore(
        sessions,
        identity_property_names=ograg.ontology.get_identity_property_names(),
    )
    queue = PgIndexQueue(sessions)
    return Indexer(
        queue,
        partial(
            create_knowledge_index, settings, sessions, ograg.ontology, records, queue
        ),
        records,
        PgGraphStore(sessions),
        PgVectorStore(sessions),
        settings.indexer,
        beat=beat,
    )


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
                catalog,
                stopping,
                beat,
                settings.cad_queue.max_concurrent_jobs,
            )
        except StopRequested:
            return
        except TRANSIENT_ERRORS:
            logger.exception(f"Processing failed, retrying in {RETRY_PAUSE_SECONDS} s")
            await pause_worker(stopping, RETRY_PAUSE_SECONDS)
            continue
        if not processed:
            await pause_worker(stopping, PROCESSING_POLL_SECONDS)


async def _run_cleanup_loop(
    sessions: async_sessionmaker[AsyncSession],
    read_sessions: async_sessionmaker[AsyncSession],
    catalog: CatalogService,
    beat: Callable[[], None],
) -> None:
    next_cleanup: float = 0.0
    while not stopping.is_set():
        beat()
        if time.monotonic() >= next_cleanup:
            await _run_cleanup(sessions, read_sessions, catalog, beat)
            next_cleanup = time.monotonic() + CLEANUP_INTERVAL_SECONDS
        await pause_worker(
            stopping, min(PROCESSING_POLL_SECONDS, next_cleanup - time.monotonic())
        )


async def _run_cleanup(
    sessions: async_sessionmaker[AsyncSession],
    read_sessions: async_sessionmaker[AsyncSession],
    catalog: CatalogService,
    beat: Callable[[], None],
) -> None:
    try:
        await expire_abandoned_uploads(sessions, read_sessions, catalog, stopping, beat)
        await delete_orphan_objects(read_sessions, catalog, stopping, beat)
    except TRANSIENT_ERRORS:
        logger.exception("Cleanup failed, retrying at the next interval")


def _stop(*_: object) -> None:
    stopping.set()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    signal.signal(signal.SIGTERM, _stop)
    logger.info(LOG_WORKER_STARTED)
    asyncio.run(run())
