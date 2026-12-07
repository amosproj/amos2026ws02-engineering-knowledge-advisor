import asyncio
import os
from collections.abc import AsyncGenerator, Callable, Coroutine
from contextlib import asynccontextmanager
from dataclasses import replace
from enum import StrEnum
from typing import Any

import pytest
from fakes import MemoryStorage, load_ontology
from fastapi import FastAPI
from fastapi.testclient import TestClient
from helpers import assert_mentions, recreate_tables
from httpx2 import Response
from record_store_checks import CHECK_IDS, CHECKS, IDENTITY_PROPERTY_NAMES, Check
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    create_async_engine,
)

from api.router_records import v1_records_router
from db import RecordModel, TableName
from db.session import create_sessionmaker
from handler.exception_handler import register
from handler.service_exception_handler import register as register_service
from services import Lane, Record, SearchMode, UnstorableValueError
from services.cad.model import BoundingBox, CadDefinition, CadModel, CadOccurrence
from services.catalog import CatalogService
from services.ograg.ontology import Ontology
from services.ograg.service import (
    DeleteResult,
    OgRagService,
    ParentLimitError,
    RecordError,
)
from services.postgres.record_store import PgRecordStore
from services.postgres.upload_store import PgUploadStore
from services.vectors import VectorKind

URL: str = os.environ.get("API_TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(
    not URL,
    reason="set API_TEST_DATABASE_URL to a scratch Postgres",
)

PROBLEM_JSON: str = "application/problem+json"
RECORDS_URL: str = "/api/v1/records"
MACHINE_ID: str = "RC-01"
OTHER_MACHINE_ID: str = "RC-02"
GROUP_ID: str = "AG-1"
ORPHAN_ID: str = "AG-2"  # links to a machine that does not exist
MISSING_MACHINE_ID: str = "RC-09"  # machine the orphan links to
UNSTORABLE_NAME: str = "nul \x00 byte"
REVIEW: str = "Review."
OTHER_REVIEW: str = "Other review."
MACHINE: dict[str, Any] = {
    "@type": "Machine",
    "identifier": MACHINE_ID,
    "name": "Robot cell",
}
GROUP: dict[str, Any] = {
    "@type": "AssemblyGroup",
    "name": "Input tray",
    "definedIn": MACHINE_ID,
}
ORPHAN: dict[str, Any] = {**GROUP, "definedIn": MISSING_MACHINE_ID}
ITEM_ID: str = "KI-1"
ITEM: dict[str, Any] = {
    "@type": "KnowledgeItem",
    "properties": {
        "@type": "KnowledgeProperties",
        "name": "Chamfer",
        "statement": "Chamfer the nest.",
    },
    "appliesTo": [GROUP_ID],
}
# Async psycopg refuses Windows' default ProactorEventLoop.
SELECTOR_LOOP: dict[str, Any] = {"loop_factory": asyncio.SelectorEventLoop}


def run_async(check: Callable[[], Coroutine[object, object, None]]) -> None:
    asyncio.run(check(), loop_factory=asyncio.SelectorEventLoop)


async def create_fresh_tables(engine: AsyncEngine) -> None:
    async with engine.begin() as conn:
        await recreate_tables(conn)


@asynccontextmanager
async def open_fresh_tables() -> AsyncGenerator[AsyncEngine]:
    """Engine on ``URL`` with freshly created tables, disposed afterwards."""
    engine: AsyncEngine = create_async_engine(URL)
    try:
        await create_fresh_tables(engine)
        yield engine
    finally:
        await engine.dispose()


def create_service_on(engine: AsyncEngine) -> OgRagService:
    ontology: Ontology = load_ontology()
    store = PgRecordStore(
        create_sessionmaker(engine),
        identity_property_names=ontology.get_identity_property_names(),
    )
    return OgRagService(ontology, store)


@pytest.mark.parametrize(
    "member",
    [*Lane, *SearchMode, *VectorKind],
    ids=lambda member: f"{type(member).__name__}.{member.name}",
)
def test_enum_members_are_written_as_their_value(member: StrEnum):
    async def run_check() -> None:
        engine: AsyncEngine = create_async_engine(URL)
        try:
            async with engine.connect() as conn:
                written: str | None = await conn.scalar(
                    text("SELECT CAST(:v AS text)"), {"v": member}
                )
            assert written == member.value
        finally:
            await engine.dispose()

    run_async(run_check)


def test_identity_values_of_records_have_a_gin_index():
    async def run_check() -> None:
        engine: AsyncEngine = create_async_engine(URL)
        try:
            await create_fresh_tables(engine)
            async with engine.connect() as conn:
                definition: str | None = await conn.scalar(
                    text("SELECT indexdef FROM pg_indexes WHERE indexname = :name"),
                    {"name": f"{TableName.RECORDS}_identity_values"},
                )
            assert definition is not None
            assert "gin" in definition.lower()
        finally:
            await engine.dispose()

    run_async(run_check)


