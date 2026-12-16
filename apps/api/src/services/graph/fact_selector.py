from collections.abc import Collection, Mapping, Sequence

from services import FactView


def select_facts(
    candidates: Sequence[FactView],
    matched_scores: Mapping[tuple[str, str], float],
    max_facts: int,
) -> list[FactView]:
    """Greedily select a small, deterministic set of facts covering matched pairs. Each pair counts by its score."""
    remaining: set[tuple[str, str]] = set(matched_scores)
    coverage_by_id: dict[int, set[tuple[str, str]]] = {
        fact.id: set(fact.pairs) & remaining for fact in candidates
    }
    selected: list[FactView] = []

    while remaining and len(selected) < max_facts:
        ranked: list[FactView] = sorted(
            (fact for fact in candidates if coverage_by_id[fact.id] & remaining),
            key=lambda fact: (
                -sum_scores(coverage_by_id[fact.id] & remaining, matched_scores),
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


def add_facts_sharing_matches(
    selected: Sequence[FactView],
    candidates: Sequence[FactView],
    matched_scores: Mapping[tuple[str, str], float],
    max_facts: int,
) -> list[FactView]:
    """Add other candidates sharing matched pairs, within the context limit. Each pair counts by its score."""
    expanded: list[FactView] = list(selected)
    if len(expanded) >= max_facts:
        return expanded

    selected_ids: set[int] = {fact.id for fact in selected}
    matched_pair_set: set[tuple[str, str]] = set(matched_scores)
    related: list[FactView] = sorted(
        (
            fact
            for fact in candidates
            if fact.id not in selected_ids and set(fact.pairs) & matched_pair_set
        ),
        key=lambda fact: (
            -sum_scores(set(fact.pairs) & matched_pair_set, matched_scores),
            len(fact.pairs),
            fact.record_id,
            fact.id,
        ),
    )
    expanded.extend(related[: max_facts - len(expanded)])
    return expanded


def sum_scores(
    pairs: Collection[tuple[str, str]], scores: Mapping[tuple[str, str], float]
) -> float:
    # Sorted, so equal pair sets sum to the same float.
    return sum(scores[pair] for pair in sorted(pairs))
