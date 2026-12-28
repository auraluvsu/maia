"""JSON lines over stdin and stdout: requests in, answers and events out.

The window starts this process and owns the only pipe to it, so nothing listens on a port.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import os
import sys
from pathlib import Path

from .config import load_config, move_old_folders
from .core import Core


async def main() -> None:
    # Keep the pipe for messages; anything a library prints goes to stderr instead.
    out = os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1)
    os.dup2(2, 1)

    def write(message: dict) -> None:
        try:
            out.write(json.dumps(message, ensure_ascii=False) + "\n")
        except (BrokenPipeError, ValueError):
            pass

    options = {}
    if away := os.environ.get("MAIA_DATA"):  # for tests: keep everything in another folder
        away = Path(away)
        config = dataclasses.replace(
            load_config(), chats_path=str(away / "chats"), memory_path=str(away / "memories.md"),
            about_path=str(away / "about.md"), permissions_path=str(away / "permissions.json"))
        if os.environ.get("MAIA_NO_MODEL"):
            config.cli_bin = "no-model"
        options = {"data_dir": away, "settings_path": away / "jarvis.json", "config": config}
    else:
        move_old_folders(Path.home())
    core = Core(lambda event, data: write({"event": event, "data": data}), **options)
    loop = asyncio.get_running_loop()
    reader = asyncio.StreamReader(limit=1 << 27)  # recordings come as one long line
    await loop.connect_read_pipe(lambda: asyncio.StreamReaderProtocol(reader), sys.stdin)

    async def answer(line: bytes) -> None:
        id_ = None
        try:
            m = json.loads(line)
            id_ = m["id"]
            write({"id": id_, "result": await core.handle(m["method"], m.get("params") or {})})
        except Exception as e:
            write({"id": id_, "error": str(e) or type(e).__name__})

    starting = asyncio.create_task(core.start())
    try:
        while line := await reader.readline():
            core.job(answer(line))
    finally:  # the window closed
        starting.cancel()
        await asyncio.gather(starting, return_exceptions=True)
        await core.stop()


if __name__ == "__main__":
    asyncio.run(main())