@pytest.mark.parametrize("check", CHECKS, ids=CHECK_IDS)
def test_record_store_contract_on_postgres(check: Check):
    async def run_check() -> None:
        engine: AsyncEngine = create_async_engine(URL)
        try:
            await create_fresh_tables(engine)
            await check(
                PgRecordStore(
                    create_sessionmaker(engine),
                    identity_property_names=IDENTITY_PROPERTY_NAMES,
                )
            )
        finally:
            await engine.dispose()

    run_async(run_check)


def test_read_after_write_in_one_session_returns_written_record():
    async def run_check() -> None:
        engine: AsyncEngine = create_async_engine(URL)
        await create_fresh_tables(engine)
        service: OgRagService = create_service_on(engine)
        try:
            async with AsyncSession(engine) as session, session.begin():
                await service.upsert_record(MACHINE_ID, MACHINE, tx=session)
                first: Record | None = await service.store.get_record(
                    MACHINE_ID, tx=session
                )
                assert first is not None

                held: RecordModel | None = await session.get(RecordModel, MACHINE_ID)
                await service.store.save_records(
                    [replace(first, review=REVIEW)], tx=session
                )
                second: Record | None = await service.store.get_record(
                    MACHINE_ID, tx=session
                )
                await service.store.save_records(
                    [replace(first, review=OTHER_REVIEW)], tx=session
                )
                found: list[tuple[Record, float]] = await service.store.query_records(
                    "Robot cell", tx=session
                )
            assert held is not None
            assert second is not None
            assert second.review == REVIEW
            assert [rec.review for rec, _ in found] == [OTHER_REVIEW]
        finally:
            await engine.dispose()

    run_async(run_check)


def test_writes_join_the_callers_transaction_and_roll_back_with_it():
    async def run_check() -> None:
        engine: AsyncEngine = create_async_engine(URL)
        await create_fresh_tables(engine)
        service: OgRagService = create_service_on(engine)
        try:
            # In an AsyncSession: visible inside, gone after the rollback.
            async with AsyncSession(engine) as session, session.begin() as transaction:
                await service.upsert_record(MACHINE_ID, MACHINE, tx=session)
                assert (
                    await service.store.get_record(MACHINE_ID, tx=session) is not None
                )
                assert (
                    await service.store.get_record(MACHINE_ID) is None
                )  # not committed
                await transaction.rollback()
            assert await service.store.get_record(MACHINE_ID) is None

            # In an AsyncSession: the second write sees the first one's machine.
            async with AsyncSession(engine) as session, session.begin():
                await service.upsert_record(MACHINE_ID, MACHINE, tx=session)
                await service.upsert_record(GROUP_ID, GROUP, tx=session)
            stored: list[dict[str, Any]] = await service.get_records()
            assert [rec["@id"] for rec in stored] == [GROUP_ID, MACHINE_ID]

            machine: dict[str, Any] = {**MACHINE, "identifier": OTHER_MACHINE_ID}
            with pytest.raises(RecordError, match=MISSING_MACHINE_ID):
                async with AsyncSession(engine) as session, session.begin():
                    await service.upsert_record(OTHER_MACHINE_ID, machine, tx=session)
                    await service.upsert_record(ORPHAN_ID, ORPHAN, tx=session)
            # Rolled back with the failing write:
            assert await service.store.get_record(OTHER_MACHINE_ID) is None

            unstorable: dict[str, Any] = {**MACHINE, "name": UNSTORABLE_NAME}
            with pytest.raises(UnstorableValueError):
                async with AsyncSession(engine) as session, session.begin():
                    await service.upsert_record(
                        OTHER_MACHINE_ID, unstorable, tx=session
                    )
            stored: list[dict[str, Any]] = await service.get_records()
            assert [rec["@id"] for rec in stored] == [GROUP_ID, MACHINE_ID]

            # In the service's own transaction:
            result: DeleteResult = await service.delete_record(MACHINE_ID)
            assert (result.deleted_ids, result.marked_ids) == ([MACHINE_ID], [GROUP_ID])
        finally:
            await engine.dispose()

    run_async(run_check)


def test_two_cad_files_written_at_once_take_one_place():
    async def run_check() -> None:
        engine: AsyncEngine = create_async_engine(URL)
        await create_fresh_tables(engine)
        service: OgRagService = create_service_on(engine)
        cad_file: dict[str, Any] = {
            "@type": "CadFile",
            "name": "cell.step",
            "partOf": MACHINE_ID,
        }
        try:
            await service.upsert_record(MACHINE_ID, MACHINE)
            async with AsyncSession(engine) as session, session.begin():
                await service.upsert_record("CF-1", cad_file, tx=session)
                second: asyncio.Task[list[str]] = asyncio.create_task(
                    service.upsert_record("CF-2", cad_file)
                )
                await asyncio.sleep(0.5)
                # waits for the machine's lock until the first file is committed
                assert not second.done()
            with pytest.raises(ParentLimitError):
                await second
            assert await service.store.get_record("CF-2") is None
        finally:
            await engine.dispose()

    run_async(run_check)


