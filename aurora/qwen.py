"""Qwen3-TTS 0.6B: a more natural voice than Kokoro, on the graphics card or the processor.

It runs in a process of its own (this file, as ``python -m aurora.qwen``), so that a crash there
can't end Aurora, and stopping it gives its memory back (2 to 3 GB of VRAM on the card). JSON lines both ways:
``{"id", "text", "voice"}`` or ``{"stop": id}`` in; ``{"id", "pcm"}``, then ``{"id", "done"}`` out.
"""

from __future__ import annotations

import asyncio
import base64
import importlib.util
import json
import os
import sys
import threading
from collections.abc import AsyncIterator
from pathlib import Path

FOLDER = Path.home() / ".local" / "share" / "aurora" / "voice" / "qwen"
REFERENCES = Path(__file__).parent / "voices"  # what "base" imitates: clips spoken by Kokoro
RATE = 24000
# name in the settings -> (model file, speaker in it, label)
VOICES = {
    "qwen_emma": ("base", "emma", "Emma, natural (British)"),
    "qwen_heart": ("base", "heart", "Heart, natural (American)"),
    "qwen_serena": ("customvoice", "serena", "Serena, natural"),
    "qwen_vivian": ("customvoice", "vivian", "Vivian, natural"),
    "qwen_ryan": ("customvoice", "ryan", "Ryan, natural"),
    "qwen_aiden": ("customvoice", "aiden", "Aiden, natural"),
}
WARM_UP = ("This is only a warm-up, long enough that the voice claims all the memory it will need "
           "before the language model takes what is left, so that neither runs out later on.")


class QwenError(Exception):
    pass


def available() -> dict[str, str]:
    """The voices that are installed, with their labels."""
    if not (FOLDER / "tokenizer.gguf").exists() or importlib.util.find_spec("qwentts_cpp") is None:
        return {}
    return {name: label for name, (kind, _, label) in VOICES.items() if (FOLDER / f"{kind}.gguf").exists()}


def kind_of(voice: str) -> str:
    """The model file a voice needs; "" for Kokoro's voices."""
    return VOICES[voice][0] if voice in VOICES else ""


def _environment(on_gpu: bool) -> dict[str, str]:
    """Where the CUDA 12 libraries from pip are: the loader only looks there if told at the start."""
    spec = importlib.util.find_spec("nvidia")
    found = [str(p) for root in (spec.submodule_search_locations if spec else []) for p in Path(root).glob("*/lib")]
    old = os.environ.get("LD_LIBRARY_PATH")
    return {**os.environ, "LD_LIBRARY_PATH": ":".join([*found, *([old] if old else [])]),
            **({} if on_gpu else {"GGML_BACKEND": "CPU"})}


class Qwen:
    """Aurora's side of the voice process."""

    def __init__(self) -> None:
        self.kind = ""  # the model that is loaded
        self.on_gpu = True  # and where
        self._proc: asyncio.subprocess.Process | None = None
        self._id = 0
        self._lock = asyncio.Lock()

    @property
    def running(self) -> bool:
        return self._proc is not None and self._proc.returncode is None

    def command(self, kind: str) -> list[str]:
        return [sys.executable, "-m", "aurora.qwen", kind]

    async def start(self, kind: str, on_gpu: bool = True) -> None:
        await self.stop()
        self._proc = await asyncio.create_subprocess_exec(
            *self.command(kind), env=_environment(on_gpu), cwd=Path(__file__).parent.parent, limit=1 << 23,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
        try:
            async with asyncio.timeout(60):
                await self._read()  # it says when it is ready
        except (TimeoutError, QwenError) as e:
            await self.stop()
            raise QwenError(str(e) or "it took too long to load") from None
        self.kind, self.on_gpu = kind, on_gpu

    async def stop(self) -> None:
        proc, self._proc, self.kind = self._proc, None, ""
        if proc and proc.returncode is None:
            proc.kill()
            await proc.wait()

    async def _read(self) -> dict:
        line = await self._proc.stdout.readline() if self._proc else b""
        if not line:
            raise QwenError("the voice process ended")
        message = json.loads(line)
        if "error" in message:
            raise QwenError(message["error"])
        return message

    def _send(self, message: dict) -> None:
        if self.running:
            self._proc.stdin.write(json.dumps(message).encode() + b"\n")

    async def stream(self, text: str, voice: str) -> AsyncIterator[str]:
        """Pieces of speech as they are made (base64 of 16-bit audio). Closing this stops it."""
        async with self._lock:
            if not self.running:
                raise QwenError("the voice process is not running")
            self._id += 1
            id_, finished = self._id, False
            self._send({"id": id_, "text": text, "voice": VOICES[voice][1]})
            try:
                while True:
                    message = await self._read()
                    if message.get("id") != id_:
                        continue  # left over from speech that was stopped
                    if "done" in message:
                        finished = True
                        return
                    yield message["pcm"]
            finally:
                if not finished:
                    self._send({"stop": id_})


def _work(kind: str) -> None:
    """The voice process."""
    out = os.fdopen(os.dup(1), "w", buffering=1)
    os.dup2(2, 1)  # anything the library prints goes to the log

    def say(message: dict) -> None:
        out.write(json.dumps(message) + "\n")

    import queue

    import numpy as np
    from qwentts_cpp import QwenTTS, load_voice_ref

    jobs: queue.Queue = queue.Queue()
    stopped = 0

    def listen() -> None:
        nonlocal stopped
        for line in sys.stdin:
            message = json.loads(line)
            if "stop" in message:
                stopped = max(stopped, message["stop"])
            else:
                jobs.put(message)
        os._exit(0)  # Aurora is gone

    try:
        model = QwenTTS(FOLDER / f"{kind}.gguf", FOLDER / "tokenizer.gguf", log_level="error")
        who = {}
        for file, speaker, _ in VOICES.values():
            if file == "customvoice" == kind:
                who[speaker] = {"speaker": speaker}
            elif file == "base" == kind:
                ref = load_voice_ref(REFERENCES / f"{speaker}.spk", REFERENCES / f"{speaker}.rvq", model.num_codebooks())
                who[speaker] = {"ref_spk_emb": ref.ref_spk_emb, "ref_codes": ref.ref_codes,
                                "ref_text": (REFERENCES / "said.txt").read_text()}

        # The CPU is only a little faster than speech, so it needs a longer first piece to stay ahead.
        first = 8 if os.environ.get("GGML_BACKEND") == "CPU" else 4

        def speak(text: str, speaker: str):
            # 12.5 steps make a second. The limit ends the rare reply that would never stop.
            return model.stream(text=text, max_new_tokens=60 + 2 * len(text), first_chunk_frames=first, **who[speaker])

        for _ in speak(WARM_UP, next(iter(who))):
            pass
    except Exception as e:
        say({"error": str(e) or type(e).__name__})
        return
    threading.Thread(target=listen, daemon=True).start()
    say({"ready": True})
    while True:
        job = jobs.get()
        id_ = job["id"]
        if id_ <= stopped:
            continue
        try:
            pieces = speak(job["text"], job["voice"])
            for audio, _ in pieces:
                if id_ <= stopped:
                    break
                pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes()
                say({"id": id_, "pcm": base64.b64encode(pcm).decode()})
            pieces.close()
            say({"id": id_, "done": True})
        except Exception as e:
            say({"id": id_, "error": str(e) or type(e).__name__})


if __name__ == "__main__":
    _work(sys.argv[1])
