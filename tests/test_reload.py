"""/reload, and how Aurora reports and recovers from the model's server dying."""

import os
import signal
import stat
import sys
import textwrap

from test_memory_app import reloaded
from test_slash import Env, boot, say, settle, wait_for


async def test_reload_restarts_the_model_and_keeps_the_chat(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "hello")
        await settle(env, pilot)
        await say(pilot, "/reload")
        await reloaded(env, pilot, 2)
        assert len(env.app.query(".user-row")) == 1  # chat still on screen
        await wait_for(lambda: len(env.app.query(".note")) == 1, pilot)
        note = str(env.app.query(".note").last()._markdown)
        assert note.startswith("The model was restarted.") and "last 2 messages" in note
        assert "hello" in env.loaded()[-1]  # and given back to the model
        await say(pilot, "again")
        await settle(env, pilot)
        assert env.received()[-1] == "again"


async def test_reload_is_refused_while_generating(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "slow one")
        await wait_for(lambda: env.app._generating, pilot)
        await say(pilot, "/reload")
        await pilot.pause(0.3)
        assert len(env.starts()) == 1
        await pilot.press("ctrl+q")
        await settle(env, pilot)


def status(app):
    return str(app.query_one("#status").render())


def last_note(app):
    return str(app.query(".note").last()._markdown)


async def test_crash_mid_reply_is_reported_and_reload_recovers(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "hello")
        await settle(env, pilot)
        await say(pilot, "slow one")
        await wait_for(lambda: env.app._generating, pilot)
        await pilot.pause(0.2)
        os.kill(env.app.engine.proc.pid, signal.SIGKILL)  # as the OOM killer would
        await settle(env, pilot)
        await wait_for(lambda: len(env.app.query(".note")) == 1, pilot)
        assert "llama server was killed (SIGKILL), possibly out of memory." in last_note(env.app)
        assert "/reload" in last_note(env.app)
        assert env.app.query(".assistant").last().has_class("error")
        assert "/reload to restart" in status(env.app)

        await say(pilot, "/reload")
        await reloaded(env, pilot, 2)
        assert len(env.app.query(".user-row")) == 2  # chat kept
        loaded = env.loaded()[-1]
        assert "hello" in loaded and "first:hello" in loaded
        await say(pilot, "again")
        await settle(env, pilot)
        assert env.received()[-1] == "again"
        assert "/reload" not in status(env.app)


async def test_crash_while_idle_is_noticed_and_messages_are_held_back(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        os.kill(env.app.engine.proc.pid, signal.SIGSEGV)
        await wait_for(lambda: len(env.app.query(".note")) == 1, pilot)
        assert "crashed (SIGSEGV)" in last_note(env.app)
        await say(pilot, "anyone there?")
        await pilot.pause(0.3)
        assert env.received() == [] and not env.app.query(".user-row")  # not sent, not lost to a dead process
        await say(pilot, "/reload")
        await reloaded(env, pilot, 2)
        await say(pilot, "anyone there?")
        await settle(env, pilot)
        assert env.received() == ["anyone there?"]


async def test_failed_start_shows_llama_cli_errors_and_reload_retries(tmp_path):
    env = Env(tmp_path)
    good = env.app.cfg.cli_bin
    bad = tmp_path / "badllama"
    bad.write_text(textwrap.dedent(f"""\
        #!{sys.executable}
        import sys
        sys.stderr.write("0.00.256.180 E gguf_init_from_reader: invalid magic characters\\n")
        sys.exit(1)
        """))
    bad.chmod(bad.stat().st_mode | stat.S_IEXEC)
    env.app.cfg.cli_bin = str(bad)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await wait_for(lambda: len(env.app.query(".note")) == 1, pilot)
        note = last_note(env.app)
        assert "llama server exited with code 1." in note
        assert "gguf_init_from_reader: invalid magic characters" in note
        await wait_for(lambda: "/reload to restart" in status(env.app), pilot)
        env.app.cfg.cli_bin = good  # e.g. the user fixed the model path
        await pilot.click("#prompt")
        await say(pilot, "/reload")
        await reloaded(env, pilot, 1)
        await say(pilot, "hi")
        await settle(env, pilot)
        assert env.received() == ["hi"]
