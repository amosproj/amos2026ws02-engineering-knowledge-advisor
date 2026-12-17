"""The worker on a scratch Postgres, with an in-memory object storage."""

import gzip
import logging
import tempfile
import threading
from collections.abc import AsyncGenerator, Callable, Generator, Iterator
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fakes import MemoryIndexQueue, load_ontology
from helpers import needs_database, open_fresh_tables, run_async
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
)
from step_documents import DocumentBuilder, box

from db.session import create_read_only_sessionmaker
from logger import logger
from services import Record
from services.cad.errors import PreviewError
from services.catalog import CatalogService, PresignedForm, TreeNode
from services.object_storage import ObjectStorage, ObjectStorageError, StoredObject
from services.ograg.ontology import Ontology
from services.ograg.service import OgRagService
from services.postgres.record_store import PgRecordStore
from services.postgres.upload_store import PgUploadStore
from services.uploads import Upload, UploadStatus
from worker.cad import cleanup, processing
from worker.cad.cleanup import delete_orphan_objects, expire_abandoned_uploads
from worker.cad.conversion import Conversion
from worker.cad.processing import process_next_cad_upload

pytestmark = needs_database

EMPTY_STEP: bytes = (
    b"ISO-10303-21;\nHEADER;\nENDSEC;\nDATA;\nENDSEC;\nEND-ISO-10303-21;\n"
)
NOT_STEP: bytes = b"solid cube\nendsolid cube\n"
LONG_AGO: datetime = datetime(2020, 1, 1, tzinfo=UTC)

type Sessions = async_sessionmaker[AsyncSession]


def write_plate() -> bytes:
    builder = DocumentBuilder()
    builder.part("Plate", box())
    with tempfile.TemporaryDirectory() as folder:
        return builder.write_step(Path(folder) / "plate.step").read_bytes()


STEP: bytes = write_plate()


class ContentStorage(ObjectStorage):
    """Objects by key with their content and when they were written."""

    def __init__(self) -> None:
        self.contents: dict[str, bytes] = {}
        self.modified: dict[str, datetime] = {}
        self.encodings: dict[str, str | None] = {}

    def put(self, key: str, content: bytes, modified: datetime | None = None) -> None:
        self.contents[key] = content
        self.modified[key] = modified or datetime.now(UTC)

    def ensure_bucket(self) -> None:
        raise NotImplementedError

    def create_upload_form(self, key: str, size: int) -> tuple[str, dict[str, str]]:
        return "/storage/test", {"key": key}

    def upload_file(
        self,
        key: str,
        path: Path,
        content_type: str,
        content_encoding: str | None = None,
    ) -> None:
        self.put(key, path.read_bytes())
        self.encodings[key] = content_encoding

    def create_download_url(self, key: str) -> str:
        return f"/storage/test/{key}?signed"

    def get_object_size(self, key: str) -> int | None:
        content: bytes | None = self.contents.get(key)
        return None if content is None else len(content)

    def read_object(self, key: str, chunk_size: int) -> Generator[bytes] | None:
        if key not in self.contents:
            return None
        content: bytes = self.contents[key]
        return (
            content[start : start + chunk_size]
            for start in range(0, len(content), chunk_size)
        )

    def list_objects(self, prefix: str) -> Iterator[list[StoredObject]]:
        yield [
            StoredObject(key, self.modified[key])
            for key in sorted(self.contents)
            if key.startswith(prefix)
        ]

    def delete_objects(self, keys: list[str]) -> None:
        for key in keys:
            self.contents.pop(key, None)

    def delete_folders_quietly(self, prefixes: list[str]) -> None:
        self.delete_objects(
            [key for key in self.contents if key.startswith(tuple(prefixes))]
        )


