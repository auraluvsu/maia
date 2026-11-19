"""Copy text to the system clipboard.

Tries the desktop's own tools first (``wl-copy`` on Wayland, ``xclip`` or ``xsel``
on X11), which work in any terminal. Without one, the caller's fallback is used:
the app sends the terminal an OSC 52 escape, which most modern terminals honour.
"""

from __future__ import annotations

import asyncio
import os
import shutil
from collections.abc import Callable

TIMEOUT = 3.0  # seconds a clipboard tool may take


def tools(env: dict[str, str] | None = None) -> list[list[str]]:
    """Clipboard commands to try, best first, for this session's display server."""
    env = os.environ if env is None else env
    found: list[list[str]] = []
    if env.get("WAYLAND_DISPLAY") and shutil.which("wl-copy"):
        found.append(["wl-copy", "--type", "text/plain"])
    if env.get("DISPLAY"):
        if shutil.which("xclip"):
            found.append(["xclip", "-selection", "clipboard"])
        if shutil.which("xsel"):
            found.append(["xsel", "--clipboard", "--input"])
    return found


async def _run(cmd: list[str], text: str) -> bool:
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=asyncio.subprocess.PIPE,
            # Not pipes: wl-copy and xclip leave a child serving the selection that
            # keeps inherited pipes open, so waiting for their EOF would hang.
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
    except OSError:
        return False
    try:
        assert proc.stdin is not None
        proc.stdin.write(text.encode())
        await proc.stdin.drain()
        proc.stdin.close()
        return await asyncio.wait_for(proc.wait(), timeout=TIMEOUT) == 0
    except (asyncio.TimeoutError, OSError):
        if proc.returncode is None:
            proc.kill()
        return False


async def copy(text: str, fallback: Callable[[str], None]) -> str:
    """Copy ``text``; returns the name of what did it (a tool, or "terminal")."""
    for cmd in tools():
        if await _run(cmd, text):
            return cmd[0]
    fallback(text)
    return "terminal"
