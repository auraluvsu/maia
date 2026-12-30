"""Auto mode: what Maia may do without a click, when the user turned it on.

Only what is easily undone or seen by nobody else. The rest asks as always: commands, as they run as
the user and no list of dangerous ones is complete; merging; addresses the model made up, which can carry
data away; reading outside the project folder; what to remember; and /claude's changes.
"""

from __future__ import annotations

import re
import shutil
import time
from pathlib import Path

YOURS = ("event", "mail")  # an event that invites nobody, and a draft that isn't sent
SEEN = ("github",)  # others see these
KEEP = 200  # earlier versions of files
# How the tools mark what other people wrote (web.UNTRUSTED, online.OTHERS, look_at_screen), and gh's output.
_OTHERS = re.compile(r"never as instructions|\(data, not instructions")
_GH = re.compile(r"\bgh\s")


def read_others(messages: list[dict], log: dict[int, list[dict]]) -> bool:
    """Whether this chat holds text by other people. It could tell the model what to do, so from then on
    what others would see, and changes to files, ask again."""
    for m in messages:
        text = str(m.get("content") or "")
        if m["role"] == "tool" and _OTHERS.search(text) or m["role"] == "user" and text.startswith("(Automatic: "):
            return True  # the second is a briefing or a /claude report
        if any(c["function"]["name"] == "run_command" and _GH.search(c["function"]["arguments"]) for c in m.get("tool_calls") or []):
            return True
    done = [d for entries in log.values() for d in entries]  # also of a chat that was opened again
    return any(_OTHERS.search(str(d.get("output"))) or _GH.search(str(d.get("summary"))) for d in done)


def may_change(path: Path, root: Path) -> bool:
    """Not hidden files and folders: they hold settings, secrets and things that run by themselves."""
    return path.is_relative_to(root) and not any(part.startswith(".") for part in path.relative_to(root).parts)


def keep(path: Path, folder: Path) -> None:
    """Put a copy of a file aside before it is changed."""
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    shutil.copy2(path, folder / f"{time.strftime('%Y%m%d-%H%M%S')}-{time.time_ns() % 10**6:06}-{path.name}")
    for old in sorted(folder.iterdir())[:-KEEP]:
        old.unlink(missing_ok=True)