class Worker:
    """The catalog the worker runs with, and what the API does before."""

    def __init__(
        self, engine: AsyncEngine, sessions: Sessions, catalog: CatalogService
    ) -> None:
        self.engine: AsyncEngine = engine
        self.sessions: Sessions = sessions
        self.catalog: CatalogService = catalog
        storage: ObjectStorage = catalog.storage
        assert isinstance(storage, ContentStorage)
        self.storage: ContentStorage = storage
        self.machine_id: str = ""

    async def add_file(self, content: bytes | None, name: str = "tray.step") -> str:
        """Creates a machine with a CAD file record and uploads ``content``. ``None`` uploads nothing."""
        async with self.sessions() as session, session.begin():
            self.machine_id = (
                await self.catalog.create_record(
                    session, {"@type": "Machine", "name": "Robot cell"}
                )
            ).record.id
            file_id: str = (
                await self.catalog.create_record(
                    session,
                    {
                        "@type": "CadFile",
                        "format": "STEP",
                        "name": name,
                        "partOf": self.machine_id,
                    },
                )
            ).record.id
            form: PresignedForm = await self.catalog.create_upload_form(
                session, file_id, len(content or b"x")
            )
        if content is not None:
            self.storage.put(form.fields["key"], content)
        return file_id

    async def add_processing_file(self, content: bytes | None) -> str:
        """A file the API queued for processing. ``None``: its object vanished meanwhile."""
        file_id: str = await self.add_file(content or STEP)
        async with self.sessions() as session, session.begin():
            await self.catalog.complete_upload(session, file_id)
        if content is None:
            self.storage.contents.clear()
        return file_id

    async def process(self) -> bool:
        return await process_next_cad_upload(
            self.engine,
            self.catalog,
            threading.Event(),
            lambda: None,
            max_concurrent_jobs=1,
        )

    async def get_upload(self, file_id: str) -> Upload | None:
        async with self.sessions() as session:
            uploads: dict[str, Upload] = await self.catalog.uploads.get_uploads(
                [file_id], session
            )
        return uploads.get(file_id)

    async def get_status(self, record_id: str) -> UploadStatus | None:
        async with self.sessions() as session:
            return await self.catalog.get_status(session, record_id)

    async def get_machine(self) -> Record:
        async with self.sessions() as session:
            return await self.catalog.get_record(session, self.machine_id)

    async def get_assemblies(self) -> list[Record]:
        """The machine's assembly groups and instances."""
        async with self.sessions() as session:
            tree: TreeNode = await self.catalog.get_tree(session, self.machine_id)
        # a record appears once per parent
        found: dict[str, Record] = {}
        pending: list[TreeNode] = [tree]
        while pending:
            node: TreeNode = pending.pop()
            pending += node.linked
            if node.record.cls in ("AssemblyGroup", "AssemblyInstance"):
                found[node.record.id] = node.record
        return sorted(found.values(), key=lambda rec: (rec.cls, rec.id))


@asynccontextmanager
async def open_worker() -> AsyncGenerator[Worker]:
    """Fresh tables with a machine."""
    async with open_fresh_tables() as engine:
        sessions: async_sessionmaker[AsyncSession] = async_sessionmaker(
            engine, expire_on_commit=False
        )
        ontology: Ontology = load_ontology()
        ograg = OgRagService(
            ontology,
            PgRecordStore(
                sessions,
                identity_property_names=ontology.get_identity_property_names(),
            ),
            MemoryIndexQueue(),
        )
        worker = Worker(
            engine,
            sessions,
            CatalogService(ograg, PgUploadStore(), ContentStorage()),
        )
        yield worker


def test_a_valid_step_file_becomes_ready():
    async def run_check() -> None:
        async with open_worker() as worker:
            assert not await worker.process()
            file_id: str = await worker.add_processing_file(STEP)

            assert await worker.process()
            upload: Upload | None = await worker.get_upload(file_id)
            assert upload is not None and upload.status == UploadStatus.READY
            assert await worker.get_status(worker.machine_id) == UploadStatus.READY
            model_key: str = f"files/{file_id}/model.glb"
            assert upload.model_key == model_key
            # gzipped, the browser unpacks it on download
            assert worker.storage.encodings[model_key] == "gzip"
            assert gzip.decompress(worker.storage.contents[model_key])[:4] == b"glTF"
            preview_key: str = f"files/{file_id}/preview.png"
            assert upload.preview_key == preview_key
            assert worker.storage.contents[preview_key][:4] == b"\x89PNG"
            assert not await worker.process()
            group, instance = await worker.get_assemblies()
            assert (group.cls, group.input["name"]) == ("AssemblyGroup", "Plate")
            assert instance.input["rootOf"] == worker.machine_id
            assert instance.input["instanceOf"] == group.id
            assert "properties" not in (await worker.get_machine()).input
            assert group.input["properties"] == {
                "sizeX": 0.01,
                "sizeY": 0.01,
                "sizeZ": 0.01,
            }

    run_async(run_check)


