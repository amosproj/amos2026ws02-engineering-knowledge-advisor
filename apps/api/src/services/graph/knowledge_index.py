from __future__ import annotations

from collections.abc import Sequence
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
from services.postgres.record_store import PgRecordStore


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
    ) -> None:
        self.sessions = sessions
        self.ontology = ontology
        self.records = records
        self.graph = graph
        self.vectors = vectors
        self.embeddings = embeddings
        self.builder = GraphBuilder(ontology, embeddings)

    @override
    async def write_records(
        self,
        records: Sequence[Record],
        deleted_ids: Sequence[str],
        tx: Tx | None = None,
    ) -> None:
        replace_ids: list[str] = list(
            dict.fromkeys([*(record.id for record in records), *deleted_ids])
        )
        if not replace_ids:
            return

        async with self.records.open_transaction(tx) as own:
            # locked before they are read, so concurrent writes rewrite a linking record's facts one after the other
            await self.records.lock_linking_records(replace_ids, own)
            records_to_index: list[Record] = await self._records_to_index(
                records, replace_ids, deleted_ids, own
            )
            identity_pairs: dict[str, list[PropertyPair]] = await self._identity_pairs(
                records_to_index, own
            )
            facts: list[FactRow]
            vector_batches: dict[VectorKind, VectorBatch]
            facts, vector_batches = await self.builder.build(
                records_to_index, identity_pairs
            )

            for kind, (ids, matrix) in vector_batches.items():
                await self.vectors.upsert_vectors(
                    kind, self.embeddings.name, ids, matrix, own
                )

            replaced_ids: list[str] = list(
                dict.fromkeys(
                    [*(record.id for record in records_to_index), *deleted_ids]
                )
            )
            await self.graph.replace_facts(replaced_ids, facts, own)

    async def _records_to_index(
        self,
        records: Sequence[Record],
        replace_ids: Sequence[str],
        deleted_ids: Sequence[str],
        tx: Tx | None,
    ) -> list[Record]:
        linking_records: list[Record] = await self.records.get_linking_records(
            replace_ids, tx
        )
        by_id: dict[str, Record] = {
            record.id: record for record in [*records, *linking_records]
        }
        for record_id in deleted_ids:
            by_id.pop(record_id, None)
        return list(by_id.values())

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
