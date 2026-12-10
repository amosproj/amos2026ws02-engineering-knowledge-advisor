import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import pytest
from fakes import MemoryStorage, load_ontology
from helpers import assert_mentions
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from test_knowledge_index_pg import FixedEmbeddingService
from test_pg import URL, open_fresh_tables, run_async

from db import FactModel, UploadModel
from db.session import create_sessionmaker
from services import ConflictError, Link, Record
from services.catalog import CatalogService
from services.catalog.errors import BusyError
from services.graph.graph_store import PgGraphStore
from services.graph.knowledge_index import PgKnowledgeIndex
from services.ograg.ontology import Ontology
from services.ograg.service import OgRagService, RecordError
from services.postgres.record_store import PgRecordStore
from services.postgres.transaction import DEADLOCK_DETECTED, lock_index_shared
from services.postgres.upload_store import PgUploadStore
from services.postgres.vector_store import PgVectorStore
from services.uploads import LockTimeoutError

pytestmark = pytest.mark.skipif(
    not URL,
    reason="set API_TEST_DATABASE_URL to a scratch Postgres",
)

LOCK_WAIT_SECONDS: float = 0.5
# shorter than the upload store's lock timeout (2 s), longer than a write
FINISH_SECONDS: float = 1.5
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


class DeadlockDetected(Exception):
    sqlstate: str = DEADLOCK_DETECTED


def create_catalog(engine: AsyncEngine) -> CatalogService:
    """Catalog on Postgres stores with the knowledge index."""
    sessions: async_sessionmaker[AsyncSession] = create_sessionmaker(engine)
    ontology: Ontology = load_ontology()
    records = PgRecordStore(
        sessions, identity_property_names=ontology.get_identity_property_names()
    )
    index = PgKnowledgeIndex(
        sessions,
        ontology,
        records,
        PgGraphStore(sessions),
        PgVectorStore(sessions),
        FixedEmbeddingService(),
    )
    return CatalogService(
        OgRagService(ontology, records, index), PgUploadStore(), MemoryStorage()
    )


async def run_in_transaction[T](
    engine: AsyncEngine, write: Callable[[AsyncSession], Awaitable[T]]
) -> T:
    async with AsyncSession(engine) as session, session.begin():
        return await write(session)


async def is_waiting[T](task: asyncio.Task[T]) -> bool:
    finished: tuple[set[asyncio.Task[T]], set[asyncio.Task[T]]] = await asyncio.wait(
        {task}, timeout=LOCK_WAIT_SECONDS
    )
    return not finished[0]


async def get_fact_text(engine: AsyncEngine, record_id: str) -> str:
    async with AsyncSession(engine) as session:
        texts = list(
            await session.scalars(
                select(FactModel.text).where(FactModel.record_id == record_id)
            )
        )
    return "\n".join(texts)


def test_writes_of_two_parents_rewrite_the_facts_of_their_child_one_after_the_other():
    async def check() -> None:
        async with open_fresh_tables() as engine:
            catalog: CatalogService = create_catalog(engine)
            await catalog.ograg.upsert_records(RECORDS)
            async with AsyncSession(engine) as first, first.begin():
                await catalog.ograg.upsert_record(
                    GROUP_ID, {**GROUP, "name": "Gripper 2"}, first
                )
                second: asyncio.Task[list[str]] = asyncio.create_task(
                    run_in_transaction(
                        engine,
                        lambda tx: catalog.ograg.upsert_record(
                            OTHER_GROUP_ID, {**OTHER_GROUP, "name": "Feeder 2"}, tx
                        ),
                    )
                )
                # waits for the item, then reads the first rename
                assert await is_waiting(second)
            await second
            assert_mentions(
                await get_fact_text(engine, ITEM_ID), "Gripper 2", "Feeder 2"
            )

    run_async(check)


def test_a_locked_record_does_not_block_writes_that_link_to_it():
    async def check() -> None:
        async with open_fresh_tables() as engine:
            catalog: CatalogService = create_catalog(engine)
            await catalog.ograg.upsert_records(RECORDS)
            async with AsyncSession(engine) as first, first.begin():
                await catalog.ograg.store.lock_record(MACHINE_ID, first)
                await asyncio.wait_for(
                    run_in_transaction(
                        engine,
                        lambda tx: catalog.ograg.upsert_record(
                            "AG-3", {**GROUP, "name": "Clamp"}, tx
                        ),
                    ),
                    FINISH_SECONDS,
                )

    run_async(check)


