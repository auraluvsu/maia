"""The engine: a private llama server, driven over HTTP on a Unix socket."""

import asyncio
import os
import shutil
import signal
import stat
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from maia.config import Config
from maia.engine import (
    THINK_END,
    THINK_START,
    EngineError,
    LlamaServer,
    Timings,
    build_command,
    describe_exit,
    error_lines,
    parse_timings,
    server_program,
    sse_data,
)
from maia.history import build as build_history
from fake_env import Env


async def collect(eng, text):
    return "".join([p async for p in eng.ask(text) if isinstance(p, str)])


@pytest.fixture
async def env(tmp_path):
    env = Env(tmp_path)
    yield env
    await env.engine.stop()


# ---- the command line --------------------------------------------------------
def test_build_command_starts_a_private_server():
    cmd = build_command(Config(model_path="/m.gguf"), "/run/x/llama.sock")
    assert cmd[:2] == ["llama", "server"]
    assert cmd[cmd.index("-m") + 1] == "/m.gguf"
    assert "--no-webui" in cmd  # no browser page
    assert cmd[cmd.index("--host") + 1] == "/run/x/llama.sock"  # a socket, not a port
    assert "--port" not in cmd
    assert cmd[cmd.index("-c") + 1] == "32768"
    assert cmd[cmd.index("-np") + 1] == "2" and "-kvu" in cmd
    assert "-nkvo" not in cmd
    assert " ".join(cmd).count("-fa on -ctk q8_0 -ctv q8_0") == 1


def test_build_command_options():
    cfg = Config(model_path="/m.gguf", context_size=0, low_vram=True, reasoning="off",
                 cli_args=["-ngl", "20"])
    cmd = build_command(cfg, "/s")
    assert "-c" not in cmd  # 0: the model's own maximum
    assert "-nkvo" in cmd
    assert cmd[cmd.index("-rea") + 1] == "off"
    assert cmd.index("-ctk") < cmd.index("-ngl")
    assert cmd[-2:] == ["-ngl", "20"]  # last, so they can override anything


def test_a_named_models_own_flags_come_after_cli_args():
    models = {"qwen": {"path": "/q.gguf", "args": ["--cpu-moe", "-ngl", "99"]},
              "small": "/s.gguf"}
    qwen = build_command(Config(model_path="/q.gguf", models=models, cli_args=["-ngl", "20"]), "/s")
    assert qwen[-5:] == ["-ngl", "20", "--cpu-moe", "-ngl", "99"]  # the model's win
    small = build_command(Config(model_path="/s.gguf", models=models), "/s")
    assert "--cpu-moe" not in small


def test_server_program_for_older_builds():
    assert server_program(Config(cli_bin="llama-cli", cli_subcommand="")) == ["llama-server"]
    assert server_program(Config(cli_bin="/opt/b/llama-cli", cli_subcommand="")) == [
        "/opt/b/llama-server"]
    assert server_program(Config(cli_bin="/x/llama")) == ["/x/llama", "server"]


# ---- reading the stream ------------------------------------------------------
def test_sse_data():
    assert sse_data('data: {"a": 1}') == {"a": 1}
    assert sse_data("data: [DONE]") is None
    assert sse_data("") is None and sse_data(": ping") is None
    assert sse_data("data: not json") is None


def test_parse_timings():
    data = {"timings": {"prompt_per_second": 140.9, "predicted_per_second": 88.8,
                        "predicted_n": 12}}
    assert parse_timings(data) == Timings(140.9, 88.8, 12)
    assert parse_timings({"choices": []}) is None


# ---- chat --------------------------------------------------------------------
async def test_streams_a_reply_with_timings(env):
    eng = env.engine
    await eng.start()
    assert eng.ready
    assert await collect(eng, "hello") == "first:hello"
    assert eng.last_timings == Timings(140.9, 88.8, 1)
    first, last = eng.last_times
    assert 0 <= first <= last
    assert eng.messages == [
        {"role": "user", "content": "hello"},
        {"role": "assistant", "content": "first:hello"},
    ]


async def test_each_request_carries_the_whole_conversation(env):
    eng = env.engine
    eng.system_prompt = "SYS"
    await eng.start()
    await collect(eng, "one")
    await collect(eng, "two")
    _, body = env.requests()[-1]
    assert body["stream"] is True
    assert [m["role"] for m in body["messages"]] == ["system", "user", "assistant", "user"]
    assert body["messages"][0]["content"] == "SYS"
    assert body["messages"][-1]["content"] == "two"


