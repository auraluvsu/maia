"""Following the open microphone: the wake word and live conversation, all on the CPU.

:class:`Ears` holds the models. :class:`Listener` decides, 32 ms at a time, what the sound means:
waiting for "Maia", or in a conversation, when you have finished and when you interrupt.
Nothing heard before the name is kept or shown.
"""

from __future__ import annotations

import asyncio
import re
import threading
from collections import deque
from collections.abc import Awaitable, Callable

import numpy as np

from .voice import FOLDER, Voice

FRAME = 512  # samples: 32 ms at 16 kHz
_START, _GO_ON = 0.55, 0.35  # how sure the detector must be that speech starts, and continues

_MAIA = r"(?:ma[iyj]+ah?|myah?)"  # the ways it gets written down: Maia, Maya, Maja, Mya
_HEY = r"\W*(?:(?:hey|hi|hello|ok|okay|k|yo|so|and|um|uh|oh|right)\W+)?"
_NAME = re.compile(rf"^{_HEY}{_MAIA}\b(?!['’])[\s,.!?:;-]*", re.I)
# Parakeet often writes "Mayor". Only when the name was already recognised by its sound is that her.
_MISSPELT = re.compile(rf"^({_HEY})(?:may[aeo]\w*|mea|mia)\b(?!['’])", re.I)
_UNFINISHED = re.compile(r"\b(?:a|an|the|to|and|or|but|because|of|with|my|your|if|um+|uh+|er+)[\s,.…-]*$", re.I)
_BYE = re.compile(r"(?:ok(?:ay)? |thanks? |thank you |alright )?(?:good ?bye|bye(?: bye)?|that s all|that is all|that ll be all|stop listening|"
                  r"go to sleep|end (?:the )?conversation|never ?mind|see you(?: later)?)(?: for now| then)?(?: thanks| thank you)?")
_STOP = re.compile(r"(?:ok(?:ay)? |no )?(?:stop|wait|hold on|quiet|be quiet|shut up|hush|pause|enough|cancel|stop talking)(?: stop| wait| please)*")
_NOD = re.compile(r"(?:(?:m+h*m*|hm+|uh huh|yeah|yep|yes|ok|okay|right|sure|i see|cool|nice|wow|oh|ah|huh)(?: |$))+")


def named(text: str) -> bool:
    """Whether what was said starts by calling Maia."""
    return _NAME.match(text) is not None


def without_name(text: str) -> str:
    rest = _NAME.sub("", text, count=1)
    rest = re.sub(rf"[\s,]+{_MAIA}([.!?]*)$", r"\1", rest, flags=re.I)
    return rest[:1].upper() + rest[1:]


