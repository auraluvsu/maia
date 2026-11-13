"""Slash commands typed into the prompt (``/clear``, ``/help`` …).

This module is pure data and parsing. Each command names an *action* on the app
(``action_<name>`` in ``app.py``), the same actions the key bindings use, so a
command and its shortcut can never drift apart.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Command:
    name: str
    summary: str
    action: str  # run via App.run_action(); i.e. AuroraApp.action_<action>
    key: str = ""  # shortcut shown in /help, if there is one
    aliases: tuple[str, ...] = ()


COMMANDS: tuple[Command, ...] = (
    Command("help", "Show the available commands", "commands_help"),
    Command("clear", "Clear the chat and the model's memory of it", "clear", key="Ctrl+L"),
    Command("stop", "Stop the reply that is generating", "stop", key="Ctrl+Q"),
    Command("regen", "Regenerate the last reply", "regen"),
    Command("quit", "Quit Aurora", "quit", key="Ctrl+C", aliases=("exit",)),
)


@dataclass(frozen=True)
class Invocation:
    name: str  # as typed, lower-cased
    args: str
    command: Command | None  # None when the name is not a known command


# "/word" optionally followed by whitespace and arguments. Something like
# "/etc/passwd explain" does not match (the "/" after "etc"), so it stays a message.
_SLASH = re.compile(r"^/([A-Za-z][A-Za-z0-9_-]*)(?:\s+(.*))?$", re.DOTALL)


def find(name: str) -> Command | None:
    name = name.lower()
    for cmd in COMMANDS:
        if name == cmd.name or name in cmd.aliases:
            return cmd
    return None


def parse_input(text: str) -> Invocation | str:
    """Classify what was typed.

    Returns an ``Invocation`` for a slash command (known or not), otherwise the
    text to send to the model. A leading ``//`` is an escape: ``//hi`` sends ``/hi``.
    """
    text = text.strip()
    if text.startswith("//"):
        return text[1:]
    m = _SLASH.match(text)
    if not m:
        return text
    name = m.group(1).lower()
    return Invocation(name=name, args=(m.group(2) or "").strip(), command=find(name))


def help_markdown() -> str:
    lines = ["**Commands**", ""]
    for c in COMMANDS:
        extra = []
        if c.aliases:
            extra.append("also " + ", ".join(f"`/{a}`" for a in c.aliases))
        if c.key:
            extra.append(c.key)
        tail = f" ({'; '.join(extra)})" if extra else ""
        lines.append(f"- `/{c.name}`: {c.summary}{tail}")
    lines += [
        "",
        "Start a message with `//` to send a literal leading slash.",
        "",
        "**Keys**",
        "",
        "`Enter` send · `Ctrl+J` new line · `Ctrl+Q` stop · `Ctrl+L` clear · `Ctrl+C` quit",
    ]
    return "\n".join(lines)
