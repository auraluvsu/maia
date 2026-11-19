from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from . import chats as _chats
from . import memory as _memory

CONFIG_PATH = Path.home() / ".config" / "aurora" / "config.toml"

DEFAULT_MODEL = (
    "~/.cache/huggingface/hub/models--unsloth--gemma-4-E4B-it-GGUF/snapshots/"
    "bfc15c382204943c3a8fff0c750b94ae2364d7a3/gemma-4-E4B-it-Q4_K_M.gguf"
)


@dataclass
class Config:
    model_path: str = DEFAULT_MODEL
    # Runs: <cli_bin> <cli_subcommand> -m <model> ...  (i.e. `llama cli -m ...`)
    cli_bin: str = "llama"
    cli_subcommand: str = "cli"
    system_prompt: str = ""
    temperature: float | None = None
    max_tokens: int | None = None
    # "auto" follows the model's template; "on"/"off" force thinking on or off.
    reasoning: str = "auto"
    # Short names for models, for /model: {"gemma" = "~/models/gemma.gguf"}
    models: dict[str, str] = field(default_factory=dict)
    # Extra flags passed straight to `llama cli`, e.g. ["-c", "8192", "-ngl", "99"]
    cli_args: list[str] = field(default_factory=list)
    # A quiet line under each reply: speed, approximate tokens, time.
    show_stats: bool = True
    # Long-term memory: facts about you, added to the system prompt at start-up.
    memory: bool = True
    memory_path: str = field(default_factory=lambda: str(_memory.DEFAULT_PATH))
    memory_budget_chars: int = 1200  # most the facts may add to the system prompt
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


def resolve_model(text: str, aliases: dict[str, str]) -> str:
    """``/model`` input: an alias from ``models`` or a path to an existing .gguf file.

    Returns the path as given (``~`` kept, so it reads well); raises ValueError otherwise.
    """
    text = text.strip()
    path = aliases.get(text, text)
    full = os.path.expanduser(path)
    if not os.path.isfile(full):
        known = f" (aliases: {', '.join(sorted(aliases))})" if aliases else ""
        raise ValueError(f"no such model file: {path}{known}")
    if not full.endswith(".gguf"):
        raise ValueError(f"not a .gguf file: {path}")
    return path


def model_label(path: str, aliases: dict[str, str]) -> str:
    """A short name for a model path: its alias if it has one, else the file stem."""
    for name, target in aliases.items():
        if os.path.expanduser(target) == os.path.expanduser(path):
            return name
    return os.path.basename(path).removesuffix(".gguf")
