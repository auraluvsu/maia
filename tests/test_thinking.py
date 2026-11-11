from aurora.thinking import END, START, Parsed, parse_reply

FULL = f"{START}\n\nstep 1\nstep 2\n{END}\n\nThe answer is **391**."


def test_plain_reply_has_no_thinking():
    assert parse_reply("Hello there") == Parsed(None, "Hello there", False)


def test_full_reply_is_split():
    p = parse_reply(FULL)
    assert p == Parsed("step 1\nstep 2", "The answer is **391**.", True)


def test_unfinished_thinking():
    p = parse_reply(f"{START}\n\nstep 1\nst")
    assert p.thinking == "step 1\nst" and p.answer == "" and not p.thinking_done


def test_no_prefix_of_a_stream_leaks_marker_fragments():
    for n in range(len(FULL) + 1):
        p = parse_reply(FULL[:n])
        shown = (p.thinking or "") + p.answer
        assert "[Start" not in shown and "[End" not in shown, (n, p)
        assert not shown.endswith("["), (n, p)  # no dangling marker fragment


def test_thinking_only_grows_while_streaming():
    last = ""
    for n in range(len(FULL) + 1):
        t = parse_reply(FULL[:n]).thinking or ""
        assert t.startswith(last) or last.startswith(t), n
        last = t if len(t) >= len(last) else last


def test_answer_that_merely_starts_with_bracket_is_kept():
    assert parse_reply("[not a marker] hi").answer == "[not a marker] hi"