@pytest.mark.parametrize(
    ("content", "error_code", "deleted"),
    [
        (NOT_STEP, "invalid_step_file", True),
        (None, "upload_not_found", False),
        (EMPTY_STEP, "parse_error", True),
    ],
    ids=["not a step file", "object missing", "no shapes"],
)
def test_a_file_that_cannot_be_checked_fails(
    content: bytes | None, error_code: str, deleted: bool
):
    async def run_check() -> None:
        async with open_worker() as worker:
            file_id: str = await worker.add_processing_file(content)

            assert await worker.process()
            upload: Upload | None = await worker.get_upload(file_id)
            assert upload is not None
            assert (upload.status, upload.error_code) == ("failed", error_code)
            if deleted:
                assert worker.storage.contents == {}

    run_async(run_check)


def test_the_same_content_is_ready_on_two_machines():
    async def run_check() -> None:
        async with open_worker() as worker:
            first_id: str = await worker.add_processing_file(STEP)
            await worker.process()
            copy_id: str = await worker.add_processing_file(STEP)

            assert await worker.process()
            for file_id in (first_id, copy_id):
                upload: Upload | None = await worker.get_upload(file_id)
                assert upload is not None and upload.status == UploadStatus.READY
            # each file with its source, its 3D model and its preview
            assert sorted(key.rsplit("/", 1)[1] for key in worker.storage.contents) == [
                "model.glb",
                "model.glb",
                "preview.png",
                "preview.png",
                "source.step",
                "source.step",
            ]
            assert len(await worker.get_assemblies()) == 2

    run_async(run_check)


def test_a_machine_with_an_assembly_tree_refuses_the_import():
    async def run_check() -> None:
        async with open_worker() as worker:
            file_id: str = await worker.add_processing_file(STEP)
            async with worker.sessions() as session, session.begin():
                group_id: str = (
                    await worker.catalog.create_record(
                        session,
                        {
                            "@type": "AssemblyGroup",
                            "name": "Old",
                            "identifier": "old",
                            "definedIn": worker.machine_id,
                        },
                    )
                ).record.id
                await worker.catalog.create_record(
                    session,
                    {
                        "@type": "AssemblyInstance",
                        "name": "Old",
                        "instanceOf": group_id,
                        "rootOf": worker.machine_id,
                    },
                )
            kept: list[Record] = await worker.get_assemblies()

            assert await worker.process()
            upload: Upload | None = await worker.get_upload(file_id)
            assert upload is not None
            assert (upload.status, upload.error_code) == ("failed", "import_error")
            assert await worker.get_assemblies() == kept
            assert "properties" not in (await worker.get_machine()).input
            assert worker.storage.contents == {}

    run_async(run_check)


