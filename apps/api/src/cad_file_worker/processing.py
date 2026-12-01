import asyncio
import gzip
import shutil
import tempfile
import threading
import time
from collections.abc import Callable, Generator, Iterator
from contextlib import closing
from pathlib import Path
from typing import BinaryIO

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from cad_file_worker.conversion import Conversion, convert_step_file
from cad_file_worker.errors import ConversionTimeoutError, StopRequested
from cad_file_worker.preview import create_preview
from cad_file_worker.step_file import StepFileScan, scan_step_file
from logger import logger
from services import UnstorableValueError
from services.cad.errors import PreviewError, StepImportError
from services.cad.model import CadModel
from services.catalog import CatalogService
from services.catalog.files import (
    MODEL_CONTENT_TYPE,
    MODEL_FILE_NAME,
    PREVIEW_CONTENT_TYPE,
    PREVIEW_FILE_NAME,
    get_model_key,
    get_preview_key,
)
from services.object_storage import ObjectStorageError
from services.ograg.service import ParentLimitError, RecordError
from services.uploads import Upload, UploadStore

CHUNK_SIZE: int = 8 * 1024 * 1024
MAX_PROCESSING_SECONDS: int = 30 * 60
MAX_CONVERSION_SECONDS: int = 30 * 60
MAX_PREVIEW_SECONDS: int = 2 * 60
# gzip's default (9) is several times slower for a few percent less
GZIP_LEVEL: int = 6

UPLOAD_NOT_FOUND: str = "upload_not_found"
INVALID_STEP_FILE: str = "invalid_step_file"
PARSE_ERROR: str = "parse_error"
IMPORT_ERROR: str = "import_error"
PROCESSING_TIMEOUT: str = "processing_timeout"


async def process_next_cad_upload(
    engine: AsyncEngine,
    sessions: async_sessionmaker[AsyncSession],
    catalog: CatalogService,
    stopping: threading.Event,
    on_progress: Callable[[], None],
    max_concurrent_jobs: int,
) -> bool:
    """Process one queued STEP file, returning False when the queue is empty or at capacity.

    A database advisory lock protects the claimed job between transactions and is released on
    process exit. The upload row stays locked during parsing/import, so a crash rolls that work
    back; the next claimant requeues processing rows whose job lock is free.
    """
    locked_id: str | None = None
    async with engine.connect() as connection, AsyncSession(
        bind=connection, expire_on_commit=False
    ) as session:
        try:
            async with session.begin():
                upload: Upload | None = await catalog.uploads.claim_next_to_process(
                    max_concurrent_jobs, session
                )
            if upload is None:
                return False

            locked_id = upload.file_id
            source_key = upload.source_key
            logger.info(f"Processing CAD file {locked_id}")
            try:
                async with session.begin():
                    processing_upload: Upload | None = (
                        await catalog.uploads.lock_processing(locked_id, session)
                    )
                    if processing_upload is None:
                        return True
                    error_code: str | None = await _process(
                        catalog, session, processing_upload, stopping, on_progress
                    )
                    if error_code is not None:
                        await catalog.uploads.set_failed(
                            locked_id, error_code, session
                        )
            except StopRequested:
                raise
            except Exception:
                await _move_to_back(sessions, catalog.uploads, locked_id)
                raise

            if error_code is None:
                logger.info(f"CAD file {locked_id} is ready")
            else:
                logger.info(f"CAD file {locked_id} failed: {error_code}")
                if error_code != UPLOAD_NOT_FOUND:
                    await asyncio.to_thread(
                        catalog.delete_source_folders, [source_key]
                    )
            return True
        finally:
            if locked_id is not None:
                await catalog.uploads.release_job_lock(locked_id, session)
                await session.commit()


async def _process(
    catalog: CatalogService,
    session: AsyncSession,
    upload: Upload,
    stopping: threading.Event,
    on_progress: Callable[[], None],
) -> str | None:
    """Check, convert and import the file, then mark it ready. Returns the error code, None when ready."""
    with tempfile.TemporaryDirectory(prefix="cad-file-") as folder:
        step_path: Path = Path(folder) / "source.step"
        scan: StepFileScan | None = await asyncio.to_thread(
            _scan, catalog, upload.source_key, step_path, stopping, on_progress
        )
        if scan is None:
            return UPLOAD_NOT_FOUND
        if not scan.is_valid:
            return INVALID_STEP_FILE
        error_code, model_key, preview_key = await _convert_and_import(
            catalog, session, upload.file_id, step_path, stopping, on_progress
        )
    if error_code is None:
        await catalog.uploads.set_ready(
            upload.file_id, scan.sha256, model_key, preview_key, session
        )
    return error_code


def _scan(
    catalog: CatalogService,
    source_key: str,
    step_path: Path,
    stopping: threading.Event,
    on_progress: Callable[[], None],
) -> StepFileScan | None:
    """Scan the uploaded file, None if it does not exist."""
    chunks: Generator[bytes] | None = catalog.storage.read_object(
        source_key, CHUNK_SIZE
    )
    if chunks is None:
        return None
    # closed also when stopping or timing out, to release the connection
    with closing(chunks), step_path.open("wb") as file:
        return scan_step_file(_copy(_watch(chunks, stopping, on_progress), file))


