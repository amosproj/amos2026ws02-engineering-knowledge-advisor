import asyncio
import gzip
import shutil
import tempfile
import threading
import time
from collections.abc import Callable, Generator, Iterator
from contextlib import closing
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import BinaryIO

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from db.session import run_write
from logger import logger
from services import RecordError, UnstorableValueError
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
from services.ograg.service import ParentLimitError
from services.uploads import Upload, UploadErrorCode, UploadStore
from worker.cad.conversion import Conversion, convert_step_file
from worker.cad.errors import ConversionTimeoutError, StopRequested
from worker.cad.preview import create_preview
from worker.cad.step_file import StepFileScan, scan_step_file

CHUNK_SIZE: int = 8 * 1024 * 1024
MAX_PROCESSING_SECONDS: int = 30 * 60
MAX_CONVERSION_SECONDS: int = 30 * 60
MAX_PREVIEW_SECONDS: int = 2 * 60
# gzip's default (9) is several times slower for a few percent less
GZIP_LEVEL: int = 6
# the conversion is kept between attempts, so an import that conflicts with user edits is tried more often
IMPORT_ATTEMPTS: int = 10
# claims of several jobs conflict with each other while they poll
CLAIM_ATTEMPTS: int = 10


async def process_next_cad_upload(
    engine: AsyncEngine,
    catalog: CatalogService,
    stopping: threading.Event,
    on_progress: Callable[[], None],
    max_concurrent_jobs: int,
) -> bool:
    """Process one queued STEP file, returning False when the queue is empty or at capacity.

    The file is claimed for a connection of its own that stays open until the file is done. The claim lapses when the
    connection ends, so the next claim queues the file of a crashed worker again. The file is converted outside any
    transaction, then imported and marked ready or failed in one transaction on that connection. ``run_write`` retries
    each transaction that conflicts with another one.
    """
    async with engine.connect() as connection:
        sessions = async_sessionmaker(bind=connection, expire_on_commit=False)
        upload: Upload | None = await run_write(
            sessions,
            partial(catalog.uploads.claim_next_to_process, max_concurrent_jobs),
            CLAIM_ATTEMPTS,
        )
        if upload is None:
            return False

        logger.info(f"Processing CAD file {upload.file_id}")
        try:
            error_code: UploadErrorCode | None = await _process_upload(
                catalog, sessions, upload, stopping, on_progress
            )
        except (StopRequested, asyncio.CancelledError):
            # the claim ends with the connection, so a pooled connection must not keep it
            await connection.invalidate()
            raise
        except Exception:
            try:
                await _move_to_back(sessions, catalog.uploads, upload.file_id)
            finally:
                await connection.invalidate()
            raise

        if error_code is None:
            logger.info(f"CAD file {upload.file_id} is ready")
        else:
            logger.info(f"CAD file {upload.file_id} failed: {error_code}")
            if error_code != UploadErrorCode.UPLOAD_NOT_FOUND:
                await asyncio.to_thread(
                    catalog.delete_source_folders, [upload.source_key]
                )
        return True


async def _process_upload(
    catalog: CatalogService,
    sessions: async_sessionmaker[AsyncSession],
    upload: Upload,
    stopping: threading.Event,
    on_progress: Callable[[], None],
) -> UploadErrorCode | None:
    """Check, convert and import the file, then mark it ready. Returns the error code, None when ready."""
    with tempfile.TemporaryDirectory(prefix="cad-file-") as folder:
        step_path: Path = Path(folder) / "source.step"
        scan: StepFileScan | None = await asyncio.to_thread(
            _scan_upload, catalog, upload.source_key, step_path, stopping, on_progress
        )
        if scan is None:
            return await _mark_upload_failed(
                catalog, sessions, upload.file_id, UploadErrorCode.UPLOAD_NOT_FOUND
            )
        if not scan.is_valid:
            return await _mark_upload_failed(
                catalog, sessions, upload.file_id, UploadErrorCode.INVALID_STEP_FILE
            )
        converted: Converted | UploadErrorCode = await _convert_upload(
            catalog, upload.file_id, step_path, stopping, on_progress
        )
    if isinstance(converted, UploadErrorCode):
        return await _mark_upload_failed(catalog, sessions, upload.file_id, converted)
    imported: Imported = await run_write(
        sessions,
        partial(_import_assembly_tree, catalog, upload.file_id, scan.sha256, converted),
        IMPORT_ATTEMPTS,
    )
    for warning in imported.warnings:
        logger.warning(f"CAD file {upload.file_id}: {warning}")
    return imported.error_code


