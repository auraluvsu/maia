"""Noticing that something has finished or changed: long builds and tests in any terminal, git
branches you asked about, and a window you asked about. It only looks: nothing is run in your projects but git
commands that read.
"""

from __future__ import annotations

import os
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path

from .desktop import DesktopError, capture, fingerprint, locked, run, windows
from .store import Store

LONG = 30  # seconds a build must have taken to be worth a word

_CHECKS = {"build", "test", "tests", "check", "lint", "typecheck", "install", "ci"}
# Programs that build or test, and with which first word. None: whatever follows.
_PROGRAMS: dict[str, set[str] | None] = {
    "cargo": {"build", "b", "test", "t", "check", "c", "clippy", "bench", "nextest", "install"}, "go": {"build", "test", "vet", "install"},
    "npm": _CHECKS, "pnpm": _CHECKS, "yarn": _CHECKS, "bun": _CHECKS, "docker": {"build"}, "podman": {"build"},
    "vite": {"build"}, "next": {"build"}, "vitest": {"run"}, "uv": {"sync"}, "zig": {"build", "test"}, "meson": {"compile", "test"},
    "dotnet": {"build", "test"}, "swift": {"build", "test"},
    **dict.fromkeys(("make", "ninja", "cmake", "ctest", "pytest", "py.test", "tox", "nox", "tsc", "jest", "gradle", "gradlew", "mvn", "bazel"))}
_RUNNERS = ("node", "sh", "bash", "zsh", "dash")
# These go on until you stop them, so their end is no news.
_ENDLESS = {"dev", "serve", "start", "run-dev", "watch", "--watch", "--watchall", "--continuous", "runserver"}


def job_name(argv: list[str]) -> str | None:
    """What a command line builds or tests, in a word or two ("cargo test"), or None for anything else.

    Its other arguments are left out: they may hold a password.
    """
    if len(argv) == 1:  # npm names itself "npm run build", as one word
        argv = argv[0].split()
    if not argv:
        return None
    program, rest = os.path.basename(argv[0]), argv[1:]
    if program.startswith("python"):
        while rest and rest[0].startswith("-") and rest[0] != "-m":
            rest = rest[1:]
        rest = rest[1:] if rest[:1] == ["-m"] else rest
        program, rest = os.path.basename(rest[0]) if rest else "", rest[1:]
    elif program in _RUNNERS and rest:
        program, rest = os.path.basename(rest[0]).removesuffix(".js").removesuffix("-cli"), rest[1:]
    if program not in _PROGRAMS or _ENDLESS & {w.lower() for w in rest} or program == "tsc" and "-w" in rest:
        return None
    words = [w for w in rest if not w.startswith(("-", "+"))]
    if (first := _PROGRAMS[program]) is None:
        return program
    if words[:1] == ["run"] and "run" not in first:
        words = words[1:]
    # "build:prod" and "test-unit" are builds and tests too.
    if not words or words[0] not in first and words[0].replace("-", ":").split(":")[0] not in first:
        return None
    return f"{program} {words[0]}"


def took(seconds: float) -> str:
    m, s = divmod(round(seconds), 60)
    h, m = divmod(m, 60)
    return f"{h} h {m} min" if h else f"{m} min {s} s" if m else f"{s} s"


@dataclass(frozen=True)
class Job:
    name: str
    project: str
    began: float


class Builds:
    """Builds and tests running in the project folder, in whatever terminal."""

    def __init__(self) -> None:
        self.running: dict[tuple[int, float], Job] = {}

    def look(self, root: Path) -> list[tuple[Job, float]]:
        """The ones that ended since the last look, with the seconds they took, if that was long.

        How they ended can't be seen: only the shell that started them is told.
        """
        import psutil

        procs = {p.pid: p.info for p in psutil.process_iter(["ppid", "create_time", "cmdline", "status"])
                 if p.info["status"] != psutil.STATUS_ZOMBIE}
        now, root = time.time(), root.resolve()
        found = {pid: name for pid, i in procs.items() if (name := job_name(i["cmdline"] or []))}
        alive: dict[tuple[int, float], Job] = {}
        for pid, info in procs.items():
            key = (pid, info["create_time"])
            if key in self.running:
                alive[key] = self.running[key]
            elif pid in found and not self._part_of_another(pid, procs, found):
                try:
                    folder = Path(os.readlink(f"/proc/{pid}/cwd"))
                except OSError:
                    continue  # just ended, or another user's
                if folder.is_relative_to(root):
                    inside = folder.relative_to(root).parts
                    alive[key] = Job(found[pid], inside[0] if inside else root.name, info["create_time"])
        ended = [(job, now - job.began) for key, job in self.running.items() if key not in alive]
        self.running = alive
        return [(job, seconds) for job, seconds in ended if seconds >= LONG]

    @staticmethod
    def _part_of_another(pid: int, procs: dict, found: dict) -> bool:
        """Whether another build started it, or Maia did: her own tools, and /claude."""
        seen = set()
        while (pid := procs.get(pid, {}).get("ppid") or 0) and pid not in seen:
            if pid in found or pid == os.getpid():
                return True
            seen.add(pid)
        return False


