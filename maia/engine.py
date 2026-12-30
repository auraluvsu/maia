"""Drives a private `llama server` and talks to it over HTTP on a Unix socket.

Maia starts the server itself (``llama server --no-webui``), bound to a socket file in
a directory only you can open, so there is no network port and no browser page. Chat
goes through the OpenAI-style ``/v1/chat/completions`` endpoint, streamed. Maia keeps
the conversation (the message list) and sends it with every request; the server keeps
what it has already read in its cache, so only the new part is processed each turn.

Side jobs (memory suggestions, chat summaries) are separate requests to the same server,
in its second slot, so the model is never loaded twice and the chat is never touched.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import os
import re
import shutil
import signal
import tempfile
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import httpx

from .config import Config
from .models import args_for

# The model's thinking is streamed separately by the server. The app's thinking
# parser (thinking.py) reads it between these markers, as llama cli used to print it.
THINK_START = "[Start thinking]\n"
THINK_END = "\n[End thinking]\n\n"

SLOTS = 2  # the chat, and one side job at a time
LOAD_TIMEOUT = 300  # seconds to wait for the model to load


class EngineError(Exception):
    def __init__(self, message: str, details: str = "") -> None:
        super().__init__(message)
        self.details = details  # e.g. llama server's last error lines, for a crash report


# A llama.cpp log line: "0.00.256.180 E gguf_init_from_reader: ..." (time, level, text).
_LOG_LINE = re.compile(r"^[\d.]+ ([A-Z]) +(.*)$")
# llama.cpp colours its log.
_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def error_lines(stderr: list[str], limit: int = 8) -> str:
    """The error lines from the end of llama server's log, without timestamps.

    Falls back to the last few lines when none are marked as errors.
    """
    stderr = [_ANSI.sub("", line) for line in stderr]
    errors = []
    for line in stderr:
        if (m := _LOG_LINE.match(line.strip())) and m.group(1) == "E":
            if m.group(2) not in errors:
                errors.append(m.group(2))
    if not errors:
        errors = [line.strip() for line in stderr if line.strip()][-3:]
    return "\n".join(errors[-limit:])


def server_program(cfg: Config) -> list[str]:
    """``llama server``, or ``llama-server`` beside an older build's ``llama-cli``."""
    if cfg.cli_subcommand:
        return [cfg.cli_bin, "server"]
    head, name = os.path.split(cfg.cli_bin)
    return [os.path.join(head, name.replace("llama-cli", "llama-server"))]


# The context at 8 bits instead of 16: 544 MB instead of 1 GB for Qwen3.5 9B at 32k. Measured on
# that model, the answers change no more than they do with another batch size. Needs flash attention.
CACHE_ARGS = ["-fa", "on", "-ctk", "q8_0", "-ctv", "q8_0"]


def build_command(cfg: Config, socket_path: str) -> list[str]:
    """The server's command line. Per-message settings (temperature, length) go with
    each request instead. ``cli_args`` come next, then the loaded model's own ``args``
    from ``[models]``, so the most specific flag wins."""
    cmd = server_program(cfg)
    cmd += ["-m", os.path.expanduser(cfg.model_path), "--no-webui", "--host", socket_path]
    cmd += ["-np", str(SLOTS), "-kvu"]  # the slots share one context pool
    if cfg.context_size:
        cmd += ["-c", str(cfg.context_size)]
    cmd += CACHE_ARGS
    if cfg.low_vram:
        cmd.append("-nkvo")  # the context lives in system RAM instead of VRAM
    if cfg.reasoning:
        cmd += ["-rea", cfg.reasoning]
    return cmd + list(cfg.cli_args) + args_for(cfg.model_path, cfg.models)


def describe_exit(code: int | None) -> str:
    """Say in words how a process ended, from its asyncio return code."""
    if code is None:
        return "stopped"
    if code < 0:
        try:
            name = signal.Signals(-code).name
        except ValueError:
            name = f"signal {-code}"
        if -code == signal.SIGKILL:
            return f"was killed ({name}), possibly out of memory"
        if -code in (signal.SIGSEGV, signal.SIGBUS, signal.SIGABRT, signal.SIGILL, signal.SIGFPE):
            return f"crashed ({name})"
        return f"was stopped by {name}"
    return "exited" if code == 0 else f"exited with code {code}"


