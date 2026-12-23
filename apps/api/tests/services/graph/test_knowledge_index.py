from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import replace
from typing import override
from uuid import UUID

import numpy as np
import pytest
from fakes import load_ontology
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from config.settings import SearchSettings
from services import (
    Confidence,
    FactRow,
    FactView,
    HypernodeSpec,
    HypernodeView,
    JsonObject,
    Link,
    Record,
    Tx,
    VectorKind,
)
from services.graph.graph_store import PgGraphStore
from services.graph.knowledge_index import PgKnowledgeIndex
from services.ograg.ontology import Ontology
from services.postgres.index_queue import PgIndexQueue
from services.postgres.record_store import PgRecordStore
from services.postgres.vector_store import PgVectorStore

pytestmark = pytest.mark.anyio

GROUP_ID: str = "AG-1"
INSTANCE_ID: str = "AI-1"
MACHINE_ID: str = "M-1"
ITEM_ID: str = "KI-1"
DELETED_ID: str = "KI-deleted"


class RecordStoreSpy(PgRecordStore):
    def __init__(
        self,
        linking_records: Mapping[str, Sequence[Record]] | None = None,
        records: Sequence[Record] = (),
    ) -> None:
        super().__init__(async_sessionmaker())
        self.linking_records: dict[str, list[Record]] = {
            target_id: list(linking)
            for target_id, linking in (linking_records or {}).items()
        }
        self.records: dict[str, Record] = {record.id: record for record in records}
        self.record_calls: list[tuple[list[str], Tx | None]] = []

    @override
    async def get_linking_records(
        self, target_ids: Sequence[str], tx: Tx | None = None
    ) -> list[Record]:
        found: dict[str, Record] = {
            record.id: record
            for target_id in target_ids
            for record in self.linking_records.get(target_id, [])
        }
        return [found[record_id] for record_id in sorted(found)]

    @override
    async def get_records(
        self, record_ids: Sequence[str], tx: Tx | None = None
    ) -> list[Record]:
        self.record_calls.append((list(record_ids), tx))
        return [
            self.records[record_id]
            for record_id in record_ids
            if record_id in self.records
        ]


class GraphStoreSpy(PgGraphStore):
    def __init__(
        self, stored_pairs: Mapping[str, set[tuple[str, str]]] | None = None
    ) -> None:
        super().__init__(async_sessionmaker())
        self.stored_pairs: dict[str, set[tuple[str, str]]] = dict(stored_pairs or {})
        self.calls: list[tuple[list[str], list[FactRow], Tx | None]] = []
        self.hypernodes: list[HypernodeView] = []
        self.lexical_hits: list[tuple[HypernodeView, float]] = []
        self.lexical_search_calls: list[tuple[str, float, int]] = []
        self.facts_by_node: dict[UUID, list[int]] = {}
        self.facts: dict[int, FactView] = {}
        self.fact_id_calls: list[list[UUID]] = []
        self.fact_calls: list[list[int]] = []

    @override
    async def replace_facts(
        self, record_ids: Sequence[str], facts: Sequence[FactRow], tx: Tx | None = None
    ) -> None:
        self.calls.append((list(record_ids), list(facts), tx))

    @override
    async def get_record_pairs(
        self, record_ids: Sequence[str], tx: Tx | None = None
    ) -> dict[str, set[tuple[str, str]]]:
        return {
            record_id: self.stored_pairs[record_id]
            for record_id in record_ids
            if record_id in self.stored_pairs
        }

    @override
    async def get_hypernodes_by_vectors(
        self, value_ids: Sequence[UUID]
    ) -> list[HypernodeView]:
        return [node for node in self.hypernodes if node.value_vid in value_ids]

    @override
    async def search_lexical_hypernodes(
        self, query: str, min_similarity: float, limit: int
    ) -> list[tuple[HypernodeView, float]]:
        self.lexical_search_calls.append((query, min_similarity, limit))
        return [hit for hit in self.lexical_hits if hit[1] >= min_similarity][:limit]

    @override
    async def get_fact_ids(self, hypernode_ids: Sequence[UUID]) -> list[int]:
        self.fact_id_calls.append(list(hypernode_ids))
        return list(
            dict.fromkeys(
                fact_id
                for node_id in hypernode_ids
                for fact_id in self.facts_by_node.get(node_id, [])
            )
        )

    @override
    async def get_facts(self, fact_ids: Sequence[int]) -> list[FactView]:
        self.fact_calls.append(list(fact_ids))
        return [self.facts[fact_id] for fact_id in fact_ids if fact_id in self.facts]


