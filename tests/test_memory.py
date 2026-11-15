from aurora.memory import (
    HEADER,
    MAX_FACT_CHARS,
    FactsSource,
    MemoryStore,
    compose_system_prompt,
    normalize,
    parse_suggestions,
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
