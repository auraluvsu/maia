"""The core with Maia's fake llama server standing in for the model."""

import asyncio
import dataclasses
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from maia.config import Config
from maia.engine import ToolCall, ToolDone
from maia.core import Core
from maia.voice import Sentences, Voice, joined, speakable, take


class Model:
    """Stands in for the engine: plays back a scripted reply."""

    ready, exit_reason, last_timings, on_exit = True, None, None, None
    system_prompt, history, tools = "", "", None

    def __init__(self):
        self.script, self.messages, self.asked, self.interrupted = [], [], [], 0

    async def start(self): ...
    async def stop(self): ...
    async def interrupt(self): self.interrupted += 1
    async def read_ahead(self): ...
    async def clear(self): self.messages, self.history = [], ""
    async def oneshot(self, *a): return "The user said hello."

    def ask(self, text):
        self.asked.append(text)
        self.messages.append({"role": "user", "content": text})
        return self.play()

    regenerate = lambda self: self.play()

    async def play(self):
        for piece in self.script:
            if isinstance(piece, ToolCall):
                yield piece
                r = await self.tool_runner(piece)
                yield ToolDone(piece, r.summary, r.output, r.ok)
            elif isinstance(piece, float):
                await asyncio.sleep(piece)
            else:
                yield piece


@pytest.fixture
async def core(tmp_path):
    cfg = Config(model_path=str(tmp_path / "m.gguf"), chats_path=str(tmp_path / "chats"), memory_path=str(tmp_path / "m.md"),
                 about_path=str(tmp_path / "a.md"), permissions_path=str(tmp_path / "p.json"))
    seen = []
    c = Core(lambda e, d: seen.append((e, d)), data_dir=tmp_path / "data", settings_path=tmp_path / "s.json", config=cfg)
    (tmp_path / "work").mkdir()
    c.ws.root = tmp_path / "work"
    runner, c.engine = c.engine.tool_runner, Model()
    c.engine.tool_runner = runner
    c.settings["voice"] = False
    c.seen = seen
    yield c
    await c.stop()


def events(core, name):
    return [d for e, d in core.seen if e == name]


async def until(test, seconds=3):
    async with asyncio.timeout(seconds):
        while not test():
            await asyncio.sleep(0.005)


async def test_a_reply_streams_and_is_saved(core):
    core.engine.script = ["[Start thinking]\n", "hmm", "\n[End thinking]\n\n", "Hel", "lo."]
    await core.do_send("hi")
    await core.turn
    assert "".join(d["text"] for d in events(core, "text")) == "Hello."
    assert events(core, "thought")[0]["text"] == "hmm"
    assert core.turns == [("user", "hi"), ("assistant", "Hello.")]
    assert core.chats.all()[0].messages == core.turns
    assert core.state == "idle"


async def test_a_change_waits_for_approval(core):
    core.engine.script = [ToolCall("1", "write_file", '{"path": "a.txt", "content": "x"}'), "Done."]
    for answer, exists in (("deny", False), ("once", True)):
        core.seen.clear()
        await core.do_send("write it")
        await until(lambda: events(core, "approval"))
        assert not (core.ws.root / "a.txt").exists()
        card = events(core, "approval")[0]
        assert "+x" in card["detail"]
        assert await core.do_answer(card["id"], answer)
        await core.turn
        assert (core.ws.root / "a.txt").exists() is exists


async def test_always_says_what_it_covers(core):
    core.engine.script = [ToolCall("1", "run_command", '{"command": "gh issue close 3"}')]
    await core.do_send("close it")
    await until(lambda: events(core, "approval"))
    card = events(core, "approval")[0]
    assert card["always"] == "Always allow closing and reopening"
    await core.do_answer(card["id"], "deny")
    await core.turn
    core.ws.permissions.grant_kinds({"close"})
    assert (await core.do_hello())["kinds"] == ["close"]
    assert await core.do_remove("kinds", "close") == []