class IndexQueueSpy(PgIndexQueue):
    def __init__(self) -> None:
        super().__init__(async_sessionmaker())
        self.calls: list[tuple[list[str], Tx]] = []

    @override
    async def ensure_queued(self, record_ids: Sequence[str], tx: Tx) -> None:
        self.calls.append((list(record_ids), tx))


class VectorStoreSpy(PgVectorStore):
    def __init__(self) -> None:
        super().__init__(async_sessionmaker())
        self.calls: list[tuple[VectorKind, str, list[UUID], np.ndarray, Tx | None]] = []
        self.search_hits: dict[VectorKind, list[tuple[UUID, float]]] = {}
        self.search_calls: list[tuple[VectorKind, np.ndarray, int]] = []

    @override
    async def upsert_vectors(
        self,
        kind: VectorKind,
        model: str,
        ids: list[UUID],
        vectors: np.ndarray,
        tx: Tx | None = None,
    ) -> None:
        self.calls.append((kind, model, ids, vectors.copy(), tx))

    @override
    async def get_stored_vector_ids(
        self, kind: VectorKind, ids: Collection[UUID], tx: Tx | None = None
    ) -> set[UUID]:
        return set()

    @override
    async def search_vectors(
        self, kind: VectorKind, vector: np.ndarray, k: int
    ) -> list[tuple[UUID, float]]:
        self.search_calls.append((kind, vector.copy(), k))
        return self.search_hits.get(kind, [])[:k]


class FixedEmbeddingService:
    name: str = "test:embeddings"

    def __init__(self) -> None:
        self.text_batches: list[list[str]] = []
        self.query_texts: list[str] = []

    async def embed_texts(self, texts: list[str]) -> np.ndarray:
        self.text_batches.append(list(texts))
        return np.full((len(texts), 4), 0.5, dtype=np.float32)

    async def embed_query(self, query_text: str) -> np.ndarray:
        self.query_texts.append(query_text)
        return np.full(4, 0.25, dtype=np.float32)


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
    queue: IndexQueueSpy | None = None,
) -> PgKnowledgeIndex:
    sessions: async_sessionmaker[AsyncSession] = async_sessionmaker()
    return PgKnowledgeIndex(
        sessions,
        ontology,
        records,
        graph,
        vectors,
        embeddings,
        queue or IndexQueueSpy(),
    )


async def test_index_records_indexes_records_with_parent_identity() -> None:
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
            "buckets": ["buildAndService", "costAndTime"],
            "statement": "Chamfer the nest.",
            "editorEmail": "editor@example.com",
            "appliesTo": [GROUP_ID],
        },
        links=(Link("appliesTo", GROUP_ID),),
    )
    records = RecordStoreSpy({GROUP_ID: [item]}, [group, item])
    graph = GraphStoreSpy()
    vectors = VectorStoreSpy()
    embeddings = FixedEmbeddingService()
    index: PgKnowledgeIndex = make_index(ontology, records, graph, vectors, embeddings)

    await index.index_records([GROUP_ID, ITEM_ID, DELETED_ID, DELETED_ID])

    read_tx: Tx | None = records.record_calls[0][1]
    assert records.record_calls == [
        ([GROUP_ID, ITEM_ID, DELETED_ID], read_tx),
        ([GROUP_ID], read_tx),
    ]
    assert len(graph.calls) == 1
    replaced_ids: list[str]
    facts: list[FactRow]
    write_tx: Tx | None
    replaced_ids, facts, write_tx = graph.calls[0]
    assert replaced_ids == [GROUP_ID, ITEM_ID, DELETED_ID]
    assert write_tx is not None and write_tx is not read_tx
    assert [fact.record_id for fact in facts] == [GROUP_ID, ITEM_ID]

    group_fact, item_fact = facts
    assert any(
        node.key == "AssemblyProperties sizeX"
        and node.value == "1.25"
        and node.value_vid is None
        for node in group_fact.nodes
    )
    item_pairs: set[tuple[str, str]] = {
        (node.key, node.value) for node in item_fact.nodes
    }
    assert ("AssemblyGroup identifier", GROUP_ID) in item_pairs
    assert ("AssemblyGroup name", "Input tray") in item_pairs
    assert ("KnowledgeItem statement", "Chamfer the nest.") in item_pairs
    buckets: list[HypernodeSpec] = [
        node for node in item_fact.nodes if node.key == "KnowledgeItem buckets"
    ]
    assert [node.value for node in buckets] == ["Build and service", "Cost and time"]
    assert all(node.lexical and node.value_vid is not None for node in buckets)
    assert "editor@example.com" not in item_fact.text

    assert {call[0] for call in vectors.calls} == {VectorKind.KEY, VectorKind.VALUE}
    assert all(
        call[1] == embeddings.name and call[4] is write_tx for call in vectors.calls
    )
    value_texts: list[str] = embeddings.text_batches[1]
    assert "Chamfer the nest." in value_texts
    assert "1.25" not in value_texts


