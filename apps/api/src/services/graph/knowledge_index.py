from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import override
from uuid import UUID

import numpy as np
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from config.settings import SearchSettings
from services import (
    Confidence,
    EmbeddingService,
    FactRow,
    FactView,
    GraphStore,
    HypernodeView,
    KnowledgeIndex,
    Record,
    Retrieval,
    Tx,
    VectorKind,
    VectorStore,
)
from services.graph.fact_selector import add_facts_sharing_matches, select_facts
from services.graph.graph_builder import (
    PROPERTY_KEY_PATTERN,
    GraphBuilder,
    PropertyPair,
    VectorBatch,
    VectorTextsDict,
)
from services.ograg.ontology import Ontology, Property
from services.postgres.index_queue import PgIndexQueue
from services.postgres.record_store import PgRecordStore
from services.postgres.transaction import get_transaction

FULL_MATCH_SCORE: float = 1.0


@dataclass(frozen=True)
class _HypernodeMatches:
    nodes_by_id: dict[UUID, HypernodeView]
    scores_by_id: dict[UUID, float]
    confident_ids: set[UUID]
    best_similarity: float
    best_lexical: float


class PgKnowledgeIndex(KnowledgeIndex):
    """Builds and stores facts derived from records."""

    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        ontology: Ontology,
        records: PgRecordStore,
        graph: GraphStore,
        vectors: VectorStore,
        embeddings: EmbeddingService,
        queue: PgIndexQueue,
    ) -> None:
        self.sessions = sessions
        self.ontology = ontology
        self.records = records
        self.graph = graph
        self.vectors = vectors
        self.embeddings = embeddings
        self.queue = queue
        self.builder = GraphBuilder(ontology, embeddings)
        self.identity_classes: dict[str, str] = {
            PROPERTY_KEY_PATTERN.format(cls=domain, name=name): domain
            for (domain, name), prop in ontology.properties.items()
            if prop.identity
        }

    @override
    async def index_records(
        self,
        record_ids: Sequence[str],
        check_lead: Callable[[Tx], Awaitable[None]] | None = None,
    ) -> None:
        requested_ids = list(dict.fromkeys(record_ids))
        if not requested_ids:
            return

        async with get_transaction(self.sessions, None) as read_tx:
            found: list[Record] = await self.records.get_records(requested_ids, read_tx)
            identity_pairs: dict[str, list[PropertyPair]] = await self._identity_pairs(
                found, read_tx
            )
            facts: list[FactRow]
            vector_texts: VectorTextsDict
            facts, vector_texts = self.builder.build(found, identity_pairs)
            unstored_texts: VectorTextsDict = await self._get_unstored_texts(
                vector_texts, read_tx
            )
            linked_ids: list[str] = await self._get_linked_ids_to_queue(
                found, facts, read_tx
            )
        found_ids: set[str] = {record.id for record in found}
        deleted_ids: list[str] = [
            record_id for record_id in requested_ids if record_id not in found_ids
        ]

        vector_batches: dict[
            VectorKind, VectorBatch
        ] = await self.builder.embed_vectors(unstored_texts)

        async with get_transaction(self.sessions, None) as write_tx:
            if check_lead is not None:
                await check_lead(write_tx)
            for kind, (ids, matrix) in vector_batches.items():
                await self.vectors.upsert_vectors(
                    kind, self.embeddings.name, ids, matrix, write_tx
                )
            await self.graph.replace_facts(
                [*(record.id for record in found), *deleted_ids], facts, write_tx
            )
            await self.queue.ensure_queued(linked_ids, write_tx)

    @override
    async def is_index_complete(self) -> bool:
        return not await self.queue.has_pending()

    async def _get_unstored_texts(
        self, vector_texts: VectorTextsDict, tx: Tx | None
    ) -> VectorTextsDict:
        stored: set[tuple[VectorKind, UUID]] = set()
        for kind in VectorKind:
            ids: list[UUID] = [
                vector_id for text_kind, vector_id in vector_texts if text_kind is kind
            ]
            stored.update(
                (kind, vector_id)
                for vector_id in await self.vectors.get_stored_vector_ids(kind, ids, tx)
            )
        return {
            vector_key: text
            for vector_key, text in vector_texts.items()
            if vector_key not in stored
        }

    async def _get_linked_ids_to_queue(
        self, records: Sequence[Record], facts: Sequence[FactRow], tx: Tx | None
    ) -> list[str]:
        """The records whose facts copy identity pairs that changed in the facts of ``records``.

        A record of the same class as a parent counts a parent's change as its own, so its grandchildren may be
        queued without need.
        """
        stored: dict[str, set[tuple[str, str]]] = await self.graph.get_record_pairs(
            [record.id for record in records], tx
        )
        built: dict[str, set[tuple[str, str]]] = {
            fact.record_id: {(node.key, node.value) for node in fact.nodes}
            for fact in facts
        }
        own_changed_ids: list[str] = []
        parent_changed_ids: list[str] = []
        for record in records:
            changed_classes: set[str] = {
                self.identity_classes[key]
                for key, _ in stored.get(record.id, set()) ^ built.get(record.id, set())
                if key in self.identity_classes
            }
            if record.cls in changed_classes:
                own_changed_ids.append(record.id)
            elif changed_classes & self._get_parent_classes(record.cls):
                parent_changed_ids.append(record.id)

        children: list[Record] = await self._get_children(own_changed_ids, tx)
        grandchildren: list[Record] = await self._get_children(
            [record.id for record in children], tx
        )
        parent_children: list[Record] = await self._get_children(parent_changed_ids, tx)
        indexed_ids: set[str] = {record.id for record in records}
        return [
            record_id
            for record_id in dict.fromkeys(
                record.id for record in [*children, *parent_children, *grandchildren]
            )
            if record_id not in indexed_ids
        ]

    def _get_parent_classes(self, cls: str) -> set[str]:
        return {
            prop.range
            for prop in self.ontology.get_properties_of(cls)
            if prop.is_parent_link
        }

    async def _get_children(
        self, record_ids: Sequence[str], tx: Tx | None
    ) -> list[Record]:
        """The records whose parent links point to one of ``record_ids``."""
        if not record_ids:
            return []
        targets: set[str] = set(record_ids)
        return [
            record
            for record in await self.records.get_linking_records(record_ids, tx)
            if any(
                link.target_id in targets
                and self._is_parent_link(record, link.property_name)
                for link in record.links
            )
        ]

    async def _identity_pairs(
        self, records: Sequence[Record], tx: Tx | None
    ) -> dict[str, list[PropertyPair]]:
        """The identity pairs of each record's parents and of their parents."""
        parents: dict[str, Record] = await self._get_parents(records, tx)
        grandparents: dict[str, Record] = await self._get_parents(
            list(parents.values()), tx
        )
        identities: dict[str, list[PropertyPair]] = {}
        for record in records:
            for parent in self._find_parents(record, parents):
                pairs: list[PropertyPair] = identities.setdefault(record.id, [])
                pairs.extend(
                    self.builder.collect_property_pairs(
                        parent.cls, parent.graph, identity_only=True
                    )
                )
                for grandparent in self._find_parents(parent, grandparents):
                    pairs.extend(
                        self.builder.collect_property_pairs(
                            grandparent.cls, grandparent.graph, identity_only=True
                        )
                    )
        return identities

    async def _get_parents(
        self, records: Sequence[Record], tx: Tx | None
    ) -> dict[str, Record]:
        parent_ids: set[str] = {
            link.target_id
            for record in records
            for link in record.links
            if self._is_parent_link(record, link.property_name)
        }
        if not parent_ids:
            return {}
        return {
            record.id: record
            for record in await self.records.get_records(sorted(parent_ids), tx)
        }

    def _find_parents(
        self, record: Record, parents: Mapping[str, Record]
    ) -> list[Record]:
        return [
            parents[link.target_id]
            for link in record.links
            if self._is_parent_link(record, link.property_name)
            and link.target_id in parents
        ]

    def _is_parent_link(self, record: Record, property_name: str) -> bool:
        prop: Property | None = self.ontology.properties.get(
            (record.cls, property_name)
        )
        return prop is not None and prop.is_parent_link

    @override
    async def retrieve_facts(self, query: str, settings: SearchSettings) -> Retrieval:
        if not query.strip():
            return Retrieval([], 0.0)

        matches: _HypernodeMatches = await self._find_hypernode_matches(query, settings)
        if not matches.nodes_by_id:
            return Retrieval([], matches.best_similarity, matches.best_lexical)

        selected: list[FactView] = await self._select_context(matches, settings)
        confident_pairs: set[tuple[str, str]] = {
            (matches.nodes_by_id[node_id].key, matches.nodes_by_id[node_id].value)
            for node_id in matches.confident_ids
        }
        return Retrieval(
            selected,
            matches.best_similarity,
            matches.best_lexical,
            {
                fact.id: Confidence.CONFIDENT
                if confident_pairs & set(fact.pairs)
                else Confidence.PARTIAL
                for fact in selected
            },
        )

    async def _find_hypernode_matches(
        self, query: str, settings: SearchSettings
    ) -> _HypernodeMatches:
        """Search both modalities and merge their matching hypernodes."""
        lexical_hits: list[tuple[HypernodeView, float]] = (
            self._drop_hits_below_full_matches(
                await self.graph.search_lexical_hypernodes(
                    query, settings.lexical_min_similarity, settings.top_k
                )
            )
        )
        query_embedding: np.ndarray = await self.embeddings.embed_query(query)
        value_hits: list[tuple[UUID, float]] = await self.vectors.search_vectors(
            VectorKind.VALUE, query_embedding, settings.candidate_pool
        )
        best_similarity: float = max((score for _, score in value_hits), default=0.0)
        best_lexical: float = max((score for _, score in lexical_hits), default=0.0)
        if (
            best_similarity < settings.min_similarity
            and best_lexical < settings.lexical_min_similarity
        ):
            return _HypernodeMatches({}, {}, set(), best_similarity, best_lexical)

        value_floor: float = max(
            settings.min_similarity, best_similarity - settings.relative_margin
        )
        value_vector_ids: list[UUID] = self._qualified_vector_ids(
            value_hits, value_floor, settings.top_k
        )
        hypernodes: list[HypernodeView] = await self.graph.get_hypernodes_by_vectors(
            value_vector_ids
        )
        node_by_id: dict[UUID, HypernodeView] = {}
        node_scores: dict[UUID, float] = {}
        confident_ids: set[UUID] = set()
        value_scores: dict[UUID, float] = dict(value_hits)
        value_vector_id_set: set[UUID] = set(value_vector_ids)
        fully_named_keys: set[str] = {
            node.key for node, score in lexical_hits if score >= FULL_MATCH_SCORE
        }
        for node in hypernodes:
            if node.key in fully_named_keys:
                continue
            if node.value_vid is not None and node.value_vid in value_vector_id_set:
                node_by_id[node.id] = node
                node_scores[node.id] = value_scores[node.value_vid]
                if node_scores[node.id] >= settings.confident_similarity:
                    confident_ids.add(node.id)

        for node, score in lexical_hits:
            node_by_id[node.id] = node
            node_scores[node.id] = max(node_scores.get(node.id, 0.0), score)
            if score >= settings.confident_lexical_similarity:
                confident_ids.add(node.id)

        return _HypernodeMatches(
            node_by_id, node_scores, confident_ids, best_similarity, best_lexical
        )

    async def _select_context(
        self, matches: _HypernodeMatches, settings: SearchSettings
    ) -> list[FactView]:
        """Select facts covering matched pairs and include related candidates."""
        fact_ids: list[int] = await self.graph.get_fact_ids(list(matches.nodes_by_id))
        if not fact_ids:
            return []

        candidates: list[FactView] = await self.graph.get_facts(fact_ids)
        matched_scores: dict[tuple[str, str], float] = {
            (node.key, node.value): matches.scores_by_id[node_id]
            for node_id, node in matches.nodes_by_id.items()
        }
        selected: list[FactView] = select_facts(
            candidates, matched_scores, settings.max_edges
        )
        return add_facts_sharing_matches(
            selected, candidates, matched_scores, settings.max_edges
        )

    @staticmethod
    def _drop_hits_below_full_matches(
        hits: Sequence[tuple[HypernodeView, float]],
    ) -> list[tuple[HypernodeView, float]]:
        """Drops similar values, e.g. ``G02_002``, of a key whose value the query names in full, e.g. ``G02_007``."""
        full_match_keys: set[str] = {
            node.key for node, score in hits if score >= FULL_MATCH_SCORE
        }
        return [
            (node, score)
            for node, score in hits
            if score >= FULL_MATCH_SCORE or node.key not in full_match_keys
        ]

    @staticmethod
    def _qualified_vector_ids(
        hits: Sequence[tuple[UUID, float]], threshold: float, limit: int
    ) -> list[UUID]:
        return [
            vector_id
            for vector_id, score in sorted(hits, key=lambda hit: (-hit[1], hit[0]))
            if score >= threshold
        ][:limit]
