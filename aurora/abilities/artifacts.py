"""Artifacts: things Aurora makes for you to look at and use.

One JSON file each, with every version kept. Showing them (sandboxed) is up to the app.
"""

from __future__ import annotations

import json
import re
import uuid
from pathlib import Path

from .store import now, write_json

KINDS = ("document", "app", "chart", "diagram", "image", "code")
MAX_CHARS = 400_000
MAX_VERSIONS = 30
_FENCE = re.compile(r"\A\s*```[\w+-]*\n(.*?)\n?```\s*\Z", re.S)


class ArtifactError(Exception):
    pass


def clean(kind: str, content: str) -> str:
    """The content, checked for its kind, without a code fence around it."""
    if isinstance(content, dict) and kind == "chart":  # models often send the JSON itself
        content = json.dumps(content)
    if not isinstance(content, str) or not content.strip():
        raise ArtifactError("content must be text and not empty")
    if len(content) > MAX_CHARS:
        raise ArtifactError(f"content is over {MAX_CHARS} characters")
    if kind != "document" and (m := _FENCE.match(content)):
        content = m.group(1)
    if kind == "chart":
        try:
            data = json.loads(content)
        except ValueError as e:
            raise ArtifactError(f"a chart must be valid JSON, without functions or comments ({e})") from None
        if not (isinstance(data, dict) and data.get("type") and isinstance(data.get("data"), dict)):
            raise ArtifactError('a chart needs "type" and "data", as in Chart.js')
    if kind == "image" and "<svg" not in content:
        raise ArtifactError("an image must be SVG")
    if kind == "app" and "<" not in content:
        raise ArtifactError("an app must be HTML")
    return content


class Artifacts:
    def __init__(self, folder: Path) -> None:
        self.dir = folder

    def _path(self, id_: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{6}", str(id_)):
            raise ArtifactError(f"no artifact {id_}")
        return self.dir / f"{id_}.json"

    def load(self, id_: str) -> dict:
        try:
            return json.loads(self._path(id_).read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            raise ArtifactError(f"no artifact {id_}") from None

    def create(self, title: str, kind: str, content: str, language: str = "") -> dict:
        if kind not in KINDS:
            raise ArtifactError(f"kind must be one of {', '.join(KINDS)}")
        art = {"id": uuid.uuid4().hex[:6], "title": title.strip()[:120] or "Untitled", "kind": kind,
               "language": language, "content": clean(kind, content), "version": 1,
               "created": now(), "updated": now(), "history": []}
        write_json(self._path(art["id"]), art)
        return art

    def edit(self, id_: str, old: str | None = None, new: str | None = None,
             content: str | None = None) -> dict:
        art = self.load(id_)
        if content is None:
            if not old or new is None:
                raise ArtifactError("give old and new, or content")
            count = art["content"].count(old)
            if count != 1:
                raise ArtifactError(f"the old text appears {count} times; it must appear exactly once. "
                                    "Read the artifact with list_artifacts first")
            content = art["content"].replace(old, new, 1)
        content = clean(art["kind"], content)
        art["history"] = [*art["history"], {"version": art["version"], "content": art["content"],
                                            "updated": art["updated"]}][-MAX_VERSIONS:]
        art.update(content=content, version=art["version"] + 1, updated=now())
        write_json(self._path(id_), art)
        return art

    def all(self) -> list[dict]:
        """Every artifact without its content, newest first."""
        found = []
        for path in self.dir.glob("*.json") if self.dir.is_dir() else []:
            try:
                art = json.loads(path.read_text(encoding="utf-8"))
                found.append({k: art[k] for k in ("id", "title", "kind", "version", "created", "updated")})
            except (OSError, ValueError, KeyError, TypeError):
                continue
        return sorted(found, key=lambda x: x["updated"], reverse=True)

    def remove(self, id_: str) -> bool:
        path = self._path(id_)
        existed = path.exists()
        path.unlink(missing_ok=True)
        return existed