def make_instance_tree() -> tuple[Record, Record, Record, Record]:
    """A machine, a group defined in it, an instance of the group and an item on the instance."""
    machine: Record = make_record(
        MACHINE_ID, "Machine", {"identifier": MACHINE_ID, "name": "Press"}
    )
    group: Record = make_record(
        GROUP_ID,
        "AssemblyGroup",
        {"identifier": GROUP_ID, "name": "Input tray", "definedIn": MACHINE_ID},
        links=(Link("definedIn", MACHINE_ID),),
    )
    instance: Record = make_record(
        INSTANCE_ID,
        "AssemblyInstance",
        {"name": "Tray left", "instanceOf": GROUP_ID, "rootOf": MACHINE_ID},
        links=(Link("instanceOf", GROUP_ID), Link("rootOf", MACHINE_ID)),
    )
    item: Record = make_record(
        ITEM_ID,
        "KnowledgeItem",
        {
            "itemType": "lesson learned",
            "properties": {"name": "Chamfer", "statement": "Chamfer the nest."},
            "appliesToInstance": [INSTANCE_ID],
        },
        links=(Link("appliesToInstance", INSTANCE_ID),),
    )
    return machine, group, instance, item


def get_pairs(fact: FactRow) -> list[tuple[str, str]]:
    return [(node.key, node.value) for node in fact.nodes]


async def test_index_records_copies_identity_of_parents_and_their_parents() -> None:
    machine, group, instance, item = make_instance_tree()
    records = RecordStoreSpy(records=[machine, group, instance, item])
    graph = GraphStoreSpy()
    index: PgKnowledgeIndex = make_index(
        load_ontology(),
        records,
        graph,
        VectorStoreSpy(),
        FixedEmbeddingService(),
    )

    await index.index_records([ITEM_ID])

    pairs: list[tuple[str, str]] = get_pairs(graph.calls[0][1][0])
    assert ("AssemblyInstance name", "Tray left") in pairs
    assert ("AssemblyGroup identifier", GROUP_ID) in pairs
    assert ("AssemblyGroup name", "Input tray") in pairs
    assert ("Machine identifier", MACHINE_ID) in pairs
    assert ("Machine name", "Press") in pairs
    assert len(pairs) == len(set(pairs))


async def index_with_stored_facts(
    record_id: str, records: RecordStoreSpy, stored: Sequence[Record]
) -> tuple[GraphStoreSpy, IndexQueueSpy]:
    """Indexes ``stored`` as stored before, then ``record_id`` from ``records``."""
    ontology: Ontology = load_ontology()
    before = GraphStoreSpy()
    await make_index(
        ontology,
        RecordStoreSpy(records=stored),
        before,
        VectorStoreSpy(),
        FixedEmbeddingService(),
    ).index_records([record_id])
    graph = GraphStoreSpy(
        {fact.record_id: set(get_pairs(fact)) for fact in before.calls[0][1]}
    )
    queue = IndexQueueSpy()
    await make_index(
        ontology, records, graph, VectorStoreSpy(), FixedEmbeddingService(), queue
    ).index_records([record_id])
    return graph, queue


