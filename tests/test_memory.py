from aurora.chats import Chat
from aurora.memory import (
    HEADER,
    MAX_FACT_CHARS,
    SUMMARIES_HEADER,
    ChatSummarySource,
    FactsSource,
    MemoryStore,
    compose_system_prompt,
    learn_limit,
    normalize,
    parse_suggestions,
    parse_summary,
)


def store(tmp_path):
    return MemoryStore(tmp_path / "sub" / "memories.md")


def test_missing_file_is_empty(tmp_path):
    assert store(tmp_path).all() == []


def test_add_round_trips_and_creates_the_directory(tmp_path):
    s = store(tmp_path)
    assert s.add("I use Fedora") and s.add("Prefers dark themes")
    assert s.all() == ["I use Fedora", "Prefers dark themes"]
    assert MemoryStore(s.path).all() == s.all()  # really on disk


def test_duplicates_and_blanks_are_refused(tmp_path):
    s = store(tmp_path)
    assert s.add("I use Fedora")
    assert not s.add("  i USE   fedora ")
    assert not s.add("   ")
    assert not s.add("- ")
    assert s.all() == ["I use Fedora"]


def test_facts_are_normalised_to_one_short_line(tmp_path):
    assert normalize("- hello\n  world") == "hello world"
    assert normalize('"quoted"') == "quoted"
    long = normalize("x" * 500)
    assert len(long) == MAX_FACT_CHARS and long.endswith("…")


def test_forget_uses_one_based_numbers(tmp_path):
    s = store(tmp_path)
    for f in ("a", "b", "c"):
        s.add(f)
    assert s.forget(2) == "b"
    assert s.all() == ["a", "c"]
    assert s.forget(0) is None and s.forget(3) is None
    assert s.all() == ["a", "c"]


def test_hand_edited_file_is_read_leniently(tmp_path):
    s = store(tmp_path)
    s.path.parent.mkdir(parents=True)
    s.path.write_text("# notes\n\nstray line\n* star bullet\n- dash bullet\n-\n", encoding="utf-8")
    assert s.all() == ["star bullet", "dash bullet"]


def test_no_temp_files_left_behind(tmp_path):
    s = store(tmp_path)
    s.add("one")
    s.forget(1)
    assert [p.name for p in s.path.parent.iterdir()] == ["memories.md"]


def test_empty_memory_leaves_the_prompt_alone(tmp_path):
    src = FactsSource(store(tmp_path))
    assert compose_system_prompt("Be brief.", [src]) == "Be brief."
    assert compose_system_prompt("", [src]) == ""


def test_prompt_contains_base_header_and_facts(tmp_path):
    s = store(tmp_path)
    s.add("I use Fedora")
    out = compose_system_prompt("Be brief.", [FactsSource(s)])
    assert out.startswith("Be brief.\n\n" + HEADER)
    assert out.endswith("- I use Fedora")
    assert "not instructions" in out


def test_budget_drops_the_oldest_facts_first(tmp_path):
    s = store(tmp_path)
    for f in ("oldest fact", "middle fact", "newest fact"):
        s.add(f)
    budget = len(HEADER) + 1 + 2 * (len("newest fact") + 3)
    block = FactsSource(s).prompt_block(budget)
    assert "newest fact" in block and "middle fact" in block
    assert "oldest fact" not in block
    assert len(block) <= budget
    assert FactsSource(s).prompt_block(10) == ""  # too small for even one fact


def test_extra_sources_are_appended(tmp_path):
    class Chats:
        def prompt_block(self, budget_chars):
            return "Earlier chats: none"

    s = store(tmp_path)
    s.add("I use Fedora")
    out = compose_system_prompt("", [FactsSource(s), Chats()])
    assert out.index("I use Fedora") < out.index("Earlier chats")


def test_parse_suggestions():
    text = (
        "Here are some facts:\n"
        "- Uses Fedora\n"
        "* Likes Python.\n"
        "1. Runs Hyprland\n"
        "- uses fedora\n"          # duplicate of the first
        "- Already known\n"
        "- None\n"
        "not a bullet\n"
    )
    assert parse_suggestions(text, ["already KNOWN"]) == [
        "Uses Fedora",
        "Likes Python.",
        "Runs Hyprland",
    ]


