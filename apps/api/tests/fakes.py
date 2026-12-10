import asyncio
import json
from collections.abc import AsyncGenerator, Generator, Iterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, override
from uuid import UUID

import numpy as np
from sqlalchemy.ext.asyncio import AsyncSession

from config.settings import get_schema_settings
from services import Record, RecordLinkedError, RecordStore, Tx, UnstorableValueError
from services.catalog import CatalogService
from services.index_queue import IndexQueue
from services.object_storage import ObjectStorage, StoredObject
from services.ograg.ontology import Ontology, to_list
from services.ograg.service import OgRagService
from services.records import ERROR_STILL_LINKED
from services.uploads import UpAxis, Upload, UploadStatus, UploadStore
from services.vectors import (
    ERROR_LENGTH_MISMATCH,
    VectorCountMismatchError,
    VectorKind,
    VectorStore,
)

EMBEDDING_MODEL_NAME: str = "test:embeddings"
ONTOLOGY_PATH: Path = Path(__file__).parents[1] / "ontology_v0.jsonld"
ERROR_ESCAPE_SEQUENCE: str = (
    "cannot store the value: unsupported Unicode escape sequence"
)
ERROR_BROKEN_CHARACTER: str = "cannot store the value: text with a broken character"


def _check_storable(value: object) -> None:
    """Refuse what Postgres refuses (NUL characters, lone surrogates), like ``PgRecordStore`` does."""
    if isinstance(value, str):
        if "\x00" in value:
            raise UnstorableValueError(ERROR_ESCAPE_SEQUENCE)
        try:
            value.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise UnstorableValueError(ERROR_BROKEN_CHARACTER) from exc
    elif isinstance(value, dict):
        for k, v in value.items():
            _check_storable(k)
            _check_storable(v)
    elif isinstance(value, (list, tuple)):
        for val in value:
            _check_storable(val)


class MemoryIndexQueue(IndexQueue):
    """Records the ids that were enqueued. ``tx`` is ignored (there is nothing to join)."""

    def __init__(self) -> None:
        self.enqueued: list[str] = []
        self.enqueued_all: int = 0

    @override
    async def enqueue_records(self, record_ids: Sequence[str], tx: Tx) -> None:
        self.enqueued.extend(record_ids)

    @override
    async def enqueue_all_records(self, tx: Tx) -> int:
        self.enqueued_all += 1
        return 0


