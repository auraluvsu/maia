from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from . import chats as _chats
from . import memory as _memory
from . import permissions as _permissions

CONFIG_PATH = Path.home() / ".config" / "maia" / "config.toml"

DEFAULT_MODEL = (
    "~/.cache/huggingface/hub/models--unsloth--Qwen3.5-9B-GGUF/snapshots/"
    "3885219b6810b007914f3a7950a8d1b469d598a5/Qwen3.5-9B-Q4_K_M.gguf"
)


def move_old_folders(home: Path) -> None:
    """Maia was called Aurora until December 2026: bring what was saved then along, once."""
    for parent in (home / ".config", home / ".local" / "share"):
        old, new = parent / "aurora", parent / "maia"
        if old.is_dir() and not new.exists():
            old.rename(new)


@dataclass
class Config:
    model_path: str = DEFAULT_MODEL
    # Maia runs `<cli_bin> server` (i.e. `llama server`). With cli_subcommand = "" it
    # runs cli_bin itself, with "llama-cli" in its name changed to "llama-server".
    cli_bin: str = "llama"
    cli_subcommand: str = "cli"
    system_prompt: str = ""
    temperature: float | None = None
    max_tokens: int | None = None
    # "auto" follows the model's template; "on"/"off" force thinking on or off.
    reasoning: str = "off"
    # Names for models: `small = "~/m/small.gguf"`, or a table with flags for
    # that model only: [models.qwen] path = "...", args = ["--cpu-moe"]. See README.
    models: dict[str, str | dict] = field(default_factory=dict)
    # Folders to look for .gguf models in, besides the Hugging Face and llama.cpp caches.
    model_dirs: list[str] = field(default_factory=list)
    # The model's working memory, in tokens (-c). Each token of it takes VRAM up front
    # (16 KiB for Gemma 4 E4B); 0 means the model's maximum. See docs/troubleshooting.md.
    context_size: int = 32768
    # Keep that working memory in system RAM instead of VRAM (-nkvo): slower, smaller.
    low_vram: bool = False
    # How to open a project in your editor; its folder is added at the end.
    editor: list[str] = field(default_factory=lambda: ["alacritty", "-e", "nvim"])
    # Seconds a command may run before it is stopped.
    tool_timeout: float = 30.0
    # Most tool steps in a row for one message; then she stops and asks whether to go on.
    max_tool_steps: int = 40
    # Give the model the tools for GitHub, mail and the calendar only in chats that need them.
    tool_groups: bool = True
    # Folders outside that one the tools may read, added when you answer "always".
    permissions_path: str = field(default_factory=lambda: str(_permissions.DEFAULT_PATH))
    # Extra flags passed straight to `llama server`, e.g. ["-ngl", "99"]
    cli_args: list[str] = field(default_factory=list)
    # Long-term memory: facts about you, added to the system prompt at start-up.
    memory: bool = True
    memory_path: str = field(default_factory=lambda: str(_memory.DEFAULT_PATH))
    # Free-form Markdown about you, given to the model as written.
    about_path: str = field(default_factory=lambda: str(_memory.ABOUT_PATH))
    memory_budget_chars: int = 1200  # most the facts may add to the system prompt
    # Summarize finished chats (in the background) and give recent summaries to the
    # model in later chats, within their own share of the system prompt.
    chat_summaries: bool = True
    summary_budget_chars: int = 800
    # Save every conversation (as JSON, one file per chat) so it can be resumed later.
    save_chats: bool = True
    chats_path: str = field(default_factory=lambda: str(_chats.DEFAULT_DIR))
    # Most of the chat so far to give the model after a reload (the newest part).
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
