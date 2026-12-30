"""What Maia brings up by herself, against stand-ins for the model, the desktop and the accounts."""

import asyncio
from datetime import datetime, timedelta

import pytest

import maia.core as module
from maia import nudges
from maia.abilities import online, web
from test_core import core, events, until  # noqa: F401 (core is a fixture)


@pytest.fixture
def desk(core, monkeypatch):
    """The desktop: whether it is locked, and the notifications it was sent."""
    class Desk:
        locked, told = False, []
    Desk.told = []

    async def locked(): return Desk.locked
    async def notify(*text): Desk.told.append(text)
    monkeypatch.setattr(module.desktop, "locked", locked)
    monkeypatch.setattr(module.desktop, "notify", notify)
    monkeypatch.setattr(module, "BRIEF_EVERY", 0.01)
    monkeypatch.setattr(module, "NETWORK_WAIT", 0.01)
    return Desk


def connect(core, monkeypatch, mail=(), day=(), github=()):
    core.accounts.data |= {"github": True, "google": {"refresh": "x"}}

    async def get_mail(*_): return list(mail)
    async def get_events(*_): return list(day)
    async def waiting(): return list(github)
    monkeypatch.setattr(online, "mail", get_mail)
    monkeypatch.setattr(online, "events", get_events)
    monkeypatch.setattr(core.accounts, "waiting", waiting)


async def test_the_briefing_waits_until_you_are_there_and_comes_once(core, desk):
    core.can.tasks.add(title="Water the plants", status="doing")
    core.settings["briefing"], desk.locked = "00:00", True
    core.job(core._brief())
    await asyncio.sleep(0.05)
    assert not core.turns
    desk.locked = False
    await until(lambda: desk.told)
    await asyncio.sleep(0.05)
    assert core.turns == [("assistant", "The user said hello.")] and len(desk.told) == 1
    assert "Water the plants" in core.engine.messages[0]["content"]  # she can go on about it
    assert nudges.Log(core.nudged.path).briefed(datetime.now())  # also after a restart
    assert not core.nudged.briefed(datetime.now() + timedelta(days=1))


@pytest.mark.parametrize("at", ["", "23:59"])
async def test_no_briefing_before_its_time_or_when_off(core, desk, at):
    core.can.tasks.add(title="x", status="doing")
    core.settings["briefing"] = at
    core.job(core._brief())
    await asyncio.sleep(0.05)
    assert not core.turns


async def test_the_briefing_lets_a_reply_end_first(core, desk):
    core.can.tasks.add(title="x", status="doing")
    core.engine.script = ["one ", 0.1, "two"]
    await core.do_send("hi")
    assert await core.do_briefing()
    assert [t for _, t in core.turns] == ["hi", "one two", "The user said hello."]


async def test_what_the_briefing_is_made_from(core, desk, monkeypatch):
    now = datetime(2026, 12, 30, 9)
    connect(core, monkeypatch, mail=[({"id": "t1"}, {"sender": "anna@x.org", "subject": "Lunch"})],
            day=[{"summary": "Dentist", "start": {"dateTime": "2026-12-30T10:00:00"}, "end": {}}],
            github=[{"kind": "issue", "repo": "me/app", "number": 3, "title": "It broke", "by": "sam", "updated": "2026-12-29"}])

    async def weather(place): raise web.WebError("no network")
    monkeypatch.setattr(web, "weather", weather)
    core.can.tasks.add(title="Late", status="todo", due="2026-12-29")
    core.can.tasks.add(title="Some day", status="todo", due="")
    core.can.reminders.add(text="tea", at="2026-12-30T16:00:00", fired=False)
    facts, whole = await nudges.gather(core.can, "Oslo", now)
    for part in ("Late", "Reminder at 16:00: tea", "Dentist", "anna@x.org: Lunch", "me/app#3: It broke", "no network"):
        assert part in facts
    assert not whole and "Some day" not in facts
    core.can.mode = "off"
    facts, whole = await nudges.gather(core.can, "", now)
    assert whole and "Late" in facts and "Lunch" not in facts and "Dentist" not in facts


async def test_nothing_to_say(core, desk):
    assert await core.do_briefing() is False and not core.turns


async def test_the_briefing_without_an_answer_from_the_model(core, desk):
    async def oneshot(*_): raise module.EngineError("gone")
    core.engine.oneshot = oneshot
    core.can.tasks.add(title="Water the plants", status="doing")
    assert await core.do_briefing() and "Water the plants" in core.turns[0][1]


async def test_the_first_message_after_a_briefing_still_chooses_the_facts(core, desk):
    core.memory.add("Has a cat called Miso")
    for i in range(60):
        core.memory.add(f"Filler fact number {i} about nothing in particular")
    core.can.tasks.add(title="x", status="doing")
    await core.do_briefing()
    await core.do_send("How is my cat?")
    assert "Miso" in core.engine.system_prompt


async def test_the_briefings_time(core):
    assert (await core.do_set({"briefing": " 8:30 "}))["briefing"] == "08:30"
    assert (await core.do_set({"briefing": ""}))["briefing"] == ""
    with pytest.raises(ValueError, match="like 09:00"):
        await core.do_set({"briefing": "nine"})


# ---- before a meeting --------------------------------------------------------------------------
def meeting(minutes=8, **more):
    at = datetime.now().astimezone() + timedelta(minutes=minutes)
    return {"id": "e1", "summary": "Weekly sync: solar panels", "start": {"dateTime": at.isoformat()}, "end": {}, **more}


