"""Commands that take arguments (no real command uses them yet, so a test one is added)."""

import pytest
from textual.widgets import OptionList

from aurora import commands
from aurora.app import AuroraApp
from aurora.commands import Command, help_markdown, parse_input
from test_slash import Env, boot, say

ECHO = Command("echo", "Echo the text back", "echo", args="<text>")


class EchoApp(AuroraApp):
    def __init__(self, cfg):
        super().__init__(cfg)
        self.got = []

    async def action_echo(self, args: str) -> None:
        self.got.append(args)


@pytest.fixture
def echo_env(tmp_path, monkeypatch):
    monkeypatch.setattr(commands, "COMMANDS", (*commands.COMMANDS, ECHO))
    env = Env(tmp_path)
    env.app = EchoApp(env.app.cfg)
    return env


def test_most_commands_take_no_arguments():
    takes = {c.name for c in commands.COMMANDS if c.args}
    assert takes == {
        "remember", "forget", "accept", "system", "temp", "reasoning", "model", "resume",
        "tools", "permissions", "thinking",
    }


async def test_arguments_reach_the_action_and_never_the_model(echo_env):
    env = echo_env
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "/echo hello  world")
        await pilot.pause(0.3)
        assert env.app.got == ["hello  world"]
        assert env.received() == []


async def test_help_shows_the_argument_hint(echo_env):
    assert "`/echo <text>`" in help_markdown()


async def test_tab_completes_with_a_trailing_space(echo_env):
    env = echo_env
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await pilot.press(*"/ec")
        await pilot.pause(0.1)
        await pilot.press("tab")
        await pilot.pause(0.1)
        assert env.app.query_one("#prompt").text == "/echo "
        assert not env.app.query_one("#suggestions", OptionList).display


async def test_enter_on_a_command_that_needs_arguments_completes_it(echo_env):
    env = echo_env
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await pilot.press(*"/ech", "enter")
        await pilot.pause(0.2)
        assert env.app.got == []  # not run bare
        assert env.app.query_one("#prompt").text == "/echo "