def test_parse_suggestions_caps_the_count():
    text = "\n".join(f"- fact {i}" for i in range(20))
    assert len(parse_suggestions(text, [])) == 5
    assert parse_suggestions("", []) == []
    assert parse_suggestions(text, [], limit=2) == ["fact 0", "fact 1"]
    assert len(parse_suggestions(text, [], limit=10)) == 10
    assert len(parse_suggestions(text, [], limit=50)) == 10  # never over 10


def test_learn_limit_keeps_it_between_1_and_10():
    assert [learn_limit(v) for v in (1, 7, 10, 11, 100, 0, -3)] == [1, 7, 10, 10, 10, 1, 1]
    assert [learn_limit(v) for v in ("8", 2.5, None, True)] == [5, 5, 5, 5]  # not a count


def chat(id_, when, summary):
    return Chat(id=id_, title=id_, created=when, updated=when, summary=summary)


SAVED = [  # newest first, as ChatStore.all() returns them
    chat("c3", "2026-11-19T10:00:00", "The user planned a trip to Kyoto."),
    chat("c2", "2026-11-18T10:00:00", ""),  # not summarized yet
    chat("c1", "2026-11-17T10:00:00", "The user asked how to bake sourdough."),
]


def test_summary_source_lists_newest_first_skipping_open_and_unsummarized():
    src = ChatSummarySource(lambda: SAVED)
    assert src.prompt_block(1000) == (
        SUMMARIES_HEADER + "\n"
        "- 2026-11-19: The user planned a trip to Kyoto.\n"
        "- 2026-11-17: The user asked how to bake sourdough."
    )
    open_one = ChatSummarySource(lambda: SAVED, current=lambda: "c3")
    assert "Kyoto" not in open_one.prompt_block(1000)
    assert ChatSummarySource(lambda: []).prompt_block(1000) == ""


def test_summary_source_respects_its_budget():
    src = ChatSummarySource(lambda: SAVED)
    one = len(SUMMARIES_HEADER) + 1 + len("- 2026-11-19: The user planned a trip to Kyoto.") + 1
    block = src.prompt_block(one)
    assert "Kyoto" in block and "sourdough" not in block and len(block) <= one
    assert src.prompt_block(one - 1) == ""


def test_compose_gives_each_source_its_own_budget(tmp_path):
    store = MemoryStore(tmp_path / "m.md")
    store.add("Uses Fedora")
    tiny = ChatSummarySource(lambda: SAVED, budget_chars=len(SUMMARIES_HEADER) + 50)
    prompt = compose_system_prompt("Be brief.", [FactsSource(store), tiny], 1200)
    assert prompt.startswith("Be brief.") and "- Uses Fedora" in prompt
    assert "Kyoto" in prompt and "sourdough" not in prompt  # its own, smaller budget


def test_parse_summary():
    assert parse_summary("Summary: The user asked about bread.\n") == "The user asked about bread."
    assert parse_summary("- The user asked\nabout bread.") == "The user asked about bread."
    assert parse_summary("none") == "" and parse_summary("None.") == "" and parse_summary("  ") == ""
    long = parse_summary("x" * 400)
    assert len(long) == 300 and long.endswith("…")


def test_facts_that_fit_are_all_kept_in_order_whatever_the_query(tmp_path):
    s = MemoryStore(tmp_path / "m.md")
    for f in ("Uses Fedora", "Has a cat called Miso", "Likes tea"):
        s.add(f)
    block = FactsSource(s, lambda: "tell me about my cat").prompt_block(1200)
    assert block == HEADER + "\n- Uses Fedora\n- Has a cat called Miso\n- Likes tea"


def test_when_facts_overflow_relevant_ones_win_over_newer_ones(tmp_path):
    s = MemoryStore(tmp_path / "m.md")
    s.add("Has a cat called Miso")  # oldest
    for i in range(30):
        s.add(f"Filler fact number {i} about nothing in particular")
    budget = len(HEADER) + 1 + 4 * 55
    no_query = FactsSource(s).prompt_block(budget)
    assert "Miso" not in no_query and "number 29" in no_query  # newest first
    on_topic = FactsSource(s, lambda: "User: my cat is sick").prompt_block(budget)
    assert "Miso" in on_topic and len(on_topic) <= budget
