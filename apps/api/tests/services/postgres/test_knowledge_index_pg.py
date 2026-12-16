import asyncio
from uuid import NAMESPACE_URL, uuid5

import numpy as np
from fakes import (
    EMBEDDING_MODEL_NAME,
    FixedEmbeddingService,
    WaitingEmbeddingService,
    load_ontology,
)
from helpers import get_fact_record_ids, needs_database, open_fresh_tables, run_async
from sqlalchemy import TextClause, insert, select, text, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from config.settings import SearchSettings
from db import (
    CommonColumn,
    FactModel,
    HypernodeColumn,
    HypernodeModel,
    IndexQueueModel,
    RecordModel,
    VectorModel,
)
from db.session import create_sessionmaker
from services import GraphStore, JsonObject, Link, Record, VectorKind
from services.graph.graph_store import PgGraphStore
from services.graph.knowledge_index import PgKnowledgeIndex
from services.ograg.ontology import Ontology
from services.postgres.index_queue import PgIndexQueue
from services.postgres.record_store import PgRecordStore
from services.postgres.vector_store import PgVectorStore

pytestmark = needs_database

GROUP_ID: str = "AG-graph-index-e2e"
ITEM_ID: str = "KI-graph-index-e2e"
# a record write waiting for the indexer would take longer
FINISH_SECONDS: float = 1.0
START_SECONDS: float = 5.0
OPEN_TRANSACTIONS: TextClause = text(
    "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()"
    " AND state LIKE 'idle in transaction%' AND pid <> pg_backend_pid()"
)


class QueryFixedEmbeddingService(FixedEmbeddingService):
    def __init__(self) -> None:
        self.vectors_by_text: dict[str, np.ndarray] = {}

    async def embed_texts(self, texts: list[str]) -> np.ndarray:
        vectors: np.ndarray = await super().embed_texts(texts)
        self.vectors_by_text.update(
            {text: vector.copy() for text, vector in zip(texts, vectors, strict=True)}
        )
        return vectors

    async def embed_query(self, query_text: str) -> np.ndarray:
        vector: np.ndarray | None = self.vectors_by_text.get(query_text)
        if vector is not None:
            return vector.copy()
        return (await self.embed_texts([query_text]))[0]


def make_group(ontology_version: str, name: str) -> Record:
    graph: JsonObject = {
        "identifier": GROUP_ID,
        "name": name,
        "properties": {"sizeX": 1.25},
    }
    return Record(GROUP_ID, "AssemblyGroup", graph, graph, ontology_version)