async def test_index_records_queues_children_and_grandchildren_of_a_renamed_record() -> (
    None
):
    machine, group, instance, item = make_instance_tree()
    renamed: Record = replace(group, graph={**group.graph, "name": "Output tray"})
    records = RecordStoreSpy(
        {GROUP_ID: [instance], INSTANCE_ID: [item]},
        [machine, renamed, instance, item],
    )

    graph, queue = await index_with_stored_facts(
        GROUP_ID, records, [machine, group, instance, item]
    )

    replaced_ids, _, write_tx = graph.calls[0]
    assert replaced_ids == [GROUP_ID]
    assert queue.calls == [([INSTANCE_ID, ITEM_ID], write_tx)]


async def test_index_records_queues_only_children_on_a_parent_change() -> None:
    machine, group, instance, item = make_instance_tree()
    renamed: Record = replace(machine, graph={**machine.graph, "name": "Lathe"})
    records = RecordStoreSpy(
        {GROUP_ID: [instance], INSTANCE_ID: [item]},
        [renamed, group, instance, item],
    )

    _, queue = await index_with_stored_facts(
        GROUP_ID, records, [machine, group, instance, item]
    )

    assert [call[0] for call in queue.calls] == [[INSTANCE_ID]]


async def test_retrieve_facts_includes_facts_sharing_identity_matches() -> None:
    ontology: Ontology = load_ontology()
    records = RecordStoreSpy()
    graph = GraphStoreSpy()
    vectors = VectorStoreSpy()
    embeddings = FixedEmbeddingService()
    index: PgKnowledgeIndex = make_index(ontology, records, graph, vectors, embeddings)

    key_one: UUID = UUID("00000000-0000-0000-0000-000000000001")
    key_two: UUID = UUID("00000000-0000-0000-0000-000000000002")
    value_one: UUID = UUID("00000000-0000-0000-0000-000000000003")
    value_two: UUID = UUID("00000000-0000-0000-0000-000000000004")
    node_one = HypernodeView(
        UUID("10000000-0000-0000-0000-000000000001"),
        "AssemblyGroup name",
        "Input tray",
        key_one,
        value_one,
    )
    node_two = HypernodeView(
        UUID("10000000-0000-0000-0000-000000000002"),
        "KnowledgeItem itemType",
        "lesson learned",
        key_two,
        value_two,
    )
    graph.hypernodes = [node_one, node_two]
    vectors.search_hits = {
        VectorKind.VALUE: [(value_one, 0.94), (value_two, 0.91)],
    }
    first_fact = FactView(
        1,
        "AG-1",
        ((node_one.key, node_one.value), (node_two.key, node_two.value)),
        "two semantic matches",
    )
    related_fact = FactView(
        2,
        "KI-1",
        (
            (node_one.key, node_one.value),
            ("KnowledgeProperties statement", "Chamfer the nest."),
        ),
        "related knowledge item",
    )
    graph.facts = {1: first_fact, 2: related_fact}
    graph.facts_by_node = {node_one.id: [1, 2], node_two.id: [1]}

    result = await index.retrieve_facts(
        "input tray code", SearchSettings(top_k=2, candidate_pool=3, max_edges=2)
    )

    assert embeddings.query_texts == ["input tray code"]
    assert [call[0] for call in vectors.search_calls] == [VectorKind.VALUE]
    assert [call[2] for call in vectors.search_calls] == [3]
    assert result.best_similarity == 0.94
    assert result.facts == [first_fact, related_fact]
    assert graph.fact_id_calls == [[node_one.id, node_two.id]]


async def test_retrieve_facts_rejects_below_threshold_matches() -> None:
    ontology: Ontology = load_ontology()
    records = RecordStoreSpy()
    graph = GraphStoreSpy()
    vectors = VectorStoreSpy()
    embeddings = FixedEmbeddingService()
    index: PgKnowledgeIndex = make_index(ontology, records, graph, vectors, embeddings)
    vectors.search_hits = {
        VectorKind.VALUE: [(UUID("00000000-0000-0000-0000-000000000001"), 0.69)],
        VectorKind.KEY: [(UUID("00000000-0000-0000-0000-000000000002"), 0.65)],
    }
    result = await index.retrieve_facts(
        "unrelated", SearchSettings(top_k=1, candidate_pool=1, min_similarity=0.7)
    )

    assert result.facts == []
    assert result.best_similarity == 0.69
    assert graph.fact_id_calls == []
    assert graph.fact_calls == []


