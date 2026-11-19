"""Drives `llama cli` as a subprocess over a pseudo-terminal.

Protocol (observed with `llama cli --simple-io`): the program prints "> " when it
is waiting for input; a reply streams as plain text and ends with "\\n\\n> ".
`llama cli` keeps the conversation history itself.
"""

from __future__ import annotations

import asyncio
import codecs
import os
import platform
import pty
import re
import shutil
import signal
import tempfile
import tty
from collections import deque
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from pathlib import Path

from .config import Config

PROMPT = "\n> "  # appears at the end of output when llama cli awaits input
END = "\n\n> "  # reply text ends right before this
IDLE = 0.35  # seconds of silence after PROMPT before we trust it's the real prompt

# The read(2) syscall number, by machine, for reading /proc/<pid>/syscall.
READ_SYSCALL = {"x86_64": 0, "amd64": 0, "aarch64": 63, "arm64": 63, "riscv64": 63}


class EngineError(Exception):
    def __init__(self, message: str, details: str = "") -> None:
        super().__init__(message)
        self.details = details  # e.g. llama cli's last error lines, for a crash report


# A llama.cpp log line: "0.00.256.180 E gguf_init_from_reader: ..." (time, level, text).
_LOG_LINE = re.compile(r"^[\d.]+ ([A-Z]) +(.*)$")
# llama.cpp colours its log even with "-co off" (that flag is for the chat output).
_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def error_lines(stderr: list[str], limit: int = 8) -> str:
    """The error lines from the end of llama cli's stderr, without timestamps.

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


def build_command(cfg: Config, system_prompt: str | None = None) -> list[str]:
    """``system_prompt`` replaces the configured one (used to add memories)."""
    if system_prompt is None:
        system_prompt = cfg.system_prompt
    cmd = [cfg.cli_bin]
    if cfg.cli_subcommand:
        cmd.append(cfg.cli_subcommand)
    # Timings stay on: llama cli ends each reply with a speed line, which _turn reads
    # into last_timings and keeps out of the reply text.
    cmd += ["-m", os.path.expanduser(cfg.model_path), "--simple-io", "-co", "off"]
    if system_prompt:
        cmd += ["-sys", system_prompt]
    if cfg.temperature is not None:
        cmd += ["--temp", str(cfg.temperature)]
    if cfg.reasoning:
        cmd += ["-rea", cfg.reasoning]
    if cfg.max_tokens is not None:
        cmd += ["-n", str(cfg.max_tokens)]
    return cmd + list(cfg.cli_args)


def build_oneshot_command(cfg: Config, system: str, prompt: str) -> list[str]:
    """One question to a fresh llama cli that answers and exits (``-st``).

    Used for side jobs such as memory suggestions, so the live chat is never touched.
    Thinking is off and the temperature low: these are extraction tasks.
    """
    cmd = [cfg.cli_bin]
    if cfg.cli_subcommand:
        cmd.append(cfg.cli_subcommand)
    cmd += ["-m", os.path.expanduser(cfg.model_path), "--simple-io", "--no-show-timings", "-co", "off"]
    cmd += ["-sys", system, "-rea", "off", "--temp", "0.2", "-n", "300", "-st", "-p", prompt]
    return cmd + list(cfg.cli_args)


def parse_oneshot(raw: str, prompt: str) -> str:
    """The answer inside a ``-st`` run: after the echoed ``> <prompt>`` line, before ``Exiting...``."""
    marker = f"\n> {prompt}\n"
    at = raw.find(marker)
    if at < 0:
        raise EngineError("llama cli gave no answer")
    answer = raw[at + len(marker):]
    if (end := answer.rfind("Exiting...")) >= 0:
        answer = answer[:end]
    return answer.strip()


def encode_prompt(text: str) -> bytes:
    """llama cli submits on newline; a trailing backslash continues the line.

    llama cli treats input *starting with* ``/exit``, ``/clear``, ``/regen``,
    ``/read`` or ``/glob`` as its own command (even ``/exit now please``). A user
    message must never be able to do that, so a leading ``/`` gets a space in front,
    which makes llama cli treat the line as ordinary text. Only the engine's own
    ``clear()`` and ``regenerate()`` send real commands, and they bypass this.
    """
    lines = text.strip().splitlines() or [""]
    if lines[0].startswith("/"):
        lines[0] = " " + lines[0]
    return ("\\\n".join(lines) + "\n").encode()


def parse_syscall(line: str, read_nr: int) -> bool | None:
    """Whether a ``/proc/<pid>/syscall`` line shows a blocking ``read`` on fd 0.

    The line is ``<nr> <arg0> ...`` while blocked in a syscall, ``running`` while on a
    CPU, and ``-1 ...`` while blocked outside one. Returns None if it can't be read.
    """
    fields = line.split()
    if not fields:
        return None
    if fields[0] == "running":
        return False
    try:
        nr = int(fields[0])
        fd = int(fields[1], 16) if len(fields) > 1 else -1
    except ValueError:
        return None
    return nr == read_nr and fd == 0


def waiting_on_stdin(pid: int) -> bool | None:
    """Whether the main thread of ``pid`` is blocked reading its stdin.

    That is how ``llama cli`` waits at its prompt; while generating, its main thread
    polls instead (checked against the real binary). None means the state could not
    be read (not Linux, unknown machine, no permission, process gone), so the caller
    falls back to timing alone.
    """
    read_nr = READ_SYSCALL.get(platform.machine().lower())
    if read_nr is None:
        return None
    try:
        with open(f"/proc/{pid}/syscall") as f:
            return parse_syscall(f.read(), read_nr)
    except OSError:
        return None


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


TIMINGS = "\n\n[ Prompt: "  # starts llama cli's speed line after a reply
_TIMINGS_LINE = re.compile(
    r"\n*\[ Prompt: ([\d.]+) t/s \| Generation: ([\d.]+) t/s \]\s*$"
)


@dataclass(frozen=True)
class Timings:
    """Speeds llama cli reports for one reply."""

    prompt_tps: float  # tokens per second reading the prompt
    generation_tps: float  # tokens per second writing the reply


def split_timings(reply: str) -> tuple[str, Timings | None]:
    """Separate a finished reply from llama cli's trailing speed line, if it has one."""
    m = _TIMINGS_LINE.search(reply)
    if m is None:
        return reply, None
    return reply[: m.start()].rstrip("\n"), Timings(float(m.group(1)), float(m.group(2)))


