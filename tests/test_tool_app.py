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
