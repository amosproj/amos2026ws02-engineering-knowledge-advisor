from collections.abc import Sequence
from typing import cast, override
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy import (
    ColumnElement,
    CursorResult,
    Result,
    Row,
    Select,
    delete,
    func,
    or_,
    select,
)
from sqlalchemy.dialects.postgresql import Insert, insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from db.models import FactModel, FactNodeModel, HypernodeModel
from db.names import CommonColumn, FactColumn, FactNodeColumn, HypernodeColumn
from services import (
    FactRow,
    FactView,
    GraphStore,
    HypernodeSpec,
    HypernodeView,
    Lane,
    Tx,
)
from services.postgres.shared import Conditions, Statements
from services.postgres.transaction import BATCH_SIZE, get_batches, get_transaction

HYPERNODE_SEPARATOR: str = "\x00"
FACT_RECORD_ID_MISMATCH_ERROR: str = "each fact record_id must be in record_ids"
DUPLICATE_FACT_NODE_ERROR: str = "a fact cannot contain the same hypernode twice"


class PgGraphStore(GraphStore):
    """Postgres implementation of the hypergraph store."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self.sessions = sessions

    @override
    async def replace_facts(
        self,
        record_ids: Sequence[str],
        facts: Sequence[FactRow],
        tx: Tx | None = None,
    ) -> None:
        specs: dict[UUID, HypernodeSpec] = self._collect_specs(record_ids, facts)

        async with get_transaction(self.sessions, tx) as session:
            for batch in get_batches(record_ids):
                await session.execute(
                    delete(FactModel).where(
                        Conditions.match_any(FactModel.record_id, batch)
                    )
                )

            await self._insert_hypernodes(session, specs)
            fact_ids: list[int] = await self._insert_facts(session, facts)
            membership_rows: list[dict[str, str | UUID | int]] = (
                self._to_membership_rows(facts, fact_ids)
            )
            if membership_rows:
                await session.execute(
                    Statements.build_unnest_insert(
                        FactNodeModel.get_table(), membership_rows
                    )
                )

    @classmethod
    def _collect_specs(
        cls, record_ids: Sequence[str], facts: Sequence[FactRow]
    ) -> dict[UUID, HypernodeSpec]:
        record_id_set: set[str] = set(record_ids)
        if any(fact.record_id not in record_id_set for fact in facts):
            raise ValueError(FACT_RECORD_ID_MISMATCH_ERROR)

        specs: dict[UUID, HypernodeSpec] = {}
        for fact in facts:
            fact_node_ids: set[UUID] = set()
            for spec in fact.nodes:
                node_id: UUID = cls._node_id(spec)
                if node_id in fact_node_ids:
                    raise ValueError(DUPLICATE_FACT_NODE_ERROR)
                fact_node_ids.add(node_id)
                specs[node_id] = spec
        return specs

    @staticmethod
    async def _insert_hypernodes(session: Tx, specs: dict[UUID, HypernodeSpec]) -> None:
        if not specs:
            return
        rows: list[dict[str, object]] = [
            {
                CommonColumn.ID: node_id,
                HypernodeColumn.KEY: spec.key,
                CommonColumn.VALUE: spec.value,
                HypernodeColumn.KEY_VID: spec.key_vid,
                HypernodeColumn.VALUE_VID: spec.value_vid,
                HypernodeColumn.LEXICAL: spec.lexical,
            }
            for node_id, spec in sorted(specs.items())
        ]
        statement: Insert = insert(HypernodeModel)
        # the vector ids change with the embedding model, and the search modes with the ontology
        statement = statement.on_conflict_do_update(
            index_elements=[HypernodeModel.id],
            set_={
                HypernodeColumn.KEY_VID: statement.excluded.key_vid,
                HypernodeColumn.VALUE_VID: statement.excluded.value_vid,
                HypernodeColumn.LEXICAL: statement.excluded.lexical,
            },
            where=or_(
                HypernodeModel.key_vid.is_distinct_from(statement.excluded.key_vid),
                HypernodeModel.value_vid.is_distinct_from(statement.excluded.value_vid),
                HypernodeModel.lexical.is_distinct_from(statement.excluded.lexical),
            ),
        )
        for start in range(0, len(rows), BATCH_SIZE):
            await session.execute(statement, rows[start : start + BATCH_SIZE])

    @staticmethod
    async def _insert_facts(session: Tx, facts: Sequence[FactRow]) -> list[int]:
        fact_ids: list[int] = []
        for fact in facts:
            result: Result[int] = await session.execute(
                insert(FactModel)
                .values(
                    {
                        CommonColumn.RECORD_ID: fact.record_id,
                        CommonColumn.LANE: fact.lane.value,
                        FactColumn.SORT_KEY: fact.sort_key,
                        FactColumn.TEXT: fact.text,
                    }
                )
                .returning(FactModel.id)
            )
            fact_ids.append(result.scalar_one())
        return fact_ids

    @classmethod
    def _to_membership_rows(
        cls, facts: Sequence[FactRow], fact_ids: Sequence[int]
    ) -> list[dict[str, str | UUID | int]]:
        return [
            {
                CommonColumn.LANE: fact.lane.value,
                CommonColumn.NODE_ID: cls._node_id(spec),
                FactNodeColumn.FACT_ID: fact_id,
                CommonColumn.POSITION: position,
            }
            for fact, fact_id in zip(facts, fact_ids, strict=True)
            for position, spec in enumerate(fact.nodes)
        ]

    @override
    async def get_facts(self, fact_ids: Sequence[int]) -> list[FactView]:
        if not fact_ids:
            return []
        async with get_transaction(self.sessions, None) as session:
            stmt: Select[int, str, str, str, str, str] = (
                select(
                    FactModel.id,
                    FactModel.record_id,
                    FactModel.text,
                    FactModel.sort_key,
                    HypernodeModel.key,
                    HypernodeModel.value,
                )
                .outerjoin(FactNodeModel, FactNodeModel.fact_id == FactModel.id)
                .outerjoin(HypernodeModel, HypernodeModel.id == FactNodeModel.node_id)
                .where(Conditions.match_any(FactModel.id, fact_ids))
                .order_by(FactModel.id, FactNodeModel.position)
            )
            rows: Sequence[Row[int, str, str, str, str, str]] = (
                await session.execute(stmt)
            ).all()

        grouped: dict[int, tuple[str, str, str, list[tuple[str, str]]]] = {}
        for row in rows:
            fact_id: int = row.id
            if fact_id not in grouped:
                grouped[fact_id] = (row.record_id, row.text, row.sort_key, [])
            if row.key is not None and row.value is not None:
                grouped[fact_id][3].append((row.key, row.value))
        return [
            FactView(
                id=fact_id,
                record_id=record_id,
                pairs=tuple(pairs),
                text=text,
                sort_key=sort_key,
            )
            for fact_id, (record_id, text, sort_key, pairs) in grouped.items()
        ]

    @override
    async def get_record_pairs(
        self, record_ids: Sequence[str], tx: Tx | None = None
    ) -> dict[str, set[tuple[str, str]]]:
        pairs: dict[str, set[tuple[str, str]]] = {}
        async with get_transaction(self.sessions, tx) as session:
            for batch in get_batches(record_ids):
                rows: Sequence[Row[str, str, str]] = (
                    await session.execute(
                        select(
                            FactModel.record_id,
                            HypernodeModel.key,
                            HypernodeModel.value,
                        )
                        .join(FactNodeModel, FactNodeModel.fact_id == FactModel.id)
                        .join(
                            HypernodeModel, HypernodeModel.id == FactNodeModel.node_id
                        )
                        .where(Conditions.match_any(FactModel.record_id, batch))
                    )
                ).all()
                for record_id, key, value in rows:
                    pairs.setdefault(record_id, set()).add((key, value))
        return pairs

    @override
    async def get_hypernodes_by_vectors(
        self, key_ids: Sequence[UUID], value_ids: Sequence[UUID]
    ) -> list[HypernodeView]:
        if not key_ids and not value_ids:
            return []
        conditions: list[ColumnElement[bool]] = []
        if key_ids:
            conditions.append(Conditions.match_any(HypernodeModel.key_vid, key_ids))
        if value_ids:
            conditions.append(Conditions.match_any(HypernodeModel.value_vid, value_ids))
        stmt: Select[UUID, str, str, UUID, UUID | None] = (
            select(
                HypernodeModel.id,
                HypernodeModel.key,
                HypernodeModel.value,
                HypernodeModel.key_vid,
                HypernodeModel.value_vid,
            )
            .where(or_(*conditions))
            .order_by(HypernodeModel.id)
        )
        async with get_transaction(self.sessions, None) as session:
            rows: Sequence[Row[UUID, str, str, UUID, UUID | None]] = (
                await session.execute(stmt)
            ).all()
        return [self._row_to_hypernode(row) for row in rows]

    @override
    async def search_lexical_hypernodes(
        self, query: str, min_similarity: float, limit: int
    ) -> list[tuple[HypernodeView, float]]:
        if limit <= 0:
            return []

        similarity: ColumnElement[float] = func.similarity(HypernodeModel.value, query)
        lexical_match: ColumnElement[bool] = HypernodeModel.value.bool_op("%")(query)
        stmt: Select[HypernodeModel, float] = (
            select(HypernodeModel, similarity.label("similarity"))
            .where(
                HypernodeModel.lexical.is_(True),
                lexical_match,
                similarity >= min_similarity,
            )
            .order_by(similarity.desc(), HypernodeModel.id)
            .limit(limit)
        )
        async with get_transaction(self.sessions, None) as session:
            await session.execute(
                select(
                    func.set_config(
                        "pg_trgm.similarity_threshold", str(min_similarity), True
                    )
                )
            )
            rows: Sequence[Row[HypernodeModel, float]] = (
                await session.execute(stmt)
            ).all()

        return [
            (
                HypernodeView(
                    id=node.id,
                    key=node.key,
                    value=node.value,
                    key_vid=node.key_vid,
                    value_vid=node.value_vid,
                ),
                float(score),
            )
            for node, score in rows
        ]

    @override
    async def get_fact_ids(self, hypernode_ids: Sequence[UUID]) -> list[int]:
        if not hypernode_ids:
            return []
        stmt: Select[int] = (
            select(FactNodeModel.fact_id)
            .join(FactModel, FactModel.id == FactNodeModel.fact_id)
            .where(
                Conditions.match_any(FactNodeModel.node_id, hypernode_ids),
                FactNodeModel.lane == Lane.FACT.value,
                FactModel.lane == Lane.FACT.value,
            )
            .distinct()
            .order_by(FactNodeModel.fact_id)
        )
        async with get_transaction(self.sessions, None) as session:
            return list((await session.scalars(stmt)).all())

    @override
    async def prune_nodes(self, tx: Tx | None = None) -> int:
        async with get_transaction(self.sessions, tx) as session:
            result: CursorResult = cast(
                CursorResult,
                await session.execute(
                    delete(HypernodeModel).where(
                        ~select(FactNodeModel.node_id)
                        .where(FactNodeModel.node_id == HypernodeModel.id)
                        .exists()
                    )
                ),
            )
            return result.rowcount or 0

    @staticmethod
    def _node_id(spec: HypernodeSpec) -> UUID:
        return uuid5(NAMESPACE_URL, f"{spec.key}{HYPERNODE_SEPARATOR}{spec.value}")

    @staticmethod
    def _row_to_hypernode(
        row: Row[UUID, str, str, UUID, UUID | None],
    ) -> HypernodeView:
        return HypernodeView(
            id=row.id,
            key=row.key,
            value=row.value,
            key_vid=row.key_vid,
            value_vid=row.value_vid,
        )
