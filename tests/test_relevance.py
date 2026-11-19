from aurora.relevance import bm25, pick, tokens

FACTS = [
    "Uses Fedora with Hyprland",                 # 0, oldest
    "Has a cat called Miso",                     # 1
    "Bakes sourdough bread on Sundays",          # 2
    "Works as a backend developer in Go",        # 3
    "Allergic to cats",                          # 4
    "Prefers concise answers",                   # 5, newest
]


def test_tokens_drop_stopwords_and_lightly_stem():
    assert tokens("The user's cats are baking bread!") == ["cat", "bak", "bread"]


def test_bm25_scores_shared_words_and_rarer_ones_higher():
    scores = bm25(FACTS, "my cat Miso is sick")
    assert scores[1] > scores[4] > 0  # Miso is rarer than cat
    assert scores[0] == scores[2] == scores[3] == scores[5] == 0
    assert bm25([], "x") == []


def test_pick_prefers_relevant_facts_within_budget():
    cost = lambda f: len(f) + 3  # noqa: E731
    budget = cost(FACTS[1]) + cost(FACTS[4]) + cost(FACTS[5])
    kept = pick(FACTS, "my cat seems unwell", budget, cost)
    assert kept == [1, 4, 5]  # both cat facts, then the newest that still fits
    assert sum(cost(FACTS[i]) for i in kept) <= budget


def test_pick_without_a_query_is_newest_first():
    cost = lambda f: len(f) + 3  # noqa: E731
    budget = cost(FACTS[4]) + cost(FACTS[5])
    assert pick(FACTS, "", budget, cost) == [4, 5]
    assert pick(FACTS, "quantum chromodynamics", budget, cost) == [4, 5]  # nothing shared


def test_pick_keeps_everything_that_fits_and_never_overflows():
    cost = lambda f: len(f) + 3  # noqa: E731
    assert pick(FACTS, "bread", 10_000, cost) == list(range(len(FACTS)))
    assert pick(FACTS, "bread", 5, cost) == []
    small = pick(FACTS, "bread Go developer", 60, cost)
    # Two shared words beat one: the Go fact comes first, then bread no longer fits,
    # and the space left goes to the newest fact that does.
    assert small == [3, 4] and sum(cost(FACTS[i]) for i in small) <= 60