class MemoryRecordStore(RecordStore):
    """Committed at once unless the service owns the transaction: then a failing write rolls back.

    ``tx`` from the caller is ignored (there is nothing to join). ``identity_property_names``: record class ->
    names of its identity properties (``Ontology.get_identity_property_names()``), used by ``find_record_ids``.
    """

    def __init__(self, identity_property_names: dict[str, list[str]] | None = None):
        self.rows: dict[str, Record] = {}
        self.saves: int = 0
        self.identity_property_names: dict[str, list[str]] = (
            identity_property_names or {}
        )

    @override
    async def save_records(
        self, records: Sequence[Record], tx: Tx | None = None
    ) -> None:
        for rec in records:
            _check_storable(
                [
                    rec.id,
                    rec.graph,
                    rec.input,
                    [(link.property_name, link.target_id) for link in rec.links],
                ]
            )
        self.saves += 1
        for rec in records:
            self.rows[rec.id] = replace(rec, version=str(self.saves))

    @override
    async def get_record(self, record_id: str, tx: Tx | None = None) -> Record | None:
        _check_storable(record_id)
        return self.rows.get(record_id)

    @override
    async def delete_record(self, record_id: str, tx: Tx | None = None) -> bool:
        linking: list[Record] = await self.get_linking_records([record_id])
        linking_ids: list[str] = sorted(
            {rec.id for rec in linking if rec.id != record_id}
        )
        if linking_ids:
            raise RecordLinkedError(
                ERROR_STILL_LINKED.format(record_id=record_id, linking_ids=linking_ids)
            )
        return self.rows.pop(record_id, None) is not None

    @override
    async def get_all_records(self, tx: Tx | None = None) -> list[Record]:
        return [self.rows[rec_id] for rec_id in sorted(self.rows)]

    @override
    async def get_records(
        self, record_ids: Sequence[str], tx: Tx | None = None
    ) -> list[Record]:
        return [self.rows[rec_id] for rec_id in record_ids if rec_id in self.rows]

    @override
    @asynccontextmanager
    async def open_transaction(self, tx: Tx | None = None) -> AsyncGenerator[Tx]:
        if tx is not None:
            yield tx
            return
        before = dict(self.rows)
        try:
            yield AsyncSession()
        except BaseException:
            self.rows = before  # roll back
            raise

    @override
    async def get_ontology_versions(self, tx: Tx | None = None) -> dict[str, int]:
        counts: dict[str, int] = {}
        for rec in self.rows.values():
            counts[rec.ontology_version] = counts.get(rec.ontology_version, 0) + 1
        return counts

    @override
    async def get_linking_records(
        self, target_ids: Sequence[str], tx: Tx | None = None
    ) -> list[Record]:
        wanted_ids: set[str] = set(target_ids)
        return [
            rec
            for rec in await self.get_all_records()
            if any(link.target_id in wanted_ids for link in rec.links)
        ]

    @override
    async def get_records_to_review(self, tx: Tx | None = None) -> list[Record]:
        return [rec for rec in await self.get_all_records() if rec.review]

    @override
    async def get_records_by_class(
        self, cls: str, tx: Tx | None = None
    ) -> list[Record]:
        return [rec for rec in await self.get_all_records() if rec.cls == cls]

    @override
    async def lock_record(self, record_id: str, tx: Tx) -> str | None:
        # nothing runs concurrently in memory
        found: Record | None = self.rows.get(record_id)
        return None if found is None else found.version

    @override
    async def lock_records(self, record_ids: Sequence[str], tx: Tx) -> None:
        pass

    @override
    async def lock_tree_links(self, cls: str, tx: Tx) -> None:
        pass

    @override
    async def find_record_ids(
        self, cls: str, text: str, tx: Tx | None = None
    ) -> list[str]:
        wanted: str = text.casefold()
        prop_names: list[str] = self.identity_property_names.get(cls, [])
        return [
            rec.id
            for rec in await self.get_all_records()
            if rec.cls == cls
            and (
                rec.id.casefold() == wanted
                or any(
                    str(val).casefold() == wanted
                    for prop_name in prop_names
                    for val in to_list(rec.graph.get(prop_name, []))
                )
            )
        ]

    @override
    async def query_records(
        self,
        query: str,
        cls: str | None = None,
        limit: int | None = None,
        tx: Tx | None = None,
    ) -> list[tuple[Record, float]]:
        records: list[Record] = await self.get_all_records()
        if cls is not None:
            records = [rec for rec in records if rec.cls == cls]
        query_lower: str = query.lower()
        matched: list[tuple[Record, float]] = []
        for rec in records:
            graph_text: str = str(rec.graph).lower()
            if query_lower in graph_text:
                score: float = 1.0 / (1 + abs(graph_text.find(query_lower)))
                matched.append((rec, score))
        matched.sort(key=lambda item: item[1], reverse=True)
        if limit is not None:
            matched = matched[:limit]
        return matched


def load_ontology() -> Ontology:
    return Ontology.load(ONTOLOGY_PATH)


def load_document() -> dict[str, Any]:
    """The parsed ontology file, a fresh copy each time: tests may change it."""
    return json.loads(ONTOLOGY_PATH.read_text("utf-8"))


def build_ontology_with(*items: dict[str, Any]) -> Ontology:
    """The ontology with ``items`` added to its ``@graph``."""
    document: dict[str, Any] = load_document()
    document["@graph"] += list(items)
    return Ontology.from_jsonld(document)


def make_service(
    ontology: Ontology | None = None, store: RecordStore | None = None
) -> OgRagService:
    """A record service on the in-memory store (or on ``store``) and an in-memory queue."""
    ontology = ontology or load_ontology()
    return OgRagService(
        ontology,
        store
        if store is not None
        else MemoryRecordStore(ontology.get_identity_property_names()),
        MemoryIndexQueue(),
    )


