from textual.widgets import OptionList

from aurora.commands import COMMANDS

from test_slash import Env, boot, say, settle, wait_for


ALL = [c.name for c in COMMANDS]


def box(app):
    return app.query_one("#suggestions", OptionList)


def prompt(app):
    return app.query_one("#prompt")


def shown(app):
    b = box(app)
    if not b.display:
        return []
    matches = prompt(app)._matches
    return [matches[int(b.get_option_at_index(i).id)].label for i in range(b.option_count)]


def rendered(app):
    rows = ["".join(s.text for s in strip) for strip in app.screen._compositor.render_strips()]
    return "\n".join(rows)


async def type_text(pilot, text):
    await pilot.press(*text)
    await pilot.pause(0.1)


async def test_popup_opens_on_slash_and_filters_as_you_type(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        assert shown(env.app) == []
        await type_text(pilot, "/")
        assert shown(env.app) == ALL
        await type_text(pilot, "cl")
        assert shown(env.app) == ["clear"]
        await pilot.press("backspace")  # "/c"
        await pilot.pause(0.1)
        assert shown(env.app) == ["clear", "copy", "changes", "config", "chats"]
        await pilot.press("backspace")  # "/"
        await pilot.pause(0.1)
        assert shown(env.app) == ALL
        await pilot.press("backspace")  # ""
        await pilot.pause(0.1)
        assert shown(env.app) == []


async def test_no_popup_for_normal_text_escape_or_arguments(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        for text in ("hello", "//", "/clear now", "/bogus", "hi /clear"):
            await type_text(pilot, text)
            assert shown(env.app) == [], text
            prompt(env.app).clear()
            await pilot.pause(0.05)


async def test_popup_rows_really_render_on_screen(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await type_text(pilot, "/")
        screen = rendered(env.app)
        for name in ("/help", "/clear", "/stop", "/regen", "/copy", "/reload", "/temp [0-2]"):
            assert name in screen, name
        assert "Start a new chat" in screen and "Ctrl+L" in screen


async def test_long_list_scrolls_to_the_highlight(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await type_text(pilot, "/")
        assert box(env.app).size.height <= 10  # capped, not one row per command
        for _ in range(len(ALL) - 1):
            await pilot.press("ctrl+j")
        await pilot.pause(0.1)
        assert box(env.app).highlighted == len(ALL) - 1
        assert "/quit" in rendered(env.app)  # scrolled into view


async def test_enter_runs_the_first_suggestion_by_default(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await type_text(pilot, "/")
        await pilot.press("enter")  # highlighted: /help
        await wait_for(lambda: len(env.app.query(".note")) == 1, pilot)
        assert env.received() == []
        assert shown(env.app) == []  # closed after running
        assert prompt(env.app).text == ""


async def test_down_then_enter_runs_the_chosen_command(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "hello")
        await settle(env, pilot)
        await type_text(pilot, "/")
        await pilot.press("down")  # help -> clear
        assert box(env.app).highlighted == 1
        await pilot.press("enter")
        await wait_for(lambda: len(env.app.query("#chat > *")) == 0, pilot)
        await wait_for(lambda: env.app.engine.messages == [], pilot)  # the model forgot too


async def test_up_moves_back_and_arrows_do_not_move_the_text_cursor(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await type_text(pilot, "/")
        await pilot.press("down", "down", "up")
        assert box(env.app).highlighted == 1
        assert prompt(env.app).text == "/"


async def test_partial_word_plus_enter_runs_the_match(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await type_text(pilot, "/qui")
        await pilot.press("enter")
        await wait_for(lambda: not env.app.is_running, pilot)


async def test_tab_completes_without_running(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await type_text(pilot, "/re")
        await pilot.press("tab")
        await pilot.pause(0.1)
        assert prompt(env.app).text == "/regen"
        assert shown(env.app) == []  # nothing left to suggest
        assert env.received() == []  # completed, not run
        assert prompt(env.app).has_focus  # focus stayed in the prompt


async def test_escape_closes_the_popup_and_typing_continues(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await type_text(pilot, "/c")
        assert shown(env.app) == ["clear", "copy", "changes", "config", "chats"]
        await pilot.press("escape")
        await pilot.pause(0.1)
        assert shown(env.app) == []
        assert prompt(env.app).text == "/c"  # text untouched
        await pilot.press("l")
        await pilot.pause(0.1)
        assert shown(env.app) == ["clear"]  # reopens as you keep typing


async def test_selecting_an_option_fills_the_prompt_without_running(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await type_text(pilot, "/")
        box(env.app).highlighted = 2
        box(env.app).action_select()  # what a mouse click on a row does
        await pilot.pause(0.2)
        assert prompt(env.app).text == "/stop"
        assert env.received() == []


async def test_arrows_still_move_the_cursor_when_there_is_no_popup(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await type_text(pilot, "a")
        await pilot.press("ctrl+j")
        await type_text(pilot, "b")
        assert prompt(env.app).cursor_location[0] == 1
        await pilot.press("up")
        assert prompt(env.app).cursor_location[0] == 0


async def test_vim_keys_move_the_highlight(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await type_text(pilot, "/")
        assert box(env.app).highlighted == 0
        await pilot.press("ctrl+j")  # down, like j
        await pilot.press("ctrl+j")
        assert box(env.app).highlighted == 2
        await pilot.press("ctrl+k")  # up, like k
        assert box(env.app).highlighted == 1
        assert prompt(env.app).text == "/"  # no newline inserted, nothing deleted
        await pilot.press("enter")  # runs the highlighted one: /clear
        await wait_for(lambda: prompt(env.app).text == "", pilot)
        await pilot.pause(0.2)
        assert env.received() == []  # a command, not a message


async def test_ctrl_j_still_inserts_a_newline_when_no_popup_is_open(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await type_text(pilot, "hello")
        await pilot.press("ctrl+j")
        await type_text(pilot, "world")
        assert prompt(env.app).text == "hello\nworld"


async def test_ctrl_k_keeps_its_normal_edit_behavior_without_a_popup(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await type_text(pilot, "hello world")
        for _ in range(5):
            await pilot.press("left")  # cursor before "world"
        await pilot.press("ctrl+k")  # delete to end of line, as before
        assert prompt(env.app).text == "hello "


def shown_values(app):
    b = box(app)
    if not b.display:
        return []
    matches = prompt(app)._matches
    return [matches[int(b.get_option_at_index(i).id)].value for i in range(b.option_count)]


async def test_reasoning_values_complete_then_run(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await type_text(pilot, "/reasoning ")
        assert shown_values(env.app) == ["auto", "on", "off", "default"]
        assert "always think first" in rendered(env.app)
        await pilot.press("down", "tab")
        await pilot.pause(0.1)
        assert prompt(env.app).text == "/reasoning on" and not box(env.app).display
        await pilot.press("enter")
        await wait_for(lambda: len(env.starts()) == 2 and env.app.engine.ready, pilot)
        argv = env.starts()[1]
        assert argv[argv.index("-rea") + 1] == "on"


async def test_forget_offers_memories_and_a_stray_enter_only_fills_in(tmp_path):
    env = Env(tmp_path)
    for i in range(1, 11):
        env.app.memory.add(f"fact number {i}")
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await type_text(pilot, "/forget ")
        assert shown_values(env.app)[:3] == ["1", "2", "3"]
        assert "fact number 1" in rendered(env.app)
        await pilot.press("enter")  # fills in, does not forget
        await pilot.pause(0.2)
        assert prompt(env.app).text == "/forget 1"
        assert len(env.app.memory.all()) == 10
        assert shown_values(env.app) == ["1", "10"]  # still open: 1 is a prefix of 10
        await pilot.press("enter")  # now it runs what is typed
        await wait_for(lambda: len(env.app.memory.all()) == 9, pilot)
        assert "fact number 1" not in env.app.memory.all()


async def test_accept_offers_pending_suggestions(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await type_text(pilot, "/accept ")
        assert shown_values(env.app) == []  # nothing pending yet
        prompt(env.app).clear()
        env.app._pending = ["Uses Fedora", "Likes tea"]
        await type_text(pilot, "/accept ")
        assert shown_values(env.app) == ["all", "1", "2"]
        assert "save all 2 suggestions" in rendered(env.app)


async def test_model_offers_named_models_and_a_click_completes(tmp_path):
    env = Env(tmp_path)
    env.app.cfg.models = {"tiny": "/m/tiny.gguf", "big": "/m/big.gguf"}
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await type_text(pilot, "/model ")
        assert shown_values(env.app) == ["default", "big", "tiny"]
        env.app.query_one("#suggestions", OptionList).action_cursor_down()
        await pilot.pause(0.05)
        box(env.app).action_select()
        await pilot.pause(0.1)
        assert prompt(env.app).text == "/model big"


async def test_model_also_offers_models_found_on_disk(tmp_path):
    env = Env(tmp_path)
    folder = tmp_path / "models"
    folder.mkdir()
    (folder / "found-Q4.gguf").write_bytes(b"x")
    env.app.cfg.model_dirs = [str(folder)]
    env.app.cfg.models = {"tiny": "/m/tiny.gguf"}
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await type_text(pilot, "/model ")
        assert shown_values(env.app) == ["default", "tiny", "found-Q4"]
