from datetime import UTC, datetime
from functools import partial
from typing import Any

import pytest
from fakes import MemoryStorage, load_ontology
from helpers import assert_mentions, assert_one_refused, run_together
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from test_knowledge_index_pg import create_index
from test_pg import URL, open_fresh_tables, run_async

from db import FactModel, UploadModel
from db.session import create_sessionmaker
from services import Link, Record
from services.catalog import CatalogService
from services.catalog.errors import BusyError
from services.catalog.service import DeletedRecords
from services.graph.knowledge_index import PgKnowledgeIndex
from services.index_queue import QueueEntry
from services.ograg.ontology import Ontology
from services.ograg.service import OgRagService, RecordError
from services.postgres.index_queue import PgIndexQueue
from services.postgres.record_store import PgRecordStore
from services.postgres.upload_store import PgUploadStore
from services.uploads import UploadStatus

pytestmark = pytest.mark.skipif(
    not URL,
    reason="set API_TEST_DATABASE_URL to a scratch Postgres",
)

# more than the records the tests enqueue
CLAIM_LIMIT: int = 100
MACHINE_ID: str = "M-1"
OTHER_MACHINE_ID: str = "M-2"
GROUP_ID: str = "AG-1"
OTHER_GROUP_ID: str = "AG-2"
ITEM_ID: str = "KI-1"
ROOT_ID: str = "AI-1"
ARM_ID: str = "AI-2"
HAND_ID: str = "AI-3"
CAD_FILE_ID: str = "CF-1"
GROUP: dict[str, Any] = {
    "@type": "AssemblyGroup",
    "name": "Gripper",
    "definedIn": MACHINE_ID,
}
OTHER_GROUP: dict[str, Any] = {**GROUP, "name": "Feeder"}
ITEM: dict[str, Any] = {
    "@type": "KnowledgeItem",
    "itemType": "lesson learned",
    "properties": {"name": "Chamfer", "statement": "Chamfer the nest."},
    "appliesTo": [GROUP_ID, OTHER_GROUP_ID],
}
ARM: dict[str, Any] = {
    "@type": "AssemblyInstance",
    "name": "Arm",
    "instanceOf": OTHER_GROUP_ID,
    "partOf": ROOT_ID,
}
HAND: dict[str, Any] = {**ARM, "name": "Hand"}
RECORDS: dict[str, dict[str, Any]] = {
    MACHINE_ID: {"@type": "Machine", "identifier": MACHINE_ID, "name": "Press"},
    OTHER_MACHINE_ID: {
        "@type": "Machine",
        "identifier": OTHER_MACHINE_ID,
        "name": "Lathe",
    },
    GROUP_ID: GROUP,
    OTHER_GROUP_ID: OTHER_GROUP,
    ITEM_ID: ITEM,
    ROOT_ID: {
        "@type": "AssemblyInstance",
        "name": "Root",
        "instanceOf": GROUP_ID,
        "rootOf": MACHINE_ID,
    },
    ARM_ID: ARM,
    HAND_ID: HAND,
    CAD_FILE_ID: {"@type": "CadFile", "name": "lathe.step", "partOf": OTHER_MACHINE_ID},
}


def create_catalog(engine: AsyncEngine) -> CatalogService:
    """Catalog on Postgres stores with the index queue."""
    sessions: async_sessionmaker[AsyncSession] = create_sessionmaker(engine)
    ontology: Ontology = load_ontology()
    records = PgRecordStore(
        sessions, identity_property_names=ontology.get_identity_property_names()
    )
    return CatalogService(
        OgRagService(ontology, records, PgIndexQueue(sessions)),
        PgUploadStore(),
        MemoryStorage(),
    )


