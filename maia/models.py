"""Which models there are: the ones you named in the config file, and GGUF files found
on disk (the Hugging Face cache that ``llama server -hf`` downloads into, llama.cpp's own
cache, and any ``model_dirs`` you list).

Pure data and file handling, no UI. A named model can carry its own ``llama server``
flags (``[models.qwen]`` with ``path`` and ``args``), added whenever it is loaded.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

# Split models come as name-00001-of-00003.gguf ...; llama loads the rest from the first.
_SHARD = re.compile(r"-(\d{5})-of-\d{5}$")


@dataclass(frozen=True)
class Model:
    name: str
    path: str  # as written (``~`` kept, so it reads well)
    args: tuple[str, ...] = field(default=())
    named: bool = False  # from [models] in the config file, not found on disk


def _expand(path: str) -> str:
    return os.path.realpath(os.path.expanduser(path))


def named_models(table: dict) -> list[Model]:
    """``[models]`` from the config: ``name = "path"`` or ``[models.name]`` with
    ``path`` and optional ``args``. Malformed entries are skipped (see ``problems``)."""
    found = []
    for name, value in table.items():
        if isinstance(value, str):
            found.append(Model(name, value, named=True))
        elif isinstance(value, dict) and isinstance(value.get("path"), str):
            args = value.get("args", [])
            if isinstance(args, list) and all(isinstance(a, str) for a in args):
                found.append(Model(name, value["path"], tuple(args), named=True))
    return found


def problems(table: dict) -> list[str]:
    """What's wrong with ``[models]`` entries, in words (empty when all are usable)."""
    out = []
    for name, value in table.items():
        if isinstance(value, str):
            continue
        if not isinstance(value, dict) or not isinstance(value.get("path"), str):
            out.append(f"[models] {name} needs a path")
        elif not (
            isinstance(value.get("args", []), list)
            and all(isinstance(a, str) for a in value.get("args", []))
        ):
            out.append(f"[models] {name}: args must be a list of strings")
    return out


def hf_cache() -> Path:
    """Where Hugging Face downloads go, following the same environment variables."""
    if cache := os.environ.get("HF_HUB_CACHE"):
        return Path(cache).expanduser()
    home = os.environ.get("HF_HOME") or os.path.join(
        os.environ.get("XDG_CACHE_HOME") or "~/.cache", "huggingface"
    )
    return Path(home).expanduser() / "hub"


def default_dirs() -> list[Path]:
    llama = os.environ.get("LLAMA_CACHE") or os.path.join(
        os.environ.get("XDG_CACHE_HOME") or "~/.cache", "llama.cpp"
    )
    return [hf_cache(), Path(llama).expanduser()]


def _is_model_file(path: Path) -> bool:
    if path.suffix != ".gguf" or path.name.lower().startswith("mmproj"):
        return False
    shard = _SHARD.search(path.stem)
    return shard is None or shard.group(1) == "00001"


def _label(path: Path) -> str:
    """The file name without .gguf, or without the shard suffix for split models."""
    return _SHARD.sub("", path.stem)


def discover(dirs: list[Path]) -> list[Model]:
    """GGUF models under ``dirs`` (searched a few folders deep), by name.

    In the Hugging Face cache only the ``snapshots`` copies are used; the blobs they
    point at have no useful names.
    """
    found: dict[str, Model] = {}
    seen: set[str] = set()
    for root in dirs:
        if not root.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            depth = Path(dirpath).relative_to(root).parts
            dirnames[:] = [
                d for d in sorted(dirnames)
                if not d.startswith(".") and d != "blobs" and len(depth) < 4
            ]
            for fname in sorted(filenames):
                path = Path(dirpath) / fname
                if not _is_model_file(path):
                    continue
                real = _expand(str(path))
                if real in seen or not os.path.isfile(real):
                    continue
                seen.add(real)
                name = _label(path)
                if name.casefold() in (n.casefold() for n in found):
                    name = f"{name} ({path.parent.name})"
                found[name] = Model(name, _tilde(path))
    return sorted(found.values(), key=lambda m: m.name.casefold())


def _tilde(path: Path) -> str:
    home = str(Path.home())
    text = str(path)
    return "~" + text[len(home):] if text == home or text.startswith(home + os.sep) else text


def catalog(table: dict, dirs: list[Path]) -> list[Model]:
    """Your named models, then every other model found on disk (one entry per file)."""
    named = sorted(named_models(table), key=lambda m: m.name.casefold())
    taken = {_expand(m.path) for m in named}
    names = {m.name.casefold() for m in named}
    rest = [
        m for m in discover(dirs)
        if _expand(m.path) not in taken and m.name.casefold() not in names
    ]
    return named + rest


def find(text: str, models: list[Model]) -> Model | None:
    """The model called ``text`` (any case), or the one at that path."""
    text = text.strip()
    for m in models:
        if m.name == text:
            return m
    for m in models:
        if m.name.casefold() == text.casefold():
            return m
    real = _expand(text)
    return next((m for m in models if _expand(m.path) == real), None)


def size_label(path: str) -> str:
    """The file's size, like "21.2 GB" (all parts of a split model), or "" if unknown."""
    full = Path(os.path.expanduser(path))
    parts = [full]
    if _SHARD.search(full.stem):
        parts = sorted(full.parent.glob(_SHARD.sub("", full.stem) + "-*-of-*.gguf"))
    try:
        total = sum(p.stat().st_size for p in parts)
    except OSError:
        return ""
    return f"{total / 1e9:.1f} GB" if total >= 1e8 else f"{total / 1e6:.0f} MB"


def args_for(path: str, table: dict) -> list[str]:
    """The extra flags of the named model at ``path`` (none if it has no entry)."""
    real = _expand(path)
    for m in named_models(table):
        if _expand(m.path) == real:
            return list(m.args)
    return []
