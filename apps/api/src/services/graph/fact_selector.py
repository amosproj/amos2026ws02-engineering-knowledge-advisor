from collections.abc import Collection, Sequence

from services import FactView


def select_facts(
    candidates: Sequence[FactView],
    matched_pairs: Collection[tuple[str, str]],
    max_facts: int,
) -> list[FactView]:
    """Greedily select a small, deterministic set of facts covering matched pairs."""
    remaining: set[tuple[str, str]] = set(matched_pairs)
    coverage_by_id: dict[int, set[tuple[str, str]]] = {
        fact.id: set(fact.pairs) & remaining for fact in candidates
    }
    selected: list[FactView] = []

    while remaining and len(selected) < max_facts:
        ranked: list[FactView] = sorted(
            (fact for fact in candidates if coverage_by_id[fact.id] & remaining),
            key=lambda fact: (
                -len(coverage_by_id[fact.id] & remaining),
                len(fact.pairs),
                fact.sort_key,
                fact.record_id,
                fact.id,
            ),
        )
        if not ranked:
            break

        chosen: FactView = ranked[0]
        selected.append(chosen)
        remaining.difference_update(coverage_by_id[chosen.id])

    return selected