def make_item(ontology_version: str) -> Record:
    graph: JsonObject = {
        "buckets": ["buildAndService", "costAndTime"],
        "statement": "Chamfer the nest.",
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


async def get_queued_ids(sessions: async_sessionmaker[AsyncSession]) -> list[str]:
    async with sessions() as session:
        return list(
            await session.scalars(
                select(IndexQueueModel.record_id).order_by(IndexQueueModel.id)
            )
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


def test_knowledge_index_persists_and_replaces_graph_facts_end_to_end() -> None:
    async def check() -> None:
        async with open_fresh_tables() as engine:
            sessions: async_sessionmaker[AsyncSession] = create_sessionmaker(engine)
            index: PgKnowledgeIndex
            records: PgRecordStore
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
            assert by_record[GROUP_ID].text == (
                "AssemblyGroup identifier: "
                + GROUP_ID
                + "\nAssemblyGroup name: Input tray\nAssemblyProperties sizeX: 1.25"
            )
            item_fact = by_record[ITEM_ID]
            assert ("AssemblyGroup name", "Input tray") in item_fact.pairs
            assert (
                "KnowledgeItem statement",
                "Chamfer the nest.",
            ) in item_fact.pairs
            assert {row.kind for row in vector_rows} == {
                VectorKind.KEY.value,
                VectorKind.VALUE.value,
            }
            assert {row.model for row in vector_rows} == {EMBEDDING_MODEL_NAME}

            updated_group: Record = make_group(version, "Updated input tray")
            await records.save_records([updated_group])
            await index.index_records([GROUP_ID])
            assert await get_queued_ids(sessions) == [ITEM_ID]
            await index.index_records([ITEM_ID])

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
            index: PgKnowledgeIndex
            records: PgRecordStore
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
            index: PgKnowledgeIndex
            records: PgRecordStore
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


def test_the_index_is_complete_without_untried_rows() -> None:
    async def check() -> None:
        async with open_fresh_tables() as engine:
            sessions: async_sessionmaker[AsyncSession] = create_sessionmaker(engine)
            index: PgKnowledgeIndex
            index, _ = create_index(sessions)
            queue = PgIndexQueue(sessions)
            assert await index.is_index_complete()

            async with sessions() as session, session.begin():
                await queue.enqueue_records([ITEM_ID], session)
            assert not await index.is_index_complete()

            entry_ids: list[int] = [entry.id for entry in await queue.claim_entries(1)]
            await queue.record_error(entry_ids, "failed", 0)
            assert await index.is_index_complete()

    run_async(check)


def test_retrieve_facts_searches_postgres_backed_graph_end_to_end() -> None:
    async def check() -> None:
        async with open_fresh_tables() as engine:
            sessions: async_sessionmaker[AsyncSession] = create_sessionmaker(engine)
            ontology: Ontology = load_ontology()
            records = PgRecordStore(
                sessions,
                identity_property_names=ontology.get_identity_property_names(),
            )
            index = PgKnowledgeIndex(
                sessions,
                ontology,
                records,
                PgGraphStore(sessions),
                PgVectorStore(sessions),
                QueryFixedEmbeddingService(),
                PgIndexQueue(sessions),
            )
            group: Record = make_group(ontology.version, "Input tray")
            item: Record = make_item(ontology.version)
            await records.save_records([group, item])
            await index.index_records([group.id, item.id])

            retrieval = await index.retrieve_facts(
                "Input tray",
                SearchSettings(top_k=3, candidate_pool=10, max_edges=3),
            )

            assert retrieval.best_similarity >= SearchSettings().min_similarity
            assert {fact.record_id for fact in retrieval.facts} == {GROUP_ID, ITEM_ID}

    run_async(check)


async def add_lexical_values(engine: AsyncEngine, values: list[str]) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            insert(HypernodeModel),
            [
                {
                    CommonColumn.ID: uuid5(NAMESPACE_URL, value),
                    HypernodeColumn.KEY: "AssemblyGroup identifier",
                    CommonColumn.VALUE: value,
                    HypernodeColumn.KEY_VID: uuid5(NAMESPACE_URL, "identifier"),
                    HypernodeColumn.VALUE_VID: None,
                    HypernodeColumn.LEXICAL: True,
                }
                for value in values
            ],
        )


def test_lexical_search_picks_the_named_identifier_among_many_with_its_prefix() -> None:
    async def check() -> None:
        async with open_fresh_tables() as engine:
            await add_lexical_values(
                engine, [f"G02_{number:03}" for number in range(50)]
            )
            graph = PgGraphStore(create_sessionmaker(engine))

            hits = await graph.search_lexical_hypernodes(
                "knowledge about G02_007", 0.6, 10
            )
            misses = await graph.search_lexical_hypernodes(
                "knowledge about chamfers", 0.6, 10
            )

            assert [(node.value, score) for node, score in hits[:1]] == [
                ("G02_007", 1.0)
            ]
            assert all(score < 1.0 for _, score in hits[1:])
            assert misses == []

    run_async(check)


class RecordingEmbeddingService(FixedEmbeddingService):
    """Remembers every text it embeds."""

    def __init__(self) -> None:
        self.texts: list[str] = []

    async def embed_texts(self, texts: list[str]) -> np.ndarray:
        self.texts.extend(texts)
        return await super().embed_texts(texts)


async def index_group_and_item(
    sessions: async_sessionmaker[AsyncSession], embeddings: RecordingEmbeddingService
) -> tuple[PgKnowledgeIndex, PgRecordStore]:
    index, records = create_index(sessions, embeddings)
    version: str = index.ontology.version
    await records.save_records([make_group(version, "Input tray"), make_item(version)])
    await index.index_records([GROUP_ID])
    return index, records


def test_writing_unchanged_records_again_embeds_no_text():
    async def check() -> None:
        async with open_fresh_tables() as engine:
            sessions: async_sessionmaker[AsyncSession] = create_sessionmaker(engine)
            embeddings = RecordingEmbeddingService()
            index, _ = await index_group_and_item(sessions, embeddings)
            embeddings.texts.clear()

            await index.index_records([GROUP_ID])

            assert embeddings.texts == []

    run_async(check)


def test_a_changed_value_embeds_only_its_new_text():
    async def check() -> None:
        async with open_fresh_tables() as engine:
            sessions: async_sessionmaker[AsyncSession] = create_sessionmaker(engine)
            embeddings = RecordingEmbeddingService()
            index, records = await index_group_and_item(sessions, embeddings)
            embeddings.texts.clear()

            renamed: Record = make_group(index.ontology.version, "Output tray")
            await records.save_records([renamed])
            await index.index_records([GROUP_ID])

            assert embeddings.texts == ["Output tray"]

    run_async(check)