class MemoryUploadStore(UploadStore):
    """Uploads by file id. Nothing runs concurrently in memory, so nothing is locked."""

    def __init__(self) -> None:
        self.uploads: dict[str, Upload] = {}

    @override
    @asynccontextmanager
    async def limit_lock_wait(self, tx: Tx) -> AsyncGenerator[None]:
        yield

    @override
    async def lock_uploads_without_waiting(
        self, file_ids: Sequence[str], tx: Tx
    ) -> None:
        pass

    @override
    async def start_upload(
        self, file_id: str, source_key: str, size_bytes: int, tx: Tx
    ) -> Upload | None:
        current: Upload | None = self.uploads.get(file_id)
        if current is not None and current.status in (
            UploadStatus.QUEUED,
            UploadStatus.PROCESSING,
            UploadStatus.READY,
        ):
            return None
        now: datetime = datetime.now(UTC)
        self.uploads[file_id] = Upload(
            file_id, UploadStatus.UPLOADING, None, source_key, size_bytes, now, now
        )
        return self.uploads[file_id]

    @override
    async def delete_upload(self, file_id: str, tx: Tx) -> None:
        self.uploads.pop(file_id, None)

    @override
    async def get_uploads(self, file_ids: Sequence[str], tx: Tx) -> dict[str, Upload]:
        return {
            file_id: self.uploads[file_id]
            for file_id in file_ids
            if file_id in self.uploads
        }

    @override
    async def finish_upload(
        self, file_id: str, error_code: str | None, tx: Tx
    ) -> Upload | None:
        current: Upload | None = self.uploads.get(file_id)
        if current is None or current.status != UploadStatus.UPLOADING:
            return None
        status: UploadStatus = (
            UploadStatus.QUEUED if error_code is None else UploadStatus.FAILED
        )
        now: datetime = datetime.now(UTC)
        self.uploads[file_id] = Upload(
            file_id,
            status,
            error_code,
            current.source_key,
            current.size_bytes,
            current.created_at,
            now,
            queued_at=now if error_code is None else None,
        )
        return self.uploads[file_id]

    @override
    async def lock_next_to_process(self, tx: Tx) -> Upload | None:
        raise NotImplementedError

    @override
    async def claim_next_to_process(
        self, max_concurrent_jobs: int, tx: Tx
    ) -> Upload | None:
        raise NotImplementedError

    @override
    async def get_queue_positions(
        self, file_ids: Sequence[str], tx: Tx
    ) -> dict[str, int]:
        requested: set[str] = set(file_ids)
        queued: list[Upload] = sorted(
            (
                upload
                for upload in self.uploads.values()
                if upload.status == UploadStatus.QUEUED
            ),
            key=lambda upload: (upload.queued_at or upload.updated_at, upload.file_id),
        )
        return {
            upload.file_id: position
            for position, upload in enumerate(queued, start=1)
            if upload.file_id in requested
        }

    @override
    async def lock_processing(self, file_id: str, tx: Tx) -> Upload | None:
        raise NotImplementedError

    @override
    async def release_job_lock(self, file_id: str, tx: Tx) -> None:
        raise NotImplementedError

    @override
    async def set_ready(
        self,
        file_id: str,
        sha256: str,
        model_key: str | None,
        preview_key: str | None,
        tx: Tx,
    ) -> None:
        raise NotImplementedError

    @override
    async def set_failed(self, file_id: str, error_code: str, tx: Tx) -> None:
        raise NotImplementedError

    @override
    async def set_up_axis(self, file_id: str, up_axis: UpAxis, tx: Tx) -> Upload | None:
        current: Upload | None = self.uploads.get(file_id)
        if current is None or current.status != UploadStatus.READY:
            return None
        self.uploads[file_id] = replace(current, up_axis=up_axis)
        return self.uploads[file_id]

    @override
    async def move_to_back(self, file_id: str, tx: Tx) -> None:
        raise NotImplementedError

    @override
    async def get_abandoned_ids(self, max_age: timedelta, tx: Tx) -> list[str]:
        raise NotImplementedError

    @override
    async def lock_abandoned(
        self, file_id: str, max_age: timedelta, tx: Tx
    ) -> Upload | None:
        raise NotImplementedError

    @override
    async def get_kept_ids(self, file_ids: Sequence[str], tx: Tx) -> set[str]:
        raise NotImplementedError


