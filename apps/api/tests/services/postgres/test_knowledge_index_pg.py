import asyncio
from datetime import UTC, datetime

import numpy as np
import pytest
from fakes import load_ontology
from sqlalchemy import TextClause, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from test_pg import URL, open_fresh_tables, run_async

from config.settings import get_schema_settings
from db import FactModel, RecordModel, VectorModel
from db.session import create_sessionmaker
from services import GraphStore, JsonObject, Link, Record, VectorKind
from services.graph.graph_store import PgGraphStore
from services.graph.knowledge_index import PgKnowledgeIndex
from services.ograg.ontology import Ontology
from services.postgres.index_queue import PgIndexQueue
from services.postgres.record_store import PgRecordStore
from services.postgres.vector_store import PgVectorStore

pytestmark = pytest.mark.skipif(
    not URL,
    reason="set API_TEST_DATABASE_URL to a scratch Postgres",
)

GROUP_ID: str = "AG-graph-index-e2e"
ITEM_ID: str = "KI-graph-index-e2e"
MODEL_NAME: str = "test:embeddings"
# a record write waiting for the indexer would take longer
FINISH_SECONDS: float = 1.0
START_SECONDS: float = 5.0
OPEN_TRANSACTIONS: TextClause = text(
    "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()"
    " AND state LIKE 'idle in transaction%' AND pid <> pg_backend_pid()"
)


class FixedEmbeddingService:
    name: str = MODEL_NAME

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


def make_group(ontology_version: str, name: str) -> Record:
    graph: JsonObject = {
        "identifier": GROUP_ID,
        "name": name,
        "properties": {"sizeX": 1.25},
    }
    return Record(GROUP_ID, "AssemblyGroup", graph, graph, ontology_version)


def make_item(ontology_version: str) -> Record:
    graph: JsonObject = {
        "itemType": "lesson learned",
        "properties": {"name": "Chamfer", "statement": "Chamfer the nest."},
        "appliesTo": [GROUP_ID],
    }
    return Record(
        ITEM_ID,
        "KnowledgeItem",
        graph,
        graph,
        ontology_version,
        links=(Link("appliesTo", GROUP_ID),),
    )


def create_index(
    sessions: async_sessionmaker[AsyncSession],
    embeddings: FixedEmbeddingService | None = None,
) -> tuple[PgKnowledgeIndex, PgRecordStore]:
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
        embeddings or FixedEmbeddingService(),
        PgIndexQueue(sessions),
    )
    return index, records


async def get_fact_record_ids(sessions: async_sessionmaker[AsyncSession]) -> set[str]:
    async with sessions() as session:
        return set(await session.scalars(select(FactModel.record_id)))