def test_a_delete_waits_for_a_write_of_a_linking_record_and_keeps_its_changes():
    async def check() -> None:
        async with open_fresh_tables() as engine:
            catalog: CatalogService = create_catalog(engine)
            await catalog.ograg.upsert_records(RECORDS)
            async with AsyncSession(engine) as first, first.begin():
                await catalog.update_record(first, ITEM_ID, {"itemType": "requirement"})
                deletion: asyncio.Task[object] = asyncio.create_task(
                    run_in_transaction(
                        engine, lambda tx: catalog.delete_record(tx, OTHER_GROUP_ID)
                    )
                )
                assert await is_waiting(deletion)
            await deletion
            item: Record | None = await catalog.ograg.store.get_record(ITEM_ID)
            assert item is not None
            assert item.graph["itemType"] == "requirement"
            assert Link("appliesTo", OTHER_GROUP_ID) not in item.links

    run_async(check)


def test_two_writes_that_would_close_a_parent_loop_together_refuse_the_second():
    async def check() -> None:
        async with open_fresh_tables() as engine:
            catalog: CatalogService = create_catalog(engine)
            await catalog.ograg.upsert_records(RECORDS)
            async with AsyncSession(engine) as first, first.begin():
                await catalog.ograg.upsert_record(
                    ARM_ID, {**ARM, "partOf": HAND_ID}, first
                )
                second: asyncio.Task[list[str]] = asyncio.create_task(
                    run_in_transaction(
                        engine,
                        lambda tx: catalog.ograg.upsert_record(
                            HAND_ID, {**HAND, "partOf": ARM_ID}, tx
                        ),
                    )
                )
                assert await is_waiting(second)
            with pytest.raises(RecordError):
                await second

    run_async(check)


def test_a_write_that_keeps_its_tree_links_does_not_lock_its_ancestors():
    async def check() -> None:
        async with open_fresh_tables() as engine:
            catalog: CatalogService = create_catalog(engine)
            await catalog.ograg.upsert_records(RECORDS)
            async with AsyncSession(engine) as first, first.begin():
                # stand-in for a delete of the tree, which locks it top-down
                await catalog.ograg.store.lock_record(ROOT_ID, first)
                await asyncio.wait_for(
                    run_in_transaction(
                        engine,
                        lambda tx: catalog.update_record(tx, ARM_ID, {"name": "Arm 2"}),
                    ),
                    FINISH_SECONDS,
                )

    run_async(check)


def test_a_delete_does_not_wait_for_the_upload_the_worker_holds():
    async def check() -> None:
        async with open_fresh_tables() as engine:
            catalog: CatalogService = create_catalog(engine)
            await catalog.ograg.upsert_records(RECORDS)
            await run_in_transaction(
                engine,
                lambda tx: catalog.uploads.start_upload(
                    CAD_FILE_ID, "files/CF-1/source/lathe.step", 100, tx
                ),
            )
            async with AsyncSession(engine) as worker, worker.begin():
                await worker.execute(
                    select(UploadModel.file_id)
                    .where(UploadModel.file_id == CAD_FILE_ID)
                    .with_for_update()
                )
                with pytest.raises(BusyError):
                    await asyncio.wait_for(
                        run_in_transaction(
                            engine, lambda tx: catalog.delete_record(tx, CAD_FILE_ID)
                        ),
                        FINISH_SECONDS,
                    )

    run_async(check)


def test_a_prune_of_hypernodes_waits_for_indexing_writes():
    async def check() -> None:
        async with open_fresh_tables() as engine:
            graph = PgGraphStore(create_sessionmaker(engine))
            async with AsyncSession(engine) as writer, writer.begin():
                # stand-in for an indexing write in progress
                await lock_index_shared(writer)
                prune: asyncio.Task[int] = asyncio.create_task(graph.prune_nodes())
                assert await is_waiting(prune)
            assert await asyncio.wait_for(prune, FINISH_SECONDS) == 0

    run_async(check)


def test_a_deadlock_while_lock_waits_are_limited_is_a_lock_timeout():
    async def check() -> None:
        async with (
            open_fresh_tables() as engine,
            AsyncSession(engine) as session,
            session.begin(),
        ):
            with pytest.raises(LockTimeoutError):
                async with PgUploadStore().limit_lock_wait(session):
                    # what the record store's get_transaction raises for a deadlock
                    raise ConflictError("conflict") from DBAPIError(
                        "SELECT 1", None, DeadlockDetected()
                    )

    run_async(check)
