"""What you have allowed the model's tools to do, remembered between sessions.

Pure data and file handling, no UI. Stored as JSON in
``~/.local/share/maia/permissions.json``. It holds folders the tools may read outside
the one Maia was started in, exact commands they may run without asking (with
``tools = "all"``), and kinds of action, such as every comment on GitHub. You add them by answering "always" when asked, and remove them in
the Settings view.
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Callable
from pathlib import Path

DEFAULT_PATH = Path.home() / ".local" / "share" / "maia" / "permissions.json"


class Permissions:
    def __init__(self, path: str | Path = DEFAULT_PATH) -> None:
        self.path = Path(os.path.expanduser(str(path)))
        self.changed: Callable[[], None] = lambda: None

    def _load(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def folders(self) -> list[str]:
        """Folders the tools may read, as absolute paths, in the order they were added."""
        folders = self._load().get("read_folders", [])
        return [f for f in folders if isinstance(f, str)] if isinstance(folders, list) else []

    def allows(self, path: Path) -> bool:
        """Whether ``path`` (already resolved) is inside a folder you allowed."""
        return any(path.is_relative_to(folder) for folder in self.folders())

    def grant(self, folder: Path) -> None:
        folders = self.folders()
        if str(folder) not in folders:
            self._save({**self._load(), "read_folders": folders + [str(folder)]})

    def revoke(self, folder: str) -> bool:
        folders = self.folders()
        if folder not in folders:
            return False
        folders.remove(folder)
        self._save({**self._load(), "read_folders": folders})
        return True

    # ---- commands run without asking (tools = "all") --------------------------------
    def commands(self) -> list[str]:
        """Exact command lines you allowed to run without asking, in the order added."""
        cmds = self._load().get("commands", [])
        return [c for c in cmds if isinstance(c, str)] if isinstance(cmds, list) else []

    def allows_command(self, command: str) -> bool:
        return command.strip() in self.commands()

    def grant_command(self, command: str) -> None:
        command = command.strip()
        cmds = self.commands()
        if command and command not in cmds:
            self._save({**self._load(), "commands": cmds + [command]})

    def revoke_command(self, command: str) -> bool:
        cmds = self.commands()
        if command not in cmds:
            return False
        cmds.remove(command)
        self._save({**self._load(), "commands": cmds})
        return True

    # ---- kinds of action (tools.KINDS) ------------------------------------------------
    def kinds(self) -> list[str]:
        kinds = self._load().get("kinds", [])
        return [k for k in kinds if isinstance(k, str)] if isinstance(kinds, list) else []

    def grant_kinds(self, kinds: set[str]) -> None:
        if new := sorted(kinds - set(self.kinds())):
            self._save({**self._load(), "kinds": self.kinds() + new})

    def revoke_kind(self, kind: str) -> bool:
        kinds = self.kinds()
        if kind not in kinds:
            return False
        kinds.remove(kind)
        self._save({**self._load(), "kinds": kinds})
        return True

    def _save(self, data: dict) -> None:
        """Write atomically: a crash mid-write never leaves a broken file."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".permissions-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
                f.write("\n")
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        self.changed()
