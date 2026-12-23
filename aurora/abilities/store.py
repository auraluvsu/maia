"""Small JSON stores for what Aurora keeps: tasks, reminders, ideas and artifacts.

Each store is one file, written atomically, in ``~/.local/share/aurora``. A file that
can't be read is moved aside (``.broken``), never overwritten.
"""

from __future__ import annotations

import json
import os
import tempfile
import uuid
from datetime import datetime
from pathlib import Path

DATA_DIR = Path.home() / ".local" / "share" / "aurora"


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


class Store:
    """A list of records (dicts with an ``id``), kept in one JSON file."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def all(self) -> list[dict]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return []
        except ValueError:
            data = None
        if not isinstance(data, list):
            self.path.replace(self.path.with_name(f"{self.path.name}.{uuid.uuid4().hex[:6]}.broken"))
            return []
        return [d for d in data if isinstance(d, dict) and d.get("id")]

    def get(self, id_: str) -> dict | None:
        return next((d for d in self.all() if d["id"] == id_), None)

    def add(self, **fields) -> dict:
        items = self.all()
        taken = {d["id"] for d in items}
        id_ = uuid.uuid4().hex[:5]
        while id_ in taken:
            id_ = uuid.uuid4().hex[:5]
        item = {"id": id_, "created": now(), "updated": now(), **fields}
        write_json(self.path, [*items, item])
        return item

    def update(self, id_: str, **fields) -> dict | None:
        items = self.all()
        for item in items:
            if item["id"] == id_:
                item.update(fields, updated=now())
                write_json(self.path, items)
                return item
        return None

    def remove(self, id_: str) -> dict | None:
        items = self.all()
        gone = next((d for d in items if d["id"] == id_), None)
        if gone:
            write_json(self.path, [d for d in items if d["id"] != id_])
        return gone