async def test_risky_commands_never_get_always(core):
    core.engine.script = [ToolCall("1", "run_command", '{"command": "rm -rf stuff"}')]
    await core.do_send("clean")
    await until(lambda: events(core, "approval"))
    card = events(core, "approval")[0]
    assert card["danger"] and not card["always"]
    await core.do_answer(card["id"], "deny")
    await core.turn
    assert not events(core, "tool_done")[0]["ok"]


async def test_stop_declines_what_is_waiting(core):
    core.engine.script = [ToolCall("1", "write_file", '{"path": "a.txt", "content": "x"}'), "never"]
    await core.do_send("write")
    await until(lambda: events(core, "approval"))
    await core.do_stop()
    assert not (core.ws.root / "a.txt").exists() and core.waiting == {} and core.state == "idle"


async def test_a_new_message_replaces_the_running_reply(core):
    core.engine.script = ["one ", 5.0, "two"]
    await core.do_send("first")
    await until(lambda: events(core, "text"))
    core.engine.script = ["fine"]
    await core.do_send("second")
    await core.turn
    assert core.turns == [("user", "first"), ("assistant", "one "), ("user", "second"), ("assistant", "fine")]


async def test_new_chat_and_reopening(core):
    core.engine.script = ["Hello."]
    await core.do_send("remember the milk")
    await core.turn
    old = core.chat.id
    await core.do_new_chat()
    assert core.turns == [] and core.chat is None
    view = await core.do_open_chat(old)
    assert [m["text"] for m in view["messages"]] == ["remember the milk", "Hello."]
    assert "remember the milk" in core.engine.history
    with pytest.raises(ValueError):
        await core.do_open_chat("../../etc/passwd")


async def test_links_you_give_are_trusted_but_not_the_models(core):
    core.engine.script = ["ok https://made.up/by-model"]
    await core.do_send("see https://example.com/a")
    await core.turn
    assert "https://example.com/a" in core.can.seen and "https://made.up/by-model" not in core.can.seen


async def test_a_claim_without_a_tool_is_sent_back(core):
    replies = [["I've added a task to water the plants."], [ToolCall("1", "add_task", '{"title": "Water"}'), "Now it is there."]]
    ask = core.engine.ask

    def scripted(text):
        core.engine.script = replies.pop(0)
        return ask(text)
    core.engine.ask = scripted
    await core.do_send("add a task to water the plants")
    await core.turn
    assert [t["title"] for t in core.can.tasks.all()] == ["Water"] and not events(core, "notice")
    replies[:] = [["Done, I opened it."], ["Sure."]]
    await core.do_send("open it")
    await core.turn
    assert "nothing was changed" in events(core, "notice")[0]["text"]
    assert core.turns[-1] == ("assistant", "Done, I opened it.")


@pytest.mark.parametrize("text,claim", [
    ("I've added it.", True), ("I'll set the volume.", True), ("Done.", True), ("I'm capturing that.", True),
    ("I think you should add a test.", False), ("I would open with e4.", False), ("Tea was created in China.", False)])
def test_what_counts_as_a_claim(text, claim):
    from maia.core import CLAIM
    assert bool(CLAIM.search(text)) is claim


async def test_reminders_ring_once(core):
    core.can.reminders.add(text="tea", at=(datetime.now() - timedelta(seconds=1)).isoformat(), fired=False)
    import maia.core as module
    told = []

    async def notify(*a): told.append(a)
    old, module.desktop.notify = module.desktop.notify, notify
    try:
        core.job(core._ring())
        await until(lambda: told)
        await asyncio.sleep(1.2)
    finally:
        module.desktop.notify = old
    assert len(events(core, "reminder")) == 1 == len(told)


async def test_settings(core, tmp_path):
    assert (await core.do_set({"voice_speed": 9}))["voice_speed"] == 1.6
    for bad in ({"nope": 1}, {"voice": "yes"}, {"workspace": "/no/such"}):
        with pytest.raises(ValueError):
            await core.do_set(bad)


