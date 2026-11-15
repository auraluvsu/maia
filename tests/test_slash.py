import stat
import sys
import textwrap

from aurora.app import AuroraApp
from aurora.config import Config

# A fake `llama cli` that logs every line it receives (so tests can prove what did
# and did not reach the model) and understands /clear and /regen like the real one.
FAKE = textwrap.dedent(
    """\
    #!{py}
    import sys, time, signal
    LOG = {log!r}
    if "-st" in sys.argv:  # one-shot side job: print the canned answer and exit
        import os
        argv = sys.argv[1:]
        open(LOG + ".oneshot", "a").write(repr(argv) + "\\n")
        ans = open(LOG + ".learn").read() if os.path.exists(LOG + ".learn") else "- none"
        sys.stdout.write("\\n\\nLoading model... \\n\\nbanner\\n\\n> " + argv[argv.index("-p") + 1] + "\\n" + ans + "\\n\\n\\nExiting...\\n")
        sys.stdout.flush(); sys.exit(0)
    stop = False
    def h(*a):
        global stop; stop = True
    signal.signal(signal.SIGINT, h)
    last = ""
    open(LOG + ".args", "a").write(repr(sys.argv[1:]) + "\\n")  # one line per start
    sys.stdout.write("banner\\n\\n> "); sys.stdout.flush()
    for line in sys.stdin:
        line = line.rstrip("\\n"); stop = False
        open(LOG, "a").write(line + "\\n")
        if line.startswith("/read "):
            path = line[6:]
            try:
                open(LOG + ".read", "a").write(open(path).read() + "\\n=====\\n")
                sys.stdout.write("Loaded text from '" + path + "'\\n\\n> ")
            except OSError:
                sys.stdout.write("Failed to open file '" + path + "'\\n\\n> ")
            sys.stdout.flush(); continue
        if line == "/clear":
            last = ""; sys.stdout.write("\\n> "); sys.stdout.flush(); continue
        if line == "/regen":
            out = "again:" + last
        elif line.startswith("slow"):
            last = line
            for i in range(600):
                if stop: break
                sys.stdout.write(f"w{{i}} "); sys.stdout.flush(); time.sleep(0.02)
            sys.stdout.write("\\n\\n> "); sys.stdout.flush(); continue
        else:
            last = line; out = "first:" + line
        sys.stdout.write(out + "\\n\\n> "); sys.stdout.flush()
    """
)


class Env:
    def __init__(self, tmp_path):
        self.log = tmp_path / "received.log"
        self.log.write_text("")
        exe = tmp_path / "fakellama"
        exe.write_text(FAKE.format(py=sys.executable, log=str(self.log)))
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
        model = tmp_path / "m.gguf"
        model.write_text("x")
        self.app = AuroraApp(
            Config(cli_bin=str(exe), cli_subcommand="", model_path=str(model))
        )

    def received(self):
        return self.log.read_text().splitlines()

    def set_learn(self, answer):
        """What the fake model answers to a one-shot (memory suggestion) request."""
        self.log.with_name(self.log.name + ".learn").write_text(answer)

    def loaded(self):
        """Texts that were /read into the fake model, oldest first."""
        path = self.log.with_name(self.log.name + ".read")
        return path.read_text().split("\n=====\n")[:-1] if path.exists() else []

    def oneshots(self):
        path = self.log.with_name(self.log.name + ".oneshot")
        return [eval(line) for line in path.read_text().splitlines()] if path.exists() else []

    def starts(self):
        """argv of every llama cli start, oldest first."""
        path = self.log.with_name(self.log.name + ".args")
        return [eval(line) for line in path.read_text().splitlines()] if path.exists() else []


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
        # The engine pads a leading "/" with a space so llama cli sees plain text.
        assert env.received() == [" /clear"]
        assert last_reply(env.app) == "first: /clear"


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
        assert env.received() == ["hello", "/regen"]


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
        await wait_for(lambda: env.received() == ["hello", "/clear"], pilot)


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
