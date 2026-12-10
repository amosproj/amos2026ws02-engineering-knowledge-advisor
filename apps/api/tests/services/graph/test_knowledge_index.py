from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from uuid import UUID

import numpy as np
import pytest
from fakes import load_ontology
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from services import FactRow, JsonObject, Link, Record, Tx, VectorKind
from services.graph.knowledge_index import PgKnowledgeIndex
from services.ograg.ontology import Ontology

pytestmark = pytest.mark.anyio

GROUP_ID: str = "AG-1"
ITEM_ID: str = "KI-1"
DELETED_ID: str = "KI-deleted"


class RecordStoreSpy:
    def __init__(
        self,
        linking_records: Sequence[Record] = (),
        records: Sequence[Record] = (),
    ) -> None:
        self.linking_records: list[Record] = list(linking_records)
        self.records: dict[str, Record] = {record.id: record for record in records}
        self.linking_calls: list[tuple[list[str], Tx | None]] = []
        self.record_calls: list[tuple[list[str], Tx | None]] = []

    @asynccontextmanager
    async def open_transaction(self, tx: Tx | None = None) -> AsyncGenerator[Tx | None]:
        yield tx

    async def lock_linking_records(
        self, target_ids: Sequence[str], tx: Tx | None
    ) -> None:
        pass

    async def get_linking_records(
        self, target_ids: Sequence[str], tx: Tx | None = None
    ) -> list[Record]:
        self.linking_calls.append((list(target_ids), tx))
        return self.linking_records

    async def get_records(
        self, record_ids: Sequence[str], tx: Tx | None = None
    ) -> list[Record]:
        self.record_calls.append((list(record_ids), tx))
        return [
            self.records[record_id]
            for record_id in record_ids
            if record_id in self.records
        ]


class GraphStoreSpy:
    def __init__(self) -> None:
        self.calls: list[tuple[list[str], list[FactRow], Tx | None]] = []

    async def replace_facts(
        self, record_ids: Sequence[str], facts: Sequence[FactRow], tx: Tx | None = None
    ) -> None:
        self.calls.append((list(record_ids), list(facts), tx))


class VectorStoreSpy:
    def __init__(self) -> None:
        self.calls: list[tuple[VectorKind, str, list[UUID], np.ndarray, Tx | None]] = []

    async def upsert_vectors(
        self,
        kind: VectorKind,
        model: str,
        ids: list[UUID],
        vectors: np.ndarray,
        tx: Tx | None = None,
    ) -> None:
        self.calls.append((kind, model, ids, vectors.copy(), tx))


class FixedEmbeddingService:
    name: str = "test:embeddings"

    def __init__(self) -> None:
        self.text_batches: list[list[str]] = []

    async def embed_texts(self, texts: list[str]) -> np.ndarray:
        self.text_batches.append(list(texts))
        return np.full((len(texts), 4), 0.5, dtype=np.float32)


def make_record(
    record_id: str,
    cls: str,
    graph: JsonObject,
    links: tuple[Link, ...] = (),
) -> Record:
    return Record(
        id=record_id,
        cls=cls,
        graph=graph,
        input=graph,
        ontology_version="test",
        links=links,
    )


def make_index(
    ontology: Ontology,
    records: RecordStoreSpy,
    graph: GraphStoreSpy,
    vectors: VectorStoreSpy,
    embeddings: FixedEmbeddingService,
) -> PgKnowledgeIndex:
    return PgKnowledgeIndex(
        async_sessionmaker[AsyncSession](),
        ontology,
        records,  # type: ignore[arg-type]
        graph,  # type: ignore[arg-type]
        vectors,  # type: ignore[arg-type]
        embeddings,  # type: ignore[arg-type]
    )


async def test_write_records_indexes_linked_records_and_parent_identity() -> None:
    ontology: Ontology = load_ontology()
    group: Record = make_record(
        GROUP_ID,
        "AssemblyGroup",
        {
            "identifier": GROUP_ID,
            "name": "Input tray",
            "properties": {"sizeX": 1.25},
        },
    )
    item: Record = make_record(
        ITEM_ID,
        "KnowledgeItem",
        {
            "itemType": "lesson learned",
            "properties": {"name": "Chamfer", "statement": "Chamfer the nest."},
            "appliesTo": [GROUP_ID],
        },
        links=(Link("appliesTo", GROUP_ID),),
    )
    records = RecordStoreSpy([item], [group])
    graph = GraphStoreSpy()
    vectors = VectorStoreSpy()
    embeddings = FixedEmbeddingService()
    index: PgKnowledgeIndex = make_index(ontology, records, graph, vectors, embeddings)
    tx = AsyncSession()

    await index.write_records([group], [DELETED_ID, DELETED_ID], tx)

    assert records.linking_calls == [([GROUP_ID, DELETED_ID], tx)]
    assert records.record_calls == [([GROUP_ID], tx)]
    assert len(graph.calls) == 1
    replaced_ids, facts, graph_tx = graph.calls[0]
    assert replaced_ids == [GROUP_ID, ITEM_ID, DELETED_ID]
    assert graph_tx is tx
    assert [fact.record_id for fact in facts] == [GROUP_ID, ITEM_ID]

    group_fact, item_fact = facts
    assert group_fact.anchor_id == GROUP_ID
    assert any(
        node.key == "AssemblyProperties sizeX"
        and node.value == "1.25"
        and node.value_vid is None
        for node in group_fact.nodes
    )
    assert item_fact.anchor_id == GROUP_ID
    item_pairs: set[tuple[str, str]] = {
        (node.key, node.value) for node in item_fact.nodes
    }
    assert ("AssemblyGroup identifier", GROUP_ID) in item_pairs
    assert ("AssemblyGroup name", "Input tray") in item_pairs
    assert ("KnowledgeProperties statement", "Chamfer the nest.") in item_pairs

    assert {call[0] for call in vectors.calls} == {VectorKind.KEY, VectorKind.VALUE}
    assert all(call[1] == embeddings.name and call[4] is tx for call in vectors.calls)
    value_texts: list[str] = embeddings.text_batches[1]
    assert "Chamfer the nest." in value_texts
    assert "1.25" not in value_texts


async def test_write_records_with_no_ids_is_a_no_op() -> None:
    records = RecordStoreSpy()
    graph = GraphStoreSpy()
    vectors = VectorStoreSpy()
    embeddings = FixedEmbeddingService()
    index: PgKnowledgeIndex = make_index(
        load_ontology(), records, graph, vectors, embeddings
    )

    await index.write_records([], [])

    assert records.linking_calls == []
    assert records.record_calls == []
    assert graph.calls == []
    assert vectors.calls == []
    assert embeddings.text_batches == []