async def test_a_meeting_is_prepared_once(core, desk, monkeypatch):
    monkeypatch.setattr(module, "MEET_EVERY", 0.01)
    connect(core, monkeypatch, day=[meeting(), meeting(-20, id="e0"), {"summary": "Trip", "start": {"date": "2026-12-30"}}],
            github=[{"kind": "issue", "repo": "me/app", "number": 3, "title": "Solar chart is empty", "url": "https://github.com/me/app/issues/3"}])
    core.memory.add("Has twelve solar panels")
    core.memory.add("Has a weekly sync with the bank")  # shares only plain words
    core.job(core._meet())
    await until(lambda: desk.told)
    await asyncio.sleep(0.05)
    assert len(desk.told) == 1 and "solar panels starts at" in desk.told[0][1]
    [art] = core.can.artifacts.all()
    text = core.can.artifacts.load(art["id"])["content"]
    assert "twelve solar panels" in text and "me/app#3" in text and "bank" not in text
    assert events(core, "changed")[-1]["id"] == ""  # listed, not opened
    await core._prepare(meeting(id="e2"), datetime.now())  # next week's
    assert [a["version"] for a in core.can.artifacts.all()] == [2]


async def test_a_meeting_maia_knows_nothing_about(core, desk, monkeypatch):
    connect(core, monkeypatch)
    await core._prepare(meeting(), datetime(2026, 12, 30, 10))
    assert desk.told == [("Calendar", "Weekly sync: solar panels starts at 10:00.")] and not core.can.artifacts.all()


def test_what_a_meeting_is_about():
    about = nudges.subject(meeting(description="Join: https://zoom.us/j/1 <b>Budget</b>", attendees=[
        {"email": "me@x.org", "self": True}, {"email": "anna.berg@x.org"}, {"displayName": "Sam Lee"}]))
    assert about == "solar panels join budget anna berg sam lee"


# ---- written ahead -----------------------------------------------------------------------------------
@pytest.fixture
async def at(core, desk, monkeypatch):
    """A clock for the core, and a count of the briefings written."""
    now = [datetime(2026, 12, 30, 8, 45)]

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None): return now[0]
    monkeypatch.setattr(module, "datetime", Clock)
    core.can.tasks.add(title="Water the plants", status="doing")
    core.written = 0

    async def oneshot(*_):
        core.written += 1
        return f"Briefing {core.written}."
    core.engine.oneshot = oneshot
    core.job(core._brief())
    return lambda h, m: now.__setitem__(0, datetime(2026, 12, 30, h, m))


async def test_the_briefing_is_written_ahead(core, desk, at):
    await asyncio.sleep(0.05)
    assert not core.written
    at(8, 51)
    await until(lambda: core._staged)
    await asyncio.sleep(0.05)
    assert core.written == 1 and not core.turns
    at(9, 0)
    await until(lambda: core.turns)
    assert core.written == 1 and core.turns == [("assistant", "Briefing 1.")]


async def test_a_late_unlock_gets_a_fresh_one(core, desk, at):
    desk.locked = True
    at(8, 51)
    await until(lambda: core._staged)
    at(10, 0)
    await until(lambda: core._staged.made.hour == 10)
    assert core.written == 1  # nothing changed, so it wasn't put in words again
    core.can.tasks.add(title="Call the bank", status="doing")
    at(11, 0)
    await until(lambda: core.written == 2)
    assert not core.turns
    desk.locked = False
    await until(lambda: core.turns)
    assert core.turns == [("assistant", "Briefing 2.")]


# ---- links and the project of a meeting ----------------------------------------------------------------
def test_links_of_a_meeting():
    event = meeting(hangoutLink="https://meet.google.com/abc", location="Room 2", description=(
        '<a href="https://docs.example.org/d/1?a=1&amp;b=2">Plan</a> (see https://docs.example.org/d/1?a=1&b=2). http://plain.example javascript:alert(1)'))
    assert nudges.links(event) == [("meet.google.com", "https://meet.google.com/abc"), ("docs.example.org", "https://docs.example.org/d/1?a=1&b=2")]
    assert nudges.links(meeting()) == []


@pytest.mark.parametrize("title, found", [
    ("Design sync: Solar-App", "solar_app"), ("solar plans", "solar"), ("Solarium visit", ""), ("Weekly team sync", ""), ("../secrets", "")])
def test_the_project_of_a_meeting(tmp_path, title, found):
    for name in ("solar", "solar_app", "team", "notes"):
        (tmp_path / name / ".git").mkdir(parents=True)
    (tmp_path / "secrets").mkdir()
    assert nudges.project({"summary": title}, tmp_path) == found


async def test_a_meeting_offers_its_project_and_links(core, desk, monkeypatch):
    connect(core, monkeypatch)
    (core.ws.root / "solar" / ".git").mkdir(parents=True)
    await core._prepare(meeting(description="https://zoom.example/j/1"), datetime(2026, 12, 30, 10))
    assert events(core, "notice")[0]["actions"] == [{"name": "Open solar", "project": "solar"}, {"name": "zoom.example", "url": "https://zoom.example/j/1"}]
    [art] = core.can.artifacts.all()
    assert "<https://zoom.example/j/1>" in core.can.artifacts.load(art["id"])["content"]
    opened = []

    async def launch(*argv): opened.append(argv)
    monkeypatch.setattr(module.desktop, "launch", launch)
    assert not opened  # only on a click
    await core.do_open_project("solar")
    assert opened == [("alacritty", "-e", "nvim", str(core.ws.root / "solar"))]
    with pytest.raises(ValueError, match="no git project"):
        await core.do_open_project("../solar")
