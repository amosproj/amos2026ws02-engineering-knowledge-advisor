"""Worker: checks uploaded STEP files, cleans up abandoned uploads and orphan objects, and indexes saved records.

Run with `python -m worker`. See the "Storage and background jobs" section of the api/README.
"""

import asyncio
import logging
import shutil
import signal
import tempfile
import threading
import time
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path

import anyio
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from config.embedding import EMBEDDING_DIMENSIONS
from config.settings import Settings, get_settings
from db.session import (
    create_catalog_service,
    create_embedding_service,
    create_engine,
    create_knowledge_index,
    create_ograg_service,
    create_read_committed_sessionmaker,
    create_read_only_sessionmaker,
    create_sessionmaker,
)
from logger import logger
from services import ConflictError, EmbeddingService
from services.catalog import CatalogService
from services.embedding.http_service import HttpEmbeddingService
from services.embedding_service import MODEL_NAME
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
    """Track when each worker loop last made progress."""

    def __init__(self, loops: int) -> None:
        self._last = 0.0
        self._last_seen: list[float] = [time.monotonic()] * loops
        self._lock = threading.Lock()

    def beat(self, loop: int) -> None:
        with self._lock:
            self._last_seen[loop] = time.monotonic()

    def should_write(self) -> bool:
        with self._lock:
            now: float = time.monotonic()
            if now - self._last >= HEARTBEAT_INTERVAL_SECONDS and all(
                now - seen < HEARTBEAT_STALE_SECONDS for seen in self._last_seen
            ):
                self._last = now
                return True
        return False


@asynccontextmanager
async def _temporary_heartbeat_directory() -> AsyncGenerator[Path]:
    directory: str = await anyio.to_thread.run_sync(
        partial(tempfile.mkdtemp, prefix="worker-heartbeat-")
    )
    try:
        yield Path(directory)
    finally:
        await anyio.to_thread.run_sync(shutil.rmtree, directory)


async def _write_heartbeat_file(
    heartbeat: Heartbeat, file: anyio.AsyncFile[str]
) -> None:
    if heartbeat.should_write():
        await file.seek(0)
        await file.write("alive")
        await file.flush()


async def _run_heartbeat_file(
    heartbeat: Heartbeat, file: anyio.AsyncFile[str], stopping: threading.Event
) -> None:
    while not stopping.is_set():
        await _write_heartbeat_file(heartbeat, file)
        await pause_worker(stopping, HEARTBEAT_INTERVAL_SECONDS)


async def run() -> None:
    settings: Settings = get_settings()
    engine: AsyncEngine = create_engine(settings)
    sessions: async_sessionmaker[AsyncSession] = create_sessionmaker(engine)
    ograg: OgRagService = create_ograg_service(settings, sessions)
    catalog: CatalogService = create_catalog_service(settings, ograg)
    embeddings: HttpEmbeddingService = create_embedding_service(settings)
    jobs: int = settings.cad_queue.max_concurrent_jobs
    try:
        async with (
            _temporary_heartbeat_directory() as heartbeat_dir,
            await anyio.open_file(
                heartbeat_dir / "heartbeat", mode="w"
            ) as heartbeat_file,
        ):
            heartbeat = Heartbeat(jobs + 2)
            indexer: Indexer = _create_indexer(
                settings,
                create_read_committed_sessionmaker(engine),
                ograg,
                embeddings,
                partial(heartbeat.beat, jobs + 1),
            )
            async with asyncio.TaskGroup() as tasks:
                tasks.create_task(
                    _run_heartbeat_file(heartbeat, heartbeat_file, stopping)
                )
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
                            catalog,
                            settings,
                            stopping,
                            partial(heartbeat.beat, job),
                        )
                    )
    finally:
        await embeddings.close()
        await engine.dispose()
    logger.info(LOG_WORKER_STOPPED)


def _create_indexer(
    settings: Settings,
    sessions: async_sessionmaker[AsyncSession],
    ograg: OgRagService,
    embeddings: EmbeddingService,
    beat: Callable[[], None],
) -> Indexer:
    records = PgRecordStore(
        sessions,
        identity_property_names=ograg.ontology.get_identity_property_names(),
    )
    queue = PgIndexQueue(sessions)
    return Indexer(
        queue,
        create_knowledge_index(sessions, ograg.ontology, records, queue, embeddings),
        PgGraphStore(sessions),
        PgVectorStore(sessions),
        settings.indexer,
        MODEL_NAME,
        EMBEDDING_DIMENSIONS,
        beat=beat,
    )


async def _run_jobs(
    engine: AsyncEngine,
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
