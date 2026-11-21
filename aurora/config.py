from __future__ import annotations

import json
import os
import re
import tempfile
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from . import chats as _chats
from . import memory as _memory
from . import models as _models
from . import permissions as _permissions

CONFIG_PATH = Path.home() / ".config" / "aurora" / "config.toml"

DEFAULT_MODEL = (
    "~/.cache/huggingface/hub/models--unsloth--Qwen3.5-9B-GGUF/snapshots/"
    "3885219b6810b007914f3a7950a8d1b469d598a5/Qwen3.5-9B-Q4_K_M.gguf"
)


@dataclass
class Config:
    model_path: str = DEFAULT_MODEL
    # Aurora runs `<cli_bin> server` (i.e. `llama server`). With cli_subcommand = "" it
    # runs cli_bin itself, with "llama-cli" in its name changed to "llama-server".
    cli_bin: str = "llama"
    cli_subcommand: str = "cli"
    system_prompt: str = ""
    temperature: float | None = None
    max_tokens: int | None = None
    # "auto" follows the model's template; "on"/"off" force thinking on or off.
    reasoning: str = "off"
    # Names for models, for /model: `small = "~/m/small.gguf"`, or a table with flags for
    # that model only: [models.qwen] path = "...", args = ["--cpu-moe"]. See README.
    models: dict[str, str | dict] = field(default_factory=dict)
    # Folders to look for .gguf models in, besides the Hugging Face and llama.cpp caches.
    model_dirs: list[str] = field(default_factory=list)
    # The model's working memory, in tokens (-c). Each token of it takes VRAM up front
    # (16 KiB for Gemma 4 E4B); 0 means the model's maximum. See docs/troubleshooting.md.
    context_size: int = 32768
    # Keep that working memory in system RAM instead of VRAM (-nkvo): slower, smaller.
    low_vram: bool = False
    # What the model's tools may do: "off"; "read" (read files and run read-only commands
    # in the folder Aurora was started in); or "all" (also any other command, each one
    # only after you approve it). See README.
    tools: str = "read"
    # Seconds a command may run before it is stopped.
    tool_timeout: float = 30.0
    # Folders outside that one the tools may read, added when you answer "always".
    permissions_path: str = field(default_factory=lambda: str(_permissions.DEFAULT_PATH))
    # Extra flags passed straight to `llama server`, e.g. ["-ngl", "99"]
    cli_args: list[str] = field(default_factory=list)
    # Accessibility: no grey text, clear focus borders, the state in words in the
    # status line. See README.
    high_contrast: bool = False
    # Ring the terminal bell when a reply finishes or fails (not when you stop it).
    bell_on_reply: bool = False
    # A quiet line under each reply: speed, approximate tokens, time.
    show_stats: bool = True
    # The collapsible "Thinking…" block above a reply. When false the model still thinks
    # (see `reasoning`), shown as one quiet line instead.
    show_thinking: bool = True
    # Long-term memory: facts about you, added to the system prompt at start-up.
    memory: bool = True
    memory_path: str = field(default_factory=lambda: str(_memory.DEFAULT_PATH))
    # Free-form Markdown about you, given to the model as written (edit it with /about).
    about_path: str = field(default_factory=lambda: str(_memory.ABOUT_PATH))
    memory_budget_chars: int = 1200  # most the facts may add to the system prompt
    # How many facts /learn may suggest at once: 1 to 10.
    learn_max: int = _memory.DEFAULT_SUGGESTIONS
    # Summarize finished chats (in the background) and give recent summaries to the
    # model in later chats, within their own share of the system prompt.
    chat_summaries: bool = True
    summary_budget_chars: int = 800
    # Save every conversation (as JSON, one file per chat) so it can be resumed later.
    save_chats: bool = True
    chats_path: str = field(default_factory=lambda: str(_chats.DEFAULT_DIR))
    # After a reload, give the model the chat so far (newest messages, up to this size).
    restore_history: bool = True
    history_budget_chars: int = 6000


def load_config(path: Path = CONFIG_PATH) -> Config:
    cfg = Config()
    if not path.exists():
        return cfg
    with path.open("rb") as f:
        data = tomllib.load(f)
    for key, value in data.items():
        if hasattr(cfg, key):
            setattr(cfg, key, value)
    return cfg


