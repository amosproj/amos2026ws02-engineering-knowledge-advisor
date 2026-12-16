from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import override
from uuid import UUID

import numpy as np
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from config.settings import SearchSettings
from services import (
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
    GraphBuilder,
    PropertyPair,
    VectorBatch,
    VectorTextsDict,
)
from services.ograg.ontology import Ontology, Property
from services.postgres.index_queue import PgIndexQueue
from services.postgres.record_store import PgRecordStore
from services.postgres.transaction import get_transaction


@dataclass(frozen=True)
class _HypernodeMatches:
    nodes_by_id: dict[UUID, HypernodeView]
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
            linking: list[Record] = await self.records.get_linking_records(
                requested_ids, read_tx
            )
            records_to_index = list(
                {record.id: record for record in [*found, *linking]}.values()
            )
            identity_pairs: dict[str, list[PropertyPair]] = await self._identity_pairs(
                records_to_index, read_tx
            )
            facts: list[FactRow]
            vector_texts: VectorTextsDict
            facts, vector_texts = self.builder.build(records_to_index, identity_pairs)
            unstored_texts: VectorTextsDict = await self._get_unstored_texts(
                vector_texts, read_tx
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
                [*(record.id for record in records_to_index), *deleted_ids],
                facts,
                write_tx,
            )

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

    async def _identity_pairs(
        self, records: Sequence[Record], tx: Tx | None
    ) -> dict[str, list[PropertyPair]]:
        parent_ids: set[str] = {
            link.target_id
            for record in records
            for link in record.links
            if self._is_parent_link(record, link.property_name)
        }
        parents: dict[str, Record] = {
            record.id: record
            for record in await self.records.get_records(sorted(parent_ids), tx)
        }

        identities: dict[str, list[PropertyPair]] = {}
        for record in records:
            for link in record.links:
                if not self._is_parent_link(record, link.property_name):
                    continue
                parent: Record | None = parents.get(link.target_id)
                if parent is None:
                    continue
                identities.setdefault(record.id, []).extend(
                    self.builder.collect_property_pairs(
                        parent.cls, parent.graph, identity_only=True
                    )
                )
        return identities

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
        return Retrieval(selected, matches.best_similarity, matches.best_lexical)

    async def _find_hypernode_matches(
        self, query: str, settings: SearchSettings
    ) -> _HypernodeMatches:
        """Search both modalities and merge their matching hypernodes."""
        lexical_hits: list[
            tuple[HypernodeView, float]
        ] = await self.graph.search_lexical_hypernodes(
            query, settings.lexical_min_similarity, settings.top_k
        )
        query_embedding: np.ndarray = await self.embeddings.embed_query(query)
        value_hits: list[tuple[UUID, float]] = await self.vectors.search_vectors(
            VectorKind.VALUE, query_embedding, settings.candidate_pool
        )
        key_hits: list[tuple[UUID, float]] = await self.vectors.search_vectors(
            VectorKind.KEY, query_embedding, settings.top_k
        )
        best_similarity: float = max(
            (score for _, score in [*value_hits, *key_hits]), default=0.0
        )
        best_lexical: float = max((score for _, score in lexical_hits), default=0.0)
        if (
            best_similarity < settings.min_similarity
            and best_lexical < settings.lexical_min_similarity
        ):
            return _HypernodeMatches({}, best_similarity, best_lexical)

        value_vector_ids: list[UUID] = self._qualified_vector_ids(
            value_hits, settings.min_similarity, settings.top_k
        )
        key_vector_ids: list[UUID] = self._qualified_vector_ids(
            key_hits, settings.min_similarity, settings.top_k
        )
        hypernodes: list[HypernodeView] = await self.graph.get_hypernodes_by_vectors(
            key_vector_ids, value_vector_ids
        )
        node_by_id: dict[UUID, HypernodeView] = {}
        value_vector_id_set: set[UUID] = set(value_vector_ids)
        key_vector_id_set: set[UUID] = set(key_vector_ids)
        for node in hypernodes:
            if node.key_vid in key_vector_id_set or (
                node.value_vid is not None and node.value_vid in value_vector_id_set
            ):
                node_by_id[node.id] = node

        for node, _ in lexical_hits:
            node_by_id[node.id] = node

        return _HypernodeMatches(node_by_id, best_similarity, best_lexical)

    async def _select_context(
        self, matches: _HypernodeMatches, settings: SearchSettings
    ) -> list[FactView]:
        """Select facts covering matched pairs and include related candidates."""
        matched_nodes: list[HypernodeView] = list(matches.nodes_by_id.values())
        fact_ids: list[int] = await self.graph.get_fact_ids(
            [node.id for node in matched_nodes]
        )
        if not fact_ids:
            return []

        candidates: list[FactView] = await self.graph.get_facts(fact_ids)
        matched_pairs: set[tuple[str, str]] = {
            (node.key, node.value) for node in matched_nodes
        }
        selected: list[FactView] = select_facts(
            candidates, matched_pairs, settings.max_edges
        )
        return add_facts_sharing_matches(
            selected, candidates, matched_pairs, settings.max_edges
        )

    @staticmethod
    def _qualified_vector_ids(
        hits: Sequence[tuple[UUID, float]], threshold: float, limit: int
    ) -> list[UUID]:
        return [
            vector_id
            for vector_id, score in sorted(hits, key=lambda hit: (-hit[1], hit[0]))
            if score >= threshold
        ][:limit]
