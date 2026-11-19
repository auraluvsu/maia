import asyncio
import os
import signal
import stat
import sys
import textwrap

import pytest

from aurora.config import Config
from aurora.engine import (
    EngineError,
    LlamaCli,
    build_command,
    describe_exit,
    encode_prompt,
    error_lines,
    Timings,
    parse_syscall,
    split_reply,
    split_timings,
    waiting_on_stdin,
)


def test_build_command_matches_llama_cli_usage():
    cfg = Config(model_path="/m.gguf", system_prompt="be brief", temperature=0.5,
                 cli_args=["-c", "4096"])
    cmd = build_command(cfg)
    assert cmd[:4] == ["llama", "cli", "-m", "/m.gguf"]
    assert "--simple-io" in cmd
    assert cmd[cmd.index("-sys") + 1] == "be brief"
    assert cmd[cmd.index("--temp") + 1] == "0.5"
    assert cmd[-2:] == ["-c", "4096"]


def test_encode_prompt_continues_multiline_with_backslash():
    assert encode_prompt("hi") == b"hi\n"
    assert encode_prompt("a\nb") == b"a\\\nb\n"


def test_messages_starting_with_a_slash_cannot_become_llama_cli_commands():
    # Verified against the real llama cli: "/exit" quits it, " /exit" is just text.
    assert encode_prompt("/exit") == b" /exit\n"
    assert encode_prompt("/read secrets.txt") == b" /read secrets.txt\n"
    assert encode_prompt("/exit\nsecond") == b" /exit\\\nsecond\n"
    assert encode_prompt("hello /exit") == b"hello /exit\n"  # only the start matters


def test_split_reply():
    assert split_reply("Hello.\n\n> ") == "Hello."
    assert split_reply("Hello.\n> ") == "Hello."
    assert split_reply("> ") == ""


def test_parse_syscall_spots_a_blocking_read_on_stdin():
    assert parse_syscall("0 0x0 0x55d0 0x1000 0x0 0x0 0x0 0x7ffd 0x7f12\n", 0) is True
    assert parse_syscall("0 0x3 0x55d0 0x1000 0x0 0x0 0x0 0x7ffd 0x7f12\n", 0) is False
    assert parse_syscall("7 0x7ffdbdca35e8 0x1 0x64 0x0 0x0 0x0 0x7ffd 0x7f12\n", 0) is False
    assert parse_syscall("running\n", 0) is False
    assert parse_syscall("-1 0x7ffd 0x7f12\n", 0) is False
    assert parse_syscall("63 0x0 0x1 0x2 0x0 0x0 0x0 0x7ffd 0x7f12\n", 63) is True
    assert parse_syscall("", 0) is None


async def test_waiting_on_stdin_tells_reading_from_busy(tmp_path):
    import asyncio
    import platform
    if platform.system() != "Linux":
        pytest.skip("reads /proc")
    reader = await asyncio.create_subprocess_exec(
        sys.executable, "-c", "import sys; sys.stdin.read()",
        stdin=asyncio.subprocess.PIPE)
    sleeper = await asyncio.create_subprocess_exec(
        sys.executable, "-c", "import time; time.sleep(30)",
        stdin=asyncio.subprocess.PIPE)
    try:
        await asyncio.sleep(0.5)  # let both reach their blocking call
        if waiting_on_stdin(reader.pid) is None:
            pytest.skip("/proc/<pid>/syscall not readable here")
        assert waiting_on_stdin(reader.pid) is True
        assert waiting_on_stdin(sleeper.pid) is False
    finally:
        for p in (reader, sleeper):
            p.kill()
            await p.wait()
    assert waiting_on_stdin(reader.pid) is None  # gone


FAKE = textwrap.dedent(
    """\
    #!{py}
    import sys, time
    sys.stdout.write("banner\\n\\n> "); sys.stdout.flush()
    for line in sys.stdin:
        line = line.rstrip("\\n")
        if line == "/clear":
            sys.stdout.write("\\n> "); sys.stdout.flush(); continue
        for word in ("You", " said:", " " + line, "\\n> quoted"):
            sys.stdout.write(word); sys.stdout.flush(); time.sleep(0.02)
        sys.stdout.write("\\n\\n> "); sys.stdout.flush()
    """
)


