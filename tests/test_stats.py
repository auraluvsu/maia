"""The stats line under each reply."""

import stat
import sys
import textwrap

from aurora.app import format_stats
from aurora.engine import Timings
from test_slash import Env, boot, say, settle, wait_for


def test_format_stats():
    t = Timings(prompt_tps=140.9, generation_tps=88.8)
    assert format_stats(t, 0.3, 2.6) == "~204 tokens · 88.8 t/s · 2.6 s · prompt 141 t/s"
    assert format_stats(t, 0.3, 0.3) == "88.8 t/s · 0.3 s · prompt 141 t/s"  # one burst
    assert format_stats(None, 0.1, 1.24) == "1.2 s"  # a llama cli without timings


def timed_env(tmp_path):
    env = Env(tmp_path)
    exe = tmp_path / "timedllama"
    exe.write_text(textwrap.dedent(f"""\
        #!{sys.executable}
        import sys, time
        sys.stdout.write("banner\\n\\n> "); sys.stdout.flush()
        for line in sys.stdin:
            for word in ("Some", " words", " here."):
                sys.stdout.write(word); sys.stdout.flush(); time.sleep(0.1)
            sys.stdout.write("\\n\\n[ Prompt: 140.9 t/s | Generation: 50.0 t/s ]\\n\\n> ")
            sys.stdout.flush()
        """))
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    env.app.cfg.cli_bin = str(exe)
    return env


def stats(app):
    return [str(s.render()) for s in app.query(".stats")]


async def test_reply_gets_a_stats_line_that_stays_out_of_the_text(tmp_path):
    env = timed_env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "hi")
        await settle(env, pilot)
        await wait_for(lambda: stats(env.app), pilot)
        line = stats(env.app)[0]
        assert "50.0 t/s" in line and "prompt 141 t/s" in line and "tokens" in line
        reply = env.app.query(".assistant").last()._answer._markdown
        assert reply == "Some words here."
        assert env.app.history()[-1] == ("assistant", "Some words here.")


async def test_stats_can_be_turned_off(tmp_path):
    env = timed_env(tmp_path)
    env.app.cfg.show_stats = False
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "hi")
        await settle(env, pilot)
        assert stats(env.app) == []


async def test_stopped_replies_get_no_stats(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "slow one")
        await wait_for(lambda: env.app._generating, pilot)
        await pilot.pause(0.2)
        await pilot.press("ctrl+q")
        await settle(env, pilot)
        assert stats(env.app) == []
        await say(pilot, "quick")
        await settle(env, pilot)
        assert len(stats(env.app)) == 1 and stats(env.app)[0].endswith(" s")
