"""Slash commands typed into the prompt (``/clear``, ``/help`` …).

This module is pure data and parsing. Each command names an *action* on the app
(``action_<name>`` in ``app.py``), the same actions the key bindings use, so a
command and its shortcut can never drift apart.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class Command:
    name: str
    summary: str
    action: str  # run via App.run_action(); i.e. AuroraApp.action_<action>
    key: str = ""  # shortcut shown in /help, if there is one
    aliases: tuple[str, ...] = ()
    # Hint such as "<fact>". Non-empty means the command accepts arguments, which are
    # passed to the action as one string; empty means any argument is refused.
    args: str = ""
    # Argument values the suggestion list offers, as (value, hint). Values that depend
    # on the app's state (memory numbers, model names) come from the app instead.
    values: tuple[tuple[str, str], ...] = ()


_DEFAULT = ("default", "the value from your config file")


COMMANDS: tuple[Command, ...] = (
    Command("help", "Show the available commands", "commands_help"),
    Command(
        "clear", "Start a new chat (the last one stays saved)", "clear", key="Ctrl+L",
        aliases=("new",),
    ),
    Command("stop", "Stop the reply that is generating", "stop", key="Ctrl+Q"),
    Command("regen", "Regenerate the last reply", "regen"),
    Command("copy", "Copy the last reply to the clipboard", "copy", key="Ctrl+Y"),
    Command("changes", "List the files the model changed in this chat", "changes"),
    Command("reload", "Restart the model, keeping the chat", "reload"),
    Command("system", "Show or set the system prompt", "system", args="[text]", values=(_DEFAULT,)),
    Command(
        "temp", "Show or set the temperature", "temp", args="[0-2]",
        values=(("0.2", "focused"), ("0.7", "balanced"), ("1.0", "more varied"), _DEFAULT),
    ),
    Command(
        "reasoning", "Show or set thinking: auto, on or off", "reasoning", args="[auto|on|off]",
        values=(
            ("auto", "the model decides"),
            ("on", "always think first"),
            ("off", "never think"),
            _DEFAULT,
        ),
    ),
    Command(
        "thinking", "Show or hide the thinking dropdown", "thinking", args="[show|hide]",
        values=(
            ("show", "a dropdown with the model's thinking"),
            ("hide", "one quiet line while it thinks"),
            _DEFAULT,
        ),
    ),
    Command("model", "Show or switch the model", "model", args="[name|path]", values=(_DEFAULT,)),
    Command(
        "tools", "Show or set the model's tools: read, all or off", "tools",
        args="[read|all|off]",
        values=(
            ("read", "read files and run read-only commands"),
            ("all", "also other commands, each after you approve it"),
            ("off", "no tools"),
            _DEFAULT,
        ),
    ),
    Command(
        "permissions", "List or revoke folders the tools may read", "permissions",
        args="[revoke <number>]",
    ),
    Command("settings", "See and change settings in one place", "settings", aliases=("config",)),
    Command("remember", "Remember a fact about you for future chats", "remember", args="<fact>"),
    Command("memories", "List what Aurora remembers", "memories"),
    Command("about", "Write what the model should always know about you", "about"),
    Command("forget", "Forget a remembered fact by its number", "forget", args="<number>"),
    Command("chats", "Browse, resume or delete saved chats", "chats", aliases=("sessions", "history")),
    Command("resume", "Bring back a saved chat", "resume", args="<chat>"),
    Command("learn", "Suggest facts worth remembering from this chat", "learn"),
    Command("accept", "Save suggested facts (numbers, or all)", "accept", args="<numbers|all>"),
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


@dataclass(frozen=True)
class Suggestion:
    label: str  # the name to complete to, without the slash (a command name or alias)
    command: Command
    value: str | None = None  # set when this suggests an argument value, not a command
    hint: str = ""  # what the value means, e.g. the fact behind a memory number

    @property
    def completion(self) -> str:
        """What the message box holds after choosing this suggestion.

        A command that takes arguments gets a trailing space, ready for them.
        """
        if self.value is not None:
            return f"/{self.label} {self.value}"
        return f"/{self.label}" + (" " if self.command.args else "")


# Gives the app's own values for a command: memory numbers for /forget, and so on.
ValueSource = Callable[[Command], Sequence[tuple[str, str]]]


# Only a lone, still-being-typed command word gets suggestions: "/", "/cl", "/qu".
_PARTIAL = re.compile(r"^/([A-Za-z0-9_-]*)$")
# A command followed by one still-being-typed argument word: "/reasoning ", "/temp 0.".
_ARGUMENT = re.compile(r"^/([A-Za-z][A-Za-z0-9_-]*)\s+(\S*)$")


def suggest(text: str, values: ValueSource | None = None) -> list[Suggestion]:
    """What to offer while the user is typing a slash command.

    A lone ``/word`` gets matching command names; a command and one argument word
    get matching argument values (the command's own, then those from ``values``).
    Empty for anything else (ordinary messages, ``//`` escapes, several argument
    words), when nothing matches, or when the only match is exactly what is
    already typed (nothing left to suggest).
    """
    if a := _ARGUMENT.match(text):
        return _suggest_values(a.group(1).lower(), a.group(2), values)
    m = _PARTIAL.match(text)
    if not m:
        return []
    typed = m.group(1).lower()
    found: list[Suggestion] = []
    for cmd in COMMANDS:
        # A bare "/" lists primary names only; a prefix may also match an alias.
        names = (cmd.name,) if not typed else (cmd.name, *cmd.aliases)
        label = next((n for n in names if n.startswith(typed)), None)
        if label is not None:
            found.append(Suggestion(label, cmd))
    if len(found) == 1 and found[0].label == typed:
        return []
    return found


def _suggest_values(name: str, typed: str, values: ValueSource | None) -> list[Suggestion]:
    cmd = find(name)
    if cmd is None or not cmd.args:
        return []
    offered = list(cmd.values) + list(values(cmd) if values else [])
    typed_low = typed.lower()
    found = [
        Suggestion(name, cmd, value, hint)
        for value, hint in offered
        if value.lower().startswith(typed_low)
    ]
    if len(found) == 1 and found[0].value.lower() == typed_low:
        return []
    return found


def help_markdown() -> str:
    lines = ["**Commands**", ""]
    for c in COMMANDS:
        extra = []
        if c.aliases:
            extra.append("also " + ", ".join(f"`/{a}`" for a in c.aliases))
        if c.key:
            extra.append(c.key)
        tail = f" ({'; '.join(extra)})" if extra else ""
        usage = f"/{c.name} {c.args}".rstrip()
        lines.append(f"- `{usage}`: {c.summary}{tail}")
    lines += [
        "",
        "Start a message with `//` to send a literal leading slash.",
        "",
        "**Keys**",
        "",
        "`Enter` send · `Ctrl+J` new line · `Ctrl+Q` stop · `Ctrl+L` clear · `Ctrl+Y` copy reply · `Ctrl+C` quit",
        "",
        "`PageUp`/`PageDown` scroll the chat · `Ctrl+Home`/`Ctrl+End` top/bottom · "
        "`Esc` (empty box) reads the chat: `j`/`k` scroll, `g`/`G` top/bottom, `[`/`]` messages, `i` back",
        "",
        "Type `/` to see suggestions: `↑`/`↓` or `Ctrl+K`/`Ctrl+J` choose, `Tab` complete, `Enter` run, `Esc` close.",
        "After a command and a space, the list offers its values (`/reasoning `, `/forget `, `/model ` …).",
    ]
    return "\n".join(lines)
