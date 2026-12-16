from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from typing import override

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from config.settings import SearchSettings
from services import (
    EmbeddingService,
    FactRow,
    GraphStore,
    JsonValue,
    KnowledgeIndex,
    Record,
    Retrieval,
    SearchMode,
    Tx,
    VectorKind,
    VectorStore,
)
from services.graph.graph_builder import GraphBuilder, PropertyPair, VectorBatch
from services.ograg.ontology import Ontology, Property
from services.postgres.index_queue import PgIndexQueue
from services.postgres.record_store import PgRecordStore
from services.postgres.transaction import get_transaction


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
        fence: Callable[[Tx], Awaitable[None]] | None = None,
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
        found_ids: set[str] = {record.id for record in found}
        deleted_ids: list[str] = [
            record_id for record_id in requested_ids if record_id not in found_ids
        ]

        facts: list[FactRow]
        vector_batches: dict[VectorKind, VectorBatch]
        facts, vector_batches = await self.builder.build(
            records_to_index, identity_pairs
        )

        async with get_transaction(self.sessions, None) as write_tx:
            if fence is not None:
                await fence(write_tx)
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
                    self._identity_properties(parent)
                )
        return identities

    def _identity_properties(self, record: Record) -> list[PropertyPair]:
        pairs: list[PropertyPair] = []
        for (domain, name), prop in self.ontology.properties.items():
            value: JsonValue = record.graph.get(name)
            if domain != record.cls or not prop.identity or value is None:
                continue
            modes: tuple[SearchMode, ...] = prop.search or ()
            pairs.append(
                PropertyPair(
                    key=f"{record.cls} {name}",
                    value=str(value),
                    semantic=SearchMode.SEMANTIC in modes,
                    lexical=SearchMode.LEXICAL in modes,
                )
            )
        return pairs

    def _is_parent_link(self, record: Record, property_name: str) -> bool:
        prop: Property | None = self.ontology.properties.get(
            (record.cls, property_name)
        )
        return prop is not None and prop.is_parent_link

    @override
    async def retrieve_facts(self, query: str, settings: SearchSettings) -> Retrieval:
        raise NotImplementedError("knowledge graph retrieval is not implemented yet")