@dataclass(frozen=True)
class Timings:
    """What the server reports about one reply."""

    prompt_tps: float  # tokens per second reading the prompt
    generation_tps: float  # tokens per second writing the reply
    tokens: int | None = None  # tokens in the reply


# What she says when a turn is ended for her. "Yes" then goes on where it stopped: the work so
# far is in the conversation. (Asking the model for a last answer without its tools made it write
# out the tool call it wanted, as text.)
OUT_OF_STEPS = "I've used all {} steps I get for one message, and I'm not finished. Shall I carry on?"
IN_CIRCLES = "I keep getting the same result from the same step, so I've stopped. How would you like me to go on?"
REPEATS_WARN, REPEATS_STOP = 3, 5  # the same call with the same result, in a row
REPEATED = "\n\n(You have now done exactly this {} times in a row, with the same result. Do something else, or answer.)"
# In place of an old tool result, when one long job fills the context.
REMOVED = "(This result was removed to save space. Use the tool again if you still need it.)"
KEEP_RESULTS = 3  # the newest ones stay


@dataclass(frozen=True)
class ToolCall:
    """The model asking to use a tool; ``arguments`` is its JSON text."""

    id: str
    name: str
    arguments: str

    @property
    def whole(self) -> bool:
        """Whether the arguments are a JSON object, not something cut off halfway."""
        try:
            return isinstance(json.loads(self.arguments or "{}"), dict)
        except ValueError:
            return False

    def as_message(self) -> dict:
        # The server refuses the whole conversation, for good, if one call in it is not JSON.
        return {"id": self.id, "type": "function",
                "function": {"name": self.name, "arguments": self.arguments if self.whole else "{}"}}


@dataclass(frozen=True)
class ToolDone:
    """A tool call that has run: a line for the chat, and what the model was given."""

    call: ToolCall
    summary: str
    output: str
    ok: bool


class ToolOutcome(Protocol):
    output: str
    summary: str
    ok: bool


@dataclass
class _TurnState:
    """What one reply has streamed so far, across its tool-call rounds."""

    sent: float
    first: float | None = None
    last: float | None = None
    answer: str = ""  # the reply's text, across rounds
    round_text: str = ""  # the text of the current round
    thinking: str = "no"  # "no", "open" (shown so far) or "closed" (the answer began)
    calls: list = field(default_factory=list)
    cut: bool = False  # the round ended for lack of room, not because the model was done
    tokens: int = 0

    def text_piece(self, reasoning: str | None, content: str | None) -> str:
        piece = ""
        if reasoning and self.thinking != "closed":
            if self.thinking == "no":
                self.thinking = "open"
                piece += THINK_START
            piece += reasoning
        if content:
            if self.thinking == "open":
                self.thinking = "closed"
                piece += THINK_END
            if self.answer and not self.round_text:  # a new round after a tool call
                content = "\n\n" + content.lstrip("\n")
            self.round_text += content
            self.answer += content
            piece += content
        return piece


def parse_timings(data: dict) -> Timings | None:
    t = data.get("timings")
    if not isinstance(t, dict):
        return None
    return Timings(
        float(t.get("prompt_per_second") or 0),
        float(t.get("predicted_per_second") or 0),
        int(t["predicted_n"]) if "predicted_n" in t else None,
    )


def sse_data(line: str) -> dict | None:
    """The JSON of one ``data: {...}`` line of a server-sent event stream."""
    if not line.startswith("data: "):
        return None
    body = line[6:].strip()
    if body == "[DONE]":
        return None
    try:
        data = json.loads(body)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


