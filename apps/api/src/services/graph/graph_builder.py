from __future__ import annotations

from collections.abc import Mapping, Sequence
from uuid import NAMESPACE_URL, UUID, uuid5

import numpy as np

from services import (
    EmbeddingService,
    FactRow,
    HypernodeSpec,
    JsonObject,
    JsonValue,
    Record,
    SearchMode,
    VectorKind,
)
from services.ograg.ontology import Ontology, Property

VECTOR_SEPARATOR: str = "\x00"
IDENTITY_PROPERTY_PREFIX: str = "@"
PROPERTY_KEY_PATTERN: str = "{cls} {name}"

type PropertyPair = tuple[str, str, bool, bool]
type VectorBatch = tuple[list[UUID], np.ndarray]
type VectorTextsDict = dict[tuple[VectorKind, UUID], str]


class GraphBuilder:
    """Turns validated records into deterministic facts and their embeddings."""

    def __init__(self, ontology: Ontology, embedding_service: EmbeddingService) -> None:
        self.ontology = ontology
        self.embedding_service = embedding_service

    async def build(
        self,
        records: Sequence[Record],
        identities: Mapping[str, Sequence[PropertyPair]] | None = None,
    ) -> tuple[list[FactRow], dict[VectorKind, VectorBatch]]:
        facts: list[FactRow] = []
        vector_texts: VectorTextsDict = {}
        identity_map: Mapping[str, Sequence[PropertyPair]] = identities or {}
        for record in records:
            fact: FactRow | None
            fact_vectors: VectorTextsDict
            fact, fact_vectors = self._build_fact(
                record, identity_map.get(record.id, ())
            )
            if fact is not None:
                facts.append(fact)
            vector_texts.update(fact_vectors)
        return facts, await self._embed_vectors(vector_texts)

    def _build_fact(
        self, record: Record, identity_pairs: Sequence[PropertyPair]
    ) -> tuple[FactRow | None, VectorTextsDict]:
        pairs: list[PropertyPair] = self._collect_property_pairs(
            record.cls, record.graph
        )
        pairs.extend(identity_pairs)

        specs: list[HypernodeSpec] = []
        rendered: list[str] = []
        vector_texts_dict: VectorTextsDict = {}
        for key, value, semantic, lexical in pairs:
            key_vid: UUID = self._vector_id(key)
            value_vid: UUID | None = self._vector_id(value) if semantic else None
            vector_texts_dict[(VectorKind.KEY, key_vid)] = key
            if value_vid is not None:
                vector_texts_dict[(VectorKind.VALUE, value_vid)] = value
            specs.append(
                HypernodeSpec(
                    key=key,
                    value=value,
                    key_vid=key_vid,
                    value_vid=value_vid,
                    lexical=lexical,
                )
            )
            rendered.append(f"{key}: {value}")

        if not specs:
            return None, vector_texts_dict
        text = "\n".join(rendered)
        return (
            FactRow(
                record_id=record.id,
                anchor_id=self._get_anchor_id(record),
                lane=self.ontology.get_lane(record.graph),
                text=text,
                sort_key=uuid5(NAMESPACE_URL, text).hex,
                nodes=tuple(specs),
            ),
            vector_texts_dict,
        )

    async def _embed_vectors(
        self, vector_texts: VectorTextsDict
    ) -> dict[VectorKind, VectorBatch]:
        unique: list[tuple[tuple[VectorKind, UUID], str]] = list(
            dict.fromkeys(vector_texts.items())
        )
        by_kind: dict[VectorKind, list[tuple[UUID, str]]] = {
            kind: [] for kind in VectorKind
        }
        for (kind, vector_id), text in unique:
            by_kind[kind].append((vector_id, text))
        embedded: dict[VectorKind, VectorBatch] = {}
        for kind, entries in by_kind.items():
            if entries:
                embedded[kind] = (
                    [entry[0] for entry in entries],
                    await self.embedding_service.embed_texts(
                        [entry[1] for entry in entries]
                    ),
                )
        return embedded

    def _collect_property_pairs(
        self,
        cls: str,
        json_node: JsonObject,
    ) -> list[PropertyPair]:
        property_pairs: list[PropertyPair] = []
        for name, value in json_node.items():
            if name.startswith(IDENTITY_PROPERTY_PREFIX):
                continue
            prop: Property | None = self.ontology.properties.get((cls, name))
            if prop is None or self.ontology.is_link(prop) or value is None:
                continue
            values: Sequence[JsonValue] = value if isinstance(value, list) else [value]
            if self.ontology.is_nested(prop):
                for nested in values:
                    if isinstance(nested, dict):
                        property_pairs.extend(
                            self._collect_property_pairs(prop.range, nested)
                        )
                continue
            for pair_value in values:
                if isinstance(pair_value, (str, int, float, bool)):
                    key: str = PROPERTY_KEY_PATTERN.format(cls=cls, name=name)
                    modes: Sequence[SearchMode] = prop.search or ()
                    property_pairs.append(
                        (
                            key,
                            str(pair_value),
                            SearchMode.SEMANTIC in modes,
                            SearchMode.LEXICAL in modes,
                        )
                    )
        return property_pairs

    def _get_anchor_id(self, record: Record) -> str | None:
        if record.cls == self.ontology.anchor_class:
            return record.id
        for link in record.links:
            prop: Property | None = self.ontology.properties.get(
                (record.cls, link.property_name)
            )
            if (
                prop
                and prop.is_parent_link
                and prop.range == self.ontology.anchor_class
            ):
                return link.target_id
        return None

    def _vector_id(self, text: str) -> UUID:
        return uuid5(
            NAMESPACE_URL,
            f"{self.embedding_service.name}{VECTOR_SEPARATOR}{text}",
        )