@pytest.fixture
def fake_cfg(tmp_path):
    exe = tmp_path / "fakellama"
    exe.write_text(FAKE.format(py=sys.executable))
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    model = tmp_path / "m.gguf"
    model.write_text("x")
    return Config(cli_bin=str(exe), cli_subcommand="", model_path=str(model))


async def collect(engine, text):
    return "".join([p async for p in engine.ask(text)])


async def test_streams_reply_and_keeps_inner_blockquote(fake_cfg):
    eng = LlamaCli(fake_cfg)
    await eng.start()
    try:
        assert await collect(eng, "hi") == "You said: hi\n> quoted"
        assert await collect(eng, "again") == "You said: again\n> quoted"
        await eng.clear()
        assert await collect(eng, "x") == "You said: x\n> quoted"
    finally:
        await eng.stop()


async def test_slow_blockquote_does_not_end_the_turn(tmp_path, fake_cfg):
    """A reply that pauses right after a "\\n\\n> " blockquote must not be cut short."""
    if waiting_on_stdin(os.getpid()) is None:
        pytest.skip("needs /proc/<pid>/syscall")
    slow = tmp_path / "quotellama"
    slow.write_text(textwrap.dedent(f"""\
        #!{sys.executable}
        import sys, time
        sys.stdout.write("banner\\n\\n> "); sys.stdout.flush()
        for line in sys.stdin:
            sys.stdout.write("Quote:\\n\\n> "); sys.stdout.flush()
            time.sleep(1.0)  # well past IDLE, as a stalled GPU would
            sys.stdout.write("wise words\\n\\nDone."); sys.stdout.flush()
            sys.stdout.write("\\n\\n> "); sys.stdout.flush()
        """))
    slow.chmod(slow.stat().st_mode | stat.S_IEXEC)
    fake_cfg.cli_bin = str(slow)
    eng = LlamaCli(fake_cfg)
    await eng.start()
    try:
        assert await collect(eng, "hi") == "Quote:\n\n> wise words\n\nDone."
        assert await collect(eng, "again") == "Quote:\n\n> wise words\n\nDone."
    finally:
        await eng.stop()


async def test_resync_waits_for_the_real_prompt(tmp_path, fake_cfg):
    """A "> " in command output followed by a pause must not end a resync early,
    or the rest of that output leaks into the next reply."""
    if waiting_on_stdin(os.getpid()) is None:
        pytest.skip("needs /proc/<pid>/syscall")
    slow = tmp_path / "clearllama"
    slow.write_text(textwrap.dedent(f"""\
        #!{sys.executable}
        import sys, time
        sys.stdout.write("banner\\n\\n> "); sys.stdout.flush()
        for line in sys.stdin:
            if line.startswith("/clear"):
                sys.stdout.write("note\\n> "); sys.stdout.flush()
                time.sleep(1.0)
                sys.stdout.write("cleared\\n\\n> "); sys.stdout.flush()
            else:
                sys.stdout.write("fresh\\n\\n> "); sys.stdout.flush()
        """))
    slow.chmod(slow.stat().st_mode | stat.S_IEXEC)
    fake_cfg.cli_bin = str(slow)
    eng = LlamaCli(fake_cfg)
    await eng.start()
    try:
        await eng.clear()
        assert await collect(eng, "hi") == "fresh"
    finally:
        await eng.stop()


async def test_missing_binary_is_reported(fake_cfg):
    fake_cfg.cli_bin = "definitely-not-a-binary"
    with pytest.raises(EngineError, match="not found"):
        await LlamaCli(fake_cfg).start()


