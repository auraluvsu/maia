import json
import stat
import sys
from pathlib import Path

from aurora.app import AuroraApp
from aurora.config import Config
from aurora.history import HEADER

FAKE_SERVER = Path(__file__).with_name("fake_server.py")


def make_fake(path: Path, log: Path) -> Path:
    """An executable that runs the fake `llama server`, logging to ``log``."""
    path.write_text(
        f"#!/bin/sh\nexec {sys.executable} {FAKE_SERVER} {log} \"$@\"\n"
    )
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


def _split_system(system: str | None) -> tuple[str | None, str | None]:
    """A request's system message as (system prompt, history given back)."""
    if not system:
        return None, None
    if (at := system.find(HEADER)) < 0:
        return system, None
    return system[:at].rstrip("\n") or None, system[at:]


def _system(body: dict) -> str | None:
    msgs = body["messages"]
    return msgs[0]["content"] if msgs and msgs[0]["role"] == "system" else None


def _is_prime(body: dict) -> bool:
    return not body.get("stream") and body.get("max_tokens") == 1 and body.get("temperature") == 0


class Env:
    def __init__(self, tmp_path):
        self.log = tmp_path / "received.log"
        self.log.write_text("")
        exe = make_fake(tmp_path / "fakellama", self.log)
        model = tmp_path / "m.gguf"
        model.write_text("x")
        self.app = AuroraApp(
            # Tools off unless a test turns them on: they add to the system prompt.
            Config(cli_bin=str(exe), cli_subcommand="", model_path=str(model), tools="off")
        )

    def _file(self, suffix):
        return self.log.with_name(self.log.name + suffix)

    def requests(self):
        """(start number, request body) for every request the fake server got."""
        path = self._file(".requests")
        if not path.exists():
            return []
        return [(r["start"], r["body"]) for r in map(json.loads, path.read_text().splitlines())]

    def received(self):
        """The user message of every chat request (what was sent to the model)."""
        return [
            [m for m in body["messages"] if m["role"] == "user"][-1]["content"]
            for _, body in self.requests()
            if body.get("stream")
        ]

    def set_learn(self, answer):
        """What the fake model answers to a side job (memory suggestions, summaries)."""
        self._file(".learn").write_text(answer)

    def loaded(self):
        """Texts given back to the model as earlier conversation, oldest first."""
        seen = []
        for _, body in self.requests():
            history = _split_system(_system(body))[1]
            if history and history not in seen:
                seen.append(history)
        return seen

    def oneshots(self):
        """Side jobs, as argv-style lists (``-sys``, ``-p``) like llama cli's were."""
        jobs = []
        for _, body in self.requests():
            if not body.get("stream") and not _is_prime(body):
                msgs = body["messages"]
                jobs.append(["-sys", msgs[0]["content"], "-p", msgs[-1]["content"]])
        return jobs

    def starts(self):
        """The arguments of every server start, oldest first, with ``-sys <prompt>``
        added: the system prompt it was first given (without any history)."""
        path = self._file(".args")
        if not path.exists():
            return []
        starts = [eval(line) for line in path.read_text().splitlines()]
        first: dict[int, str | None] = {}
        for n, body in self.requests():
            if body.get("stream") or _is_prime(body):
                first.setdefault(n, _split_system(_system(body))[0])
        for n, argv in enumerate(starts):
            if first.get(n):
                argv += ["-sys", first[n]]
        return starts


async def wait_for(predicate, pilot, timeout=5.0):
    waited = 0.0
    while not predicate():
        assert waited < timeout, "timed out waiting for UI state"
        await pilot.pause(0.05)
        waited += 0.05


async def boot(env, pilot):
    await wait_for(lambda: env.app.engine.ready, pilot)
    await pilot.click("#prompt")


async def say(pilot, text):
    await pilot.press(*text, "enter")


async def settle(env, pilot):
    await wait_for(lambda: not env.app._generating, pilot)
    await pilot.pause(0.2)


def last_reply(app):
    return app.query(".assistant").last()._answer._markdown


async def test_help_prints_a_note_and_never_reaches_the_model(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "/help")
        await wait_for(lambda: len(env.app.query(".note")) == 1, pilot)
        note = env.app.query(".note").first()._markdown
        assert "/clear" in note and "/regen" in note
        assert len(env.app.query(".user-row")) == 0
        assert len(env.app.query(".assistant")) == 0
        assert env.received() == []


async def test_unknown_command_is_swallowed_not_sent_to_the_model(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "/bogus")
        await pilot.pause(0.5)
        assert env.received() == []
        assert len(env.app.query("#chat > *")) == 0


async def test_command_with_arguments_is_refused(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "hello")
        await settle(env, pilot)
        await say(pilot, "/clear everything")
        await pilot.pause(0.5)
        assert len(env.app.query(".user-row")) == 1  # chat was not cleared
        assert env.received() == ["hello"]


async def test_double_slash_sends_a_literal_slash_message(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "//clear")
        await settle(env, pilot)
        # Sent exactly as typed: the server has no commands of its own.
        assert env.received() == ["/clear"]
        assert last_reply(env.app) == "first:/clear"


async def test_regen_replaces_the_last_reply_in_place(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "hello")
        await settle(env, pilot)
        assert last_reply(env.app) == "first:hello"
        await say(pilot, "/regen")
        await wait_for(lambda: last_reply(env.app) == "again:hello", pilot)
        await settle(env, pilot)
        assert len(env.app.query(".assistant")) == 1  # replaced, not appended
        assert len(env.app.query(".user-row")) == 1
        assert env.received() == ["hello", "hello"]  # the same message, answered again


async def test_regen_with_nothing_to_regenerate(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "/regen")
        await pilot.pause(0.5)
        assert env.received() == []
        assert len(env.app.query(".assistant")) == 0


async def test_clear_command_clears_chat_and_model(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "hello")
        await settle(env, pilot)
        await say(pilot, "/clear")
        await wait_for(lambda: len(env.app.query("#chat > *")) == 0, pilot)
        await say(pilot, "next")
        await settle(env, pilot)
        _, body = env.requests()[-1]
        assert [m["content"] for m in body["messages"]] == ["next"]  # hello is forgotten


async def test_stop_command_works_while_a_reply_is_generating(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "slow one")
        await wait_for(lambda: env.app._generating and last_reply(env.app), pilot)
        await say(pilot, "/stop")
        await wait_for(lambda: not env.app._generating, pilot)
        await pilot.pause(0.3)
        assert "[stopped]" in last_reply(env.app)
        assert env.app.is_running
        assert env.received() == ["slow one"]  # "/stop" never reached the model
        # and the model is back in sync for the next message
        await say(pilot, "next")
        await settle(env, pilot)
        assert last_reply(env.app) == "first:next"


async def test_help_works_while_generating(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "slow one")
        await wait_for(lambda: env.app._generating, pilot)
        await say(pilot, "/help")
        await wait_for(lambda: len(env.app.query(".note")) == 1, pilot)
        assert env.app._generating  # still going; the command didn't disturb it
        await say(pilot, "/stop")
        await wait_for(lambda: not env.app._generating, pilot)


async def test_quit_and_exit_commands(tmp_path):
    for word in ("/quit", "/exit"):
        env = Env(tmp_path)
        async with env.app.run_test(size=(100, 30)) as pilot:
            await boot(env, pilot)
            await say(pilot, word)
            await wait_for(lambda: not env.app.is_running, pilot)
