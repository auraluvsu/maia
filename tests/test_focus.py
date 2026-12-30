"""Noticing deep work, and holding back what can wait until it is over."""

import asyncio
import json
from datetime import datetime, timedelta

import pytest

import maia.core as module
from maia import focus
from maia.abilities import desktop
from maia.focus import BREAK, LONG, Focus
from test_core import core, events, until  # noqa: F401 (core is a fixture)
from test_nudges import desk  # noqa: F401


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(focus.time, "monotonic", lambda: now[0])
    return now


def test_half_an_hour_of_work_is_focus(clock):
    f = Focus("alacritty, code")
    f.now_in("Alacritty")
    clock[0] += LONG - 1
    assert not f.active
    clock[0] += 1
    assert f.active
    f.now_in("firefox")  # looking something up
    clock[0] += BREAK - 1
    assert f.active
    f.now_in("Code")
    clock[0] += 500
    assert f.active
    f.now_in("firefox")
    f.now_in("mpv")
    clock[0] += BREAK
    assert not f.active
    f.now_in("Alacritty")
    assert not f.active  # it starts again


def test_a_break_counts_even_if_nobody_asked_meanwhile(clock):
    f = Focus("code")
    f.now_in("code")
    clock[0] += LONG
    f.now_in("firefox")
    clock[0] += 10 * BREAK
    f.now_in("code")
    assert not f.active


def test_locking_ends_it_and_unlocking_starts_it_anew(clock):
    f = Focus("code")
    f.now_in("code")
    clock[0] += LONG
    f.stop()
    assert not f.active
    f.resume()
    clock[0] += LONG
    assert f.active


def test_you_decide(clock):
    f = Focus("")
    f.now_in("code")
    clock[0] += LONG
    assert not f.active  # no work apps
    f.forced = True
    assert f.active
    f.forced, f.apps, f.on = False, "code", False
    f.now_in("code")
    clock[0] += LONG
    assert not f.active


async def test_following_hyprland(monkeypatch, tmp_path):
    where = tmp_path / "hypr" / "sig"
    where.mkdir(parents=True)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("HYPRLAND_INSTANCE_SIGNATURE", "sig")

    async def run(*_, **__): return json.dumps({"class": "code"})
    monkeypatch.setattr(desktop, "run", run)
    out = []

    async def serve(_, writer): out.append(writer)
    server = await asyncio.start_unix_server(serve, where / ".socket2.sock")
    f = Focus("code")
    task = asyncio.create_task(f.follow())
    try:
        await until(lambda: out and f.app == "code")
        out[0].write("workspace>>2\nactivewindow>>firefox,A, b>>c\n".encode())
        await until(lambda: f.app == "firefox")
        out[0].write(b"activewindow>>,\n")
        await until(lambda: f.app == "")
        out[0].close()
        await until(lambda: f._began is None)
    finally:
        task.cancel()
        server.close()


# ---- in the core --------------------------------------------------------------------------------------------------
@pytest.fixture
def deep(core, desk, monkeypatch):
    monkeypatch.setattr(module, "FOCUS_EVERY", 0.01)
    core.focus.forced = True
    return core


async def test_what_can_wait_is_held_and_told_once(deep, desk):
    await deep._nudge("app", "main in app has 1 new commit.", "Sam: Fix")
    deep.can.reminders.add(text="tea", at=(datetime.now() - timedelta(seconds=1)).isoformat(), fired=False)
    deep.job(deep._ring())
    await until(lambda: len(deep.held.all()) == 2)
    deep.job(deep._release())
    await asyncio.sleep(0.05)
    assert not desk.told and not events(deep, "notice") and not events(deep, "reminder")
    assert events(deep, "focus")[-1] == {"on": True, "forced": True, "held": 2}
    desk.locked, deep.focus.forced = True, False
    await asyncio.sleep(0.05)
    assert not desk.told  # you aren't there
    desk.locked = False
    await until(lambda: desk.told)
    await asyncio.sleep(0.05)
    [(title, text)] = desk.told
    assert title == "While you were busy" and "main in app has 1 new commit." in text and "Reminder: tea" in text
    assert not deep.held.all() and events(deep, "focus")[-1]["held"] == 0


async def test_approvals_failures_and_builds_interrupt(deep, desk):
    await deep._nudge("app", "cargo test in app has ended.", urgent=True)
    deep._trouble("The calendar", OSError("no network"))
    asked = asyncio.create_task(deep._ask("command", "Run this command", "make"))
    await until(lambda: len(desk.told) == 3)
    assert {t for _, t in desk.told} == {"cargo test in app has ended.", "The calendar stopped working: no network", "Run this command"}
    await deep.halt()
    await asked
    assert not deep.held.all()


async def test_the_briefing_waits_for_the_end_of_focus(deep, desk):
    deep.can.tasks.add(title="x", status="doing")
    deep.settings["briefing"] = "00:00"
    deep.job(deep._brief())
    await asyncio.sleep(0.05)
    assert not deep.turns
    deep.focus.forced = False
    await until(lambda: deep.turns)


async def test_asking_for_focus(core, desk):
    assert (await core.do_focus("on"))["on"] and core.settings["focus"] == "auto"
    core._hold("One")
    assert await core.do_held() and core.focus.active and not await core.do_held()
    assert not (await core.do_focus("off"))["on"] and core.settings["focus"] == "off" and not core.focus.on
    await core.do_focus("auto")
    assert core.focus.on
    with pytest.raises(ValueError):
        await core.do_focus("maybe")
    await core.do_set({"focus_apps": "zed"})
    assert core.focus.apps == "zed"