async def test_settings_go_with_each_request(env):
    eng = env.engine
    eng.cfg.temperature = 0.3
    eng.cfg.max_tokens = 50
    await eng.start()
    await collect(eng, "hi")
    _, body = env.requests()[-1]
    assert body["temperature"] == 0.3 and body["max_tokens"] == 50


async def test_the_system_prompt_is_read_at_start(env):
    eng = env.engine
    eng.system_prompt = "You are Maia."
    await eng.start()
    (n, prime), = env.requests()
    assert prime["messages"][0] == {"role": "system", "content": "You are Maia."}
    assert not prime.get("stream")
    assert env.starts()[0][-2:] == ["-sys", "You are Maia."]


async def test_no_system_prompt_means_nothing_to_read(env):
    await env.engine.start()
    assert env.requests() == []


async def test_regenerate_replaces_the_last_reply(env):
    eng = env.engine
    await eng.start()
    await collect(eng, "hello")
    assert "".join([p async for p in eng.regenerate()]) == "again:hello"
    assert env.received() == ["hello", "hello"]
    assert [m["role"] for m in eng.messages] == ["user", "assistant"]


async def test_stopping_a_reply_stops_the_server_and_keeps_what_came(env):
    eng = env.engine
    await eng.start()
    agen = eng.ask("slow one")
    pieces = []
    async for p in agen:
        pieces.append(p)
        if len(pieces) == 5:
            break
    await eng.interrupt()
    await agen.aclose()
    assert eng.messages[-1] == {"role": "assistant", "content": "".join(pieces)}
    # The next message is answered at once: nothing is still generating.
    assert await asyncio.wait_for(collect(eng, "next"), timeout=3) == "first:next"


async def test_a_failed_turn_does_not_leave_two_user_messages(env):
    eng = env.engine
    await eng.start()
    eng.messages.append({"role": "user", "content": "lost"})  # its reply never came
    await collect(eng, "again")
    assert [m["content"] for m in eng.messages] == ["again", "first:again"]


async def test_thinking_streams_between_markers(env):
    eng = env.engine
    await eng.start()
    env._file(".gate").write_text("go")
    out = await collect(eng, "think:x")
    assert out == f"{THINK_START}hmm{THINK_END}Done: x"
    assert eng.messages[-1]["content"] == "Done: x"  # thinking is not kept


async def test_clear_forgets_the_conversation_and_history(env):
    eng = env.engine
    await eng.start()
    await eng.load_text("old talk")
    await collect(eng, "hi")
    await eng.clear()
    assert eng.messages == [] and eng.history == ""
    await collect(eng, "fresh")
    _, body = env.requests()[-1]
    assert [m["role"] for m in body["messages"]] == ["user"]


async def test_a_conversation_too_long_for_the_context_drops_its_oldest_part(env):
    eng = env.engine
    eng.cfg.context_size = 60  # characters, for the fake
    await eng.start()
    await eng.load_text("x" * 20)
    await collect(eng, "one " * 3)  # 12 + its reply 18: fits with the history (50)
    assert eng.history == "x" * 20
    assert await collect(eng, "two " * 3) == "first:" + "two " * 3  # history goes first
    assert eng.history == "" and eng.trimmed == 1
    assert await collect(eng, "three " * 2) == "first:" + "three " * 2
    assert eng.messages[0]["content"] == "two " * 3  # then the oldest exchange
    assert eng.trimmed == 2


async def test_a_message_too_long_on_its_own_is_an_error(env):
    eng = env.engine
    eng.cfg.context_size = 10
    await eng.start()
    with pytest.raises(EngineError, match="refused the request"):
        await collect(eng, "far too long for it")


# ---- giving history back -----------------------------------------------------
async def test_restart_gives_history_back(env):
    eng = env.engine
    await eng.start()
    restored = build_history([("user", "hi"), ("assistant", "yo")])
    assert await eng.restart("NEW SYS", history=restored.text)
    assert eng.ready and len(env.starts()) == 2
    assert env.loaded() == [restored.text]
    assert env.starts()[1][-2:] == ["-sys", "NEW SYS"]
    assert await collect(eng, "still works") == "first:still works"
    _, body = env.requests()[-1]
    assert body["messages"][0]["content"] == "NEW SYS\n\n" + restored.text


async def test_restart_without_history_gives_none(env):
    eng = env.engine
    await eng.start()
    assert await eng.restart("S") is True
    assert env.received() == [] and env.loaded() == []