def _partial_suffix(buf: str, marker: str) -> int:
    """Length of the longest end of ``buf`` that could be the start of ``marker``."""
    for k in range(min(len(marker) - 1, len(buf)), 0, -1):
        if buf.endswith(marker[:k]):
            return k
    return 0


def split_reply(buf: str) -> str:
    """Strip the trailing prompt marker from a finished reply."""
    if buf == PROMPT[1:]:  # empty reply: just the "> " prompt
        return ""
    return buf.removesuffix(END).removesuffix(PROMPT).rstrip("\n")


class LlamaCli:
    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self.proc: asyncio.subprocess.Process | None = None
        self._master: int | None = None
        self._q: asyncio.Queue[str | None] = asyncio.Queue()
        self._dec = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self.ready = False
        self._busy = False  # a turn is in flight (generation may be running)
        # Overrides cfg.system_prompt when set (the app adds memories to it).
        self.system_prompt: str | None = None
        # Set when llama cli ends without being asked to: a sentence saying how.
        self.exit_reason: str | None = None
        # Called with exit_reason when that happens (the app shows it).
        self.on_exit: Callable[[str], None] | None = None
        self.exit_details = ""  # llama cli's last error lines when it ended on its own
        self.last_timings: Timings | None = None  # speeds of the last finished reply
        # Seconds from sending to the first and to the last output of that reply
        # (the last before the end-of-turn wait, which is not the model's time).
        self.last_times: tuple[float, float] | None = None
        self._watcher: asyncio.Task | None = None
        self._stderr: deque[str] = deque(maxlen=60)
        self._drain: asyncio.Task | None = None

    # ---- lifecycle ----------------------------------------------------
    def check(self) -> str | None:
        if shutil.which(self.cfg.cli_bin) is None:
            return f"'{self.cfg.cli_bin}' not found in PATH"
        if not Path(os.path.expanduser(self.cfg.model_path)).exists():
            return f"model not found: {self.cfg.model_path}"
        return None

    async def start(self) -> None:
        """Launch llama cli and wait until it shows its first prompt."""
        if err := self.check():
            raise EngineError(err)
        master, slave = pty.openpty()
        tty.setraw(slave)  # no echo, no CR/LF translation, no signal chars
        self._master = master
        self.proc = await asyncio.create_subprocess_exec(
            *build_command(self.cfg, self.system_prompt),
            stdin=slave,
            stdout=slave,
            stderr=asyncio.subprocess.PIPE,  # kept for crash reports
            start_new_session=True,
        )
        os.close(slave)
        self.exit_reason = None
        self.exit_details = ""
        self._stderr = deque(maxlen=60)
        self._drain = asyncio.create_task(self._drain_stderr(self.proc.stderr, self._stderr))
        self._watcher = asyncio.create_task(self._watch(self.proc))
        asyncio.get_running_loop().add_reader(master, self._on_readable)
        await self._read_until_prompt(timeout=300)
        self.ready = True

    async def _watch(self, proc: asyncio.subprocess.Process) -> None:
        """Notice llama cli ending on its own (crash, OOM kill, kill -9)."""
        code = await proc.wait()
        if proc is not self.proc:  # stop() is shutting it down on purpose
            return
        self.ready = False
        self._busy = False
        self.exit_details = await self._last_errors()
        self.exit_reason = f"llama cli {describe_exit(code)}"
        if self.on_exit is not None:
            self.on_exit(self.exit_reason)

    @staticmethod
    async def _drain_stderr(stream: asyncio.StreamReader | None, into: deque[str]) -> None:
        """Keep reading stderr (a full pipe would block llama cli); keep the last lines."""
        if stream is None:
            return
        while line := await stream.readline():
            into.append(line.decode("utf-8", "replace").rstrip("\n"))

    async def _last_errors(self) -> str:
        """llama cli's last error lines, once its stderr has been read to the end."""
        if self._drain is not None:
            try:
                await asyncio.wait_for(asyncio.shield(self._drain), timeout=1)
            except asyncio.TimeoutError:
                pass
        return error_lines(list(self._stderr))

    async def _exited(self) -> EngineError:
        """The error to raise once llama cli's output has ended: says how it ended."""
        if self.proc is not None:
            try:
                await asyncio.wait_for(asyncio.shield(self.proc.wait()), timeout=2)
            except asyncio.TimeoutError:
                pass
            if self.proc.returncode is not None:
                return EngineError(
                    f"llama cli {describe_exit(self.proc.returncode)}",
                    await self._last_errors(),
                )
        return EngineError("llama cli exited unexpectedly")

    async def stop(self) -> None:
        self.ready = False
        proc, self.proc = self.proc, None  # the exit watcher ignores an old process
        if self._master is not None:
            try:
                asyncio.get_running_loop().remove_reader(self._master)
            except Exception:
                pass
        if proc and proc.returncode is None:
            proc.send_signal(signal.SIGTERM)
            try:
                await asyncio.wait_for(proc.wait(), timeout=5)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
        if self._master is not None:
            try:
                os.close(self._master)
            except OSError:
                pass
            self._master = None
        if self._drain is not None:
            self._drain.cancel()  # don't wait on a pipe something else may hold open
        for task in (self._watcher, self._drain):
            if task is not None:
                await asyncio.gather(task, return_exceptions=True)
        self._watcher = self._drain = None

    async def restart(
        self, system_prompt: str | None = None, history: str = ""
    ) -> bool:
        """Reload llama cli, optionally with a new system prompt.

        The model starts a fresh conversation. If ``history`` (a transcript, see
        history.py) is given it is loaded back into the new process; the result says
        whether that worked (True when there was nothing to load).
        """
        await self.interrupt()
        await self.stop()
        self._q = asyncio.Queue()  # nothing from the old process may leak in
        self._dec = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._busy = False
        if system_prompt is not None:
            self.system_prompt = system_prompt
        await self.start()
        return await self.load_text(history) if history else True

    async def load_text(self, text: str) -> bool:
        """Add ``text`` to the model's context without a reply, via llama cli's /read.

        Returns False if llama cli did not confirm it loaded the text. It is a real
        llama cli command, so it bypasses ``encode_prompt``.
        """
        fd, name = tempfile.mkstemp(prefix="aurora-history-", suffix=".txt")  # mode 0600
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(text)
            if " " in name or "\n" in name:  # /read takes the rest of the line as a path
                return False
            await self.interrupt()
            self._send(f"/read {name}\n".encode())
            out = await self._read_until_prompt(timeout=60)
            return "Loaded text from" in out
        finally:
            try:
                os.unlink(name)
            except OSError:
                pass

    async def oneshot(self, system: str, prompt: str = "Facts:", timeout: float = 240) -> str:
        """Ask a separate, short-lived llama cli one question and return its answer.

        Runs beside the live chat (it loads the model a second time, sharing the
        weights through the page cache) and never touches the chat's history.
        """
        if err := self.check():
            raise EngineError(err)
        master, slave = pty.openpty()
        tty.setraw(slave)
        proc = await asyncio.create_subprocess_exec(
            *build_oneshot_command(self.cfg, system, prompt),
            stdin=slave,
            stdout=slave,
            stderr=asyncio.subprocess.DEVNULL,
            start_new_session=True,
        )
        os.close(slave)
        loop = asyncio.get_running_loop()
        dec = codecs.getincrementaldecoder("utf-8")(errors="replace")
        parts: list[str] = []
        eof = asyncio.Event()

        def on_readable() -> None:
            try:
                data = os.read(master, 65536)
            except OSError:
                data = b""
            if not data:
                loop.remove_reader(master)
                eof.set()
                return
            parts.append(dec.decode(data))

        loop.add_reader(master, on_readable)
        try:
            await asyncio.wait_for(eof.wait(), timeout=timeout)
            await asyncio.wait_for(proc.wait(), timeout=10)
        except asyncio.TimeoutError:
            raise EngineError("timed out waiting for llama cli") from None
        finally:
            try:
                loop.remove_reader(master)
            except Exception:
                pass
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
            os.close(master)
        return parse_oneshot("".join(parts), prompt)

    # ---- io -----------------------------------------------------------
    def _on_readable(self) -> None:
        try:
            data = os.read(self._master, 65536)  # type: ignore[arg-type]
        except OSError:
            data = b""
        if not data:
            asyncio.get_running_loop().remove_reader(self._master)  # type: ignore[arg-type]
            self._q.put_nowait(None)
            return
        text = self._dec.decode(data)
        if text:
            self._q.put_nowait(text)

    def _at_prompt(self) -> bool | None:
        """Whether llama cli is waiting for input; None when that can't be told."""
        if self.proc is None or self.proc.returncode is not None:
            return None
        return waiting_on_stdin(self.proc.pid)

    def _send(self, data: bytes) -> None:
        if self._master is None or self.proc is None or self.proc.returncode is not None:
            raise EngineError("llama cli is not running")
        os.write(self._master, data)

    async def _read_until_prompt(self, timeout: float) -> str:
        buf = ""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while True:
            wait = IDLE if buf.endswith(PROMPT) else max(0.1, deadline - loop.time())
            try:
                chunk = await asyncio.wait_for(self._q.get(), timeout=wait)
            except asyncio.TimeoutError:
                if buf.endswith(PROMPT):
                    if self._at_prompt() is False and loop.time() < deadline:
                        continue  # a "> " inside output that is still coming
                    return buf
                raise EngineError("timed out waiting for llama cli")
            if chunk is None:
                raise await self._exited()
            buf += chunk

    # ---- chat ---------------------------------------------------------
    def ask(self, text: str) -> AsyncIterator[str]:
        """Send one user message and stream the reply."""
        return self._turn(encode_prompt(text))

    def regenerate(self) -> AsyncIterator[str]:
        """Ask llama cli to redo its last reply (its built-in /regen) and stream it."""
        return self._turn(b"/regen\n")

    async def _turn(self, payload: bytes) -> AsyncIterator[str]:
        """Send ``payload`` and yield the reply as it streams in."""
        if not self.ready:
            raise EngineError(self.exit_reason or "model is still loading", self.exit_details)
        if self._busy:  # previous turn was abandoned without interrupt()
            await self.interrupt()
        self._send(payload)
        self._busy = True
        self.last_timings = None
        self.last_times = None
        loop = asyncio.get_running_loop()
        sent = first = last = loop.time()
        buf = ""
        emitted = 0
        while True:
            idle = buf.endswith(END) or buf == PROMPT[1:]
            try:
                chunk = await asyncio.wait_for(
                    self._q.get(), timeout=IDLE if idle else None
                )
            except asyncio.TimeoutError:
                if self._at_prompt() is False:
                    continue  # still generating: the marker was a blockquote
                break  # silence after the prompt marker: turn is over
            if chunk is None:
                raise await self._exited()
            last = loop.time()
            if not buf:
                first = last
                chunk = chunk.lstrip("\n")  # drop leading blank lines
            buf += chunk
            # Hold back a possible partial end marker, and the speed line (or what
            # may be its start) so it never flashes on screen; emit the rest.
            if (cut := buf.find(TIMINGS)) >= 0:
                safe = cut
            else:
                safe = len(buf) - max(len(END), _partial_suffix(buf, TIMINGS))
            if safe > emitted:
                piece = buf[emitted:safe]
                emitted = safe
                yield piece
        self._busy = False  # reached only when the turn ended normally
        final, self.last_timings = split_timings(split_reply(buf))
        self.last_times = (first - sent, last - sent)
        if len(final) > emitted:
            yield final[emitted:]

    async def interrupt(self) -> None:
        """Stop an in-flight generation (SIGINT) and resync with the next prompt.

        Must be called by whoever abandons an ask() stream early; cancelling the
        consumer does not reach the generator while it is suspended at a yield.
        """
        if not self._busy:
            return
        self._busy = False
        if self.proc and self.proc.returncode is None:
            self.proc.send_signal(signal.SIGINT)
            try:
                await self._read_until_prompt(timeout=15)
            except EngineError:
                pass

    async def clear(self) -> None:
        await self.interrupt()
        self._send(b"/clear\n")
        await self._read_until_prompt(timeout=15)