def test_knowledge_index_persists_and_replaces_graph_facts_end_to_end() -> None:
    async def check() -> None:
        async with open_fresh_tables() as engine:
            sessions: async_sessionmaker[AsyncSession] = create_sessionmaker(engine)
            index, records = create_index(sessions)
            graph: GraphStore = index.graph
            version: str = index.ontology.version

            group: Record = make_group(version, "Input tray")
            item: Record = make_item(version)
            await records.save_records([group, item])
            await index.index_records([GROUP_ID, ITEM_ID])

            async with sessions() as session:
                fact_ids: list[int] = list(
                    (
                        await session.scalars(
                            select(FactModel.id).where(
                                FactModel.record_id.in_([GROUP_ID, ITEM_ID])
                            )
                        )
                    ).all()
                )
                vector_rows = (
                    await session.execute(
                        select(VectorModel.kind, VectorModel.model).distinct()
                    )
                ).all()

            stored_facts = await graph.get_facts(fact_ids)
            by_record = {fact.record_id: fact for fact in stored_facts}
            assert set(by_record) == {GROUP_ID, ITEM_ID}
            assert by_record[GROUP_ID].anchor_id == GROUP_ID
            assert by_record[GROUP_ID].text == (
                "AssemblyGroup identifier: "
                + GROUP_ID
                + "\nAssemblyGroup name: Input tray\nAssemblyProperties sizeX: 1.25"
            )
            item_fact = by_record[ITEM_ID]
            assert item_fact.anchor_id == GROUP_ID
            assert ("AssemblyGroup name", "Input tray") in item_fact.pairs
            assert (
                "KnowledgeProperties statement",
                "Chamfer the nest.",
            ) in item_fact.pairs
            assert {row.kind for row in vector_rows} == {
                VectorKind.KEY.value,
                VectorKind.VALUE.value,
            }
            assert {row.model for row in vector_rows} == {MODEL_NAME}

            updated_group: Record = make_group(version, "Updated input tray")
            await records.save_records([updated_group])
            await index.index_records([GROUP_ID])

            async with sessions() as session:
                updated_ids: list[int] = list(
                    (
                        await session.scalars(
                            select(FactModel.id).where(
                                FactModel.record_id.in_([GROUP_ID, ITEM_ID])
                            )
                        )
                    ).all()
                )
            updated_facts = await graph.get_facts(updated_ids)
            updated_by_record = {fact.record_id: fact for fact in updated_facts}
            assert len(updated_facts) == 2
            assert "Updated input tray" in updated_by_record[GROUP_ID].text
            assert ("AssemblyGroup name", "Updated input tray") in updated_by_record[
                ITEM_ID
            ].pairs
            assert all("Input tray" not in fact.text for fact in updated_facts)

    run_async(check)


def test_indexing_a_deleted_record_removes_its_facts() -> None:
    async def check() -> None:
        async with open_fresh_tables() as engine:
            sessions: async_sessionmaker[AsyncSession] = create_sessionmaker(engine)
            index, records = create_index(sessions)
            version: str = index.ontology.version
            await records.save_records([make_group(version, "Input tray")])
            await records.save_records([make_item(version)])
            await index.index_records([GROUP_ID, ITEM_ID])
            assert await get_fact_record_ids(sessions) == {GROUP_ID, ITEM_ID}

            await records.delete_record(ITEM_ID)
            await index.index_records([ITEM_ID])

            assert await get_fact_record_ids(sessions) == {GROUP_ID}

    run_async(check)


def test_embedding_holds_no_transaction_or_lock() -> None:
    async def check() -> None:
        async with open_fresh_tables() as engine:
            sessions: async_sessionmaker[AsyncSession] = create_sessionmaker(engine)
            embeddings = WaitingEmbeddingService()
            index, records = create_index(sessions, embeddings)
            version: str = index.ontology.version
            await records.save_records([make_group(version, "Input tray")])
            await records.save_records([make_item(version)])
            indexing: asyncio.Task[None] = asyncio.create_task(
                index.index_records([GROUP_ID])
            )
            try:
                await asyncio.wait_for(embeddings.started.wait(), START_SECONDS)
                async with sessions() as session:
                    assert await session.scalar(OPEN_TRANSACTIONS) == 0

                async def update_item() -> None:
                    async with sessions() as session, session.begin():
                        await session.execute(
                            update(RecordModel)
                            .where(RecordModel.id == ITEM_ID)
                            .values(review="checked")
                        )

                await asyncio.wait_for(update_item(), FINISH_SECONDS)
            finally:
                embeddings.released.set()
                await indexing

    run_async(check)


def test_the_index_is_complete_only_without_pending_rows() -> None:
    async def check() -> None:
        async with open_fresh_tables() as engine:
            sessions: async_sessionmaker[AsyncSession] = create_sessionmaker(engine)
            index, _ = create_index(sessions)
            queue = PgIndexQueue(sessions)
            assert await index.is_index_complete()

            async with sessions() as session, session.begin():
                await queue.enqueue_records([ITEM_ID], session)
            assert not await index.is_index_complete()

            entry_ids: list[int] = [
                entry.id
                for entry in await queue.claim_entries(
                    1, retry_parked_before=datetime.now(UTC)
                )
            ]
            await queue.park_entries(entry_ids, "failed")
            assert await index.is_index_complete()

    run_async(check)
