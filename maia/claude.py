"""Hands bigger coding jobs to Claude Code: what ``/claude`` in the message box does.

Each job gets its own git worktree and branch, so Claude never touches your copy of a
project. ``claude -p`` runs there in the background with the login you already have. The
result comes back as a diff, applied to your copy only once you approve it.

No UI here: ``Core`` turns a message into these calls and shows what comes back.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import signal
import uuid
from collections.abc import Callable
from pathlib import Path

from .abilities.store import Store

# The window lists these too: LIST in window/ui/main.ts.
WORDS = ("accept", "diff", "discard", "status", "stop")
HELP = (
    "**`/claude PROJECT what to do`** hands a job to Claude, in a separate copy of the project. "
    "Your code goes to Anthropic, and it uses your Claude plan.\n\n"
    "- `/claude and also…` continues the last job\n"
    "- `/claude status` shows how it is going\n"
    "- `/claude diff` shows what changed, `/claude accept` puts it in your project after you approve it\n"
    "- `/claude stop` stops it, `/claude discard` deletes its work\n\n"
    "With several jobs open, add the project: `/claude accept website`.")
BRIEF = (
    "You were started by Maia, the user's local assistant, and nobody can answer questions while you "
    "work: make sensible choices and say which. You are in a fresh git worktree of the user's project, "
    "on your own branch. Ignored files such as installed dependencies and .env are missing; install "
    "what you need. Don't push, and don't touch other folders. The user reviews your work as a diff. "
    "Run the project's checks. End with a short summary: what you changed, what you checked, and "
    "anything unfinished or uncertain.")
# Without these Claude uses the login of the `claude` command, not an API key that is billed apart,
# and doesn't take itself for part of another session.
_NOT_PASSED = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDECODE")


class ClaudeError(Exception):
    """Why something could not be done, in words for the user."""


def command(text: str) -> str | None:
    """What follows ``/claude`` in a message, or None when it is an ordinary message."""
    head, *rest = text.strip().split(None, 1)[:2] or [""]
    return "".join(rest) if head.lower() == "/claude" else None


async def git(folder: Path, *args: str, data: bytes | None = None) -> bytes:
    proc = await asyncio.create_subprocess_exec(
        "git", "-C", str(folder), *args, stdin=asyncio.subprocess.PIPE if data is not None else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    out, err = await proc.communicate(data)
    if proc.returncode:
        raise ClaudeError(err.decode("utf-8", "replace").strip()[-600:] or f"git {args[0]} failed")
    return out


def _doing(block: dict) -> str:
    """A tool Claude uses, in a few words."""
    given = block.get("input") or {}
    about = next((str(given[k]) for k in ("description", "file_path", "pattern", "url", "query") if given.get(k)), "")
    return f"{block.get('name', '')}: {about}"[:160].rstrip(": ")


class Claude:
    def __init__(self, data_dir: Path, root: Callable[[], Path], program: str = "claude") -> None:
        self.jobs = Store(data_dir / "claude.json")
        self.trees = data_dir / "claude"
        self.root = root  # the project folder in Settings: a project, or a folder of them
        self.program = program
        self.doing: dict[str, str] = {}  # by job, what Claude is doing now
        self._running: dict[str, asyncio.subprocess.Process | None] = {}
        self._stopped: set[str] = set()

    @property
    def available(self) -> bool:
        return shutil.which(self.program) is not None

    def running(self, job: dict) -> bool:
        return job["id"] in self._running

    # ---- which project, which job ------------------------------------------------------
    def _project(self, name: str) -> Path | None:
        """The project of that name in the project folder, if it is one."""
        name, root = name.rstrip(":,").lower(), self.root()
        if not name:
            return None
        places = [root, *(p for p in sorted(root.iterdir()) if p.is_dir())]
        return next((p for p in places if p.name.lower() == name and (p / ".git").exists()), None)

    def find(self, name: str = "") -> dict:
        """The open job for a project, or without a name the latest one."""
        jobs = self.jobs.all()
        if name:
            jobs = [j for j in jobs if Path(j["project"]).name.lower() == name.lower()]
        if not jobs:
            raise ClaudeError(f"Claude has no open job{f' for {name}' if name else ''}.")
        return max(jobs, key=lambda j: j["updated"])

    def split(self, rest: str) -> tuple[Path | None, str]:
        """The project a message starts with, if any, and the task."""
        first, *task = rest.split(None, 1)
        project = self._project(first)
        return (project, "".join(task)) if project else (None, rest)

    async def start(self, rest: str) -> dict:
        """Begin a job, or go on with the open one for that project."""
        if not self.available:
            raise ClaudeError("Claude Code is not installed: there is no `claude` command.")
        project, task = self.split(rest)
        jobs = self.jobs.all()
        if project is None:
            if jobs:
                project = Path(self.find()["project"])
            elif (self.root() / ".git").exists():
                project = self.root()
            else:
                raise ClaudeError(f"Start with the project's name: `/claude PROJECT what to do`. "
                                  f"It must be a git project in {self.root()}.")
        if not task:
            raise ClaudeError(f"Say what Claude should do in {project.name}.")
        job = next((j for j in jobs if j["project"] == str(project)), None)
        if job and self.running(job):
            raise ClaudeError(f"Claude is still working on {project.name}. Wait, or use `/claude stop`.")
        if job:
            if not Path(job["tree"]).is_dir():
                raise ClaudeError(f"Its copy of {project.name} is gone. Use `/claude discard`, then start again.")
            job = self.jobs.update(job["id"], task=task, report="", state="working")
            return {**job, "again": True, "dirty": False}
        id_ = uuid.uuid4().hex[:8]
        tree, branch = self.trees / f"{project.name}-{id_}", f"claude/{id_}"
        dirty = bool((await git(project, "status", "--porcelain")).strip())
        self.trees.mkdir(parents=True, exist_ok=True)
        await git(project, "worktree", "add", "-q", "-b", branch, str(tree), "HEAD")
        job = self.jobs.add(project=str(project), tree=str(tree), branch=branch, task=task, report="",
                            state="working", session=str(uuid.uuid4()), begun=False)
        return {**job, "again": False, "dirty": dirty}

    # ---- the work ----------------------------------------------------------------------
    async def run(self, job: dict) -> dict:
        """Let Claude work until it is done. Returns the job with its state and report."""
        id_ = job["id"]
        self._running[id_] = None
        self.doing[id_] = "starting"
        proc, state, report = None, "stopped", ""
        try:
            tied = ["setpriv", "--pdeathsig", "KILL", "--"] if shutil.which("setpriv") else []
            session = ["--resume" if job["begun"] else "--session-id", job["session"]]
            proc = await asyncio.create_subprocess_exec(
                *tied, self.program, "-p", "--output-format", "stream-json", "--verbose", *session,
                "--permission-mode", "auto", "--permission-prompts", "none",
                "--disallowedTools", "Bash(git push *)", "--append-system-prompt", BRIEF,
                cwd=job["tree"], env={k: v for k, v in os.environ.items() if k not in _NOT_PASSED},
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                start_new_session=True, limit=1 << 27)
            self._running[id_] = proc
            if id_ in self._stopped:  # while it was starting
                self._kill(proc)
            errors = asyncio.create_task(proc.stderr.read())
            try:
                proc.stdin.write(job["task"].encode())  # not an argument, which others could read
                proc.stdin.close()
            except (BrokenPipeError, ConnectionResetError):
                pass
            state = "failed"
            async for line in proc.stdout:
                try:
                    m = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(m, dict):
                    continue
                if m.get("type") == "system" and m.get("subtype") == "init" and not job["begun"]:
                    job = self.jobs.update(id_, begun=True) or job
                elif m.get("type") == "assistant":
                    for block in m["message"].get("content") or []:
                        if block.get("type") == "tool_use":
                            self.doing[id_] = _doing(block)
                elif m.get("type") == "result":
                    state = "failed" if m.get("is_error") else "done"
                    report = str(m.get("result") or "; ".join(map(str, m.get("errors") or [])))
                    break  # a server it left running would hold the pipe open
            if not report:
                self._kill(proc)
                code = await proc.wait()
                report = (await errors).decode("utf-8", "replace").strip()[-600:] or f"It ended with code {code}."
            else:  # it still writes down the session, to go on from later
                try:
                    await asyncio.wait_for(proc.wait(), 10)
                except asyncio.TimeoutError:
                    pass
        except asyncio.CancelledError:
            state = "stopped"
            raise
        except OSError as e:
            state = "failed"
            report = f"It could not start: {e}"
        finally:
            if proc:
                self._kill(proc)
            stopped = id_ in self._stopped
            self._stopped.discard(id_)
            self._running.pop(id_, None)
            self.doing.pop(id_, None)
            if stopped:
                state, report = "stopped", ""
            job = self.jobs.update(id_, state=state, report=report) or job
        return job

    @staticmethod
    def _kill(proc: asyncio.subprocess.Process) -> None:
        """End Claude and what it started, such as a dev server."""
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass

    def stop(self, job: dict) -> None:
        if not self.running(job):
            raise ClaudeError(f"Claude isn't working on {Path(job['project']).name} now.")
        self._stopped.add(job["id"])
        if proc := self._running[job["id"]]:
            self._kill(proc)

    # ---- the result --------------------------------------------------------------------
    def _idle(self, job: dict) -> tuple[Path, Path]:
        if self.running(job):
            raise ClaudeError(f"Claude is still working on {Path(job['project']).name}.")
        return Path(job["project"]), Path(job["tree"])

    async def diff(self, job: dict) -> bytes:
        """Everything Claude changed, committed or not, since it and your branch parted."""
        project, tree = self._idle(job)
        if not tree.is_dir():
            raise ClaudeError(f"Its copy of {project.name} is gone. Use `/claude discard`.")
        await git(tree, "add", "-A")
        yours = (await git(project, "rev-parse", "HEAD")).decode().strip()
        base = (await git(tree, "merge-base", "HEAD", yours)).decode().strip()
        return await git(tree, "diff", "--cached", "--binary", "--no-color", "--no-ext-diff", "--no-textconv",
                         "--src-prefix=a/", "--dst-prefix=b/", base)

    async def apply(self, job: dict, diff: bytes) -> None:
        """Put exactly ``diff`` in your copy, uncommitted: all of it, or nothing."""
        project, _ = self._idle(job)
        try:
            await git(project, "apply", "--whitespace=nowarn", "-", data=diff)
        except ClaudeError as e:
            raise ClaudeError(
                f"It doesn't fit your copy of {project.name} any more, so nothing was changed. Commit your own "
                f"changes, then ask `/claude {project.name} merge the user's current branch into yours`.\n\n```\n{e}\n```") from None
        try:
            await self.discard(job)
        except ClaudeError:
            pass  # the changes are in, which is what counts

    async def discard(self, job: dict) -> None:
        """Delete Claude's copy and branch."""
        project, tree = self._idle(job)
        if tree.is_dir():
            await git(project, "worktree", "remove", "--force", str(tree))
        elif project.is_dir():
            await git(project, "worktree", "prune")
        try:
            await git(project, "branch", "-D", job["branch"])
        except ClaudeError:
            pass  # deleted by hand
        self.jobs.remove(job["id"])

    def status(self) -> str:
        lines = []
        for j in self.jobs.all():
            name = Path(j["project"]).name
            if self.running(j):
                lines.append(f"- **{name}**: working. Now: {self.doing.get(j['id'], '')}")
            else:  # still "working" here means that Maia was closed meanwhile
                state = {"done": "finished, waiting for `/claude accept`", "failed": "failed"}.get(j["state"], "stopped")
                lines.append(f"- **{name}**: {state}\n\n{j['report']}".rstrip())
        return "\n".join(lines) or "Claude has no open jobs."
