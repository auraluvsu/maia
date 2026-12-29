"""The natural voice, with a small script standing in for its process."""

import asyncio
import sys

import pytest

from maia import models, qwen
from maia.voice import Voice
from test_core import core, events, until  # noqa: F401 (core is a fixture)

FAKE = """
import json, sys, threading, time
stopped = 0
def out(**m): print(json.dumps(m), flush=True)
jobs = []
def listen():
    global stopped
    for line in sys.stdin:
        m = json.loads(line)
        if "stop" in m: stopped = m["stop"]
        else: jobs.append(m)
if sys.argv[1] == "customvoice": out(error="no memory"); sys.exit()
threading.Thread(target=listen, daemon=True).start()
out(ready=True)
while True:
    if not jobs: time.sleep(0.002); continue
    m = jobs.pop(0)
    if m["text"] == "Crash.": sys.exit()
    for i in range(50 if "long" in m["text"] else 3):
        if stopped >= m["id"]: break
        out(id=m["id"], pcm="AAAA" * 800); time.sleep(0.01)
    out(id=m["id"], done=True)
"""


@pytest.fixture
async def voice(monkeypatch):
    monkeypatch.setattr(qwen.Qwen, "command", lambda self, kind: [sys.executable, "-c", FAKE, kind])
    monkeypatch.setattr(qwen, "available", lambda: {n: v[2] for n, v in qwen.VOICES.items()})

    class Speaker(Voice):
        can_speak = True

        async def speak(self, text, voice, speed): return f"kokoro {voice}", 24000

    v = Speaker()
    yield v
    await v.stop()


async def said(voice, text, name="qwen_emma"):
    return [pcm async for pcm, _ in voice.stream(text, name, 1.0)]


async def test_streams_and_stops(voice):
    await voice.use("qwen_emma")
    assert voice.ready_for("qwen_heart") and not voice.ready_for("bf_emma")
    assert len(await said(voice, "Hi.")) == 3
    stream = voice.stream("Something long.", "qwen_emma", 1.0)
    await anext(stream)
    await stream.aclose()
    assert await said(voice, "Next.") == ["AAAA" * 800] * 3  # nothing left over from the one before
    await voice.use("bf_emma")
    assert not voice.qwen.running


async def test_kokoro_takes_over(voice):
    await voice.use("qwen_serena")  # does not load
    assert "no memory" in voice.trouble
    assert await said(voice, "Hi.", "qwen_serena") == ["kokoro bf_emma"]
    await voice.use("qwen_heart")
    voice.trouble = ""
    assert await said(voice, "Crash.", "qwen_heart") == ["kokoro af_heart"]
    assert voice.trouble and await said(voice, "Hi.") == ["kokoro bf_emma"]


async def test_the_window_gets_pieces_then_a_pause(core, voice):
    core.voice, core.settings["voice"], core.settings["voice_name"] = voice, True, "qwen_emma"
    await voice.use("qwen_emma")
    talk = asyncio.create_task(core._talk())
    try:
        core._say("One sentence here.")
        core._said()
        await until(lambda: any(a["pause"] for a in events(core, "audio")))
        sent = events(core, "audio")
        assert [a["parts"] for a in sent] == [["One sentence here."], [], [], []]
        assert [bool(a["pcm"]) for a in sent] == [True, True, True, False]
        core._say("A long one that is cut off.")
        await until(lambda: len(events(core, "audio")) > 5)
        core._hush()
        await asyncio.sleep(0.05)
        count = len(events(core, "audio"))
        await asyncio.sleep(0.1)
        assert len(events(core, "audio")) == count
    finally:
        talk.cancel()


async def test_choosing_a_model(core, tmp_path, monkeypatch):
    folder = tmp_path / "big"
    folder.mkdir()
    (folder / "Big-Q4.gguf").write_bytes(b"x")
    (folder / "mmproj.gguf").write_bytes(b"x")
    monkeypatch.setattr(models, "default_dirs", lambda: [folder])
    loads = []

    async def reload(): loads.append(core.cfg.model_path)

    core.do_reload, own = reload, core.cfg.model_path
    with pytest.raises(ValueError):
        await core.do_set({"model": "nope"})
    await core.do_set({"model": "Big-Q4"})
    await until(lambda: loads)
    assert loads[0].endswith("Big-Q4.gguf") and "--mmproj" in core.cfg.cli_args and core.can.look
    await core.do_set({"model": ""})
    assert core.cfg.model_path == own and "--mmproj" not in core.cfg.cli_args and core.can.look is None


async def test_turning_the_voice_off(core, voice):
    core.voice, core.settings["voice_name"] = voice, "qwen_emma"
    voice._stt = voice._tts = object()
    await voice.use("qwen_emma")
    process = voice.qwen._proc
    core.listener.wake = True
    core.listener.set("live", "button")
    assert not (await core.do_set({"voice_on": False}))["voice_on"]
    assert process.returncode is not None and voice._stt is voice._tts is None
    assert core.listener.mode == "off" and not voice.trouble
    for request in (core.do_read("Hello there."), core.do_live(True), core.do_transcribe("")):
        with pytest.raises(ValueError, match="voice is off"):
            await request
    core.settings["voice"] = True
    core._say("Nothing.")
    assert core.speech.empty() and await said(voice, "Hi.") == []
    # Nothing else loads it: a reload, another voice, or waiting for her name.
    reloads = []

    async def reload(): reloads.append(1); await voice.use(core.settings["voice_name"])

    core.do_reload = reload
    await core.do_set({"voice_name": "qwen_heart", "wake": False})
    await core.do_set({"wake": True})
    await voice.use("qwen_heart")
    assert not reloads and not voice.qwen.running and core.listener.mode == "off"


@pytest.mark.parametrize("on_gpu", [True, False])
async def test_turning_the_voice_back_on(core, voice, on_gpu):
    core.voice, voice.on_gpu = voice, on_gpu
    core.settings.update(voice_name="qwen_emma", wake=False)
    reloads = []

    async def reload(): reloads.append(1); await voice.use("qwen_emma")

    core.do_reload = reload
    await core.do_set({"voice_on": False})
    await core.do_set({"voice_on": True})
    await until(lambda: voice.ready_for("qwen_emma"))
    assert len(reloads) == on_gpu  # the model only has to make room on the graphics card


async def test_turning_it_off_while_it_loads_or_speaks(voice):
    loading = asyncio.create_task(voice.use("qwen_emma"))
    await until(lambda: voice.qwen._proc)
    await voice.switch_off()
    await loading
    assert not voice.qwen.running and not voice.trouble
    voice.off = False
    await voice.use("qwen_emma")
    stream = voice.stream("Something long.", "qwen_emma", 1.0)
    await anext(stream)
    await voice.switch_off()
    assert len([p async for p in stream]) < 49 and not voice.trouble  # and Kokoro doesn't take over