async def test_only_listed_requests(core):
    with pytest.raises(ValueError):
        await core.handle("stop_", {})
    with pytest.raises(ValueError):
        await core.do_update("ideas", "x", {"id": "y"})


def test_speech_text():
    s, out = Sentences(), []
    for ch in "Hello there, sir. It is 3.5 degrees.\n```py\nx. y\n```\n- A **bold** item":
        out += s.feed(ch)
    assert out + s.feed("", final=True) == ["Hello there, sir.", "It is 3.5 degrees.", "A bold item"]
    assert speakable("| a | b |\n[docs](http://x)") == "docs"


def test_speech_is_grouped_without_running_dry():
    long = "The paradox says that in a room of twenty-three people, " + "there is an even chance of a match, " * 4 + "which is odd."
    head, rest = take([long, "Next one."], 0)
    assert len(head) == 1 and len(head[0]) <= 110 and head[0].endswith(",")
    assert " ".join([head[0], rest[0]]) == long and rest[1] == "Next one."
    assert take(["One.", "Two.", "Three."], 0) == (["One.", "Two.", "Three."], [])
    assert take([long, "Next."], 10) == ([long, "Next."], [])  # plenty of time: keep it whole
    unbroken = "word " * 60
    assert take([unbroken], 0) == ([unbroken], [])
    assert joined(["Buy flour", "Mix.", "Is it done?", 'He said "go."']) == 'Buy flour. Mix. Is it done? He said "go."'


async def test_speech_order_and_stop(core):
    said = []

    class Fake(Voice):
        can_speak = True

        async def speak(self, text, voice, speed):
            said.append(text)
            await asyncio.sleep(0.05)
            return "A" * 3200, 24000

    core.voice, core.settings["voice"] = Fake(), True
    task = asyncio.create_task(core._talk())
    try:
        core._say("Good question.")
        core._say("Here is why.")
        core._said()
        await until(lambda: events(core, "audio"))
        assert said == ["Good question. Here is why."]
        assert events(core, "audio")[0]["parts"] == ["Good question.", "Here is why."]
        core._say("This one is long enough to be started at once, no waiting.")
        await until(lambda: len(said) == 2)
        core._say("Never spoken.")
        core._hush()
        core._say("After the stop.")
        core._said()
        await until(lambda: len([a for a in events(core, "audio") if a["pcm"]]) == 2)
        assert said[2:] == ["After the stop."]
        core._say("Alone.")  # nothing follows and nobody says so: spoken after a short wait
        await until(lambda: said[-1] == "Alone.")
    finally:
        task.cancel()


class Talker(Voice):
    can_speak = True

    async def speak(self, text, voice, speed): return "A" * 3200, 24000
    async def hear(self, pcm): return ""


async def test_going_on_after_a_pause_is_one_message(core):
    core.voice = Talker()
    core.engine.script = [0.3, "A long enough answer to say out loud."]
    core.listener.mode = "live"
    talk = asyncio.create_task(core._talk())
    try:
        await core._heard("Tell me a story.")
        await core._heard("in ten sentences.")
        assert core.engine.asked[-1] == "Tell me a story in ten sentences."
        assert [t for r, t in core.turns if r == "user"] == ["Tell me a story in ten sentences."]
        assert [m["content"] for m in core.engine.messages if m["role"] == "user"] == ["Tell me a story in ten sentences."]
        await until(lambda: events(core, "audio"))
        await core._heard("Another one.")  # she has spoken: a new message
        assert core.engine.asked[-1] == "Another one."
    finally:
        talk.cancel()


async def test_she_waits_while_you_talk(core):
    core.voice = Talker()
    core.listener.mode, core.listener._sound = "live", [0]
    talk = asyncio.create_task(core._talk())
    try:
        core._say("Something to say.")
        core._said()
        await asyncio.sleep(0.2)
        assert not events(core, "audio")
        core.listener._sound = []
        await until(lambda: events(core, "audio"))
    finally:
        talk.cancel()