def _copy(chunks: Iterator[bytes], file: BinaryIO) -> Iterator[bytes]:
    for chunk in chunks:
        file.write(chunk)
        yield chunk


def _watch(
    chunks: Iterator[bytes], stopping: threading.Event, on_progress: Callable[[], None]
) -> Iterator[bytes]:
    deadline: float = time.monotonic() + MAX_PROCESSING_SECONDS
    for chunk in chunks:
        if stopping.is_set():
            raise StopRequested
        if time.monotonic() > deadline:
            raise TimeoutError("Reading the STEP file took too long")
        on_progress()
        yield chunk


async def _convert_and_import(
    catalog: CatalogService,
    session: AsyncSession,
    cad_file_id: str,
    step_path: Path,
    stopping: threading.Event,
    on_progress: Callable[[], None],
) -> tuple[str | None, str | None, str | None]:
    """Convert the STEP file, store its GLB and preview and import its assembly tree.

    Returns the error code, None when imported, and the keys of the GLB and the preview, None
    without one. A missing GLB or preview is logged and does not fail the file.
    """
    glb_path: Path = step_path.with_name(MODEL_FILE_NAME)
    try:
        conversion: Conversion = await asyncio.to_thread(
            convert_step_file,
            step_path,
            glb_path,
            MAX_CONVERSION_SECONDS,
            stopping,
            on_progress,
        )
    except StepImportError as error:
        logger.warning(f"CAD file {cad_file_id} cannot be parsed: {error}")
        return PARSE_ERROR, None, None
    except ConversionTimeoutError as error:
        logger.warning(f"CAD file {cad_file_id}: {error}")
        return PROCESSING_TIMEOUT, None, None
    model: CadModel = conversion.model
    # stored before the import: a failed import deletes the folder with it
    model_key: str | None = await _store_glb(catalog, cad_file_id, conversion, glb_path)
    preview_key: str | None = None
    if conversion.glb_error is None:
        preview_key = await _store_preview(
            catalog, cad_file_id, glb_path, stopping, on_progress
        )

    try:
        # the failure is saved in the same transaction, so a refused import must not abort it
        async with session.begin_nested():
            warnings: list[str] = await catalog.import_cad_file_tree(
                session, cad_file_id, model
            )
    except (RecordError, ParentLimitError, UnstorableValueError) as error:
        logger.warning(f"CAD file {cad_file_id} cannot be imported: {error}")
        return IMPORT_ERROR, None, None
    for warning in warnings:
        logger.warning(f"CAD file {cad_file_id}: {warning}")
    return None, model_key, preview_key


async def _store_glb(
    catalog: CatalogService, cad_file_id: str, conversion: Conversion, glb_path: Path
) -> str | None:
    """Upload the GLB. Returns its key, None when there is none: the 3D model is optional."""
    if conversion.glb_error is not None:
        logger.warning(
            f"CAD file {cad_file_id}: no 3D model, the GLB could not be generated: {conversion.glb_error}"
        )
        return None
    key: str = get_model_key(cad_file_id)
    try:
        gzip_path: Path = await asyncio.to_thread(_gzip, glb_path)
        await asyncio.to_thread(
            catalog.storage.upload_file, key, gzip_path, MODEL_CONTENT_TYPE, "gzip"
        )
    except (ObjectStorageError, OSError):
        logger.exception(
            f"CAD file {cad_file_id}: no 3D model, the GLB could not be stored"
        )
        return None
    return key


async def _store_preview(
    catalog: CatalogService,
    cad_file_id: str,
    glb_path: Path,
    stopping: threading.Event,
    on_progress: Callable[[], None],
) -> str | None:
    """Render and upload the preview. Returns its key, None when there is none: the preview is optional."""
    key: str = get_preview_key(cad_file_id)
    png_path: Path = glb_path.with_name(PREVIEW_FILE_NAME)
    try:
        await asyncio.to_thread(
            create_preview,
            glb_path,
            png_path,
            MAX_PREVIEW_SECONDS,
            stopping,
            on_progress,
        )
        await asyncio.to_thread(
            catalog.storage.upload_file, key, png_path, PREVIEW_CONTENT_TYPE
        )
    except (PreviewError, ObjectStorageError, OSError):
        logger.exception(f"CAD file {cad_file_id}: no preview")
        return None
    return key


def _gzip(path: Path) -> Path:
    """Writes ``path`` gzipped next to it and returns the new path. The original file is not deleted."""
    target: Path = path.with_name(f"{path.name}.gz")
    with path.open("rb") as source, gzip.open(target, "wb", GZIP_LEVEL) as packed:
        shutil.copyfileobj(source, packed, CHUNK_SIZE)
    return target


async def _move_to_back(
    sessions: async_sessionmaker[AsyncSession],
    uploads: UploadStore,
    cad_file_id: str,
) -> None:
    """Move the file to the back of the queue so it does not block the other files."""
    async with sessions() as session, session.begin():
        await uploads.move_to_back(cad_file_id, session)
