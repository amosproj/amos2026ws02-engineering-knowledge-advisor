import pytest

from services import FactRow, HypernodeSpec, Lane
from services.graph.graph_store import PgGraphStore


def make_fact(record_id: str, *nodes: HypernodeSpec) -> FactRow:
    return FactRow(
        record_id=record_id,
        anchor_id=None,
        lane=Lane.FACT,
        text="test fact",
        sort_key="test-sort-key",
        nodes=tuple(nodes),
    )


def test_collect_specs_rejects_facts_outside_the_replacement_set() -> None:
    with pytest.raises(ValueError, match="record_id must be in record_ids"):
        PgGraphStore._collect_specs(["AG-1"], [make_fact("KI-1")])