@pytest.mark.parametrize("batch_first", [True, False], ids=["batch", "single"])
def test_two_roots_written_at_once_take_one_place(batch_first: bool):
    async def run_check() -> None:
        engine: AsyncEngine = create_async_engine(URL)
        await create_fresh_tables(engine)
        service: OgRagService = create_service_on(engine)
        root: dict[str, Any] = {
            "@type": "AssemblyInstance",
            "name": "Root",
            "instanceOf": GROUP_ID,
            "rootOf": MACHINE_ID,
        }
        try:
            await service.upsert_records({MACHINE_ID: MACHINE, GROUP_ID: GROUP})
            async with AsyncSession(engine) as session, session.begin():
                if batch_first:
                    await service.upsert_records({"AI-1": root}, tx=session)
                    second: asyncio.Task[list[str]] = asyncio.create_task(
                        service.upsert_record("AI-2", root)
                    )
                else:
                    await service.upsert_record("AI-1", root, tx=session)
                    second = asyncio.create_task(service.upsert_records({"AI-2": root}))
                await asyncio.sleep(0.5)
                # waits for the machine's lock until the first root is committed
                assert not second.done()
            with pytest.raises(ParentLimitError):
                await second
            assert await service.store.get_record("AI-2") is None
        finally:
            await engine.dispose()

    run_async(run_check)


def test_an_import_waits_for_its_cad_file_to_move_to_another_machine():
    async def run_check() -> None:
        engine: AsyncEngine = create_async_engine(URL)
        await create_fresh_tables(engine)
        service: OgRagService = create_service_on(engine)
        catalog = CatalogService(service, PgUploadStore(), MemoryStorage())
        cad_file: dict[str, Any] = {"@type": "CadFile", "name": "cell.step"}
        model = CadModel(
            source_name="cell.step",
            definitions={"frame": CadDefinition("frame", "Frame", None)},
            occurrences=[CadOccurrence("frame", "frame", None, "Frame", None)],
            bounding_box=BoundingBox((0, 0, 0), (1, 2, 3)),
        )

        async def import_tree() -> None:
            async with AsyncSession(engine) as session, session.begin():
                await catalog.import_cad_file_tree(session, "CF-1", model)

        try:
            await service.upsert_records(
                {
                    MACHINE_ID: MACHINE,
                    OTHER_MACHINE_ID: {**MACHINE, "identifier": OTHER_MACHINE_ID},
                    "CF-1": {**cad_file, "partOf": MACHINE_ID},
                }
            )
            async with AsyncSession(engine) as session, session.begin():
                await service.upsert_record(
                    "CF-1", {**cad_file, "partOf": OTHER_MACHINE_ID}, tx=session
                )
                imported: asyncio.Task[None] = asyncio.create_task(import_tree())
                await asyncio.sleep(0.5)
                assert not imported.done()
            await imported

            machine: Record | None = await service.store.get_record(OTHER_MACHINE_ID)
            assert machine is not None
            assert machine.input["properties"] == {"sizeX": 1, "sizeY": 2, "sizeZ": 3}
            linking: list[Record] = await service.store.get_linking_records(
                [MACHINE_ID]
            )
            assert linking == []
        finally:
            await engine.dispose()

    run_async(run_check)


def test_the_records_api_commits_or_rolls_back_with_the_request():
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        engine: AsyncEngine = create_async_engine(URL)
        app.state.sessions = create_sessionmaker(engine)
        await create_fresh_tables(engine)
        service: OgRagService = create_service_on(engine)
        # the parents of the linked item
        await service.upsert_record(MACHINE_ID, MACHINE)
        await service.upsert_record(GROUP_ID, GROUP)
        app.state.ograg = service
        app.state.catalog = CatalogService(service, PgUploadStore(), MemoryStorage())
        yield
        await engine.dispose()

    app = FastAPI(lifespan=lifespan)
    register(app)
    register_service(app)
    app.include_router(v1_records_router)

    with TestClient(
        app, raise_server_exceptions=False, backend_options=SELECTOR_LOOP
    ) as client:
        assert client.put(f"{RECORDS_URL}/{ITEM_ID}", json=ITEM).status_code == 200

        unstorable: dict[str, Any] = {
            **ITEM,
            "properties": {"statement": UNSTORABLE_NAME},
        }
        bad: Response = client.put(f"{RECORDS_URL}/KI-2", json=unstorable)
        assert bad.status_code == 422
        assert bad.headers["content-type"] == PROBLEM_JSON

        orphan: dict[str, Any] = {**ITEM, "appliesTo": [ORPHAN_ID]}
        missing: Response = client.put(f"{RECORDS_URL}/KI-3", json=orphan)
        assert missing.status_code == 422
        assert_mentions(missing.json()["detail"], "appliesTo", ORPHAN_ID)

        stored: list[dict[str, Any]] = client.get(RECORDS_URL).json()
        # the failed ones left nothing
        assert [rec["@id"] for rec in stored] == [GROUP_ID, ITEM_ID, MACHINE_ID]

        deleted: dict[str, Any] = client.delete(f"{RECORDS_URL}/{ITEM_ID}").json()
        assert deleted == {"deletedIds": [ITEM_ID], "markedIds": []}
        assert client.delete(f"{RECORDS_URL}/{ITEM_ID}").status_code == 404