async def test_retrieve_facts_uses_qualified_lexical_matches() -> None:
    ontology: Ontology = load_ontology()
    records = RecordStoreSpy()
    graph = GraphStoreSpy()
    vectors = VectorStoreSpy()
    embeddings = FixedEmbeddingService()
    index: PgKnowledgeIndex = make_index(ontology, records, graph, vectors, embeddings)
    node = HypernodeView(
        UUID("10000000-0000-0000-0000-000000000003"),
        "AssemblyGroup identifier",
        "AG-1",
        UUID("20000000-0000-0000-0000-000000000003"),
        UUID("00000000-0000-0000-0000-000000000005"),
    )
    graph.hypernodes = [node]
    graph.lexical_hits = [(node, 0.95)]
    graph.facts_by_node = {node.id: [1]}
    graph.facts[1] = FactView(1, "AG-1", ((node.key, node.value),), "AG-1")
    vectors.search_hits = {
        VectorKind.VALUE: [(UUID("00000000-0000-0000-0000-000000000001"), 0.4)],
        VectorKind.KEY: [(UUID("00000000-0000-0000-0000-000000000002"), 0.3)],
    }

    result = await index.retrieve_facts(
        "AG-1",
        SearchSettings(
            top_k=1,
            candidate_pool=1,
            min_similarity=0.7,
        ),
    )

    assert result.best_similarity == 0.4
    assert result.best_lexical == 0.95
    assert result.facts == [graph.facts[1]]
    assert graph.lexical_search_calls == [("AG-1", 0.6, 1)]
    assert graph.fact_id_calls == [[node.id]]
    assert graph.fact_calls == [[1]]


async def test_retrieve_facts_keeps_value_matches_within_margin_of_the_best() -> None:
    records = RecordStoreSpy()
    graph = GraphStoreSpy()
    vectors = VectorStoreSpy()
    index: PgKnowledgeIndex = make_index(
        load_ontology(), records, graph, vectors, FixedEmbeddingService()
    )
    best_value: UUID = UUID("00000000-0000-0000-0000-000000000001")
    far_value: UUID = UUID("00000000-0000-0000-0000-000000000002")
    best = HypernodeView(
        UUID("10000000-0000-0000-0000-000000000001"),
        "AssemblyGroup name",
        "Input tray",
        UUID("20000000-0000-0000-0000-000000000001"),
        best_value,
    )
    far = HypernodeView(
        UUID("10000000-0000-0000-0000-000000000002"),
        "KnowledgeItem itemType",
        "lesson learned",
        UUID("20000000-0000-0000-0000-000000000002"),
        far_value,
    )
    spelled = HypernodeView(
        UUID("10000000-0000-0000-0000-000000000003"),
        "AssemblyGroup identifier",
        "AG-1",
        UUID("20000000-0000-0000-0000-000000000003"),
        None,
    )
    graph.hypernodes = [best, far, spelled]
    graph.lexical_hits = [(spelled, 0.65)]
    vectors.search_hits = {VectorKind.VALUE: [(best_value, 0.95), (far_value, 0.85)]}

    await index.retrieve_facts(
        "input tray AG-1",
        SearchSettings(min_similarity=0.72, relative_margin=0.05),
    )

    assert graph.fact_id_calls == [[best.id, spelled.id]]


async def test_retrieve_facts_drops_similar_spellings_of_a_fully_matched_key() -> None:
    graph = GraphStoreSpy()
    index: PgKnowledgeIndex = make_index(
        load_ontology(),
        RecordStoreSpy(),
        graph,
        VectorStoreSpy(),
        FixedEmbeddingService(),
    )
    named, similar, other_key = (
        HypernodeView(UUID(int=number), key, value, UUID(int=number + 10), None)
        for number, (key, value) in enumerate(
            [
                ("AssemblyGroup identifier", "G02_007"),
                ("AssemblyGroup identifier", "G02_002"),
                ("KnowledgeItem reference", "DIN EN ISO 13849"),
            ]
        )
    )
    graph.lexical_hits = [(named, 1.0), (similar, 0.86), (other_key, 0.65)]

    await index.retrieve_facts("G02_007 and ISO 13849", SearchSettings())

    assert graph.fact_id_calls == [[named.id, other_key.id]]


