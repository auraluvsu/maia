"""The model's tools in the app: lines in the chat, asking permission, /tools, /permissions."""

import json

import pytest
from textual.widgets import Collapsible

from aurora.app import PermissionScreen
from test_memory_app import reloaded, sys_prompt
from test_slash import Env, boot, say, settle, wait_for


@pytest.fixture
def project(tmp_path, monkeypatch):
    """Aurora started in a small project folder, with a file outside it."""
    root = tmp_path / "project"
    root.mkdir()
    (root / "notes.txt").write_text("buy milk\n")
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (outside / "secret.txt").write_text("hidden\n")
    monkeypatch.chdir(root)
    return root, outside


def tool_env(tmp_path):
    env = Env(tmp_path)
    env.app.cfg.tools = "read"
    return env


def call(name, **args):
    return f"tool {name} {json.dumps(args)}"


def tool_lines(app):
    return [str(c.title) for c in app.query(Collapsible).filter(".tool")]


def screen(app):
    return app.screen if isinstance(app.screen, PermissionScreen) else None


async def test_a_tool_call_shows_as_a_line_and_the_model_gets_the_result(tmp_path, project):
    env = tool_env(tmp_path)
    async with env.app.run_test(size=(110, 40)) as pilot:
        await boot(env, pilot)
        await say(pilot, call("read_file", path="notes.txt"))
        await settle(env, pilot)
        assert tool_lines(env.app) == ["read notes.txt (lines 1-1 of 1)"]
        box = env.app.query(Collapsible).filter(".tool").first()
        assert box.collapsed  # opens on click
        reply = env.app.query(".assistant").last()._answer._markdown
        assert reply == "saw:notes.txt (lines 1-1 of 1)\n1| buy milk"
        assert env.app.query(".assistant").last().tool_log[0]["summary"].startswith("read notes")


async def test_the_model_is_told_about_its_tools(tmp_path, project):
    env = tool_env(tmp_path)
    async with env.app.run_test(size=(110, 40)) as pilot:
        await boot(env, pilot)
        prompt = sys_prompt(env.starts()[0])
        assert "read_file and run_command" in prompt and str(project[0]) in prompt
        await say(pilot, "hi")
        await settle(env, pilot)
        names = [t["function"]["name"] for t in env.requests()[-1][1]["tools"]]
        assert names == ["read_file", "run_command"]


async def test_a_refused_command_shows_why(tmp_path, project):
    env = tool_env(tmp_path)
    async with env.app.run_test(size=(110, 40)) as pilot:
        await boot(env, pilot)
        await say(pilot, call("run_command", command="rm notes.txt"))
        await settle(env, pilot)
        assert tool_lines(env.app) == ["refused: rm notes.txt"]
        assert env.app.query(Collapsible).filter(".tool").first().has_class("failed")
        assert (project[0] / "notes.txt").exists()


async def test_reading_outside_asks_and_always_is_remembered(tmp_path, project):
    root, outside = project
    env = tool_env(tmp_path)
    async with env.app.run_test(size=(110, 40)) as pilot:
        await boot(env, pilot)
        await say(pilot, call("run_command", command=f"cat {outside}/secret.txt"))
        await wait_for(lambda: screen(env.app), pilot)
        assert str(screen(env.app).folder) == str(outside)
        await pilot.press("a")
        await settle(env, pilot)
        assert env.app.query(".assistant").last()._answer._markdown == "saw:hidden"
        assert env.app.permissions.folders() == [str(outside)]
        # Next time it doesn't ask.
        await say(pilot, call("read_file", path=f"{outside}/secret.txt"))
        await settle(env, pilot)
        assert screen(env.app) is None
        assert "1| hidden" in env.app.query(".assistant").last()._answer._markdown


async def test_denying_tells_the_model_and_reads_nothing(tmp_path, project):
    _, outside = project
    env = tool_env(tmp_path)
    async with env.app.run_test(size=(110, 40)) as pilot:
        await boot(env, pilot)
        await say(pilot, call("read_file", path=f"{outside}/secret.txt"))
        await wait_for(lambda: screen(env.app), pilot)
        await pilot.press("escape")
        await settle(env, pilot)
        reply = env.app.query(".assistant").last()._answer._markdown
        assert "did not allow" in reply and "hidden" not in reply
        assert env.app.permissions.folders() == []


async def test_stopping_while_asking_closes_the_question(tmp_path, project):
    _, outside = project
    env = tool_env(tmp_path)
    async with env.app.run_test(size=(110, 40)) as pilot:
        await boot(env, pilot)
        await say(pilot, call("read_file", path=f"{outside}/secret.txt"))
        await wait_for(lambda: screen(env.app), pilot)
        env.app.action_stop()
        await settle(env, pilot)
        assert screen(env.app) is None
        assert "[stopped]" in env.app.query(".assistant").last()._answer._markdown
        await say(pilot, "still there?")
        await settle(env, pilot)
        assert env.app.query(".assistant").last()._answer._markdown == "first:still there?"


