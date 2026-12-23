"""An engine wired to the fake server, and what that server received."""

import json
import stat
import sys
from pathlib import Path

from aurora.config import Config
from aurora.engine import LlamaServer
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
        self.engine = LlamaServer(Config(cli_bin=str(exe), cli_subcommand="", model_path=str(model)))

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