async def test_retrieve_facts_drops_meaning_matches_of_a_fully_matched_key() -> None:
    graph = GraphStoreSpy()
    vectors = VectorStoreSpy()
    index: PgKnowledgeIndex = make_index(
        load_ontology(), RecordStoreSpy(), graph, vectors, FixedEmbeddingService()
    )
    named, sibling, statement = (
        HypernodeView(UUID(int=number), key, value, UUID(int=number + 10), vector_id)
        for number, (key, value, vector_id) in enumerate(
            [
                ("AssemblyGroup identifier", "G02_007", None),
                ("AssemblyGroup identifier", "G02_003", UUID(int=21)),
                ("KnowledgeItem statement", "Chamfer the edges", UUID(int=22)),
            ]
        )
    )
    graph.hypernodes = [named, sibling, statement]
    graph.lexical_hits = [(named, 1.0)]
    vectors.search_hits = {
        VectorKind.VALUE: [(UUID(int=21), 0.9), (UUID(int=22), 0.88)]
    }

    await index.retrieve_facts("What do we know about G02_007?", SearchSettings())

    assert graph.fact_id_calls == [[statement.id, named.id]]


async def test_retrieve_facts_breaks_equal_set_cover_ties_by_sort_key() -> None:
    ontology: Ontology = load_ontology()
    records = RecordStoreSpy()
    graph = GraphStoreSpy()
    vectors = VectorStoreSpy()
    embeddings = FixedEmbeddingService()
    index: PgKnowledgeIndex = make_index(ontology, records, graph, vectors, embeddings)
    value_id: UUID = UUID("00000000-0000-0000-0000-000000000001")
    node = HypernodeView(
        UUID("10000000-0000-0000-0000-000000000001"),
        "AssemblyGroup name",
        "Input tray",
        UUID("20000000-0000-0000-0000-000000000001"),
        value_id,
    )
    graph.hypernodes = [node]
    graph.facts_by_node = {node.id: [1, 2]}
    graph.facts = {
        1: FactView(1, "AG-1", ((node.key, node.value),), "later", "z-key"),
        2: FactView(2, "KI-1", ((node.key, node.value),), "earlier", "a-key"),
    }
    vectors.search_hits = {VectorKind.VALUE: [(value_id, 0.9)]}

    result = await index.retrieve_facts(
        "input tray", SearchSettings(top_k=1, candidate_pool=1, max_edges=1)
    )

    assert result.facts == [graph.facts[2]]


async def test_retrieve_facts_marks_facts_with_a_close_match_confident() -> None:
    graph = GraphStoreSpy()
    vectors = VectorStoreSpy()
    index: PgKnowledgeIndex = make_index(
        load_ontology(), RecordStoreSpy(), graph, vectors, FixedEmbeddingService()
    )
    close, loose, named, similar = (
        HypernodeView(UUID(int=number), key, value, UUID(int=number + 10), vector_id)
        for number, (key, value, vector_id) in enumerate(
            [
                ("KnowledgeItem statement", "Use a soft gripper", UUID(int=20)),
                ("KnowledgeItem statement", "Grip parts gently", UUID(int=21)),
                ("AssemblyGroup name", "Gripper", None),
                ("AssemblyGroup identifier", "G02_002", None),
            ]
        )
    )
    graph.hypernodes = [close, loose, named, similar]
    graph.lexical_hits = [(named, 1.0), (similar, 0.7)]
    vectors.search_hits = {VectorKind.VALUE: [(UUID(int=20), 0.9), (UUID(int=21), 0.8)]}
    graph.facts_by_node = {
        node.id: [number] for number, node in enumerate([close, loose, named, similar])
    }
    graph.facts = {
        number: FactView(
            number, f"R-{number}", ((node.key, node.value),), node.value, ""
        )
        for number, node in enumerate([close, loose, named, similar])
    }

    result = await index.retrieve_facts(
        "Gripper G02_007", SearchSettings(relative_margin=0.2)
    )

    assert result.confidence == {
        0: Confidence.CONFIDENT,
        1: Confidence.PARTIAL,
        2: Confidence.CONFIDENT,
        3: Confidence.PARTIAL,
    }
