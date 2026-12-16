from services import FactView
from services.graph.fact_selector import add_facts_sharing_matches, select_facts

PAIR_A: tuple[str, str] = ("AssemblyGroup identifier", "G02_007")
PAIR_B: tuple[str, str] = ("AssemblyGroup name", "Input tray")
PAIR_C: tuple[str, str] = ("KnowledgeItem itemType", "lesson learned")


def make_fact(
    fact_id: int, pairs: tuple[tuple[str, str], ...], sort_key: str
) -> FactView:
    return FactView(fact_id, f"R-{fact_id}", pairs, f"fact {fact_id}", sort_key)


def test_cover_prefers_one_strong_match_over_two_weak_ones() -> None:
    strong: FactView = make_fact(1, (PAIR_A,), "b")
    weak: FactView = make_fact(2, (PAIR_B, PAIR_C), "a")

    selected: list[FactView] = select_facts(
        [weak, strong], {PAIR_A: 0.9, PAIR_B: 0.3, PAIR_C: 0.3}, 1
    )

    assert selected == [strong]


def test_related_facts_are_ranked_by_matched_score() -> None:
    both: FactView = make_fact(1, (PAIR_A, PAIR_B), "c")
    weak: FactView = make_fact(2, (PAIR_B,), "a")
    strong: FactView = make_fact(3, (PAIR_A,), "b")

    candidates: list[FactView] = [both, weak, strong]
    scores: dict[tuple[str, str], float] = {PAIR_A: 0.9, PAIR_B: 0.5}

    selected: list[FactView] = add_facts_sharing_matches(
        select_facts(candidates, scores, 2), candidates, scores, 2
    )

    assert selected == [both, strong]


def test_equal_scores_are_broken_by_sort_key() -> None:
    later: FactView = make_fact(1, (PAIR_A,), "z")
    earlier: FactView = make_fact(2, (PAIR_A,), "a")

    selected: list[FactView] = select_facts([later, earlier], {PAIR_A: 0.8}, 1)

    assert selected == [earlier]