class MemoryStorage(ObjectStorage):
    """Object sizes by key. Upload forms point to ``/storage/test`` and carry the key."""

    def __init__(self) -> None:
        self.sizes: dict[str, int] = {}
        self.contents: dict[str, bytes] = {}
        self.deleted_keys: list[str] = []

    @override
    def ensure_bucket(self) -> None:
        raise NotImplementedError

    @override
    def create_upload_form(self, key: str, size: int) -> tuple[str, dict[str, str]]:
        return "/storage/test", {"key": key}

    @override
    def upload_file(
        self,
        key: str,
        path: Path,
        content_type: str,
        content_encoding: str | None = None,
    ) -> None:
        self.sizes[key] = path.stat().st_size

    @override
    def create_download_url(self, key: str) -> str:
        return f"/storage/test/{key}?signed"

    @override
    def get_object_size(self, key: str) -> int | None:
        return self.sizes.get(key)

    @override
    def read_object(self, key: str, chunk_size: int) -> Generator[bytes] | None:
        content: bytes | None = self.contents.get(key)
        return None if content is None else (chunk for chunk in [content])

    @override
    def list_objects(self, prefix: str) -> Iterator[list[StoredObject]]:
        raise NotImplementedError

    @override
    def delete_objects(self, keys: list[str]) -> None:
        raise NotImplementedError

    @override
    def delete_folders_quietly(self, prefixes: list[str]) -> None:
        for key in list(self.sizes):
            if key.startswith(tuple(prefixes)):
                self.deleted_keys.append(key)
                del self.sizes[key]


def make_catalog(ograg: OgRagService | None = None) -> CatalogService:
    """A catalog on ``ograg`` (or ``make_service()``) with the upload state and the files in memory."""
    return CatalogService(
        ograg if ograg is not None else make_service(),
        MemoryUploadStore(),
        MemoryStorage(),
    )


class MemoryVectorStore(VectorStore):
    """Brute-force in-memory ``VectorStore``. ``tx`` is ignored.

    ``referenced_ids`` stands in for the hypernode table: tests set it, ``prune_vectors`` deletes the rest.
    """

    def __init__(self) -> None:
        self.vectors: dict[VectorKind, dict[UUID, np.ndarray]] = {
            kind: {} for kind in VectorKind
        }
        self.referenced_ids: dict[VectorKind, set[UUID]] = {}

    @override
    async def upsert_vectors(
        self,
        kind: VectorKind,
        model: str,
        ids: list[UUID],
        vectors: np.ndarray,
        tx: Tx | None = None,
    ) -> None:
        if len(ids) != len(vectors):
            raise VectorCountMismatchError(
                ERROR_LENGTH_MISMATCH.format(ids=len(ids), vectors=len(vectors))
            )
        for vid, vec in zip(ids, vectors, strict=True):
            self.vectors[kind].setdefault(vid, vec.copy())

    @override
    async def delete_vectors(self, kind: VectorKind, ids: list[UUID]) -> None:
        for vid in ids:
            self.vectors[kind].pop(vid, None)

    @override
    async def search_vectors(
        self, kind: VectorKind, vector: np.ndarray, k: int
    ) -> list[tuple[UUID, float]]:
        if k <= 0:
            return []
        scored: list[tuple[UUID, float]] = [
            (vid, float(np.dot(vec, vector))) for vid, vec in self.vectors[kind].items()
        ]
        scored.sort(key=lambda hit: hit[1], reverse=True)
        return scored[:k]

    @override
    async def prune_vectors(self, tx: Tx | None = None) -> int:
        count: int = 0
        for kind, stored in self.vectors.items():
            keep: set[UUID] = self.referenced_ids.get(kind, set())
            for vid in [vid for vid in stored if vid not in keep]:
                del stored[vid]
                count += 1
        return count


class FixedEmbeddingService:
    name: str = EMBEDDING_MODEL_NAME

    async def embed_texts(self, texts: list[str]) -> np.ndarray:
        dimensions: int = get_schema_settings().embedding_dimensions
        vectors: np.ndarray = np.zeros((len(texts), dimensions), dtype=np.float32)
        for index in range(len(texts)):
            vectors[index, index % dimensions] = 1.0
        return vectors

    async def embed_query(self, query_text: str) -> np.ndarray:
        raise NotImplementedError


class WaitingEmbeddingService(FixedEmbeddingService):
    """Embeds only after ``released`` is set, and sets ``started`` when it begins waiting."""

    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.released = asyncio.Event()

    async def embed_texts(self, texts: list[str]) -> np.ndarray:
        self.started.set()
        await self.released.wait()
        return await super().embed_texts(texts)
