import numpy as np
import pytest
from fakes import load_ontology
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from test_pg import URL, open_fresh_tables, run_async

from config.settings import get_schema_settings
from db import FactModel, VectorModel
from db.session import create_sessionmaker
from services import JsonObject, Link, Record, VectorKind
from services.graph.graph_store import PgGraphStore
from services.graph.knowledge_index import PgKnowledgeIndex
from services.ograg.ontology import Ontology
from services.postgres.record_store import PgRecordStore
from services.postgres.vector_store import PgVectorStore

pytestmark = pytest.mark.skipif(
    not URL,
    reason="set API_TEST_DATABASE_URL to a scratch Postgres",
)

GROUP_ID: str = "AG-graph-index-e2e"
ITEM_ID: str = "KI-graph-index-e2e"
MODEL_NAME: str = "test:embeddings"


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


def test_knowledge_index_persists_and_replaces_graph_facts_end_to_end() -> None:
    async def check() -> None:
        async with open_fresh_tables() as engine:
            sessions: async_sessionmaker[AsyncSession] = create_sessionmaker(engine)
            ontology: Ontology = load_ontology()
            records = PgRecordStore(
                sessions, identity_property_names=ontology.get_identity_property_names()
            )
            graph = PgGraphStore(sessions)
            index = PgKnowledgeIndex(
                sessions,
                ontology,
                records,
                graph,
                PgVectorStore(sessions),
                FixedEmbeddingService(),
            )

            group: Record = make_group(ontology.version, "Input tray")
            item: Record = make_item(ontology.version)
            await records.save_records([group, item])
            await index.write_records([group], [])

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

            updated_group: Record = make_group(ontology.version, "Updated input tray")
            await records.save_records([updated_group])
            await index.write_records([updated_group], [])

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
