"""The open microphone, with scripted speech: loud frames are speech, and the ears are told the words."""

import asyncio

import numpy as np
import pytest

from maia.listen import FRAME, Ears as RealEars, Listener, is_echo, meaning, named, without_name


class Ears:
    def __init__(self):
        self.text, self.done, self.asked = "", 0.9, 0

    def speech(self, frame):
        return float(abs(frame).max() > 0.1)

    def called(self, audio):
        self.asked += 1
        return named(self.text)

    def words(self, audio):
        return self.text

    def finished(self, audio):
        return self.done


class Room:
    """Speaks into a listener and notes what it does."""

    def __init__(self):
        self.ears, self.log, self.spoken, self.busy = Ears(), [], "", False

        async def heard(text): self.log.append(("heard", text))
        async def interrupt(all_): self.log.append(("interrupt", all_))
        self.li = Listener(self.ears, heard=heard, interrupt=interrupt, busy=lambda: self.busy, spoken=lambda: self.spoken,
                           changed=lambda m, by: self.log.append(("mode", m)), duck=lambda on: self.log.append(("duck", on)),
                           hearing=lambda t: None)
        self.li.wake = True

    async def hear(self, seconds, loud, playing=False):
        for _ in range(round(seconds * 16000 / FRAME)):
            self.li.feed((np.ones(FRAME) * (16000 if loud else 0)).astype("<i2").tobytes(), playing)
            await asyncio.sleep(0.001)
        await asyncio.sleep(0.03)

    async def say(self, text, seconds=1.0, pause=0.6, playing=False):
        self.ears.text = text
        await self.hear(seconds, True, playing)
        await self.hear(pause, False, playing)

    def got(self, kind):
        return [v for k, v in self.log if k == kind]


@pytest.fixture
async def room():
    return Room()


@pytest.mark.parametrize("text, yes", [
    ("Maia, what's the time?", True), ("Hey Maia.", True), ("OK, Maya", True), ("maia", True),
    ("My answer is no", False), ("Mayor Johnson spoke.", False), ("Maria, come here", False), ("Mia said so", False), ("I like Maia", False),
    ("Maya's late", False), ("Maybe we should", False), ("", False)])
def test_name(text, yes):
    assert named(text) is yes


def test_what_was_meant():
    assert without_name("Hey Maia, what's the time?") == "What's the time?"
    assert without_name("What's the time, Maia?") == "What's the time?"
    assert without_name("What's the time, Maya?") == "What's the time?"
    for text, kind in {"Stop.": "stop", "Maia, stop!": "stop", "Okay, hold on.": "stop", "Goodbye, Maia.": "bye",
                       "That's all, thanks.": "bye", "Mm-hmm.": "nod", "Yeah, okay.": "nod", "Maia?": "", "": "",
                       "Stop the music": "say", "Yes, do it": "say", "Say goodbye to Tom for me": "say"}.items():
        assert meaning(text) == kind, text


def test_echo():
    spoken = "The capital of France is Paris, which lies on the Seine."
    assert is_echo("capital of France is Paris", spoken)
    assert not is_echo("no, I meant the capital of Spain", spoken)
    assert not is_echo("wait, what about Lyon", spoken)


async def test_only_her_name_starts_it(room):
    room.li.set("wake")
    await room.say("I think we should order a pizza tonight.", 6)
    assert room.got("heard") == [] and room.li.mode == "wake" and not room.li.talking
    await room.say("Maia, what's the time?", 1.5)
    assert room.got("heard") == ["What's the time?"] and room.li.mode == "live"
    await room.say("And tomorrow?")
    assert room.got("heard")[-1] == "And tomorrow?"


async def test_her_name_is_dropped_when_it_is_misspelt(room):
    room.ears.called = lambda audio: True  # recognised by its sound
    room.li.set("wake")
    await room.say("Hey Mayor, what's the time?", 1.5)
    assert room.got("heard") == ["What's the time?"]
    await room.say("Mayor Johnson spoke.")
    assert room.got("heard")[-1] == "Mayor Johnson spoke."


async def test_her_own_name_from_her_is_not_you_calling(room):
    room.spoken = "Hello, I'm Maia."
    room.li.set("wake")
    await room.say("Maia.", 0.8, playing=True)
    assert room.li.mode == "wake"  # the microphone hears her say it
    await room.say("Maia.", 0.8)
    assert room.li.mode == "live"  # she is quiet, so that was you


def test_the_detector_starts_afresh_after_a_long_quiet():
    class Vad:
        p = 0.0

        def run(self, _, given):
            return [[self.p]], given["h"] + 1, given["c"] + 1
    ears = RealEars(None)
    ears._vad, frame = Vad(), np.zeros(FRAME, "float32")
    for _ in range(ears.FORGET - 1):
        ears.speech(frame)
    assert ears._h.max() == ears.FORGET - 1
    ears.speech(frame)
    assert ears._h.max() == 0
    ears._vad.p = 0.9
    for _ in range(ears.FORGET + 5):
        ears.speech(frame)
    assert ears._h.max() == ears.FORGET + 5  # never in the middle of speech


async def test_name_alone_then_question(room):
    room.li.set("wake")
    await room.say("Maia.", 0.6)
    assert room.li.mode == "live" and room.got("heard") == []
    await room.say("What's the time?")
    assert room.got("heard") == ["What's the time?"]


async def test_waits_while_you_think(room):
    room.li.set("live", "button")
    room.ears.done = 0.1
    await room.say("Can you remind me", 1, pause=1.0)
    assert room.got("heard") == []
    room.ears.done = 0.9
    await room.say("Can you remind me to call Sam?", 1)
    assert room.got("heard") == ["Can you remind me to call Sam?"]
    await room.say("I went to the shop and", 1, pause=1.5)
    assert len(room.got("heard")) == 1
    await room.hear(1.5, False)
    assert len(room.got("heard")) == 2


async def test_talking_over_her(room):
    room.li.set("live", "button")
    room.spoken = "The capital of France is Paris, which lies on the Seine."
    await room.say("capital of France is Paris", 1, playing=True)
    await room.say("Mm-hmm.", 0.4, playing=True)
    assert room.got("interrupt") == [] and room.got("heard") == [] and room.got("duck")[-1] is False
    await room.say("No, I meant Spain.", 1.2, playing=True)
    assert room.got("interrupt")[0] is False and room.got("heard") == ["No, I meant Spain."]


async def test_yes_is_an_answer_when_she_is_quiet(room):
    room.li.set("live", "button")
    room.spoken = "Shall I say yes?"
    await room.say("Yes.", 0.4)
    assert room.got("heard") == ["Yes."]


async def test_stop_and_goodbye(room):
    room.li.set("live", "name")
    await room.say("Stop.", 0.4, playing=True)
    assert room.got("interrupt")[-1] is True and room.li.mode == "live" and room.got("heard") == []
    await room.say("Goodbye.", 0.5)
    assert room.li.mode == "wake" and room.got("mode") == ["live", "wake"]


async def test_quiet_ends_it_but_not_while_she_works(room):
    room.li.PATIENCE = {"name": 0.5}
    room.li.set("live", "name")
    room.busy = True
    await room.hear(1, False)
    assert room.li.mode == "live"
    room.busy = False
    await room.hear(1, False)
    assert room.li.mode == "wake"
    room.li.wake = False
    room.li.set("live", "name")
    await room.hear(1, False)
    assert room.li.mode == "off"