async def test_where_the_voice_runs(core, tmp_path):
    big = tmp_path / "m.gguf"
    for gb, on_gpu, batches in ((3, True, False), (6, False, False), (20, True, True)):
        with open(big, "wb") as f:
            f.truncate(gb << 30)  # takes no space on the disk
        core._vram = 8 << 30
        core._pick_model()
        assert (core.voice.on_gpu, "-ub" in core.cfg.cli_args) == (on_gpu, batches), gb


async def test_a_voice_cannot_approve(core):
    core.listener.mode = "live"
    asked = asyncio.create_task(core._ask("command", "Run this?", "rm x"))
    await until(lambda: core.waiting)
    await core._heard("Yes, approve it.")
    await core._interrupted(False)  # talking over her doesn't answer it either
    assert core.waiting and not core.engine.asked
    await core._heard("No, don't.")
    assert (await asked)["answer"] == "deny"


async def test_a_failure_is_shown_once_until_it_works_again(core, capfd):
    async def broken(*a):
        raise OSError("no speaker")
        yield
    core._say = lambda text: core.speech.put_nowait((core.speech_id, text))
    core.voice.stream = broken
    core.job(core._talk())
    for text in ("One is said here, at some length.", "Two is said here, at some length."):
        core._say(text)
        core._said()
        await asyncio.sleep(0.05)
    assert [n["text"] for n in events(core, "notice")] == ["Speech stopped working: no speaker"]
    assert "OSError: no speaker" in capfd.readouterr().err  # for MAIA_DEBUG


async def test_always_allowed_can_be_seen_and_taken_back(core, tmp_path):
    core.ws.permissions.grant(tmp_path / "docs")
    core.ws.permissions.grant_command("make test")
    assert events(core, "changed")[-1] == {"what": "commands", "id": "", "items": ["make test"]}
    assert (await core.do_hello())["folders"] == [str(tmp_path / "docs")]
    assert await core.do_remove("commands", "make test") == [] and not core.ws.permissions.allows_command("make test")
    assert await core.do_remove("folders", str(tmp_path / "docs")) == []


async def test_the_first_message_chooses_the_facts(core):
    core.memory.add("Has a cat called Miso, who is eleven years old and sleeps on the warm end of the keyboard")
    core.engine.system_prompt = same = core._system()
    await core.do_send("How is my cat?")
    assert core.engine.system_prompt is same  # they all fit: the prompt the model has read stays
    await core.do_new_chat()
    for i in range(60):
        core.memory.add(f"Filler fact number {i} about nothing in particular")
    core.engine.system_prompt = core._system()
    assert "Miso" not in core.engine.system_prompt
    await core.do_send("How is my cat?")
    assert "Miso" in core.engine.system_prompt
    before = core.engine.system_prompt
    await core.do_send("And the weather?")
    assert core.engine.system_prompt is before


def queued(core):
    out = []
    while not core.speech.empty():
        id_, text = core.speech.get_nowait()
        if text and id_ == core.speech_id:
            out.append(text)
    return out


async def test_hushing_her_does_not_stop_the_reply(core, monkeypatch):
    monkeypatch.setattr(Voice, "can_speak", True)
    core.settings["voice"] = True
    core.engine.script = ["The first sentence is here. ", 0.1, "The second sentence is here. ", "And the third one."]
    await core.do_send("hi")
    await until(lambda: core.speech.qsize())
    await core.do_hush()
    await until(lambda: events(core, "turn_done"))
    assert core.turns[-1][1].endswith("And the third one.") and queued(core) == []
    core.engine.script = ["The next reply is spoken again."]
    await core.do_send("hi")
    await until(lambda: len(events(core, "turn_done")) == 2)
    assert queued(core) == ["The next reply is spoken again."]


