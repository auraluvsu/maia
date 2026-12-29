"""Speaking and listening, all on this machine.

Speech: Kokoro on the CPU, or Qwen3-TTS (qwen.py). Listening: Parakeet, or Whisper if that isn't installed. Both load on first use and work in threads.
"""

from __future__ import annotations

import asyncio
import base64
import re
import threading
from collections.abc import AsyncIterator
from contextlib import aclosing
from pathlib import Path

from . import qwen

FOLDER = Path.home() / ".local" / "share" / "maia" / "voice"
PARAKEET = FOLDER / "parakeet"
VOICES = {"bm_george": "George (British)", "bm_fable": "Fable (British)", "bm_lewis": "Lewis (British)",
          "bf_emma": "Emma (British)", "bf_isabella": "Isabella (British)",
          "am_michael": "Michael (American)", "am_adam": "Adam (American)",
          "af_heart": "Heart (American)", "af_bella": "Bella (American)"}
_END = re.compile(r"(?<=[.!?…:])[\"')\]]*\s+|\n+")


def speakable(text: str) -> str:
    """What to say out loud for a piece of Markdown."""
    text = re.sub(r"^\s*\|.*\|\s*$", "", text, flags=re.M)  # table rows
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"^\s{0,3}(?:#{1,6}|>|[-*+]|\d+[.)])\s+", "", text, flags=re.M)
    text = re.sub(r"^\s*([-*_])\1{2,}\s*$", "", text, flags=re.M)
    text = re.sub(r"[*_`~#$\\]+", "", text)
    text = re.sub(r"[\U0001F000-\U0001FFFF\u2600-\u27BF]", "", text)
    return " ".join(text.split())


class Sentences:
    """Cuts a streaming reply into sentences to speak, leaving out code blocks."""

    def __init__(self) -> None:
        self.buffer = ""
        self.in_code = False

    def feed(self, piece: str, final: bool = False) -> list[str]:
        self.buffer += piece
        out: list[str] = []
        while True:
            fence = self.buffer.find("```")
            if self.in_code:
                if fence < 0:
                    self.buffer = "" if final else self.buffer[-2:]
                    break
                self.buffer, self.in_code = self.buffer[fence + 3:], False
                continue
            head = self.buffer if fence < 0 else self.buffer[:fence]
            last = 0
            for m in _END.finditer(head):
                # Join very short pieces ("1." or "Yes.") to what follows.
                if len(head[last:m.start()].strip()) >= 12 or "\n" in m.group():
                    out.append(head[last:m.start()])
                    last = m.end()
            if fence >= 0:
                out.append(head[last:])
                self.buffer, self.in_code = self.buffer[fence + 3:], True
                continue
            self.buffer = head[last:]
            if final:
                out.append(self.buffer)
                self.buffer = ""
            break
        return [s for s in map(speakable, out) if re.search(r"\w", s)]


def _split(text: str, limit: int) -> tuple[str, str]:
    """Cut a long sentence after a clause, near ``limit`` and never leaving a scrap."""
    cuts = [m.end() for m in re.finditer(r"[,;:\u2013\u2014](?=\s)", text) if 30 <= m.end() <= len(text) - 20]
    if not cuts:
        return text, ""
    at = max((c for c in cuts if c <= limit), default=cuts[0])
    return text[:at], text[at:].strip()


def take(parts: list[str], ahead: float) -> tuple[list[str], list[str]]:
    """Which of the waiting sentences to speak as one clip, and what is left.

    Sentences spoken together flow, with natural pauses. But a clip has to be made before
    the ``ahead`` seconds of speech already waiting run out, or there is dead air.
    """
    limit = int(max(110, min(350, ahead * 80)))  # about 100 characters are made per second
    now, size = [], 0
    for i, part in enumerate(parts):
        if now and size + len(part) > limit:
            return now, parts[i:]
        if not now and len(part) > limit:
            head, rest = _split(part, limit)
            return [head], [*([rest] if rest else []), *parts[i + 1:]]
        now.append(part)
        size += len(part)
    return now, []


def joined(parts: list[str]) -> str:
    """List items and headings get a full stop, so that they are not run together."""
    return " ".join(p if re.search(r"[.!?\u2026:;,][\"')\]]*$", p) else p + "." for p in parts)


