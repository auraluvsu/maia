from aurora.commands import COMMANDS, Invocation, find, help_markdown, parse_input


def test_plain_text_is_not_a_command():
    assert parse_input("hello there") == "hello there"
    assert parse_input("  padded  ") == "padded"


def test_known_command():
    inv = parse_input("/clear")
    assert isinstance(inv, Invocation)
    assert inv.name == "clear" and inv.args == "" and inv.command.action == "clear"


def test_case_insensitive_and_aliases():
    assert parse_input("/CLEAR").command.name == "clear"
    assert parse_input("/exit").command.name == "quit"
    assert find("exit") is find("quit")


def test_unknown_command_is_still_an_invocation():
    inv = parse_input("/bogus")
    assert isinstance(inv, Invocation) and inv.command is None and inv.name == "bogus"


def test_arguments_are_captured():
    inv = parse_input("/clear   now please")
    assert inv.args == "now please"
    assert parse_input("/clear\nsecond line").args == "second line"


def test_paths_and_non_words_are_plain_messages():
    assert parse_input("/etc/passwd what is this") == "/etc/passwd what is this"
    assert parse_input("/ 5 divided by 2") == "/ 5 divided by 2"
    assert parse_input("/") == "/"
    assert parse_input("/1abc") == "/1abc"


def test_double_slash_escapes():
    assert parse_input("//clear") == "/clear"
    assert parse_input("//etc/hosts") == "/etc/hosts"


def test_every_command_has_a_matching_app_action():
    from aurora.app import AuroraApp

    for cmd in COMMANDS:
        assert hasattr(AuroraApp, f"action_{cmd.action}"), cmd.name


def test_help_lists_every_command_and_its_shortcut():
    text = help_markdown()
    for cmd in COMMANDS:
        assert f"`/{cmd.name}" in text
        if cmd.key:
            assert cmd.key in text
    assert "//" in text


def test_help_lists_the_keys_the_footer_no_longer_shows():
    text = help_markdown()
    for key in ("Enter", "Ctrl+J", "Ctrl+Q", "Ctrl+L", "Ctrl+C"):
        assert key in text


def labels(text):
    from aurora.commands import suggest

    return [s.label for s in suggest(text)]


def test_bare_slash_lists_every_command_by_primary_name():
    assert labels("/") == [c.name for c in COMMANDS]


def test_prefix_filters_case_insensitively():
    assert labels("/cl") == ["clear"]
    assert labels("/CL") == ["clear"]
    assert labels("/re") == ["regen", "reload", "reasoning", "remember", "resume"]
    assert labels("/reg") == ["regen"]


def test_alias_matches_by_prefix_only():
    assert labels("/ex") == ["exit"]  # alias of quit, shown under its own name
    assert "exit" not in labels("/")  # but not cluttering the bare list


def test_no_suggestions_for_ordinary_text_or_non_commands():
    for text in ("", "hello", "hello /clear", "//", "//cl", "/clear now", "/etc/hosts", "/bogus"):
        assert labels(text) == [], text


def test_exact_match_has_nothing_left_to_suggest():
    assert labels("/clear") == []
    assert labels("/exit") == []


def test_complete_but_ambiguous_word_still_suggests():
    # "/re" is a whole word of no command but a prefix of two; "/forget" is complete
    # yet still the only match, so it has nothing left to suggest.
    assert labels("/r") == ["regen", "reload", "reasoning", "remember", "resume"]
    assert labels("/forget") == []


def test_help_mentions_the_vim_style_keys():
    assert "Ctrl+K" in help_markdown() and "Ctrl+J" in help_markdown()


def values(text, source=None):
    from aurora.commands import suggest

    return [(s.value, s.completion) for s in suggest(text, source)]


def test_argument_values_are_suggested_after_a_space():
    assert values("/reasoning ") == [
        ("auto", "/reasoning auto"),
        ("on", "/reasoning on"),
        ("off", "/reasoning off"),
        ("default", "/reasoning default"),
    ]
    assert [v for v, _ in values("/reasoning o")] == ["on", "off"]
    assert [v for v, _ in values("/REASONING OF")] == ["off"]
    assert [v for v, _ in values("/temp 0.")] == ["0.2", "0.7"]


def test_no_value_suggestions_when_complete_unknown_or_argumentless():
    assert values("/reasoning on") == []  # exactly typed, nothing left
    assert values("/reasoning OFF") == []  # in any case
    assert values("/reasoning nope") == []
    assert values("/clear ") == []  # takes no arguments
    assert values("/bogus ") == []
    assert values("/remember ") == []  # free text, nothing to offer
    assert values("/temp 0.2 extra") == []  # only the first argument word


def test_app_supplies_values_that_depend_on_its_state():
    def source(cmd):
        return [("1", "Uses Fedora"), ("10", "Likes tea")] if cmd.name == "forget" else []

    from aurora.commands import suggest

    got = suggest("/forget ", source)
    assert [(s.value, s.hint) for s in got] == [("1", "Uses Fedora"), ("10", "Likes tea")]
    assert [s.value for s in suggest("/forget 1", source)] == ["1", "10"]  # 1 is a prefix of 10
    assert values("/model ", source) == [("default", "/model default")]
    assert values("/forget ") == []  # no source, no state