@dataclass(frozen=True)
class Converted:
    """A converted file: its model, and the keys of its stored GLB and preview, ``None`` without one."""

    model: CadModel
    model_key: str | None
    preview_key: str | None


@dataclass(frozen=True)
class Imported:
    """The outcome of ``_import_assembly_tree``: the error code, ``None`` when ready, and the warnings to log."""

    error_code: UploadErrorCode | None
    warnings: list[str]


async def _mark_upload_failed(
    catalog: CatalogService,
    sessions: async_sessionmaker[AsyncSession],
    file_id: str,
    error_code: UploadErrorCode,
) -> UploadErrorCode:
    """Marks the file failed with ``error_code`` and returns it, ``UploadErrorCode.UPLOAD_NOT_FOUND`` if this worker no longer processes it."""

    async def mark_claimed_upload_failed(session: AsyncSession) -> UploadErrorCode:
        if await catalog.uploads.get_claimed(file_id, session) is None:
            return UploadErrorCode.UPLOAD_NOT_FOUND
        await catalog.uploads.set_failed(file_id, error_code, session)
        return error_code

    return await run_write(sessions, mark_claimed_upload_failed)


async def _import_assembly_tree(
    catalog: CatalogService,
    file_id: str,
    sha256: str,
    converted: Converted,
    session: AsyncSession,
) -> Imported:
    """Imports the converted file's assembly tree and marks the file ready, or failed if the import is refused."""
    if await catalog.uploads.get_claimed(file_id, session) is None:
        return Imported(UploadErrorCode.UPLOAD_NOT_FOUND, [])
    try:
        # the failure is saved in the same transaction, so a refused import must not abort it
        async with session.begin_nested():
            warnings: list[str] = await catalog.import_cad_file_tree(
                session, file_id, converted.model
            )
    except (RecordError, ParentLimitError, UnstorableValueError) as error:
        await catalog.uploads.set_failed(file_id, UploadErrorCode.IMPORT_ERROR, session)
        return Imported(UploadErrorCode.IMPORT_ERROR, [f"cannot be imported: {error}"])
    await catalog.uploads.set_ready(
        file_id, sha256, converted.model_key, converted.preview_key, session
    )
    return Imported(None, warnings)


def _scan_upload(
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
        return scan_step_file(
            _copy_chunks(_watch_chunks(chunks, stopping, on_progress), file)
        )


def _copy_chunks(chunks: Iterator[bytes], file: BinaryIO) -> Iterator[bytes]:
    for chunk in chunks:
        file.write(chunk)
        yield chunk


def _watch_chunks(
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


async def _convert_upload(
    catalog: CatalogService,
    cad_file_id: str,
    step_path: Path,
    stopping: threading.Event,
    on_progress: Callable[[], None],
) -> Converted | UploadErrorCode:
    """Convert the STEP file and store its GLB and preview. Returns them, or the error code.

    A missing GLB or preview is logged and does not fail the file.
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
        return UploadErrorCode.PARSE_ERROR
    except ConversionTimeoutError as error:
        logger.warning(f"CAD file {cad_file_id}: {error}")
        return UploadErrorCode.PROCESSING_TIMEOUT
    model_key: str | None = await _store_glb(catalog, cad_file_id, conversion, glb_path)
    preview_key: str | None = None
    if conversion.glb_error is None:
        preview_key = await _store_preview(
            catalog, cad_file_id, glb_path, stopping, on_progress
        )
    return Converted(conversion.model, model_key, preview_key)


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
        gzip_path: Path = await asyncio.to_thread(_gzip_file, glb_path)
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


def _gzip_file(path: Path) -> Path:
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
    await run_write(sessions, partial(uploads.move_to_back, cad_file_id))