# ---- writing settings back (the /settings screen's Save) ----------------------
def toml_value(value: object) -> str:
    """A scalar as TOML. JSON's string escapes are valid in a TOML basic string."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    raise TypeError(f"can't write {type(value).__name__} to the config file")


def _key_span(lines: list[str], key: str, top_end: int) -> tuple[int, int] | None:
    """Lines [start, end) holding top-level ``key = ...``, multi-line strings included."""
    pattern = re.compile(rf"^\s*{re.escape(key)}\s*=\s*(.*)$")
    for i in range(top_end):
        m = pattern.match(lines[i].rstrip("\n"))
        if not m:
            continue
        rest = m.group(1)
        for quote in ('"""', "'''"):
            if rest.startswith(quote) and rest.count(quote) < 2:  # string goes on
                for j in range(i + 1, top_end):
                    if quote in lines[j]:
                        return i, j + 1
                return i, top_end
        return i, i + 1
    return None


def update_config_file(path: Path, changes: dict[str, object | None]) -> None:
    """Set top-level keys in a TOML config file, leaving everything else as written.

    A value of None removes the key (back to the built-in default). Comments, other
    keys and tables are kept. The result is parsed back and compared before it
    replaces the file, so a file this can't edit safely is left untouched (ValueError).
    """
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    try:
        tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:  # never "repair" a file by rewriting it
        raise ValueError(f"{path} is not valid TOML: {e}") from None
    lines = text.splitlines(keepends=True)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    for key, value in changes.items():
        top_end = next(
            (i for i, line in enumerate(lines) if re.match(r"^\s*\[", line)), len(lines)
        )
        span = _key_span(lines, key, top_end)
        new = [] if value is None else [f"{key} = {toml_value(value)}\n"]
        if span is not None:
            lines[span[0] : span[1]] = new
        elif new:
            at = top_end
            while at > 0 and not lines[at - 1].strip():  # before blank lines above a table
                at -= 1
            lines[at:at] = new
    result = "".join(lines)
    try:
        data = tomllib.loads(result)
    except tomllib.TOMLDecodeError as e:
        raise ValueError(f"could not update {path} safely: {e}") from None
    for key, value in changes.items():
        if data.get(key) != value:
            raise ValueError(f"could not update {key!r} in {path} safely")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".config-", suffix=".toml")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(result)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# ---- settings changed from inside the app (/temp, /reasoning, /model) --------
REASONING_MODES = ("auto", "on", "off")
TEMPERATURE_RANGE = (0.0, 2.0)


def parse_temperature(text: str) -> float:
    """``/temp`` input: a number in range."""
    text = text.strip().lower()
    try:
        value = float(text)
    except ValueError:
        raise ValueError(f"not a number: {text!r}") from None
    low, high = TEMPERATURE_RANGE
    if not low <= value <= high:  # also rejects nan and inf
        raise ValueError(f"temperature must be between {low:g} and {high:g}")
    return value


def parse_reasoning(text: str) -> str:
    mode = text.strip().lower()
    if mode not in REASONING_MODES:
        raise ValueError("reasoning must be one of " + ", ".join(REASONING_MODES))
    return mode


def model_catalog(cfg: Config) -> list[_models.Model]:
    """Every model /model can switch to: named ones first, then those found on disk."""
    dirs = _models.default_dirs() + [Path(os.path.expanduser(d)) for d in cfg.model_dirs]
    return _models.catalog(cfg.models, dirs)


def resolve_model(text: str, known: list[_models.Model]) -> _models.Model:
    """``/model`` input: a model's name (any case) or a path to an existing .gguf file.

    A path keeps ``~`` as given, so it reads well; raises ValueError otherwise.
    """
    text = text.strip()
    if found := _models.find(text, known):
        return found
    full = os.path.expanduser(text)
    if not os.path.isfile(full):
        raise ValueError(f"no model called {text!r} (/model lists them)")
    if not full.endswith(".gguf"):
        raise ValueError(f"not a .gguf file: {text}")
    return _models.Model(model_label(text, {}), text)


def model_label(path: str, table: dict) -> str:
    """A short name for a model path: its name in ``[models]`` if it has one, else the
    file name without .gguf."""
    real = os.path.realpath(os.path.expanduser(path))
    for m in _models.named_models(table):
        if os.path.realpath(os.path.expanduser(m.path)) == real:
            return m.name
    return os.path.basename(path).removesuffix(".gguf")
