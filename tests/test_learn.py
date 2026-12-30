"""Learning about the user: what is read, what is asked, and what is kept."""

import asyncio
from datetime import date, timedelta

import pytest

import maia.core as module
from maia import learn
from maia.memory import HEADER, WARM, FactsSource, MemoryStore
from test_core import core, events, queued, until  # noqa: F401 (core is a fixture)


@pytest.mark.parametrize("message, own", [
    ("I hate mushrooms, find me a recipe", "I hate mushrooms, find me a recipe"),
    ("Translate to French: I live in Berlin", ""), ("Please summarise this. I grew up in Kenya", ""), ("Fix the grammar: my wife have a farm", ""),
    ("Mail from Anna: I am vegetarian. What do I cook?", ""), ('He said "I love jazz" to me', "He said to me"), ("What does 'I am the walrus' mean?", "What does mean?"),
    ("I'm a nurse and don't sleep well, it's hard", "I'm a nurse and don't sleep well, it's hard"), ("I use Fedora\n> I use Arch\n```\nI = 1\n```", "I use Fedora"),
    ("I use this config:\n\n" + "x = 1\n" * 300, "I use this config"), ("y " * 900, "")])
def test_only_your_own_words_are_read(message, own):
    assert learn.own_words(message) == own


def test_no_prompt_without_own_words():
    assert learn.learn_prompt(["Translate this: I am a cat"]) is None
    assert "- I keep bees\n" in learn.learn_prompt(["I keep\nbees", "Summarize this: x"])


@pytest.mark.parametrize("answer, got", [
    ("new", ("new", "")), ("replaces 2", ("replaces", "Lives in Leeds")), ('"Same 1"', ("same", "Has a cat called Miso")),
    ("replaces 9", ("same", "")), ("replaces", ("same", "")), ("I think both", ("same", "")), ("", ("same", ""))])
def test_reading_a_decision(answer, got):
    assert learn.parse_decision("Moved to York", answer, ["Has a cat called Miso", "Lives in Leeds"]) == got


def test_a_vaguer_fact_replaces_nothing():
    assert learn.parse_decision("Has a cat", "replaces 1", ["Has a cat called Miso"]) == ("same", "Has a cat called Miso")


def test_what_is_over_is_no_fact():
    said = "- Lives in York\n- Previously lived in Leeds\n- Used to play the cello"
    assert learn.parse_facts(said, []) == ["Lives in York"] and learn.parse_facts("- No longer eats meat", []) == ["No longer eats meat"]


def test_what_is_near():
    close = lambda texts, _: [0.9 if "cat" in t else 0.2 for t in texts]
    assert learn.near("Has a cat", ["Uses Go", "Owns a cat"], close) == ["Owns a cat"]
    assert learn.near("Has a cat", ["Uses Go", "Owns a cat"], lambda *_: None) == ["Owns a cat"]  # by words


# ---- what is known of a fact ----------------------------------------------------------------------------
def test_pins_and_replacing(tmp_path):
    s = MemoryStore(tmp_path / "m.md")
    for f in ("Lives in Leeds", "Uses Go", "Likes tea"):
        s.add(f)
    s.pin("Lives in Leeds", True)
    s.pin("Never heard of", True)
    assert s.replace("Lives in Leeds", "Lives in York") and s.all() == ["Lives in York", "Uses Go", "Likes tea"] and s.pinned() == ["Lives in York"]
    assert not s.replace("Lives in Leeds", "x") and s.replace("Uses Go", "Likes tea") and s.all() == ["Lives in York", "Likes tea"]
    s.forget(1)
    s.add("Lives in York")
    assert s.pinned() == []
    (tmp_path / "m.json").write_text("nonsense")
    assert s.pinned() == [] and s.warmth(["Uses Go"]) == [0.0]


def test_use_keeps_a_fact_warm_for_a_while(tmp_path):
    s, day = MemoryStore(tmp_path / "m.md"), date(2026, 12, 30)
    s.add("Uses Go")
    for _ in range(9):
        s.used(["Uses Go"], day)
    assert s.warmth(["Uses Go", "Other"], day) == [WARM, 0.0]
    assert s.warmth(["Uses Go"], day + timedelta(days=60)) == [pytest.approx(WARM / 2)]


def test_pinned_facts_come_first_but_leave_room(tmp_path):
    s = MemoryStore(tmp_path / "m.md")
    facts = [f"Fact number {i}" for i in range(10)]
    for f in facts:
        s.add(f)
    for f in facts[:4]:
        s.pin(f, True)
    block = FactsSource(s).prompt_block(len(HEADER) + 1 + 4 * 16)  # room for four
    assert block.splitlines()[1:] == ["- Fact number 2", "- Fact number 3", "- Fact number 8", "- Fact number 9"]


# ---- in the core -------------------------------------------------------------------------------------------------
@pytest.fixture
async def quiet(core, monkeypatch):
    """No waiting, and a model with these answers to side jobs, in turn."""
    monkeypatch.setattr(module, "LEARN_EVERY", 0.01)
    monkeypatch.setattr(module, "QUIET", 0)
    answers, asked = [], []

    async def oneshot(system, *_):
        asked.append(system)
        answer = answers.pop(0)
        if isinstance(answer, float):
            await asyncio.sleep(answer)
        return answer
    core.engine.oneshot = oneshot
    core.engine.script = ["Fine."]
    core.memory.add("Lives in Leeds")
    core.answers, core.jobs_asked = answers, asked
    core.job(core._learn())
    return core