# ---- side jobs ---------------------------------------------------------------
async def test_oneshot_is_a_separate_quiet_request(env):
    eng = env.engine
    await eng.start()
    await collect(eng, "I use Fedora")
    env.set_learn("- Uses Fedora")
    assert await eng.oneshot("EXTRACT", prompt="Facts:") == "- Uses Fedora"
    _, body = env.requests()[-1]
    assert body["messages"] == [
        {"role": "system", "content": "EXTRACT"},
        {"role": "user", "content": "Facts:"},
    ]
    assert body["reasoning"] == "off" and body["temperature"] == 0.2 and not body.get("stream")
    assert len(eng.messages) == 2  # the chat never saw it
    assert len(env.starts()) == 1  # and the model was not loaded again


async def test_oneshot_before_the_model_is_ready(env):
    with pytest.raises(EngineError, match="still loading"):
        await env.engine.oneshot("x")


# ---- the socket --------------------------------------------------------------
async def test_the_socket_is_private_and_removed_on_stop(env):
    eng = env.engine
    await eng.start()
    folder = os.path.dirname(eng.socket_path)
    assert stat.S_IMODE(os.stat(folder).st_mode) == 0o700
    assert stat.S_ISSOCK(os.stat(eng.socket_path).st_mode)
    await eng.stop()
    assert not os.path.exists(folder)


# ---- failures ----------------------------------------------------------------
async def test_missing_binary_is_reported(env):
    env.engine.cfg.cli_bin = "definitely-not-a-binary"
    with pytest.raises(EngineError, match="not found in PATH"):
        await env.engine.start()


async def test_missing_model_is_reported(env):
    env.engine.cfg.model_path = "/nowhere/m.gguf"
    with pytest.raises(EngineError, match="model not found"):
        await env.engine.start()


def test_describe_exit():
    assert describe_exit(0) == "exited"
    assert describe_exit(3) == "exited with code 3"
    assert describe_exit(-9) == "was killed (SIGKILL), possibly out of memory"
    assert describe_exit(-11) == "crashed (SIGSEGV)"
    assert describe_exit(-15) == "was stopped by SIGTERM"
    assert describe_exit(None) == "stopped"


async def test_crash_mid_reply_is_reported_and_recoverable(env):
    eng = env.engine
    seen = []
    eng.on_exit = seen.append
    await eng.start()
    with pytest.raises(EngineError, match=r"killed \(SIGKILL\), possibly out of memory"):
        await collect(eng, "die")
    await asyncio.sleep(0.1)
    assert not eng.ready
    assert seen == ["llama server was killed (SIGKILL), possibly out of memory"]
    assert eng.exit_reason == seen[0]
    await eng.restart()
    assert eng.ready and eng.exit_reason is None
    assert await collect(eng, "hi") == "first:hi"
    await eng.stop()
    assert len(seen) == 1  # a requested stop is not a crash


async def test_crash_while_idle_is_noticed(env):
    eng = env.engine
    seen = []
    eng.on_exit = seen.append
    await eng.start()
    os.kill(eng.proc.pid, signal.SIGSEGV)
    for _ in range(50):
        if seen:
            break
        await asyncio.sleep(0.05)
    assert seen == ["llama server crashed (SIGSEGV)"] and not eng.ready
    with pytest.raises(EngineError, match="crashed"):
        await collect(eng, "hi")  # refused with the reason, not hung
    await eng.restart()
    assert await collect(eng, "hi") == "first:hi"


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
    stderr = [
        "\x1b[0m\x1b[34m0.00.166.813\x1b[0m \x1b[31mE srv    load_model: failed to load model",
        "\x1b[0mllama_server exited with code 1",
    ]
    assert error_lines(stderr) == "srv    load_model: failed to load model"


async def test_failed_load_reports_the_servers_errors(tmp_path):
    exe = tmp_path / "badmodel"
    exe.write_text(textwrap.dedent(f"""\
        #!{sys.executable}
        import sys
        sys.stderr.write("0.00.256.180 E gguf_init_from_reader: invalid magic characters\\n")
        sys.exit(1)
        """))
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    model = tmp_path / "m.gguf"
    model.write_text("x")
    eng = LlamaServer(Config(cli_bin=str(exe), cli_subcommand="", model_path=str(model)))
    try:
        with pytest.raises(EngineError, match="exited with code 1") as err:
            await eng.start()
        assert err.value.details == "gguf_init_from_reader: invalid magic characters"
    finally:
        await eng.stop()