async def test_permissions_lists_and_revokes(tmp_path, project):
    _, outside = project
    env = tool_env(tmp_path)
    env.app.permissions.grant(outside)
    async with env.app.run_test(size=(110, 40)) as pilot:
        await boot(env, pilot)
        await say(pilot, "/permissions")
        await wait_for(lambda: env.app.query(".note"), pilot)
        assert str(outside) in str(env.app.query(".note").last()._markdown)
        await say(pilot, "/permissions revoke 1")
        await pilot.pause(0.2)
        assert env.app.permissions.folders() == []


async def test_tools_off_offers_none_and_says_nothing_about_them(tmp_path, project):
    env = tool_env(tmp_path)
    async with env.app.run_test(size=(110, 40)) as pilot:
        await boot(env, pilot)
        await say(pilot, "/tools off")
        await reloaded(env, pilot, 2)
        assert sys_prompt(env.starts()[1]) is None
        await say(pilot, call("read_file", path="notes.txt"))
        await settle(env, pilot)
        assert "tools" not in env.requests()[-1][1] and tool_lines(env.app) == []


async def test_tool_lines_are_saved_and_come_back_on_resume(tmp_path, project):
    env = tool_env(tmp_path)
    async with env.app.run_test(size=(110, 40)) as pilot:
        await boot(env, pilot)
        await say(pilot, call("read_file", path="notes.txt"))
        await settle(env, pilot)
        chat_id = env.app.chat.id
        assert env.app.chats.load(chat_id).tools == {1: env.app.query(".assistant").last().tool_log}
        await say(pilot, "/new")
        await wait_for(lambda: not env.app.query(".assistant"), pilot)
        await say(pilot, f"/resume {chat_id}")
        await wait_for(lambda: tool_lines(env.app), pilot)
        assert tool_lines(env.app) == ["read notes.txt (lines 1-1 of 1)"]


# ---- tools = "all": other commands ask first ------------------------------------------
def command_screen(app):
    from aurora.app import CommandScreen

    return app.screen if isinstance(app.screen, CommandScreen) else None


def all_env(tmp_path):
    env = Env(tmp_path)
    env.app.cfg.tools = "all"
    return env


async def test_tools_all_offers_more_and_says_so(tmp_path, project):
    env = all_env(tmp_path)
    async with env.app.run_test(size=(110, 40)) as pilot:
        await boot(env, pilot)
        assert "approves each change and command" in sys_prompt(env.starts()[0])
        await say(pilot, "hi")
        await settle(env, pilot)
        spec = env.requests()[-1][1]["tools"][1]["function"]
        assert "approves" in spec["description"]


async def test_a_command_asks_and_runs_once(tmp_path, project):
    root, _ = project
    env = all_env(tmp_path)
    async with env.app.run_test(size=(110, 40)) as pilot:
        await boot(env, pilot)
        await say(pilot, call("run_command", command="echo hi > made.txt && cat made.txt"))
        await wait_for(lambda: command_screen(env.app), pilot)
        s = command_screen(env.app)
        assert s.query_one("#command-line").value == "echo hi > made.txt && cat made.txt"
        assert s.query("#always")  # offered: not risky
        await pilot.press("y")
        await settle(env, pilot)
        assert (root / "made.txt").read_text() == "hi\n"
        assert env.app.query(".assistant").last()._answer._markdown == "saw:hi"
        assert env.app.permissions.commands() == []


async def test_always_is_remembered_and_listed(tmp_path, project):
    env = all_env(tmp_path)
    async with env.app.run_test(size=(110, 40)) as pilot:
        await boot(env, pilot)
        await say(pilot, call("run_command", command="sh -c 'echo ok'"))
        await wait_for(lambda: command_screen(env.app), pilot)
        await pilot.press("a")
        await settle(env, pilot)
        assert env.app.permissions.commands() == ["sh -c 'echo ok'"]
        await say(pilot, call("run_command", command="sh -c 'echo ok'"))
        await settle(env, pilot)
        assert command_screen(env.app) is None
        assert env.app.query(".assistant").last()._answer._markdown == "saw:ok"


async def test_editing_runs_the_edited_line(tmp_path, project):
    env = all_env(tmp_path)
    async with env.app.run_test(size=(110, 40)) as pilot:
        await boot(env, pilot)
        await say(pilot, call("run_command", command="sh -c 'echo first'"))
        await wait_for(lambda: command_screen(env.app), pilot)
        await pilot.press("e")
        line = command_screen(env.app).query_one("#command-line")
        await pilot.pause(0.1)
        line.value = "echo second"
        await pilot.press("enter")
        await settle(env, pilot)
        reply = env.app.query(".assistant").last()._answer._markdown
        assert reply == "saw:(The user changed the command to: echo second)\nsecond"