class Voice:
    def __init__(self) -> None:
        self._tts = self._stt = None
        self._tts_lock, self._stt_lock = threading.Lock(), threading.Lock()
        self.qwen = qwen.Qwen()
        self.on_gpu = True  # where a Qwen voice should run
        self.trouble = ""  # why Kokoro is speaking instead of the chosen voice
        self.off = False  # switched off: nothing is loaded, to leave the memory to others
        self._loading = asyncio.Lock()

    @property
    def can_speak(self) -> bool:
        return (FOLDER / "kokoro.onnx").exists() and (FOLDER / "voices.bin").exists()

    def _speak(self, text: str, voice: str, speed: float) -> tuple[str, int]:
        import numpy as np

        with self._tts_lock:
            if self._tts is None:
                import onnxruntime as ort
                from kokoro_onnx import Kokoro

                options = ort.SessionOptions()
                options.intra_op_num_threads = 6  # leave the rest for the window
                options.add_session_config_entry("session.intra_op.allow_spinning", "0")
                session = ort.InferenceSession(str(FOLDER / "kokoro.onnx"), options,
                                               providers=["CPUExecutionProvider"])
                self._tts = Kokoro.from_session(session, str(FOLDER / "voices.bin"))
            audio, rate = self._tts.create(text, voice=voice, speed=speed,
                                           lang="en-gb" if voice.startswith("b") else "en-us")
        pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes()
        return base64.b64encode(pcm).decode(), int(rate)

    async def speak(self, text: str, voice: str, speed: float) -> tuple[str, int]:
        return await asyncio.to_thread(self._speak, text, voice, speed)

    def choices(self) -> dict[str, str]:
        return {**qwen.available(), **VOICES}

    def ready_for(self, voice: str) -> bool:
        """Whether this voice can be used without loading or unloading anything."""
        if self.off:
            return not self.qwen.running
        kind = qwen.kind_of(voice)
        return kind == (self.qwen.kind if self.qwen.running else "") and (not kind or self.qwen.on_gpu == self.on_gpu)

    async def use(self, voice: str) -> None:
        """Load what this voice needs, and free what it doesn't."""
        async with self._loading:
            if self.ready_for(voice):
                return
            await self.qwen.stop()
            if (kind := qwen.kind_of(voice)) and not self.off:
                try:
                    await self.qwen.start(kind, self.on_gpu)
                except (qwen.QwenError, OSError) as e:
                    if not self.off:
                        self.trouble = f"The natural voice could not start, so Kokoro speaks: {e}"
            if self.off:  # switched off while it was loading
                await self.qwen.stop()

    async def switch_off(self) -> None:
        """Give back the memory of all speech models, until ``off`` is cleared."""
        self.off = True
        await self.qwen.stop()
        await asyncio.to_thread(self._forget)

    def _forget(self) -> None:
        with self._tts_lock:  # not while one is in use
            self._tts = None
        with self._stt_lock:
            self._stt = None

    async def stop(self) -> None:
        await self.qwen.stop()

    async def stream(self, text: str, voice: str, speed: float) -> AsyncIterator[tuple[str, int]]:
        """Speech in one or more pieces to play without a gap (base64 of 16-bit audio, and its rate)."""
        if self.off:
            return
        if qwen.kind_of(voice):
            began = False
            try:
                if self.qwen.running:
                    async with aclosing(self.qwen.stream(text, voice)) as pieces:
                        async for pcm in pieces:
                            began = True
                            yield pcm, qwen.RATE
                    return
            except qwen.QwenError as e:
                if self.off:
                    return
                self.trouble = f"The natural voice stopped, so Kokoro speaks: {e}"
                if began:
                    return
            voice, speed = ("af_heart" if voice == "qwen_heart" else "bf_emma"), 1.05
        yield await self.speak(text, voice, speed)

    def _parakeet(self):
        import sherpa_onnx

        return sherpa_onnx.OfflineRecognizer.from_transducer(
            **{part: str(PARAKEET / f"{part}.int8.onnx") for part in ("encoder", "decoder", "joiner")},
            tokens=str(PARAKEET / "tokens.txt"), num_threads=8, model_type="nemo_transducer")

    def write_down(self, audio) -> str:
        """What was said in these 16 kHz samples."""
        with self._stt_lock:
            if self._stt is None and (PARAKEET / "tokens.txt").exists():
                self._stt = self._parakeet()  # as accurate as Whisper small, four times as fast
            elif self._stt is None:
                from faster_whisper import WhisperModel

                where = dict(device="cpu", compute_type="int8", cpu_threads=8,
                             download_root=str(FOLDER / "whisper"))
                try:  # don't go online once it is here
                    self._stt = WhisperModel("small.en", local_files_only=True, **where)
                except Exception:
                    self._stt = WhisperModel("small.en", **where)
            if not len(audio):
                return ""
            if hasattr(self._stt, "create_stream"):
                stream = self._stt.create_stream()
                stream.accept_waveform(16000, audio)
                self._stt.decode_stream(stream)
                return stream.result.text.strip()
            parts, _ = self._stt.transcribe(audio, language="en", vad_filter=True, beam_size=3,
                                            initial_prompt="Maia, Jarvis, Hyprland.")
            return " ".join(p.text.strip() for p in parts).strip()

    async def hear(self, pcm: bytes) -> str:
        import numpy as np

        return await asyncio.to_thread(self.write_down, np.frombuffer(pcm, "<i2").astype("float32") / 32768)