async def test_github_is_watched(core, monkeypatch):
    import maia.core
    told, item = [], {"kind": "issue", "repo": "me/app", "title": "It broke"}

    async def notify(*text): told.append(text)
    async def news(): return [item], [item] if events(core, "notice") else []
    monkeypatch.setattr(maia.core.desktop, "notify", notify)
    monkeypatch.setattr(maia.core, "WATCH_EVERY", 0.01)
    core.accounts.data["github"] = True
    monkeypatch.setattr(core.accounts, "news", news)
    core.job(core._watch())
    await until(lambda: told)
    assert "1 open issue" in events(core, "notice")[0]["text"] and told[0] == ("GitHub", "New issue in me/app: It broke")


async def test_connecting_an_account_offers_its_tools(core, monkeypatch):
    async def waiting(): return []
    monkeypatch.setattr(core.accounts, "waiting", waiting)
    assert await core.do_connect("github") == {"github": True, "google": False}
    assert "more_tools" in str(core.engine.tools) and "GitHub" in core.engine.system_prompt
    await core.do_disconnect("github")
    assert "more_tools" not in str(core.engine.tools) and "GitHub" not in core.engine.system_prompt


async def test_tools_are_loaded_for_the_chat_that_needs_them(core):
    core.accounts.data |= {"github": True, "google": {"refresh": "x"}}
    core._give_tools()
    has = lambda name: name in {s["function"]["name"] for s in core.engine.tools}
    core.engine.script = ["Two."]
    await core.do_send("How many issues are open?")
    await core.turn
    assert has("github_open") and not has("search_mail")
    await core.do_send("Thanks. And how are you?")
    await core.turn
    assert has("github_open")  # they stay for the chat
    old = core.chat.id
    await core.do_new_chat()
    assert not has("github_open") and has("more_tools")
    core.engine.script = [ToolCall("1", "more_tools", '{"group": "mail"}'), "Done."]
    await core.do_send("Did Anna write?")
    await core.turn
    assert has("search_mail")
    await core.do_open_chat(old)
    assert has("github_open") and not has("search_mail")


async def test_reading_a_reply_again(core, monkeypatch):
    monkeypatch.setattr(Voice, "can_speak", True)
    await core.do_read("**Hello** there, this is one.\n\n```\ncode\n```\nAnd this is two.")  # even with speech off
    assert queued(core) == ["Hello there, this is one.", "And this is two."]
    with pytest.raises(ValueError, match="nothing to read"):
        await core.do_read("```\ncode\n```")
    assert (await core.do_set({"voice_volume": 7}))["voice_volume"] == 1.0


# ---- what the / commands use -----------------------------------------------------------------------------
async def test_tools_can_be_limited(core):
    names = lambda: {s["function"]["name"] for s in core.engine.tools}
    await core.do_set({"tools": "read"})
    assert {"read_file", "run_command", "web_search"} <= names()
    assert not names() & {"write_file", "edit_file", "add_task", "open_app", "remember", "media"}
    for name, args in (("add_task", '{"title": "x"}'), ("write_file", '{"path": "a", "content": "b"}')):
        assert not (await core.engine.tool_runner(ToolCall("1", name, args))).ok
    assert not core.can.tasks.all() and not core.waiting and not list(core.ws.root.iterdir())
    refused = await core.engine.tool_runner(ToolCall("1", "run_command", '{"command": "touch a"}'))
    assert not refused.ok and not core.waiting and not list(core.ws.root.iterdir())
    assert "/tools all" in core.engine.system_prompt
    await core.do_set({"tools": "off"})
    assert not core.engine.tools and "turned your tools off" in core.engine.system_prompt
    assert not (await core.engine.tool_runner(ToolCall("1", "read_file", '{"path": "a"}'))).ok
    await core.do_set({"tools": "all"})
    assert {"write_file", "add_task"} <= names()
    with pytest.raises(ValueError):
        await core.do_set({"tools": "some"})


async def test_every_tool_is_sorted_into_reading_or_not():
    from maia.abilities import READS, REGISTRY
    assert READS <= set(REGISTRY)