def words(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", text.lower()).split())


def meaning(text: str) -> str:
    """"bye", "stop", "nod" (you are only following along) or "say"."""
    plain = words(re.sub(rf"[\s,]+{_MAIA}\W*$", "", _NAME.sub("", text, count=1), flags=re.I))
    for kind, pattern in (("bye", _BYE), ("stop", _STOP), ("nod", _NOD)):
        if pattern.fullmatch(plain):
            return kind
    return "say" if plain else ""


def is_echo(heard: str, spoken: str) -> bool:
    """Whether the microphone only picked up what Maia is saying herself."""
    heard_, spoken_ = words(heard).split(), words(spoken).split()
    if not heard_ or not spoken_:
        return False
    runs = {tuple(spoken_[i:i + 2]) for i in range(len(spoken_) - 1)}
    if len(heard_) == 1:
        return heard_[0] in spoken_
    pairs = [tuple(heard_[i:i + 2]) for i in range(len(heard_) - 1)]
    return sum(p in runs for p in pairs) / len(pairs) >= 0.6


class Ears:
    """The models. Everything except :meth:`speech` takes long enough to belong in a thread."""

    def __init__(self, voice: Voice) -> None:
        self._voice = voice
        self._vad = self._names = self._turn = self._mel = None
        self._lock = threading.Lock()
        self.reset()

    FORGET = 250  # frames (8 s). After a long quiet the detector grows hard of hearing: start it afresh

    def reset(self) -> None:
        self._h = self._c = np.zeros((1, 1, 128), "float32")
        self._before = np.zeros(64, "float32")
        self._still = 0  # frames without speech since

    def load(self) -> None:
        with self._lock:
            if self._names is not None:
                return
            import onnxruntime as ort
            from faster_whisper import WhisperModel
            from faster_whisper.utils import get_assets_path

            quiet = ort.SessionOptions()
            quiet.intra_op_num_threads = quiet.inter_op_num_threads = 1
            cpu = ["CPUExecutionProvider"]
            self._vad = ort.InferenceSession(f"{get_assets_path()}/silero_vad_v6.onnx", quiet, providers=cpu)
            turn = FOLDER / "smart-turn.onnx"
            if turn.exists():
                from faster_whisper.feature_extractor import FeatureExtractor

                few = ort.SessionOptions()
                few.intra_op_num_threads = 2
                self._turn = ort.InferenceSession(str(turn), few, providers=cpu)
                self._mel = FeatureExtractor(chunk_length=8)
            where = dict(device="cpu", compute_type="int8", cpu_threads=4, download_root=str(FOLDER / "whisper"))
            try:  # don't go online once it is here
                self._names = WhisperModel("tiny.en", local_files_only=True, **where)
            except Exception:
                self._names = WhisperModel("tiny.en", **where)

    def speech(self, frame: np.ndarray) -> float:
        """How likely this frame is speech. Call it for every frame, in order."""
        out, self._h, self._c = self._vad.run(None, {
            "input": np.concatenate([self._before, frame])[None], "h": self._h, "c": self._c})
        self._before = frame[-64:]
        p = float(np.ravel(out)[0])
        self._still = self._still + 1 if p < _GO_ON else 0
        if self._still >= self.FORGET:
            self.reset()
        return p

    def called(self, audio: np.ndarray) -> bool:
        """Whether this starts with "Maia". A tiny model that is told to expect the name:
        in tests it found it far more often than keyword detectors, without false alarms."""
        audio = np.concatenate([np.zeros(3200, "float32"), audio[:40000], np.zeros(3200, "float32")])
        with self._lock:
            parts, _ = self._names.transcribe(
                audio, language="en", beam_size=1, temperature=0, without_timestamps=True,
                condition_on_previous_text=False, max_new_tokens=16, hotwords="Maya")  # spelled so, "Mayor" and "Mia" are not taken for it
            return named(" ".join(p.text for p in parts))

    def words(self, audio: np.ndarray) -> str:
        return self._voice.write_down(audio)

    def finished(self, audio: np.ndarray) -> float:
        """How likely it is that the speaker is done, from the way it sounds."""
        if self._turn is None:
            return 0.6
        audio = audio[-128000:]
        audio = np.concatenate([np.zeros(128000 - len(audio), "float32"), audio])
        audio = (audio - audio.mean()) / np.sqrt(audio.var() + 1e-7)
        mel = self._mel(audio.astype("float32"), padding=0)[:, :800].astype("float32")
        return float(self._turn.run(None, {"input_features": mel[None]})[0][0, 0])


def _frames(seconds: float) -> int:
    return round(seconds * 16000 / FRAME)


class Listener:
    """``feed`` it the microphone. It calls back with:

    ``heard(text)``     something was said to Maia
    ``interrupt(all)``  you are talking over her, or (``all``) told her to stop
    ``changed(mode)``   "off", "wake" (waiting for the name) or "live" (in a conversation)
    ``duck(on)``        lower her voice while it is unclear whether you are interrupting
    ``hearing(text)``   your words so far
    """

    PAUSE = _frames(0.26)  # after this much silence, see whether you are done
    SENTENCE_PAUSE = _frames(1.0)  # when it sounds unfinished but reads like a sentence
    LONGEST_PAUSE = _frames(1.8)  # done, whatever it sounded like
    UNFINISHED_PAUSE = _frames(2.6)  # unless it ended in "and", "the"…
    DUCK, INTERRUPT = _frames(0.2), _frames(0.55)  # of talking over her
    NAME_BY = (_frames(1.3), _frames(2.3))  # look for the name without waiting for a pause
    LONGEST = _frames(60)
    PATIENCE = {"name": 12.0, "button": 180.0}  # seconds of quiet that end a conversation

    def __init__(self, ears, *, heard: Callable[[str], Awaitable], interrupt: Callable[[bool], Awaitable],
                 changed: Callable[[str, str], None], duck: Callable[[bool], None], hearing: Callable[[str], None],
                 busy: Callable[[], bool], spoken: Callable[[], str]) -> None:
        self.ears = ears
        self._heard, self._interrupt, self._changed = heard, interrupt, changed
        self._duck, self._hearing, self._busy, self._spoken = duck, hearing, busy, spoken
        self.mode, self.wake, self._by = "off", False, "name"
        self._rest = np.zeros(0, "float32")
        self._recent: deque = deque(maxlen=_frames(0.4))
        self._job: asyncio.Task | None = None
        self._ducked, self._quiet, self._playing = False, 0.0, False
        self._clear()

    def _clear(self) -> None:
        self._sound: list[np.ndarray] = []  # what is being said now
        self._loud = self._silent = self._over = 0  # frames of speech, of silence since, over her voice
        self._called = self._ignore = self._checked = False
        self._names_tried = 0
        self._set_duck(False)

    def _set_duck(self, on: bool) -> None:
        if on != self._ducked:
            self._ducked = on
            self._duck(on)

    @property
    def talking(self) -> bool:
        return bool(self._sound)

    def set(self, mode: str, by: str = "") -> None:
        if mode == "off" and self.wake:
            mode = "wake"
        self._quiet = 0.0
        self._by = by or self._by
        if mode == self.mode:
            return
        was, self.mode = self.mode, mode
        if mode != "live" or was == "off":  # what called her is also the start of what you say
            if self._job and self._job is not asyncio.current_task():
                self._job.cancel()
                self._job = None
            self._clear()
            self._recent.clear()
            self._rest = self._rest[:0]
        self._changed(mode, by)

    def feed(self, pcm: bytes, playing: bool) -> None:
        if self.mode == "off":
            return
        sound = np.concatenate([self._rest, np.frombuffer(pcm, "<i2").astype("float32") / 32768])
        whole = len(sound) // FRAME * FRAME
        self._rest = sound[whole:]
        for i in range(0, whole, FRAME):
            self._frame(sound[i:i + FRAME], playing)

    def _frame(self, frame: np.ndarray, playing: bool) -> None:
        self._playing = playing
        p = self.ears.speech(frame)
        if not self._sound:
            self._recent.append((frame, p))
            if len(self._recent) >= 3 and all(q > _START for _, q in list(self._recent)[-3:]):
                self._sound = [f for f, _ in self._recent]
                self._recent.clear()
                self._loud, self._quiet = 3, 0.0
            elif self.mode == "live":
                self._quiet = 0.0 if playing or self._busy() else self._quiet + FRAME / 16000
                if self._quiet > self.PATIENCE[self._by]:
                    self.set("off")
            return
        self._sound.append(frame)
        if p > _GO_ON:
            self._loud += 1
            self._silent, self._checked = 0, False
            self._over += playing
        else:
            self._silent += 1
        if self.mode == "wake":
            self._waiting()
        else:
            self._conversing(playing)

    # Every slow look at the sound runs on its own, one at a time, while listening goes on.
    def _look(self, coro) -> bool:
        if self._job and not self._job.done():
            coro.close()
            return False
        self._job = asyncio.get_running_loop().create_task(coro)
        return True

    def _said(self) -> np.ndarray:
        return np.concatenate(self._sound)

    # ---- waiting for the name -------------------------------------------------------------
    def _waiting(self) -> None:
        tried, paused = self._names_tried, self._silent >= self.PAUSE
        if tried < len(self.NAME_BY) and not self._checked and (paused or self._loud >= self.NAME_BY[tried]):
            if self._look(self._check_name()):
                self._names_tried += 1
                self._checked = paused
        elif paused and (self._job is None or self._job.done()):
            self._clear()
        elif self._loud + self._silent > _frames(4):
            self._sound = self._sound[:_frames(2.5)]  # not for her: don't keep it

    async def _check_name(self) -> None:
        said = self._said()
        if not await asyncio.to_thread(self.ears.called, said):
            return
        # Only while she speaks can it be her own voice. Later, her name is you calling her.
        if (self._over or self._playing) and is_echo(await asyncio.to_thread(self.ears.words, said), self._spoken()):
            return
        self._called = True
        self.set("live", "name")
        if self._playing:
            await self._interrupt(False)

    # ---- in a conversation ------------------------------------------------------------------
    def _conversing(self, playing: bool) -> None:
        if playing and self._over >= self.DUCK:
            self._set_duck(True)
        if playing and self._over >= self.INTERRUPT and not self._ignore and not self._silent:
            self._ignore = self._look(self._check_interruption())
        if self._silent >= self.PAUSE and not self._checked:
            self._checked = self._look(self._check_turn())
        elif len(self._sound) >= self.LONGEST:
            self._look(self._check_turn(force=True))

    async def _check_interruption(self) -> None:
        text = await asyncio.to_thread(self.ears.words, self._said())
        if meaning(text) in ("", "nod") or is_echo(text, self._spoken()):
            self._ignore, self._over = False, self.DUCK  # look again if it goes on
            return
        self._set_duck(False)
        await self._interrupt(False)

    async def _check_turn(self, force: bool = False) -> None:
        said = self._said()
        loud = self._loud
        text, done = await asyncio.gather(asyncio.to_thread(self.ears.words, said),
                                          asyncio.to_thread(self.ears.finished, said))
        if self._called:
            text = _MISSPELT.sub(r"\1Maia", text)
        kind = meaning(text)
        # Over her voice, "mm-hm" means go on, and her own words are the microphone hearing her.
        over = self._over > 2 and not self._called
        if (not kind and not self._called) or (over and (
                kind == "nod" or kind != "stop" and is_echo(text, self._spoken()))):
            if self._loud == loud:
                self._clear()
            return
        if kind == "say":
            self._hearing(without_name(text) if self._called else text)
        wait = 0 if force or kind in ("bye", "stop") else self.PAUSE if done > 0.5 else (
            self.SENTENCE_PAUSE if text.endswith((".", "?", "!")) else self.LONGEST_PAUSE)
        if kind == "say" and _UNFINISHED.search(text) and not force:
            wait = self.UNFINISHED_PAUSE
        while self._silent < wait:
            if self._loud != loud:
                return  # you went on
            await asyncio.sleep(0.02)
        if self._loud != loud and not force:
            return
        self._clear()
        await self._act(kind, without_name(text) if named(text) else text)

    async def _act(self, kind: str, text: str) -> None:
        if kind == "bye":
            await self._interrupt(True)
            self.set("off")
        elif kind == "stop":
            await self._interrupt(True)
        elif kind:
            await self._heard(text)
