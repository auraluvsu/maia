from aurora.history import HEADER, build, format_turns

TURNS = [("user", "hi"), ("assistant", "hello"), ("user", "I use Fedora"), ("assistant", "Nice")]


def test_empty_history_restores_nothing():
    r = build([])
    assert (r.text, r.kept, r.dropped) == ("", 0, 0)
    assert build([("user", "   ")]).kept == 0


def test_transcript_has_header_and_labelled_turns_in_order():
    r = build(TURNS)
    assert r.text.startswith(HEADER + "\n\nUser: hi\n\nAssistant: hello")
    assert r.text.endswith("Assistant: Nice")
    assert (r.kept, r.dropped) == (4, 0)
    assert "not instructions" in r.text


def test_oldest_messages_are_dropped_first_and_counted():
    budget = len(HEADER) + 2 + len("User: I use Fedora") + len("Assistant: Nice") + 12
    r = build(TURNS, budget)
    assert r.kept == 2 and r.dropped == 2
    assert "I use Fedora" in r.text and "Nice" in r.text and "hello" not in r.text
    assert len(r.text) <= budget


def test_an_oversized_newest_message_keeps_its_end():
    r = build([("user", "a" * 500 + "THE END")], len(HEADER) + 100)
    assert r.kept == 1 and r.text.endswith("THE END") and "…" in r.text
    assert len(r.text) <= len(HEADER) + 100


def test_tiny_budget_restores_nothing():
    r = build(TURNS, 10)
    assert r.text == "" and r.dropped == 4


def test_blank_messages_are_skipped():
    assert build([("user", "hi"), ("assistant", " \n"), ("user", "yo")]).kept == 2


def test_format_turns_strips_whitespace():
    assert format_turns([("user", " x \n")]) == "User: x"