def project_in(root: Path, name: str) -> Path | None:
    """The git project of that name in the project folder, which may itself be one."""
    name = name.rstrip(":,").lower()
    if not name:
        return None
    places = [root, *(p for p in sorted(root.iterdir()) if p.is_dir())]
    return next((p for p in places if p.name.lower() == name and (p / ".git").exists()), None)


async def _git(folder: str, *args: str) -> str:
    return await run("git", "-C", folder, *args)


class Branches:
    """The git branches you asked about, and the commits they had at the last look."""

    def __init__(self, path: Path) -> None:
        self.store = Store(path)

    @staticmethod
    async def _tips(folder: str, branch: str) -> dict[str, str]:
        """The branch's newest commit here and, as last fetched, on each remote."""
        out = await _git(folder, "for-each-ref", "--format=%(refname) %(objectname)", f"refs/heads/{branch}", f"refs/remotes/*/{branch}")
        return dict(line.split(" ", 1) for line in out.splitlines())

    async def add(self, project: Path, branch: str) -> bool:
        """Watch a branch. False when it already was."""
        try:
            await _git(str(project), "check-ref-format", "--branch", branch)
        except DesktopError:
            raise ValueError(f"{branch} is not the name of a branch") from None
        if self.find(project, branch):
            return False
        if not (tips := await self._tips(str(project), branch)):
            raise ValueError(f"{project.name} has no branch {branch}. If it is new on the server, fetch it first")
        self.store.add(project=str(project), branch=branch, tips=tips)
        return True

    def find(self, project: Path, branch: str) -> dict | None:
        return next((w for w in self.store.all() if (w["project"], w["branch"]) == (str(project), branch)), None)

    async def look(self) -> list[tuple[dict, list[str]]]:
        """Branches with commits that weren't there at the last look, and those, newest first.

        It doesn't fetch: what is on a server shows once you, or your editor, do.
        """
        news = []
        for w in self.store.all():
            try:
                tips = await self._tips(w["project"], w["branch"])
                if tips == w["tips"]:
                    continue
                new = sorted(set(tips.values()) - set(w["tips"].values()))
                # What it had anywhere is not new: pushing your own commits moves only the remote's side.
                commits = (await _git(w["project"], "log", "--no-show-signature", "--format=%an: %s", "-n", "100", *new,
                                      "--not", *w["tips"].values())).splitlines() if new and w["tips"] else []
            except DesktopError:
                if not Path(w["project"]).is_dir():
                    continue  # perhaps on a disk that isn't there now
                commits = []  # its old commits are gone, after a rewrite: start again from here
                try:
                    tips = await self._tips(w["project"], w["branch"])
                except DesktopError:
                    continue
            self.store.update(w["id"], tips=tips)
            if commits:
                news.append((w, commits))
        return news


STILL = 30  # seconds without a new picture before the model is asked what it sees
LONGEST = 4 * 3600  # seconds to watch a window at most
MOST_LOOKS = 12  # looks by the model, which take a while
FINISHED = ("The user waits for this to finish: {about}. Judge by the picture: has it finished, or failed? Begin with one "
            "word: FINISHED, FAILED or BUSY (also when it waits for an answer or you can't tell). Then one short sentence that says why.")


@dataclass
class Window:
    """A window you want to hear about when what goes on in it is over."""

    window: dict
    about: str
    since: float = field(default_factory=time.monotonic)
    changed: float = field(default_factory=time.monotonic)
    seen: deque = field(default_factory=lambda: deque(maxlen=20))
    asked: bool = False  # about the picture as it is now
    looks: int = 0

    @property
    def name(self) -> str:
        return self.window["title"][:60] or self.window["app"]

    async def look(self, ask: Callable[[list[bytes], str], Awaitable[str]]) -> tuple[str, str] | None:
        """(what to say, why) once it is over. A picture is compared with the last ones, without the model;
        only when nothing new shows for a while does the model look."""
        now = time.monotonic()
        if now - self.since > LONGEST:
            return f"I've stopped watching {self.name}: it is still going after 4 hours.", ""
        if await locked():
            return None
        if not any(w["id"] == self.window["id"] for w in await windows()):
            return f"{self.name} was closed.", ""
        picture = await fingerprint(self.window)
        if picture not in self.seen:  # a blinking cursor only shows old pictures again
            self.seen.append(picture)
            self.changed, self.asked = now, False
        if self.asked or now - self.changed < STILL:
            return None
        self.asked, self.looks = True, self.looks + 1
        word, _, why = (await ask([await capture(self.window)], FINISHED.format(about=self.about))).strip().partition(" ")
        word = word.strip("*:.,").upper()
        if word in ("FINISHED", "FAILED"):
            return f"{self.name} {'looks finished' if word == 'FINISHED' else 'seems to have failed'}.", why.strip()[:200]
        if self.looks >= MOST_LOOKS:
            return f"I can't tell when {self.name} is done, so I've stopped watching it.", why.strip()[:200]
        return None
