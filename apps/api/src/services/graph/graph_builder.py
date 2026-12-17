from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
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
from services.ograg.ontology.property import EnumEntry

VECTOR_SEPARATOR: str = "\x00"
PROPERTY_KEY_PATTERN: str = "{cls} {name}"

type VectorBatch = tuple[list[UUID], np.ndarray]
type VectorTextsDict = dict[tuple[VectorKind, UUID], str]


@dataclass(frozen=True)
class PropertyPair:
    key: str
    value: str
    semantic: bool
    lexical: bool


class GraphBuilder:
    """Turns validated records into deterministic facts and their embeddings."""

    def __init__(self, ontology: Ontology, embedding_service: EmbeddingService) -> None:
        self.ontology = ontology
        self.embedding_service = embedding_service
        self._enum_labels: dict[tuple[str, str, str], str] = {
            (prop.domain, prop.name, entry.id): entry.display_name
            for prop in ontology.properties.values()
            for entry in prop.allowed
            if isinstance(entry, EnumEntry)
        }

    async def build(
        self,
        records: Sequence[Record],
        identities: Mapping[str, Sequence[PropertyPair]],
    ) -> tuple[list[FactRow], dict[VectorKind, VectorBatch]]:
        facts: list[FactRow] = []
        vector_texts: VectorTextsDict = {}
        for record in records:
            fact: FactRow | None
            fact_vectors: VectorTextsDict
            fact, fact_vectors = self._build_fact(record, identities.get(record.id, ()))
            if fact is not None:
                facts.append(fact)
            vector_texts.update(fact_vectors)
        return facts, await self._embed_vectors(vector_texts)

    def _build_fact(
        self, record: Record, identity_pairs: Sequence[PropertyPair]
    ) -> tuple[FactRow | None, VectorTextsDict]:
        pairs: list[PropertyPair] = self.collect_property_pairs(
            record.cls, record.graph
        )
        pairs.extend(identity_pairs)
        pairs = self._deduplicate_pairs(pairs)

        specs: list[HypernodeSpec] = []
        rendered: list[str] = []
        vector_texts_dict: VectorTextsDict = {}
        for pair in pairs:
            key_vid: UUID = self._vector_id(pair.key)
            value_vid: UUID | None = (
                self._vector_id(pair.value) if pair.semantic else None
            )
            vector_texts_dict[(VectorKind.KEY, key_vid)] = pair.key
            if value_vid is not None:
                vector_texts_dict[(VectorKind.VALUE, value_vid)] = pair.value
            specs.append(
                HypernodeSpec(
                    key=pair.key,
                    value=pair.value,
                    key_vid=key_vid,
                    value_vid=value_vid,
                    lexical=pair.lexical,
                )
            )
            rendered.append(f"{pair.key}: {pair.value}")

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

    @staticmethod
    def _deduplicate_pairs(pairs: Sequence[PropertyPair]) -> list[PropertyPair]:
        unique: dict[tuple[str, str], PropertyPair] = {}
        for pair in pairs:
            pair_key: tuple[str, str] = (pair.key, pair.value)
            unique.setdefault(pair_key, pair)
        return list(unique.values())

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

    def collect_property_pairs(
        self,
        cls: str,
        json_node: JsonObject,
        *,
        identity_only: bool = False,
    ) -> list[PropertyPair]:
        property_pairs: list[PropertyPair] = []
        for prop in self.ontology.get_properties_of(cls):
            if identity_only and not prop.identity:
                continue
            value: JsonValue = json_node.get(prop.name)
            if self.ontology.is_link(prop) or value is None:
                continue
            values: Sequence[JsonValue] = value if isinstance(value, list) else [value]
            if self.ontology.is_nested(prop):
                for nested in values:
                    if isinstance(nested, dict):
                        property_pairs.extend(
                            self.collect_property_pairs(
                                prop.range, nested, identity_only=identity_only
                            )
                        )
                continue
            if not prop.search:
                continue
            for pair_value in values:
                if isinstance(pair_value, (str, int, float, bool)):
                    key: str = PROPERTY_KEY_PATTERN.format(cls=cls, name=prop.name)
                    text: str = str(pair_value)
                    property_pairs.append(
                        PropertyPair(
                            key=key,
                            value=self._enum_labels.get((cls, prop.name, text), text),
                            semantic=SearchMode.SEMANTIC in prop.search,
                            lexical=SearchMode.LEXICAL in prop.search,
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