class LlamaServer:
    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self.proc: asyncio.subprocess.Process | None = None
        self.ready = False
        # Overrides cfg.system_prompt when set (the app adds memories to it).
        self.system_prompt: str | None = None
        # Earlier conversation given back after a reload (see history.py).
        self.history = ""
        self.messages: list[dict] = []  # the conversation, without the system message
        self.trimmed = 0  # times old messages were dropped to fit the context
        # Tool definitions sent with each message, and what runs a call (the app sets
        # both; without them the model has no tools).
        self.tools: list[dict] | None = None
        self.tool_runner: Callable[[ToolCall], Awaitable[ToolOutcome]] | None = None
        # Called while the model writes a tool call: its name and its arguments so far.
        self.on_tool_writing: Callable[[str, str], None] | None = None
        # Set when the server ends without being asked to: a sentence saying how.
        self.exit_reason: str | None = None
        # Called with exit_reason when that happens (the app shows it).
        self.on_exit: Callable[[str], None] | None = None
        self.exit_details = ""  # the server's last error lines when it ended on its own
        self.last_timings: Timings | None = None  # of the last finished reply
        # Seconds from sending to the first and to the last output of that reply.
        self.last_times: tuple[float, float] | None = None
        self._dir: str | None = None  # private directory holding the socket
        self._client: httpx.AsyncClient | None = None
        self._response: httpx.Response | None = None  # the reply being streamed
        self._watcher: asyncio.Task | None = None
        self._stderr: deque[str] = deque(maxlen=60)
        self._drain: asyncio.Task | None = None

    # ---- lifecycle ----------------------------------------------------
    def check(self) -> str | None:
        program = server_program(self.cfg)[0]
        if shutil.which(program) is None:
            return f"'{program}' not found in PATH"
        if not Path(os.path.expanduser(self.cfg.model_path)).exists():
            return f"model not found: {self.cfg.model_path}"
        return None

    @property
    def socket_path(self) -> str | None:
        return os.path.join(self._dir, "llama.sock") if self._dir else None

    async def start(self) -> None:
        """Start the server, wait for the model to load, and read the system prompt."""
        if err := self.check():
            raise EngineError(err)
        self._dir = tempfile.mkdtemp(prefix="maia-")  # mode 0700: only you can connect
        sock = self.socket_path
        # Without this, a core that is killed outright would leave the server holding its VRAM.
        tied = ["setpriv", "--pdeathsig", "KILL", "--"] if shutil.which("setpriv") else []
        self.proc = await asyncio.create_subprocess_exec(
            *tied, *build_command(self.cfg, sock),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,  # its log, kept for crash reports
            start_new_session=True,
        )
        self.exit_reason = None
        self.exit_details = ""
        self._stderr = deque(maxlen=60)
        self._drain = asyncio.create_task(self._drain_stderr(self.proc.stderr, self._stderr))
        self._watcher = asyncio.create_task(self._watch(self.proc))
        self._client = httpx.AsyncClient(
            transport=httpx.AsyncHTTPTransport(uds=sock),
            base_url="http://maia",
            timeout=httpx.Timeout(None, connect=5),
        )
        await self._wait_until_loaded()
        await self._prime()
        self.ready = True

    async def _wait_until_loaded(self) -> None:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + LOAD_TIMEOUT
        while loop.time() < deadline:
            if self.proc is None or self.proc.returncode is not None:
                raise await self._exited()
            try:
                r = await self._client.get("/health")  # 503 while loading
                if r.status_code == 200:
                    return
            except httpx.TransportError:
                pass  # not listening yet
            await asyncio.sleep(0.1)
        raise EngineError("timed out waiting for llama server")

    async def _watch(self, proc: asyncio.subprocess.Process) -> None:
        """Notice the server ending on its own (crash, OOM kill, kill -9)."""
        code = await proc.wait()
        if proc is not self.proc:  # stop() is shutting it down on purpose
            return
        self.ready = False
        self.exit_details = await self._last_errors()
        self.exit_reason = f"llama server {describe_exit(code)}"
        if self.on_exit is not None:
            self.on_exit(self.exit_reason)

    @staticmethod
    async def _drain_stderr(stream: asyncio.StreamReader | None, into: deque[str]) -> None:
        """Keep reading the log (a full pipe would block the server); keep the last lines."""
        if stream is None:
            return
        while line := await stream.readline():
            into.append(line.decode("utf-8", "replace").rstrip("\n"))

    async def _last_errors(self) -> str:
        """The server's last error lines, once its log has been read to the end."""
        if self._drain is not None:
            try:
                await asyncio.wait_for(asyncio.shield(self._drain), timeout=1)
            except asyncio.TimeoutError:
                pass
        return error_lines(list(self._stderr))

    async def _exited(self) -> EngineError:
        """The error for a request that failed: says how the server ended, if it did."""
        if self.proc is not None:
            try:
                await asyncio.wait_for(asyncio.shield(self.proc.wait()), timeout=2)
            except asyncio.TimeoutError:
                pass
            if self.proc.returncode is not None:
                return EngineError(
                    f"llama server {describe_exit(self.proc.returncode)}",
                    await self._last_errors(),
                )
        return EngineError("lost the connection to llama server")

    async def stop(self) -> None:
        self.ready = False
        proc, self.proc = self.proc, None  # the exit watcher ignores an old process
        await self._close_response()
        if self._client is not None:
            await self._client.aclose()
            self._client = None
        if proc and proc.returncode is None:
            proc.send_signal(signal.SIGTERM)
            try:
                await asyncio.wait_for(proc.wait(), timeout=5)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
        if self._drain is not None:
            self._drain.cancel()  # don't wait on a pipe something else may hold open
        for task in (self._watcher, self._drain):
            if task is not None:
                await asyncio.gather(task, return_exceptions=True)
        self._watcher = self._drain = None
        if self._dir is not None:
            shutil.rmtree(self._dir, ignore_errors=True)
            self._dir = None

    async def restart(self, system_prompt: str | None = None, history: str = "") -> bool:
        """Restart the server (new settings or model), optionally with a new system prompt.

        The conversation starts again from ``history`` (a transcript, see history.py), if
        given. Returns whether the model read it (True when there was nothing to give).
        """
        await self.stop()
        self.messages = []
        self.history = history
        if system_prompt is not None:
            self.system_prompt = system_prompt
        await self.start()
        return True

    async def load_text(self, text: str) -> bool:
        """Give the model ``text`` (an earlier conversation) as background, with no reply."""
        self.history = text
        await self._prime()
        return True

    async def clear(self) -> None:
        """Forget the conversation, including any history given back."""
        await self.interrupt()
        self.messages = []
        self.history = ""

    # ---- requests -----------------------------------------------------
    def _system(self) -> str:
        system = self.cfg.system_prompt if self.system_prompt is None else self.system_prompt
        return "\n\n".join(part for part in (system, self.history) if part)

    def _with_system(self, messages: list[dict]) -> list[dict]:
        system = self._system()
        return ([{"role": "system", "content": system}] if system else []) + messages

    def _request(self, messages: list[dict], **extra) -> dict:
        body: dict = {"messages": messages}
        if self.cfg.temperature is not None:
            body["temperature"] = self.cfg.temperature
        if self.cfg.max_tokens is not None:
            body["max_tokens"] = self.cfg.max_tokens
        body.update(extra)
        return body

    def _need_client(self) -> httpx.AsyncClient:
        if self._client is None or self.proc is None or self.proc.returncode is not None:
            raise EngineError(self.exit_reason or "llama server is not running", self.exit_details)
        return self._client

    async def _post(self, body: dict) -> dict:
        try:
            r = await self._need_client().post("/v1/chat/completions", json=body)
        except httpx.TransportError:
            raise await self._exited() from None
        if r.status_code != 200:
            raise EngineError(f"llama server refused the request ({r.status_code})", r.text[:500])
        return r.json()

    async def _prime(self) -> None:
        """Have the server read the system prompt (and history) now, not on the first
        message: it lands in the cache, so the first reply starts as fast as the rest."""
        if not self._system():
            return
        await self._post(
            {"messages": self._with_system([{"role": "user", "content": "Hello"}]),
             "max_tokens": 1, "temperature": 0}
        )

    async def oneshot(self, system: str, prompt: str = "Facts:", timeout: float = 240) -> str:
        """Ask the model one separate question and return its answer.

        A side job: its own request with its own messages, so the chat never sees it.
        Thinking is off and the temperature low; these are extraction tasks.
        """
        if not self.ready:
            raise EngineError(self.exit_reason or "model is still loading", self.exit_details)
        body = {
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            "temperature": 0.2,
            "max_tokens": 300,
            "reasoning": "off",
            "chat_template_kwargs": {"enable_thinking": False},
        }
        try:
            data = await asyncio.wait_for(self._post(body), timeout=timeout)
        except asyncio.TimeoutError:
            raise EngineError("timed out waiting for llama server") from None
        try:
            return (data["choices"][0]["message"].get("content") or "").strip()
        except (KeyError, IndexError, TypeError):
            raise EngineError("llama server gave no answer") from None

    async def read_ahead(self) -> None:
        """Have the server read the instructions and tools now, so the first reply doesn't wait for it."""
        body = self._request(self._with_system([{"role": "user", "content": "Hi."}]), max_tokens=1)
        if self.tools:
            body["tools"] = self.tools
        try:
            await self._post(body)
        except EngineError:
            pass  # only a head start

    # ---- chat ---------------------------------------------------------
    def ask(self, text: str) -> AsyncIterator[str | ToolCall | ToolDone]:
        """Send one user message and stream the reply."""
        if self.messages and self.messages[-1]["role"] == "user":
            self.messages.pop()  # a message that never got a reply (the turn failed)
        self.messages.append({"role": "user", "content": text})
        return self._turn()

    def regenerate(self) -> AsyncIterator[str | ToolCall | ToolDone]:
        """Drop the last reply (and the tool calls it made) and stream a new one."""
        while self.messages and self.messages[-1]["role"] != "user":
            self.messages.pop()
        return self._turn()

    async def _turn(self) -> AsyncIterator[str | ToolCall | ToolDone]:
        """Stream the reply to the conversation so far; keep it in the conversation.

        Yields text, and ToolCall / ToolDone around each tool the model uses: the
        engine runs it through ``tool_runner``, gives the model the result and lets it
        continue, for up to ``cfg.max_tool_steps`` rounds; then it says so and asks whether
        to go on, as it does when the model keeps repeating one call. Thinking is yielded
        between THINK_START and THINK_END before the answer; thinking that comes after the answer has started is not shown. If
        the reply is stopped (interrupt()), what had arrived is kept as the reply.
        """
        if not self.ready:
            raise EngineError(self.exit_reason or "model is still loading", self.exit_details)
        await self.interrupt()  # a previous turn abandoned without it
        self.last_timings = None
        self.last_times = None
        loop = asyncio.get_running_loop()
        state = _TurnState(sent=loop.time())
        try:
            steps, same, before = 0, 0, None
            while True:
                # Looked up each time: a tool may have loaded more of them.
                async for piece in self._round(state, self.tools if self.tools and self.tool_runner else None):
                    yield piece
                if state.cut and self.cfg.max_tokens is None and any(not c.whole for c in state.calls):
                    # The context filled up while it wrote a call: make room and let it try again.
                    if not self._trim():
                        raise EngineError("this job no longer fits in the model's context",
                                          "Start a new chat, or raise context_size.")
                    state.calls = []
                    continue
                if not state.calls:
                    break
                self.messages.append({
                    "role": "assistant",
                    "content": state.round_text,
                    "tool_calls": [c.as_message() for c in state.calls],
                })
                calls, state.calls = state.calls, []
                for call in calls:
                    yield call
                    result = await self.tool_runner(call)
                    now = (call.name, call.arguments, result.output)
                    same, before = (same + 1 if now == before else 1), now
                    note = REPEATED.format(same) if same >= REPEATS_WARN else ""
                    self.messages.append(
                        {"role": "tool", "tool_call_id": call.id, "content": result.output + note}
                    )
                    yield ToolDone(call, result.summary, result.output, result.ok)
                steps += 1
                most = max(1, self.cfg.max_tool_steps)
                if same >= REPEATS_STOP or steps >= most:
                    state.round_text = ""
                    yield state.text_piece(None, IN_CIRCLES if same >= REPEATS_STOP else OUT_OF_STEPS.format(most))
                    break
        finally:
            self._finish_turn(state.answer)
        if state.thinking == "open":
            yield THINK_END.rstrip("\n")
        if state.first is not None:
            self.last_times = (state.first - state.sent, state.last - state.sent)
        if self.last_timings is not None and state.tokens:
            self.last_timings = dataclasses.replace(self.last_timings, tokens=state.tokens)

    async def _round(self, state: _TurnState, tools: list | None) -> AsyncIterator[str]:
        """One request: stream its text, and collect any tool calls into ``state``."""
        client = self._need_client()
        loop = asyncio.get_running_loop()
        state.round_text, state.cut = "", False
        while True:
            body = self._request(self._with_system(self.messages), stream=True)
            if tools:
                body["tools"] = tools
            try:
                request = client.build_request("POST", "/v1/chat/completions", json=body)
                response = await client.send(request, stream=True)
            except httpx.TransportError:
                raise await self._exited() from None
            if response.status_code == 200:
                break
            detail = (await response.aread()).decode("utf-8", "replace")[:500]
            await response.aclose()
            if not ("exceed_context_size" in detail and self._trim()):
                raise EngineError(
                    f"llama server refused the request ({response.status_code})", detail
                )
        self._response = response
        partial: dict[int, dict] = {}  # tool calls arrive in pieces, by index
        try:
            done = False  # the stream's own end; without it the server went away
            async for line in response.aiter_lines():
                if line.startswith("data: [DONE]"):
                    done = True
                data = sse_data(line)
                if data is None:
                    continue
                if timings := parse_timings(data):
                    self.last_timings = timings
                    state.tokens += timings.tokens or 0
                choices = data.get("choices") or []
                if choices and choices[0].get("finish_reason"):
                    done = True
                    state.cut = choices[0]["finish_reason"] == "length"
                delta = (choices[0].get("delta") or {}) if choices else {}
                for tc in delta.get("tool_calls") or []:
                    slot = partial.setdefault(tc.get("index", 0), {"id": "", "name": "", "arguments": ""})
                    slot["id"] = tc.get("id") or slot["id"]
                    fn = tc.get("function") or {}
                    slot["name"] += fn.get("name") or ""
                    slot["arguments"] += fn.get("arguments") or ""
                    if self.on_tool_writing is not None:
                        self.on_tool_writing(slot["name"], slot["arguments"])
                piece = state.text_piece(delta.get("reasoning_content"), delta.get("content"))
                if piece:
                    state.last = loop.time()
                    if state.first is None:
                        state.first = state.last
                    yield piece
            if not done:
                if self._response is None:  # interrupt() closed it
                    return
                raise await self._exited()
        except (httpx.TransportError, httpx.StreamError):
            if self._response is None:  # interrupt() closed it: the reply was stopped
                return
            raise await self._exited() from None
        finally:
            if self._response is response:
                self._response = None
            await response.aclose()
        state.calls = [
            ToolCall(slot["id"] or f"call_{i}", slot["name"], slot["arguments"])
            for i, slot in sorted(partial.items()) if slot["name"]
        ]

    def _trim(self) -> bool:
        """Make room when the conversation no longer fits the context: drop the history
        given back after a reload, else the oldest exchange (with its tool calls), else the
        older tool results of this one. False when nothing is left to drop."""
        if self.history:
            self.history = ""
        else:
            users = [i for i, m in enumerate(self.messages) if m["role"] == "user"]
            if len(users) >= 2:
                del self.messages[: users[1]]
            else:
                results = [m for m in self.messages if m["role"] == "tool"]
                old = [m for m in results[:-KEEP_RESULTS] if len(m["content"]) > len(REMOVED)]
                if not old:
                    return False
                for m in old:
                    m["content"] = REMOVED
        self.trimmed += 1
        return True

    def _finish_turn(self, answer: str) -> None:
        """Leave the conversation valid however the turn ended: every tool call has a
        result, and the turn ends with the reply (possibly partial or empty)."""
        if not self.messages:
            return
        answered = {m.get("tool_call_id") for m in self.messages if m["role"] == "tool"}
        last_calls = next(
            (m for m in reversed(self.messages) if m["role"] == "assistant"), {}
        ).get("tool_calls") or []
        for c in last_calls:
            if c["id"] not in answered:
                self.messages.append(
                    {"role": "tool", "tool_call_id": c["id"], "content": "Stopped by the user."}
                )
        if self.messages[-1]["role"] in ("user", "tool"):
            self.messages.append({"role": "assistant", "content": answer})

    async def _close_response(self) -> None:
        response, self._response = self._response, None
        if response is not None:
            await response.aclose()

    async def interrupt(self) -> None:
        """Stop an in-flight reply. Closing the stream makes the server stop generating.

        Must be called by whoever abandons an ask() stream early; cancelling the
        consumer does not reach the generator while it is suspended at a yield.
        """
        await self._close_response()