async def index_queued_records(engine: AsyncEngine) -> None:
    """Indexes every queued record once, as one round of the indexer."""
    sessions: async_sessionmaker[AsyncSession] = create_sessionmaker(engine)
    index: PgKnowledgeIndex = create_index(sessions)[0]
    entries: list[QueueEntry] = await PgIndexQueue(sessions).claim_entries(
        CLAIM_LIMIT, retry_parked_before=datetime.now(UTC)
    )
    await index.index_records([entry.record_id for entry in entries])


async def get_fact_text(engine: AsyncEngine, record_id: str) -> str:
    async with AsyncSession(engine) as session:
        texts = list(
            await session.scalars(
                select(FactModel.text).where(FactModel.record_id == record_id)
            )
        )
    return "\n".join(texts)


def test_two_parent_renames_reach_the_child_facts():
    async def check() -> None:
        async with open_fresh_tables() as engine:
            catalog: CatalogService = create_catalog(engine)
            await catalog.ograg.upsert_records(RECORDS)
            assert await run_together(
                engine,
                lambda tx: catalog.ograg.upsert_record(
                    GROUP_ID, {**GROUP, "name": "Gripper 2"}, tx
                ),
                lambda tx: catalog.ograg.upsert_record(
                    OTHER_GROUP_ID, {**OTHER_GROUP, "name": "Feeder 2"}, tx
                ),
            ) == [[], []]
            await index_queued_records(engine)
            assert_mentions(
                await get_fact_text(engine, ITEM_ID), "Gripper 2", "Feeder 2"
            )

    run_async(check)


def test_a_delete_and_a_write_of_a_linking_record_keep_its_changes():
    async def check() -> None:
        async with open_fresh_tables() as engine:
            catalog: CatalogService = create_catalog(engine)
            await catalog.ograg.upsert_records(RECORDS)
            written, deleted = await run_together(
                engine,
                lambda tx: catalog.update_record(
                    tx, ITEM_ID, {"itemType": "requirement"}
                ),
                lambda tx: catalog.delete_record(tx, OTHER_GROUP_ID),
            )
            assert not isinstance(written, Exception)
            assert not isinstance(deleted, Exception)
            item: Record | None = await catalog.ograg.store.get_record(ITEM_ID)
            assert item is not None
            assert item.graph["itemType"] == "requirement"
            assert Link("appliesTo", OTHER_GROUP_ID) not in item.links

    run_async(check)


def test_two_writes_that_would_close_a_parent_loop_together_refuse_one():
    async def check() -> None:
        async with open_fresh_tables() as engine:
            catalog: CatalogService = create_catalog(engine)
            await catalog.ograg.upsert_records(RECORDS)
            results: list[object] = await run_together(
                engine,
                lambda tx: catalog.ograg.upsert_record(
                    ARM_ID, {**ARM, "partOf": HAND_ID}, tx
                ),
                lambda tx: catalog.ograg.upsert_record(
                    HAND_ID, {**HAND, "partOf": ARM_ID}, tx
                ),
            )
            assert_one_refused(results, RecordError)

    run_async(check)


def test_a_delete_never_removes_a_file_that_is_claimed_meanwhile():
    async def check() -> None:
        async with open_fresh_tables() as engine:
            catalog: CatalogService = create_catalog(engine)
            await catalog.ograg.upsert_records(RECORDS)
            async with AsyncSession(engine) as session, session.begin():
                await catalog.uploads.start_upload(
                    CAD_FILE_ID, "files/CF-1/source/lathe.step", 100, session
                )
                await session.execute(
                    update(UploadModel)
                    .where(UploadModel.file_id == CAD_FILE_ID)
                    .values(status=UploadStatus.QUEUED, queued_at=func.now())
                )

            claimed, deleted = await run_together(
                engine,
                partial(catalog.uploads.claim_next_to_process, 1),
                lambda tx: catalog.delete_record(tx, CAD_FILE_ID),
            )
            if claimed is None:
                assert isinstance(deleted, DeletedRecords)
            else:
                assert isinstance(deleted, BusyError)

    run_async(check)