async def say(core, text):
    await core.do_send(text)
    await core.turn


async def test_a_found_fact_waits_for_your_answer(quiet):
    quiet.answers += ["- Lives in York\n- Likes tea", "replaces 1"]
    quiet.meaning.closeness = lambda texts, query: [0.9 if "York" in query else 0.1 for _ in texts]
    await say(quiet, "I moved to York. I like tea")
    await until(lambda: events(quiet, "learned"))
    first, second = events(quiet, "learned")[0]["items"]
    assert (first["fact"], first["replaces"], second["fact"], second["replaces"]) == ("Lives in York", "Lives in Leeds", "Likes tea", "")
    assert quiet.memory.all() == ["Lives in Leeds"]  # nothing is saved yet
    assert await quiet.do_learned(first["id"], "save") and quiet.memory.all() == ["Lives in York"]
    assert await quiet.do_learned(first["id"], "undo") and quiet.memory.all() == ["Lives in Leeds"]
    assert await quiet.do_learned(second["id"], "decline") and not await quiet.do_learned(second["id"], "save")
    quiet.answers += ["- Likes tea"]
    await say(quiet, "Did I say I like tea?")
    await until(lambda: not quiet._unread)
    assert len(events(quiet, "learned")) == 1  # it doesn't ask again


async def test_a_fact_is_replaced_only_once(quiet):
    quiet.answers += ["- Lives in York\n- Left Leeds in May", "replaces 1", "replaces 1"]
    quiet.meaning.closeness = lambda texts, _: [0.9 for _ in texts]
    await say(quiet, "I moved from Leeds to York")
    await until(lambda: events(quiet, "learned"))
    assert [i["fact"] for i in events(quiet, "learned")[0]["items"]] == ["Lives in York"]


async def test_saving_by_itself(quiet):
    quiet.settings["learn"] = "self"
    quiet.answers += ["- Likes tea"]
    await say(quiet, "I like tea")
    await until(lambda: events(quiet, "learned"))
    [item] = events(quiet, "learned")[0]["items"]
    assert item["state"] == "saved" and quiet.memory.all() == ["Lives in Leeds", "Likes tea"]
    await quiet.do_learned(item["id"], "undo")
    assert quiet.memory.all() == ["Lives in Leeds"]


async def test_a_new_message_goes_before_learning(quiet):
    quiet.answers += [5.0]
    await say(quiet, "I like tea")
    await until(lambda: quiet.jobs_asked)
    quiet.answers += ["- none"]
    await say(quiet, "and coffee")
    await until(lambda: len(quiet.jobs_asked) == 2 and not quiet._unread)
    assert "- I like tea\n- and coffee" in quiet.jobs_asked[1]


async def test_what_is_not_learned_from(quiet):
    quiet.settings["learn"] = "off"
    await say(quiet, "I like tea")
    await until(lambda: not quiet._unread)
    quiet.settings["learn"] = "ask"
    await say(quiet, "Translate this: I like tea")
    await until(lambda: not quiet._unread)
    assert not quiet.jobs_asked and not events(quiet, "notice")


# ---- the idea board ------------------------------------------------------------------------------------------------
NAPS = "I slept after lunch and felt sharp"


@pytest.fixture
def board(core):
    core.naps = core.can.ideas.add(title="Naps work", kind="theory", summary="They help focus", notes="", status="open")
    core.meaning.closeness = lambda texts, query: [0.7 if "Naps" in t and ("slept" in query or "Sleep" in query) else 0.4 for t in texts]
    core.engine.script = ["Fine."]
    return core


async def test_an_idea_is_pointed_out_once_a_chat(board):
    await say(board, "What is the weather like tomorrow?")
    await say(board, "slept badly")  # too short to tell
    await say(board, f"{NAPS}, does Naps work say so?")  # you named it yourself
    await say(board, NAPS)
    await until(lambda: events(board, "idea_near"))
    await say(board, NAPS)
    await asyncio.sleep(0.05)
    assert [e["title"] for e in events(board, "idea_near")] == ["Naps work"] and not queued(board)
    assert await board.do_link_idea(board.naps["id"]) and not await board.do_link_idea(board.naps["id"])
    assert f"“{NAPS}”" in board.can.ideas.get(board.naps["id"])["notes"]
    await board.do_new_chat()
    await say(board, NAPS)
    await until(lambda: len(events(board, "idea_near")) == 2)


async def test_an_idea_saved_just_now_is_linked_with_the_old_one(board):
    from maia.engine import ToolCall
    board.engine.script = [ToolCall("1", "save_idea", '{"title": "Sleep log", "kind": "project", "summary": "Notes how long I slept"}'), "Saved."]
    await say(board, "I have an idea for a new project, save it")
    await until(lambda: events(board, "idea_near"))
    assert await board.do_link_idea(board.naps["id"])
    old, new = board.can.ideas.all()
    assert old["links"] == [new["id"]] and new["links"] == [old["id"]]


async def test_no_guesses_without_the_embedding_model(board):
    board.meaning.closeness = lambda *_: None
    await say(board, NAPS)
    await asyncio.sleep(0.05)
    assert not events(board, "idea_near") and not events(board, "notice")