async def test_abandoned_stream_is_interrupted_and_resynced(tmp_path, fake_cfg):
    """Breaking out of ask() early must not leak the old reply into the next turn."""
    slow = tmp_path / "slowllama"
    slow.write_text(textwrap.dedent(f"""\
        #!{sys.executable}
        import sys, time, signal
        stop = False
        def h(*a):
            global stop; stop = True
        signal.signal(signal.SIGINT, h)
        sys.stdout.write("banner\\n\\n> "); sys.stdout.flush()
        for line in sys.stdin:
            stop = False
            if line.startswith("long"):
                for i in range(500):
                    if stop: break
                    sys.stdout.write(f"w{{i}} "); sys.stdout.flush(); time.sleep(0.01)
            else:
                sys.stdout.write("fresh")
            sys.stdout.write("\\n\\n> "); sys.stdout.flush()
        """))
    slow.chmod(slow.stat().st_mode | stat.S_IEXEC)
    fake_cfg.cli_bin = str(slow)
    eng = LlamaCli(fake_cfg)
    await eng.start()
    try:
        agen = eng.ask("long please")
        await agen.__anext__()  # reply started streaming
        await eng.interrupt()  # what the app does when the user presses Ctrl+C
        await agen.aclose()
        assert await collect(eng, "next") == "fresh"
    finally:
        await eng.stop()


THINKER = textwrap.dedent(
    """\
    #!{py}
    import os, sys, time
    GATE = {gate!r}
    sys.stdout.write("banner\\n\\n> "); sys.stdout.flush()
    for line in sys.stdin:
        for part in ("[Start thinking]\\n\\n", "hmm, let me ", "think\\n"):
            sys.stdout.write(part); sys.stdout.flush(); time.sleep(0.02)
        while not os.path.exists(GATE):  # hold here until the test releases us
            time.sleep(0.01)
        for part in ("[End thi", "nking]\\n\\n", "Done: ", line.strip()):
            sys.stdout.write(part); sys.stdout.flush(); time.sleep(0.02)
        sys.stdout.write("\\n\\n> "); sys.stdout.flush()
    """
)


async def wait_for(predicate, pilot, timeout=5.0):
    """Poll until predicate() is truthy (no fixed sleeps, so no timing races)."""
    waited = 0.0
    while not predicate():
        assert waited < timeout, "timed out waiting for UI state"
        await pilot.pause(0.05)
        waited += 0.05


async def test_ui_shows_collapsible_thinking_then_answer(tmp_path, fake_cfg):
    from textual.widgets import Collapsible, Markdown

    from aurora.app import AuroraApp

    gate = tmp_path / "gate"
    exe = tmp_path / "thinker"
    exe.write_text(THINKER.format(py=sys.executable, gate=str(gate)))
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    fake_cfg.cli_bin = str(exe)

    app = AuroraApp(fake_cfg)
    async with app.run_test(size=(100, 30)) as pilot:
        await wait_for(lambda: app.engine.ready, pilot)
        await pilot.click("#prompt")
        await pilot.press(*"go", "enter")

        # The model is parked mid-thought: the block must exist and be open.
        await wait_for(
            lambda: app.query(Collapsible)
            and "hmm" in app.query(Collapsible).first().query_one(Markdown)._markdown,
            pilot,
        )
        box = app.query(Collapsible).first()
        assert box.collapsed is False
        assert box.title == "Thinking…"

        gate.write_text("go")  # let the model finish thinking and answer
        await wait_for(lambda: app._gen.is_finished, pilot)
        await pilot.pause(0.2)
        assert box.collapsed is True and box.title.startswith("Thought for")
        texts = [m._markdown for m in app.query(Markdown)]
        assert any("Done: go" in t for t in texts)
        assert not any("[Start" in t or "[End" in t for t in texts)


# ---- restoring history after a restart -------------------------------------
async def test_restart_loads_history_and_cleans_up(tmp_path):
    from test_slash import Env

    env = Env(tmp_path)
    eng = env.app.engine
    await eng.start()
    try:
        ok = await eng.restart("NEW SYS", history="User: hi\n\nAssistant: yo")
        assert ok and eng.ready
        assert env.loaded() == ["User: hi\n\nAssistant: yo"]
        assert env.received()[-1].startswith("/read ")
        path = env.received()[-1][6:]
        assert not __import__("os").path.exists(path)  # temp file removed
        assert "NEW SYS" in env.starts()[1]
        assert "".join([p async for p in eng.ask("still works")]) == "first:still works"
    finally:
        await eng.stop()


async def test_restart_without_history_sends_no_read(tmp_path):
    from test_slash import Env

    env = Env(tmp_path)
    eng = env.app.engine
    await eng.start()
    try:
        assert await eng.restart("S") is True
        assert env.received() == [] and env.loaded() == []
    finally:
        await eng.stop()


