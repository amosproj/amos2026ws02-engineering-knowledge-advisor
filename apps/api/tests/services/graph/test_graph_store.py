from uuid import UUID, uuid4

import pytest

from db.names import CommonColumn, FactNodeColumn
from services import FactRow, HypernodeSpec, Lane
from services.graph.graph_store import PgGraphStore


def make_spec(key: str, value: str) -> HypernodeSpec:
    return HypernodeSpec(key, value, uuid4(), None)


def make_fact(record_id: str, *nodes: HypernodeSpec) -> FactRow:
    return FactRow(
        record_id=record_id,
        anchor_id=None,
        lane=Lane.FACT,
        text="test fact",
        sort_key="test-sort-key",
        nodes=tuple(nodes),
    )


def test_collect_specs_deduplicates_shared_nodes_between_facts() -> None:
    shared: HypernodeSpec = make_spec("AssemblyGroup name", "Input tray")
    facts: list[FactRow] = [make_fact("AG-1", shared), make_fact("KI-1", shared)]

    specs: dict[UUID, HypernodeSpec] = PgGraphStore._collect_specs(
        ["AG-1", "KI-1"], facts
    )

    assert specs == {PgGraphStore._node_id(shared): shared}


def test_collect_specs_rejects_facts_outside_the_replacement_set() -> None:
    with pytest.raises(ValueError, match="record_id must be in record_ids"):
        PgGraphStore._collect_specs(["AG-1"], [make_fact("KI-1")])


def test_membership_rows_keep_node_order_and_positions() -> None:
    first: HypernodeSpec = make_spec("KnowledgeItem itemType", "lesson learned")
    second: HypernodeSpec = make_spec("KnowledgeProperties statement", "Chamfer it")
    fact: FactRow = make_fact("KI-1", first, second)

    rows = PgGraphStore._to_membership_rows([fact], [41])

    assert [row[CommonColumn.POSITION] for row in rows] == [0, 1]
    assert [row[CommonColumn.NODE_ID] for row in rows] == [
        PgGraphStore._node_id(first),
        PgGraphStore._node_id(second),
    ]
    assert all(row[FactNodeColumn.FACT_ID] == 41 for row in rows)
