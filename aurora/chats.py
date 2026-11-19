"""Saved chats: one JSON file per conversation in ``~/.local/share/aurora/chats``.

Pure data and file handling, no UI and no process control. A chat is saved under an id
made of its start time and a slug of its first message
(``20261119-142233_how-do-i-bake-bread``), so files sort by age and read well in a
directory listing. Files are written atomically and can be deleted by hand.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

DEFAULT_DIR = Path.home() / ".local" / "share" / "aurora" / "chats"
VERSION = 1
_ID = re.compile(r"^\d{8}-\d{6}(?:-\d+)?_[a-z0-9-]*$")

Turn = tuple[str, str]  # (role, text), as in history.py


def slug(text: str, words: int = 6) -> str:
    """A short file-name-safe slug: "How do I bake bread?" → "how-do-i-bake-bread"."""
    parts = re.findall(r"[a-z0-9]+", text.lower())[:words]
    return "-".join(parts)[:48].rstrip("-") or "chat"


def title_for(text: str, width: int = 60) -> str:
    text = " ".join(text.split())
    return text if len(text) <= width else text[: width - 1].rstrip() + "…"


@dataclass
class Chat:
    id: str
    title: str
    created: str  # ISO 8601, local time
    updated: str
    model: str = ""
    messages: list[Turn] = field(default_factory=list)
    # A short summary for future chats' memory, and how many messages it covers
    # (so a chat that grew after it was summarized gets summarized again).
    summary: str = ""
    summary_of: int = 0
    # What the model's tools did for a reply, by its index in messages:
    # [{"summary": "ran rg -n main (3 lines)", "output": "...", "ok": true}, ...]
    tools: dict[int, list[dict]] = field(default_factory=dict)

    @property
    def needs_summary(self) -> bool:
        return len(self.messages) >= 2 and self.summary_of < len(self.messages)

    def to_json(self) -> dict:
        return {
            "version": VERSION,
            "id": self.id,
            "title": self.title,
            "created": self.created,
            "updated": self.updated,
            "model": self.model,
            "messages": [
                {"role": r, "text": t, **({"tools": self.tools[i]} if self.tools.get(i) else {})}
                for i, (r, t) in enumerate(self.messages)
            ],
            "summary": self.summary,
            "summary_of": self.summary_of,
        }

    @classmethod
    def from_json(cls, data: dict) -> Chat:
        kept = [
            m for m in data.get("messages", [])
            if m.get("role") in ("user", "assistant") and isinstance(m.get("text"), str)
        ]
        tools = {
            i: [t for t in m["tools"] if isinstance(t, dict)]
            for i, m in enumerate(kept) if isinstance(m.get("tools"), list)
        }
        return cls(
            id=str(data["id"]),
            title=str(data.get("title", "")),
            created=str(data.get("created", "")),
            updated=str(data.get("updated", "")),
            model=str(data.get("model", "")),
            messages=[(m["role"], m["text"]) for m in kept],
            tools=tools,
            summary=str(data.get("summary", "")),
            summary_of=int(data.get("summary_of", 0)),
        )


class ChatStore:
    def __init__(self, directory: str | Path = DEFAULT_DIR) -> None:
        self.dir = Path(os.path.expanduser(str(directory)))

    def _path(self, chat_id: str) -> Path:
        if not _ID.match(chat_id):  # ids become file names: no paths, no surprises
            raise ValueError(f"not a chat id: {chat_id!r}")
        return self.dir / f"{chat_id}.json"

    def new(self, first_message: str, model: str = "", now: datetime | None = None) -> Chat:
        """A new, not yet saved chat named after its first message."""
        now = now or datetime.now()
        base = f"{now:%Y%m%d-%H%M%S}"
        chat_id, n = f"{base}_{slug(first_message)}", 1
        while self._path(chat_id).exists():  # two chats in the same second
            n += 1
            chat_id = f"{base}-{n}_{slug(first_message)}"
        stamp = now.isoformat(timespec="seconds")
        return Chat(chat_id, title_for(first_message), stamp, stamp, model)

    def save(self, chat: Chat, messages: list[Turn], now: datetime | None = None,
             tools: dict[int, list[dict]] | None = None) -> None:
        """Write ``messages`` as the chat's content, atomically.

        ``tools`` holds what the tools did for a reply, by its index in ``messages``. A
        reply with tool calls is kept even if its text is empty.
        """
        tools = tools or {}
        keep = [i for i, (_, t) in enumerate(messages) if t.strip() or tools.get(i)]
        chat.messages = [messages[i] for i in keep]
        chat.tools = {n: tools[i] for n, i in enumerate(keep) if tools.get(i)}
        chat.updated = (now or datetime.now()).isoformat(timespec="seconds")
        self._write(chat)

    def set_summary(self, chat_id: str, summary: str, covers: int) -> Chat | None:
        """Store a summary in a saved chat, re-reading it first so nothing newer is lost.

        Returns the updated chat, or None if it no longer exists.
        """
        try:
            chat = self.load(chat_id)
        except FileNotFoundError:
            return None
        chat.summary, chat.summary_of = summary, covers
        self._write(chat)
        return chat

    def _write(self, chat: Chat) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.dir, prefix=".chat-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(chat.to_json(), f, ensure_ascii=False, indent=1)
            os.replace(tmp, self._path(chat.id))
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def load(self, chat_id: str) -> Chat:
        with self._path(chat_id).open(encoding="utf-8") as f:
            return Chat.from_json(json.load(f))

    def all(self) -> list[Chat]:
        """Every readable saved chat, most recently updated first. Broken files are skipped."""
        if not self.dir.is_dir():
            return []
        chats = []
        for path in self.dir.glob("*.json"):
            try:
                chats.append(self.load(path.stem))
            except (OSError, ValueError, KeyError, TypeError):
                continue
        return sorted(chats, key=lambda c: (c.updated, c.id), reverse=True)

    def delete(self, chat_id: str) -> bool:
        try:
            self._path(chat_id).unlink()
            return True
        except FileNotFoundError:
            return False
