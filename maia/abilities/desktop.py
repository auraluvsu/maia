"""The desktop: apps, windows, media, volume, the screen, how the machine is doing."""

from __future__ import annotations

import asyncio
import configparser
import difflib
import hashlib
import json
import os
import re
import shutil
import time
from pathlib import Path


class DesktopError(Exception):
    pass


async def run(*argv: str, timeout: float = 6, data: bytes | None = None) -> str:
    if shutil.which(argv[0]) is None:
        raise DesktopError(f"{argv[0]} is not installed")
    proc = await asyncio.create_subprocess_exec(
        *argv, stdin=asyncio.subprocess.PIPE if data is not None else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(proc.communicate(data), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise DesktopError(f"{argv[0]} did not answer") from None
    if proc.returncode:
        raise DesktopError(err.decode(errors="replace").strip()[:200] or f"{argv[0]} failed")
    return out.decode(errors="replace").strip()


async def launch(*argv: str) -> None:
    """Start something that outlives this command (and Maia)."""
    if shutil.which(argv[0]) is None:
        raise DesktopError(f"{argv[0]} is not installed")
    proc = await asyncio.create_subprocess_exec(
        *argv, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL, start_new_session=True)
    try:
        if await asyncio.wait_for(proc.wait(), 1.5):
            raise DesktopError(f"{argv[0]} could not start it")
    except asyncio.TimeoutError:
        pass  # still running: that's the app itself


# ---- apps ----------------------------------------------------------------------------
def apps() -> dict[str, str]:
    """Installed apps, name -> desktop file id."""
    dirs = [Path.home() / ".local/share/applications",
            *(Path(d) / "applications" for d in
              os.environ.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share").split(":") if d),
            Path("/var/lib/flatpak/exports/share/applications"),
            Path.home() / ".local/share/flatpak/exports/share/applications",
            Path("/var/lib/snapd/desktop/applications")]
    found: dict[str, str] = {}
    for d in dirs:
        for f in sorted(d.glob("*.desktop")) if d.is_dir() else []:
            p = configparser.ConfigParser(interpolation=None, strict=False)
            try:
                p.read(f, encoding="utf-8")
                e = p["Desktop Entry"]
            except (configparser.Error, KeyError, OSError, UnicodeDecodeError):
                continue
            if e.get("Type") == "Application" and e.get("NoDisplay", "").lower() != "true":
                found.setdefault(e.get("Name", f.stem), f.stem)
    return found


def match_app(wanted: str, installed: dict[str, str]) -> str | None:
    """The installed app a name most likely means."""
    w = wanted.casefold().strip()
    names = {n.casefold(): n for n in installed}
    if w in names:
        return names[w]
    for test in (lambda n: n.startswith(w), lambda n: w in n.split(), lambda n: w in n,
                 lambda n: w in installed[names[n]].casefold()):
        if hits := [n for n in names if w and test(n)]:
            return names[min(hits, key=len)]
    close = difflib.get_close_matches(w, names, n=1, cutoff=0.75)
    return names[close[0]] if close else None


async def open_app(name: str) -> str:
    installed = await asyncio.to_thread(apps)
    app = match_app(name, installed)
    if app is None:
        raise DesktopError(f"no app called {name}. Installed: {', '.join(sorted(installed))}")
    await launch("gtk-launch", installed[app])
    return app


# ---- windows ---------------------------------------------------------------------------
async def windows() -> list[dict]:
    raw = json.loads(await run("hyprctl", "clients", "-j"))
    return [{"address": w["address"], "app": w["class"], "title": w["title"],
             "workspace": w["workspace"]["name"], "focused": w["focusHistoryID"] == 0,
             "id": str(w.get("stableId") or ""), "area": w["size"][0] * w["size"][1], "pid": w["pid"]}
            for w in raw if w.get("mapped")]


async def active_window() -> str | None:
    """What the user is looking at, in a few words: the window they used last, other than Maia's own."""
    try:
        if await locked():
            return None  # it may be someone else who talks to her
        raw = json.loads(await run("hyprctl", "clients", "-j", timeout=0.3))
        own = (os.getpid(), os.getppid())  # the window started this process
        w = min((w for w in raw if w.get("mapped") and w["pid"] not in own and w["focusHistoryID"] >= 0),
                key=lambda w: w["focusHistoryID"])
        # A web page or a program chooses its title: keep it on one line, inside its quotes.
        app, title = (" ".join(str(w[k]).replace('"', "'").split()) for k in ("class", "title"))
        return f'{app[:60]}, "{title[:120]}", workspace {w["workspace"]["name"]}'
    except (DesktopError, ValueError, KeyError, TypeError):
        return None  # no Hyprland, or no windows


async def focus(wanted: str) -> str:
    w = wanted.casefold()
    hits = [x for x in await windows() if w and (w in x["app"].casefold() or w in x["title"].casefold())]
    if not hits:
        raise DesktopError(f"no open window matches {wanted}")
    address = hits[0]["address"]
    if not re.fullmatch(r"0x[0-9a-f]+", address):
        raise DesktopError("unexpected window address")
    # Hyprland with a Lua config takes Lua; older ones take the plain dispatcher.
    out = await run("hyprctl", "dispatch", f'hl.dsp.focus({{ window = "address:{address}" }})')
    if out != "ok":
        out = await run("hyprctl", "dispatch", "focuswindow", f"address:{address}")
    if out != "ok":
        raise DesktopError(f"Hyprland said: {out[:150]}")
    return f"{hits[0]['app']}: {hits[0]['title']}"


# ---- media and volume ----------------------------------------------------------------------
MEDIA = {"play": "play", "pause": "pause", "toggle": "play-pause", "next": "next",
         "previous": "previous", "stop": "stop"}


async def now_playing() -> dict | None:
    try:
        out = await run("playerctl", "metadata", "--format",
                        "{{status}}\t{{title}}\t{{artist}}\t{{playerName}}", timeout=2)
    except DesktopError:
        return None
    status, title, artist, player = (out.splitlines()[0].split("\t") + [""] * 4)[:4]
    return {"status": status, "title": title, "artist": artist, "player": player}


async def media(action: str) -> dict | None:
    if action != "status":
        if action not in MEDIA:
            raise DesktopError(f"action must be one of {', '.join(MEDIA)}, status")
        await run("playerctl", MEDIA[action])
        await asyncio.sleep(0.4)
    return await now_playing()


async def volume(percent: int | None = None, mute: bool | None = None) -> str:
    sink = "@DEFAULT_AUDIO_SINK@"
    if percent is not None:
        await run("wpctl", "set-volume", sink, f"{max(0, min(100, int(percent)))}%")
    if mute is not None:
        await run("wpctl", "set-mute", sink, "1" if mute else "0")
    out = await run("wpctl", "get-volume", sink)
    m = re.search(r"[\d.]+", out)
    level = f"{round(float(m.group()) * 100)}%" if m else out
    return level + (" (muted)" if "MUTED" in out else "")


# ---- the screen ------------------------------------------------------------------------------
async def locked() -> bool:
    try:
        return bool(await run("pgrep", "-x", "hyprlock|swaylock|gtklock"))
    except DesktopError:  # pgrep fails when nothing matches
        return False


async def screenshot() -> bytes:
    """The focused monitor as a JPEG, in memory only."""
    if await locked():
        raise DesktopError("the screen is locked, so there is nothing to see")
    args = ["grim", "-t", "jpeg", "-q", "80", "-s", "0.8"]  # smaller is faster, but then it misreads
    try:
        screens = json.loads(await run("hyprctl", "monitors", "-j"))
        args += ["-o", next(m["name"] for m in screens if m["focused"])]
    except (DesktopError, StopIteration, ValueError, KeyError):
        pass
    return await _grim(*args)


async def _grim(*args: str) -> bytes:
    proc = await asyncio.create_subprocess_exec(
        *args, "-", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    out, err = await proc.communicate()
    if proc.returncode or not out:
        raise DesktopError(f"could not capture the screen: {err.decode(errors='replace')[:150]}")
    return out


async def find_windows(where: str) -> list[dict]:
    """The windows on a workspace (by its number or name) or, failing that, with this in their app name or title. The
    largest first, without Maia's own."""
    found = [w for w in await windows() if w["pid"] not in (os.getpid(), os.getppid()) and w["id"]]
    w = where.casefold().strip()
    number = re.fullmatch(r"(?:workspace )?(\d+)", w)
    hits = [x for x in found if x["workspace"].casefold() == (number[1] if number else w)]
    if not hits and not number:
        hits = [x for x in found if w and (w in x["app"].casefold() or w in x["title"].casefold())]
    if not hits:
        raise DesktopError(f"workspace {number[1]} is empty" if number else f"no open window matches {where}")
    return sorted(hits, key=lambda x: x["area"], reverse=True)


async def capture(window: dict) -> bytes:
    """One window as a JPEG, in memory only, on whatever workspace it is. Nothing moves on the screen."""
    if await locked():
        raise DesktopError("the screen is locked, so there is nothing to see")
    return await _grim("grim", "-T", window["id"], "-t", "jpeg", "-q", "80", "-s", "0.8")


async def fingerprint(window: dict) -> str:
    """The same for the same picture."""
    return hashlib.sha1(await _grim("grim", "-T", window["id"], "-t", "ppm", "-s", "0.5")).hexdigest()


async def notify(title: str, body: str = "") -> None:
    await run("notify-send", "-a", "Maia", "--", title, body)


# ---- the machine --------------------------------------------------------------------------------
_net: tuple[float, int, int] | None = None


async def telemetry() -> dict:
    """How the machine is doing. Network speeds are measured since the last call."""
    import psutil

    global _net
    mem, disk, net = psutil.virtual_memory(), psutil.disk_usage(str(Path.home())), psutil.net_io_counters()
    t = time.monotonic()
    down = up = 0.0
    if _net and t > _net[0]:
        down = (net.bytes_recv - _net[1]) / (t - _net[0])
        up = (net.bytes_sent - _net[2]) / (t - _net[0])
    _net = (t, net.bytes_recv, net.bytes_sent)
    temps = psutil.sensors_temperatures() if hasattr(psutil, "sensors_temperatures") else {}
    cpu_temp = next((s.current for k in ("k10temp", "coretemp", "zenpower") for s in temps.get(k, [])), None)
    data = {"cpu": psutil.cpu_percent(), "cores": psutil.cpu_percent(percpu=True),
            "ram": mem.percent, "ram_used": mem.used, "ram_total": mem.total,
            "disk": disk.percent, "disk_free": disk.free, "down": max(0, down), "up": max(0, up),
            "cpu_temp": cpu_temp, "uptime": time.time() - psutil.boot_time(), "gpu": None}
    try:
        out = await run("nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total,"
                        "temperature.gpu,power.draw", "--format=csv,noheader,nounits", timeout=2)
        util, used, total, temp, power = (float(x) for x in out.splitlines()[0].split(","))
        data["gpu"] = {"util": util, "used": used, "total": total, "temp": temp, "power": power}
    except (DesktopError, ValueError, IndexError):
        pass
    return data