def test_a_glb_failure_still_makes_the_file_ready(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    convert: Callable[..., Conversion] = processing.convert_step_file

    def convert_without_glb(
        step_path: Path,
        glb_path: Path,
        timeout: float,
        stopping: threading.Event,
        on_progress: Callable[[], None],
    ) -> Conversion:
        result: Conversion = convert(
            step_path, glb_path, timeout, stopping, on_progress
        )
        glb_path.unlink()
        return replace(result, glb_error="RuntimeError: boom")

    async def run_check() -> None:
        async with open_worker() as worker:
            file_id: str = await worker.add_processing_file(STEP)
            monkeypatch.setattr(processing, "convert_step_file", convert_without_glb)

            with caplog.at_level(logging.WARNING, logger=logger.name):
                assert await worker.process()

            upload: Upload | None = await worker.get_upload(file_id)
            assert upload is not None
            assert (upload.status, upload.model_key) == ("ready", None)
            assert upload.preview_key is None
            assert len(await worker.get_assemblies()) == 2
            assert any(
                file_id in entry.getMessage() and "boom" in entry.getMessage()
                for entry in caplog.records
            )

    run_async(run_check)


def test_a_preview_failure_still_makes_the_file_ready(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    def fail(*_: object) -> None:
        raise PreviewError("boom")

    async def run_check() -> None:
        async with open_worker() as worker:
            file_id: str = await worker.add_processing_file(STEP)
            monkeypatch.setattr(processing, "create_preview", fail)

            with caplog.at_level(logging.ERROR, logger=logger.name):
                assert await worker.process()

            upload: Upload | None = await worker.get_upload(file_id)
            assert upload is not None
            assert (upload.status, upload.preview_key) == ("ready", None)
            assert upload.model_key is not None
            assert len(await worker.get_assemblies()) == 2
            assert any(file_id in entry.getMessage() for entry in caplog.records)

    run_async(run_check)


def test_an_upload_failure_still_makes_the_file_ready(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    def fail(*_: object) -> None:
        raise ObjectStorageError("storage down")

    async def run_check() -> None:
        async with open_worker() as worker:
            file_id: str = await worker.add_processing_file(STEP)
            monkeypatch.setattr(worker.storage, "upload_file", fail)

            with caplog.at_level(logging.ERROR, logger=logger.name):
                assert await worker.process()

            upload: Upload | None = await worker.get_upload(file_id)
            assert upload is not None
            assert (upload.status, upload.model_key) == ("ready", None)
            assert upload.preview_key is None
            assert not await worker.process()
            errors: list[logging.LogRecord] = [
                entry
                for entry in caplog.records
                if entry.levelno == logging.ERROR and file_id in entry.getMessage()
            ]
            assert errors and errors[0].exc_info is not None

    run_async(run_check)


def test_a_conversion_taking_too_long_fails(monkeypatch: pytest.MonkeyPatch):
    async def run_check() -> None:
        async with open_worker() as worker:
            file_id: str = await worker.add_processing_file(STEP)
            monkeypatch.setattr(processing, "MAX_CONVERSION_SECONDS", 0)

            assert await worker.process()
            upload: Upload | None = await worker.get_upload(file_id)
            assert upload is not None
            assert (upload.status, upload.error_code) == (
                "failed",
                "processing_timeout",
            )
            assert await worker.get_assemblies() == []

    run_async(run_check)


def test_abandoned_uploads_are_dropped_and_their_records_kept(
    monkeypatch: pytest.MonkeyPatch,
):
    async def run_check() -> None:
        async with open_worker() as worker:
            abandoned_id: str = await worker.add_file(STEP)
            queued_id: str = await worker.add_processing_file(STEP + b"\n")
            monkeypatch.setattr(cleanup, "ABANDONED_UPLOAD_AGE", timedelta(0))

            await expire_abandoned_uploads(
                worker.sessions,
                create_read_only_sessionmaker(worker.engine),
                worker.catalog,
                threading.Event(),
                lambda: None,
            )

            assert await worker.get_upload(abandoned_id) is None
            async with worker.sessions() as session:
                kept: Record = await worker.catalog.get_record(session, abandoned_id)
            assert kept.id == abandoned_id
            assert await worker.get_status(abandoned_id) is None
            queued: Upload | None = await worker.get_upload(queued_id)
            assert queued is not None and queued.status == UploadStatus.QUEUED
            assert len(worker.storage.contents) == 1
            # the kept record can get a new upload
            async with worker.sessions() as session, session.begin():
                await worker.catalog.create_upload_form(session, abandoned_id, 1)

    run_async(run_check)


def test_old_objects_without_a_kept_upload_are_deleted(
    monkeypatch: pytest.MonkeyPatch,
):
    async def run_check() -> None:
        async with open_worker() as worker:
            kept_id: str = await worker.add_file(STEP)
            failed_id: str = await worker.add_processing_file(NOT_STEP)
            await worker.process()
            storage: ContentStorage = worker.storage
            kept_key: str = f"files/{kept_id}/source.step"
            storage.put(kept_key, STEP, LONG_AGO)
            storage.put(f"files/{failed_id}/source.step", NOT_STEP, LONG_AGO)
            storage.put("files/deleted-id/source.step", STEP, LONG_AGO)
            storage.put("files/young-id/source.step", STEP)
            storage.put("files/stray.step", STEP, LONG_AGO)
            monkeypatch.setattr(cleanup, "ORPHAN_OBJECT_AGE", timedelta(hours=1))

            await delete_orphan_objects(
                create_read_only_sessionmaker(worker.engine),
                worker.catalog,
                threading.Event(),
                lambda: None,
            )

            assert sorted(storage.contents) == sorted(
                [kept_key, "files/stray.step", "files/young-id/source.step"]
            )

    run_async(run_check)