async def test_chatty_log_does_not_block_the_server(env):
    """The log is a pipe; it must be drained or the server would stall on a full one."""
    eng = env.engine
    await eng.start()
    assert await asyncio.wait_for(collect(eng, "chatty"), timeout=10) == "first:chatty"


# ---- in the app --------------------------------------------------------------
# ---- tools -------------------------------------------------------------------
from maia.engine import IN_CIRCLES, OUT_OF_STEPS, REMOVED, REPEATS_STOP, ToolCall, ToolDone  # noqa: E402

SPECS = [{"type": "function", "function": {"name": "run_command", "parameters": {}}}]


class Outcome:
    def __init__(self, output, summary="did it", ok=True):
        self.output, self.summary, self.ok = output, summary, ok


def with_tools(eng, answer="hello from the tool"):
    calls = []

    async def runner(call):
        calls.append(call)
        return Outcome(answer)

    eng.tools = SPECS
    eng.tool_runner = runner
    return calls


async def test_tools_loaded_during_a_turn_are_offered_at_once(env):
    eng = env.engine
    with_tools(eng)
    more = [*SPECS, {"type": "function", "function": {"name": "search_mail", "parameters": {}}}]

    async def runner(call):
        eng.tools = more
        return Outcome("loaded")
    eng.tool_runner = runner
    await eng.start()
    [p async for p in eng.ask("tool run_command {}")]
    assert [body["tools"] for _, body in env.requests() if body.get("stream")] == [SPECS, more]


async def test_a_tool_call_is_run_and_the_model_continues(env):
    eng = env.engine
    calls = with_tools(eng)
    await eng.start()
    events = [p async for p in eng.ask('tool run_command {"command": "ls -la"}')]
    texts = [e for e in events if isinstance(e, str)]
    (call,) = calls
    assert call == ToolCall("call-1", "run_command", '{"command": "ls -la"}')  # pieces joined
    assert [type(e) for e in events if not isinstance(e, str)] == [ToolCall, ToolDone]
    done = next(e for e in events if isinstance(e, ToolDone))
    assert done.summary == "did it" and done.output == "hello from the tool"
    assert "".join(texts) == f"{THINK_START}use a tool{THINK_END}saw:hello from the tool"
    assert [m["role"] for m in eng.messages] == ["user", "assistant", "tool", "assistant"]
    assert eng.messages[1]["tool_calls"][0]["function"]["name"] == "run_command"
    assert eng.messages[2] == {"role": "tool", "tool_call_id": "call-1", "content": "hello from the tool"}
    assert eng.messages[3]["content"] == "saw:hello from the tool"
    assert eng.last_timings.tokens == 7 + 4  # both rounds counted
    # The next message carries the whole exchange, tools included.
    await collect(eng, "thanks")
    _, body = env.requests()[-1]
    assert [m["role"] for m in body["messages"]] == ["user", "assistant", "tool", "assistant", "user"]
    assert body["tools"] == SPECS


async def test_without_a_runner_no_tools_are_offered(env):
    eng = env.engine
    eng.tools = SPECS  # but nothing to run them
    eng.tool_runner = None
    await eng.start()
    await collect(eng, "hi")
    assert "tools" not in env.requests()[-1][1]


def counting_tools(eng, size=0):
    """Tools whose result is different every time."""
    calls = []

    async def runner(call):
        calls.append(call)
        text = f"result {len(calls)} " + "x" * size
        return Outcome(text)

    eng.tools, eng.tool_runner = SPECS, runner
    return calls


async def test_out_of_steps_she_asks_and_can_go_on(env):
    eng = env.engine
    calls = counting_tools(eng)
    eng.cfg.max_tool_steps = 12
    await eng.start()
    out = "".join([p async for p in eng.ask("loop") if isinstance(p, str)])
    assert len(calls) == 12 and out.endswith(OUT_OF_STEPS.format(12))
    assert all("tools" in body for _, body in env.requests() if body.get("stream"))  # never asked without them
    assert eng.messages[-1] == {"role": "assistant", "content": OUT_OF_STEPS.format(12)}
    await collect(eng, "yes")
    sent = env.requests()[-1][1]["messages"]
    assert sent[-1]["content"] == "yes" and sum(m["role"] == "tool" for m in sent) == 12  # the work is still there


async def test_going_in_circles_is_stopped(env):
    eng = env.engine
    calls = with_tools(eng)  # the same result every time
    await eng.start()
    out = "".join([p async for p in eng.ask("loop") if isinstance(p, str)])
    assert len(calls) == REPEATS_STOP and out.endswith(IN_CIRCLES)
    results = [m["content"] for m in eng.messages if m["role"] == "tool"]
    assert results[1] == "hello from the tool" and "3 times in a row" in results[2]