async def test_your_own_system_prompt(core):
    core.cfg.system_prompt = "From the file."
    assert "From the file." in core._system()
    await core.do_set({"system": "Talk like a pirate."})
    assert "Talk like a pirate." in core.engine.system_prompt and "From the file." not in core.engine.system_prompt
    await core.do_set({"system": ""})
    assert "From the file." in core.engine.system_prompt


async def test_she_knows_which_project_and_model_are_hers(core):
    code = Path(__file__).resolve().parent.parent
    core.cfg.model_path = "/models/First-9B.gguf"
    assert f'"maia" is you: your own source code, in {code}.' in core._system() and "First-9B." in core._system()
    core.cfg.model_path = "/models/Second-35B.gguf"
    assert "Second-35B." in core._system() and "First-9B" not in core._system()


async def test_about_me_is_written_and_used(core, tmp_path):
    assert await core.do_about() == ""
    assert await core.do_about("  I keep bees.\n") == "I keep bees."
    assert (tmp_path / "a.md").read_text() == "I keep bees.\n" and "I keep bees." in core.engine.system_prompt
    (tmp_path / "real.md").write_text("old")
    (tmp_path / "a.md").unlink()
    (tmp_path / "a.md").symlink_to(tmp_path / "real.md")
    await core.do_about("new")
    assert (tmp_path / "a.md").is_symlink() and (tmp_path / "real.md").read_text() == "new\n"


async def test_facts_are_suggested_and_only_saved_when_accepted(core):
    with pytest.raises(ValueError):
        await core.do_suggest()
    core.turns = [("user", "I use Fedora"), ("assistant", "Nice.")]
    core.memory.add("Has a cat")
    asked = []

    async def oneshot(system, *_):
        asked.append(system)
        return "Here:\n- Uses Fedora\n- has a cat\n- none\n- Uses Fedora"
    core.engine.oneshot = oneshot
    assert await core.do_suggest() == ["Uses Fedora"] and "I use Fedora" in asked[0]
    assert core.memory.all() == ["Has a cat"]
    assert await core.do_accept(["Uses Fedora"]) == ["Has a cat", "Uses Fedora"]


async def test_thinking_became_three_choices(core, tmp_path):
    import json
    path = tmp_path / "old.json"
    path.write_text(json.dumps({"thinking": True, "tools": "nonsense"}))
    c = Core(lambda e, d: None, data_dir=tmp_path / "d2", settings_path=path, config=core.cfg)
    assert c.settings["reasoning"] == "on" == c.cfg.reasoning and c.settings["tools"] == "all"
    await core.do_set({"reasoning": "auto"})
    assert core.cfg.reasoning == "auto"


async def test_a_model_can_be_a_file(core, tmp_path):
    file = tmp_path / "other.gguf"
    with pytest.raises(ValueError):
        await core.do_set({"model": str(file)})
    file.write_text("x")
    await core.do_set({"model": str(file)})
    assert core.cfg.model_path == str(file) and str(file) in (await core.do_hello())["models"]


# ---- the active window -------------------------------------------------------------------------------------
async def test_the_model_is_told_of_a_window_once(core, monkeypatch):
    import maia.core
    window = ['Alacritty, "nvim core.py", workspace 3']

    async def active(): return window[0]
    monkeypatch.setattr(maia.core.desktop, "active_window", active)
    core.engine.script = ["Fine."]

    async def told(text):
        await core.do_send(text)
        await core.turn
        return "window in front" in core.engine.asked[-1]
    assert await told("fix this") and "nvim core.py" in core.engine.asked[-1]
    assert not await told("thanks")  # it is the same one
    window[0] = 'firefox, "News", workspace 1'
    assert await told("and this?")
    assert [t for r, t in core.turns if r == "user"] == ["fix this", "thanks", "and this?"]  # neither shown nor saved
    await core.do_new_chat()
    assert await told("hello")
    window[0] = None
    assert not await told("and now?")