async def test_risky_commands_offer_no_always_and_escape_denies(tmp_path, project):
    root, _ = project
    env = all_env(tmp_path)
    async with env.app.run_test(size=(110, 40)) as pilot:
        await boot(env, pilot)
        await say(pilot, call("run_command", command="rm -rf notes.txt"))
        await wait_for(lambda: command_screen(env.app), pilot)
        s = command_screen(env.app)
        assert not s.query("#always") and s.query("#command-danger")
        await pilot.press("a")  # not offered: nothing happens
        await pilot.pause(0.1)
        assert command_screen(env.app) is s
        await pilot.press("escape")
        await settle(env, pilot)
        assert (root / "notes.txt").exists() and env.app.permissions.commands() == []
        assert "did not allow" in env.app.query(".assistant").last()._answer._markdown


async def test_read_only_mode_never_shows_the_command_prompt(tmp_path, project):
    env = tool_env(tmp_path)
    async with env.app.run_test(size=(110, 40)) as pilot:
        await boot(env, pilot)
        await say(pilot, call("run_command", command="touch made.txt"))
        await settle(env, pilot)
        assert command_screen(env.app) is None and tool_lines(env.app) == ["refused: touch made.txt"]


async def test_permissions_lists_and_revokes_commands_too(tmp_path, project):
    _, outside = project
    env = all_env(tmp_path)
    env.app.permissions.grant(outside)
    env.app.permissions.grant_command("pytest -q")
    async with env.app.run_test(size=(110, 40)) as pilot:
        await boot(env, pilot)
        await say(pilot, "/permissions")
        await wait_for(lambda: env.app.query(".note"), pilot)
        note = str(env.app.query(".note").last()._markdown)
        assert f"1. `{outside}`" in note and "2. `pytest -q`" in note
        assert "Commands that run without asking" in note
        await say(pilot, "/permissions revoke 2")
        await pilot.pause(0.2)
        assert env.app.permissions.commands() == [] and env.app.permissions.folders() == [str(outside)]


# ---- write_file / edit_file: a diff to approve -----------------------------------------
def diff_screen(app):
    from aurora.app import DiffScreen

    return app.screen if isinstance(app.screen, DiffScreen) else None


async def test_an_edit_shows_a_diff_and_applies_on_y(tmp_path, project):
    root, _ = project
    env = all_env(tmp_path)
    async with env.app.run_test(size=(110, 40)) as pilot:
        await boot(env, pilot)
        await say(pilot, call("edit_file", path="notes.txt", old="milk", new="oat milk"))
        await wait_for(lambda: diff_screen(env.app), pilot)
        s = diff_screen(env.app)
        assert str(s.query_one("#permission-title").render()) == "Change notes.txt?"
        shown = str(s.query_one("#diff").render())
        assert "-buy milk" in shown and "+buy oat milk" in shown
        await pilot.press("y")
        await settle(env, pilot)
        assert (root / "notes.txt").read_text() == "buy oat milk\n"
        assert tool_lines(env.app) == ["edited notes.txt (+1 -1)"]
        await say(pilot, "/changes")
        await wait_for(lambda: "Files changed" in str(env.app.query(".note").last()._markdown)
                       if env.app.query(".note") else False, pilot)
        assert "`notes.txt`: +1 -1" in str(env.app.query(".note").last()._markdown)


async def test_a_new_file_can_be_refused(tmp_path, project):
    root, _ = project
    env = all_env(tmp_path)
    async with env.app.run_test(size=(110, 40)) as pilot:
        await boot(env, pilot)
        await say(pilot, call("write_file", path="todo.md", content="- a\n"))
        await wait_for(lambda: diff_screen(env.app), pilot)
        assert str(diff_screen(env.app).query_one("#permission-title").render()) == "Create todo.md?"
        await pilot.press("escape")
        await settle(env, pilot)
        assert not (root / "todo.md").exists()
        assert "did not accept" in env.app.query(".assistant").last()._answer._markdown
        await say(pilot, "/changes")
        await wait_for(lambda: env.app.query(".note"), pilot)
        assert "hasn't changed any files" in str(env.app.query(".note").last()._markdown)


async def test_a_new_chat_starts_a_new_list_of_changes(tmp_path, project):
    env = all_env(tmp_path)
    async with env.app.run_test(size=(110, 40)) as pilot:
        await boot(env, pilot)
        await say(pilot, call("write_file", path="a.txt", content="x\n"))
        await wait_for(lambda: diff_screen(env.app), pilot)
        await pilot.press("y")
        await settle(env, pilot)
        assert list(env.app.workspace.changes) == ["a.txt"]
        await say(pilot, "/new")
        await wait_for(lambda: not env.app.query(".assistant"), pilot)
        assert env.app.workspace.changes == {}