async def test_one_long_job_makes_room_in_the_context(env):
    eng = env.engine
    calls = counting_tools(eng, size=300)
    eng.cfg.max_tool_steps, eng.cfg.context_size = 15, 2600  # characters, for the fake; room for 8 results
    await eng.start()
    out = "".join([p async for p in eng.ask("loop") if isinstance(p, str)])
    assert len(calls) == 15 and out.endswith(OUT_OF_STEPS.format(15)) and eng.trimmed
    assert eng.messages[0] == {"role": "user", "content": "loop"}  # what was asked stays
    results = [m["content"] for m in eng.messages if m["role"] == "tool"]
    assert results[0] == REMOVED and results[-1].startswith("result 15 ")


async def test_a_call_cut_off_by_a_full_context_is_tried_again(env):
    eng = env.engine
    calls = with_tools(eng)
    await eng.start()
    await eng.load_text("OLD")
    assert (await collect(eng, "cutoff")).endswith("saw:hello from the tool")
    assert [c.arguments for c in calls] == ['{"command": "ls"}'] and eng.trimmed == 1
    eng.system_prompt = "OLD"  # nothing left to drop
    eng.messages.clear()
    with pytest.raises(EngineError, match="no longer fits"):
        await collect(eng, "cutoff")
    assert calls[1:] == []


async def test_half_a_call_does_not_spoil_the_chat(env):
    eng = env.engine
    calls = with_tools(eng)
    eng.cfg.max_tokens = 5  # your own limit cut it off: more room would not help
    await eng.start()
    await eng.load_text("OLD")
    await collect(eng, "cutoff")
    assert not calls[0].whole  # the tool reports it to the model
    assert eng.messages[1]["tool_calls"][0]["function"]["arguments"] == "{}"


async def test_stopping_during_a_tool_leaves_a_valid_conversation(env):
    eng = env.engine
    started = asyncio.Event()

    async def runner(call):
        started.set()
        await asyncio.sleep(30)

    eng.tools, eng.tool_runner = SPECS, runner
    await eng.start()

    async def consume():
        async for _ in eng.ask('tool run_command {"command": "ls"}'):
            pass

    task = asyncio.create_task(consume())
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert [m["role"] for m in eng.messages] == ["user", "assistant", "tool", "assistant"]
    assert eng.messages[2]["content"] == "Stopped by the user."
    eng.tool_runner = None
    assert await collect(eng, "next") == "first:next"  # and the next turn works


async def test_regenerate_drops_the_tool_calls_too(env):
    eng = env.engine
    with_tools(eng)
    await eng.start()
    [p async for p in eng.ask('tool run_command {"command": "ls"}')]
    [p async for p in eng.regenerate()]
    assert [m["role"] for m in eng.messages] == ["user", "assistant", "tool", "assistant"]


async def test_trimming_drops_whole_exchanges_with_their_tools(env):
    eng = env.engine
    with_tools(eng, answer="x" * 30)
    eng.cfg.context_size = 200
    await eng.start()
    [p async for p in eng.ask('tool run_command {"command": "ls"}')]
    [p async for p in eng.ask('tool run_command {"command": "pwd"}')]
    [p async for p in eng.ask('tool run_command {"command": "id"}')]
    assert eng.trimmed >= 1
    assert eng.messages[0]["role"] == "user"  # never starts mid-exchange


@pytest.mark.skipif(not shutil.which("setpriv"), reason="needs setpriv")
def test_the_server_ends_with_a_core_that_is_killed(tmp_path):
    script = (
        "import asyncio, os, sys; from pathlib import Path; from fake_env import Env\n"
        "async def main():\n"
        "    env = Env(Path(sys.argv[1])); await env.engine.start()\n"
        "    print(env.engine.proc.pid, flush=True); os.kill(os.getpid(), 9)\n"
        "asyncio.run(main())")
    here = Path(__file__).parent
    done = subprocess.run([sys.executable, "-c", script, str(tmp_path)], capture_output=True, text=True, timeout=30,
                          env={**os.environ, "PYTHONPATH": f"{here}:{here.parent}"})
    pid = int(done.stdout)

    def running():
        try:
            return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
        except OSError:
            return False
    for _ in range(100):
        if not running():
            return
        time.sleep(0.05)
    os.kill(pid, 9)
    pytest.fail("the server outlived the core")