async def test_load_text_reports_failure(tmp_path, monkeypatch):
    from test_slash import Env

    env = Env(tmp_path)
    eng = env.app.engine
    await eng.start()
    try:
        monkeypatch.setattr("tempfile.mkstemp", lambda **k: (__import__("os").open(str(tmp_path / "has space.txt"), 65), str(tmp_path / "has space.txt")))
        assert await eng.load_text("x") is False  # a path with a space cannot be /read
        assert env.received() == []
    finally:
        await eng.stop()


def test_describe_exit():
    assert describe_exit(0) == "exited"
    assert describe_exit(3) == "exited with code 3"
    assert describe_exit(-9) == "was killed (SIGKILL), possibly out of memory"
    assert describe_exit(-11) == "crashed (SIGSEGV)"
    assert describe_exit(-15) == "was stopped by SIGTERM"
    assert describe_exit(None) == "stopped"


@pytest.fixture
def crash_cfg(tmp_path, fake_cfg):
    """A llama cli that kills itself (as the OOM killer would) on "die"."""
    exe = tmp_path / "crashllama"
    exe.write_text(textwrap.dedent(f"""\
        #!{sys.executable}
        import os, signal, sys, time
        sys.stdout.write("banner\\n\\n> "); sys.stdout.flush()
        for line in sys.stdin:
            if line.startswith("die"):
                sys.stdout.write("half a rep"); sys.stdout.flush(); time.sleep(0.1)
                os.kill(os.getpid(), signal.SIGKILL)
            sys.stdout.write("ok\\n\\n> "); sys.stdout.flush()
        """))
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    fake_cfg.cli_bin = str(exe)
    return fake_cfg


async def test_crash_mid_reply_is_reported_and_recoverable(crash_cfg):
    eng = LlamaCli(crash_cfg)
    seen = []
    eng.on_exit = seen.append
    await eng.start()
    try:
        with pytest.raises(EngineError, match=r"killed \(SIGKILL\), possibly out of memory"):
            await collect(eng, "die")
        await asyncio.sleep(0.1)
        assert not eng.ready
        assert seen == ["llama cli was killed (SIGKILL), possibly out of memory"]
        assert eng.exit_reason == seen[0]
        await eng.restart()
        assert eng.ready and eng.exit_reason is None
        assert await collect(eng, "hi") == "ok"
    finally:
        await eng.stop()
    assert len(seen) == 1  # a requested stop is not a crash


async def test_crash_while_idle_is_noticed(crash_cfg):
    eng = LlamaCli(crash_cfg)
    seen = []
    eng.on_exit = seen.append
    await eng.start()
    try:
        os.kill(eng.proc.pid, signal.SIGSEGV)
        for _ in range(50):
            if seen:
                break
            await asyncio.sleep(0.05)
        assert seen == ["llama cli crashed (SIGSEGV)"] and not eng.ready
        with pytest.raises(EngineError, match="crashed"):
            await collect(eng, "hi")  # refused with the reason, not hung
        await eng.restart()
        assert await collect(eng, "hi") == "ok"
    finally:
        await eng.stop()


def test_error_lines_picks_llama_cpp_errors_without_timestamps():
    stderr = [
        "0.00.100.000 I loading model",
        "0.00.256.167 E common_fit_params: failed to load model",
        "0.00.256.180 E gguf_init_from_reader: invalid magic characters: 'xx', expected 'GGUF'",
        "0.00.256.186 E llama_model_load_from_file_impl: failed to load model",
        "0.00.256.186 E llama_model_load_from_file_impl: failed to load model",
        "llama_server exited with code 1",
    ]
    assert error_lines(stderr) == (
        "common_fit_params: failed to load model\n"
        "gguf_init_from_reader: invalid magic characters: 'xx', expected 'GGUF'\n"
        "llama_model_load_from_file_impl: failed to load model"
    )
    assert error_lines(stderr, limit=1) == "llama_model_load_from_file_impl: failed to load model"
    assert error_lines(["", "plain", "last words"]) == "plain\nlast words"
    assert error_lines([]) == ""


