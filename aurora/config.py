from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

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
    # Extra flags passed straight to `llama cli`, e.g. ["-c", "8192", "-ngl", "99"]
    cli_args: list[str] = field(default_factory=list)
    # Long-term memory: facts about you, added to the system prompt at start-up.
    memory: bool = True
    memory_path: str = field(default_factory=lambda: str(_memory.DEFAULT_PATH))
    memory_budget_chars: int = 1200  # most the facts may add to the system prompt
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
