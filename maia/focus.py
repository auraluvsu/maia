"""Telling when the user is deep in work, from the app in front of them.

Hyprland announces every change of window on a socket, so nothing is polled for that. ``Core`` asks
``active`` before it brings something up, and holds back what can wait.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path

from .abilities import desktop

LONG = 30 * 60  # seconds in work apps before it counts as focus
BREAK = 2 * 60  # seconds elsewhere that end it
APPS = "alacritty, kitty, foot, ghostty, wezterm, neovide, code, codium, zed, emacs, jetbrains, godot"


class Focus:
    def __init__(self, apps: str = APPS) -> None:
        self.apps = apps  # parts of app names, with commas between
        self.on = True  # whether to notice focus at all
        self.forced = False  # you said so yourself
        self.app = ""
        self._began: float | None = None  # when this stretch of work started
        self._left: float | None = None  # when you went elsewhere during it

    def _work(self) -> bool:
        return any(a.strip().casefold() in self.app.casefold() for a in self.apps.split(",") if a.strip())

    def now_in(self, app: str) -> None:
        """Another app is in front."""
        self.active  # a break that was long enough ends the stretch, also when nobody asked meanwhile
        self.app = app
        now = time.monotonic()
        if not self._work():
            self._left = self._left or now
        else:
            self._left = None
            self._began = self._began or now

    def stop(self) -> None:
        """The stretch is over: the screen was locked."""
        self._began = self._left = None

    def resume(self) -> None:
        """The screen isn't locked (any more). No window changes then, so nothing else would say it."""
        if self._began is None and self._work():
            self._began = time.monotonic()

    @property
    def active(self) -> bool:
        now = time.monotonic()
        if self._left is not None and now - self._left >= BREAK:
            self.stop()
        return self.forced or self.on and self._began is not None and (self._left or now) - self._began >= LONG

    async def follow(self) -> None:
        """Keep up with the app in front, for as long as this runs. Without Hyprland it never notices anything."""
        while True:
            try:
                where = Path(os.environ["XDG_RUNTIME_DIR"], "hypr", os.environ["HYPRLAND_INSTANCE_SIGNATURE"], ".socket2.sock")
                reader, writer = await asyncio.open_unix_connection(where, limit=1 << 20)
                try:
                    self.now_in(str(json.loads(await desktop.run("hyprctl", "activewindow", "-j")).get("class") or ""))
                    async for line in reader:  # "activewindow>>class,title"
                        event, _, data = line.decode("utf-8", "replace").rstrip("\n").partition(">>")
                        if event == "activewindow":
                            self.now_in(data.split(",", 1)[0])
                finally:
                    writer.close()
            except (KeyError, OSError, ValueError, AttributeError, desktop.DesktopError):
                pass
            self.stop()  # Hyprland is gone, so what is in front isn't known
            await asyncio.sleep(10)