def test_error_lines_ignores_colour_codes():
    # As the real llama cli writes them into a pipe, even with "-co off".
    stderr = [
        "\x1b[0m\x1b[34m0.00.166.813\x1b[0m \x1b[31mE srv    load_model: failed to load model",
        "\x1b[0mllama_server exited with code 1",
    ]
    assert error_lines(stderr) == "srv    load_model: failed to load model"


async def test_failed_load_reports_llama_cli_errors(tmp_path, fake_cfg):
    exe = tmp_path / "badmodel"
    exe.write_text(textwrap.dedent(f"""\
        #!{sys.executable}
        import sys
        sys.stdout.write("Loading model... "); sys.stdout.flush()
        sys.stderr.write("0.00.256.180 E gguf_init_from_reader: invalid magic characters\\n")
        sys.exit(1)
        """))
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    fake_cfg.cli_bin = str(exe)
    eng = LlamaCli(fake_cfg)
    try:
        with pytest.raises(EngineError, match="exited with code 1") as err:
            await eng.start()
        assert err.value.details == "gguf_init_from_reader: invalid magic characters"
    finally:
        await eng.stop()


async def test_chatty_stderr_does_not_block_llama_cli(tmp_path, fake_cfg):
    """stderr is a pipe now; it must be drained or llama cli would stall on a full one."""
    exe = tmp_path / "chatty"
    exe.write_text(textwrap.dedent(f"""\
        #!{sys.executable}
        import sys
        sys.stdout.write("banner\\n\\n> "); sys.stdout.flush()
        for line in sys.stdin:
            for _ in range(2000):
                sys.stderr.write("0.1.2.3 I " + "x" * 200 + "\\n")
            sys.stderr.flush()
            sys.stdout.write("ok\\n\\n> "); sys.stdout.flush()
        """))
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    fake_cfg.cli_bin = str(exe)
    eng = LlamaCli(fake_cfg)
    await eng.start()
    try:
        assert await asyncio.wait_for(collect(eng, "hi"), timeout=10) == "ok"
    finally:
        await eng.stop()


def test_split_timings():
    assert split_timings("Hi.\n\n[ Prompt: 140.9 t/s | Generation: 88.8 t/s ]") == (
        "Hi.", Timings(140.9, 88.8))
    assert split_timings("Hi.") == ("Hi.", None)
    assert split_timings("[ Prompt: 1 t/s | Generation: 2 t/s ] is how it looks\n\nok")[1] is None


async def test_speed_line_is_read_and_never_streamed(tmp_path, fake_cfg):
    exe = tmp_path / "timedllama"
    exe.write_text(textwrap.dedent(f"""\
        #!{sys.executable}
        import sys, time
        sys.stdout.write("banner\\n\\n> "); sys.stdout.flush()
        for line in sys.stdin:
            out = "Hello [there].\\n\\n[ Prompt: 140.9 t/s | Generation: 88.8 t/s ]\\n\\n> "
            for ch in out:  # one character at a time: every split point is seen
                sys.stdout.write(ch); sys.stdout.flush(); time.sleep(0.002)
        """))
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    fake_cfg.cli_bin = str(exe)
    eng = LlamaCli(fake_cfg)
    await eng.start()
    try:
        pieces = [p async for p in eng.ask("hi")]
        assert "".join(pieces) == "Hello [there]."
        assert not any("Prompt" in p or "t/s" in p for p in pieces)
        assert eng.last_timings == Timings(140.9, 88.8)
        assert await collect(eng, "again") == "Hello [there]."
    finally:
        await eng.stop()


async def test_no_speed_line_means_no_timings(fake_cfg):
    eng = LlamaCli(fake_cfg)
    await eng.start()
    try:
        assert await collect(eng, "hi") == "You said: hi\n> quoted"
        assert eng.last_timings is None
    finally:
        await eng.stop()


def test_timings_are_requested_from_the_chat_but_not_side_jobs():
    from aurora.engine import build_oneshot_command

    cfg = Config(model_path="/m.gguf")
    assert "--no-show-timings" not in build_command(cfg)
    assert "--no-show-timings" in build_oneshot_command(cfg, "sys", "p")
