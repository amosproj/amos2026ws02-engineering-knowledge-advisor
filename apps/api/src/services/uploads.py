"""Upload state of the records that carry a file (classes marked ``og:file``)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from services.database import Tx


class UploadStatus(StrEnum):
    """Where an uploaded file is in its life cycle."""

    UPLOADING = "uploading"
    QUEUED = "queued"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"


class UpAxis(StrEnum):
    """Axis of the CAD file that points up."""

    X = "X"
    Y = "Y"
    Z = "Z"
    MINUS_X = "-X"
    MINUS_Y = "-Y"
    MINUS_Z = "-Z"


class FileErrorCode(StrEnum):
    """Why a file or its upload cannot be used."""

    FILE_MISMATCH = "file_mismatch"
    UPLOAD_NOT_FOUND = "upload_not_found"
    UPLOAD_EXISTS = "upload_exists"
    INVALID_STEP_FILE = "invalid_step_file"
    PARSE_ERROR = "parse_error"
    IMPORT_ERROR = "import_error"
    PROCESSING_TIMEOUT = "processing_timeout"
    FILE_NOT_READY = "file_not_ready"
    MODEL_UNAVAILABLE = "model_unavailable"
    PREVIEW_UNAVAILABLE = "preview_unavailable"


@dataclass(frozen=True)
class Upload:
    """Upload state of one file record.

    Attributes:
        file_id: id of the record the file belongs to.
        status: where the file is in its life cycle.
        error_code: why the file failed, ``None`` unless failed.
        source_key: object storage key of the uploaded file.
        size_bytes: size announced before the upload.
        created_at: when the upload was registered.
        updated_at: last change of the state.
        queued_at: when the upload entered its current position in the CAD queue.
        model_key: object storage key of the 3D model (GLB), ``None`` without one.
        preview_key: object storage key of the preview image (PNG), ``None`` without one.
        up_axis: axis of the CAD file shown upwards in the 3D view.
    """

    file_id: str
    status: UploadStatus
    error_code: str | None
    source_key: str
    size_bytes: int
    created_at: datetime
    updated_at: datetime
    queued_at: datetime | None = None
    model_key: str | None = None
    preview_key: str | None = None
    up_axis: UpAxis = UpAxis.Z


class UploadStore(ABC):
    """Upload state per file record. A file record's upload is deleted with the record."""

    @abstractmethod
    async def start_upload(
        self, file_id: str, source_key: str, size_bytes: int, tx: Tx
    ) -> Upload | None:
        """Registers the upload of ``file_id``'s file, status ``uploading``.

        Replaces an upload that is still ``uploading`` or has ``failed``.

        Returns:
            The new upload, ``None`` if the file is queued, processing or ready.
        """
        ...

    @abstractmethod
    async def delete_upload(self, file_id: str, tx: Tx) -> None:
        """Deletes the upload state of ``file_id``'s file. The record stays."""
        ...

    @abstractmethod
    async def get_uploads(self, file_ids: Sequence[str], tx: Tx) -> dict[str, Upload]:
        """Returns file id -> upload, for the ids that have one."""
        ...

    @abstractmethod
    async def finish_upload(
        self, file_id: str, error_code: FileErrorCode | None, tx: Tx
    ) -> Upload | None:
        """Moves an uploading file to ``queued``, or to ``failed`` if ``error_code`` is given.

        Returns:
            The changed upload, ``None`` if the file was not uploading (any more).
        """
        ...

    @abstractmethod
    async def claim_next_to_process(
        self, max_concurrent_jobs: int, tx: Tx
    ) -> Upload | None:
        """Claims the oldest queued upload for the connection of ``tx`` if capacity allows.

        Files whose worker connection ended are queued again first. The claim lapses when the connection ends, so
        the caller keeps it open while it processes the file. ``tx`` must be serializable and retried, as ``run_write``
        does: concurrent claims conflict instead of waiting for each other.
        """
        ...

    @abstractmethod
    async def get_queue_positions(
        self, file_ids: Sequence[str], tx: Tx
    ) -> dict[str, int]:
        """Returns 1-based positions for queued uploads; running uploads have no position."""
        ...

    @abstractmethod
    async def get_claimed(self, file_id: str, tx: Tx) -> Upload | None:
        """Returns the upload of ``file_id`` if the connection of ``tx`` processes it, else ``None``."""
        ...

    @abstractmethod
    async def set_ready(
        self,
        file_id: str,
        sha256: str,
        model_key: str | None,
        preview_key: str | None,
        tx: Tx,
    ) -> None:
        """Marks the file ``ready`` with its content hash and the keys of its 3D model and preview, ``None`` without one."""
        ...

    @abstractmethod
    async def set_failed(self, file_id: str, error_code: FileErrorCode, tx: Tx) -> None:
        """Marks the file ``failed`` with ``error_code``."""
        ...

    @abstractmethod
    async def set_up_axis(self, file_id: str, up_axis: UpAxis, tx: Tx) -> Upload | None:
        """Sets the up axis of a ready file. ``updated_at`` stays.

        Returns:
            The changed upload, ``None`` if the file is not ready.
        """
        ...

    @abstractmethod
    async def move_to_back(self, file_id: str, tx: Tx) -> None:
        """Puts a file still queued or processing at the end of the queue."""
        ...

    @abstractmethod
    async def get_abandoned_ids(self, max_age: timedelta, tx: Tx) -> list[str]:
        """Returns the ids of files still ``uploading`` longer than ``max_age`` after their registration."""
        ...

    @abstractmethod
    async def get_abandoned(
        self, file_id: str, max_age: timedelta, tx: Tx
    ) -> Upload | None:
        """Returns the upload of ``file_id`` if it is still abandoned, else ``None``."""
        ...

    @abstractmethod
    async def get_kept_ids(self, file_ids: Sequence[str], tx: Tx) -> set[str]:
        """Returns those of ``file_ids`` whose upload exists and has not failed."""
        ...
