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
    # Hint such as "<fact>". Non-empty means the command accepts arguments, which are
    # passed to the action as one string; empty means any argument is refused.
    args: str = ""


COMMANDS: tuple[Command, ...] = (
    Command("help", "Show the available commands", "commands_help"),
    Command("clear", "Clear the chat and the model's memory of it", "clear", key="Ctrl+L"),
    Command("stop", "Stop the reply that is generating", "stop", key="Ctrl+Q"),
    Command("regen", "Regenerate the last reply", "regen"),
    Command("reload", "Restart the model, keeping the chat", "reload"),
    Command("system", "Show or set the system prompt", "system", args="[text]"),
    Command("temp", "Show or set the temperature", "temp", args="[0-2]"),
    Command("reasoning", "Show or set thinking: auto, on or off", "reasoning", args="[auto|on|off]"),
    Command("model", "Show or switch the model", "model", args="[name|path]"),
    Command("remember", "Remember a fact about you for future chats", "remember", args="<fact>"),
    Command("memories", "List what Aurora remembers", "memories"),
    Command("forget", "Forget a remembered fact by its number", "forget", args="<number>"),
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

    @property
    def completion(self) -> str:
        """What the message box holds after choosing this suggestion.

        A command that takes arguments gets a trailing space, ready for them.
        """
        return f"/{self.label}" + (" " if self.command.args else "")


# Only a lone, still-being-typed command word gets suggestions: "/", "/cl", "/qu".
_PARTIAL = re.compile(r"^/([A-Za-z0-9_-]*)$")


def suggest(text: str) -> list[Suggestion]:
    """Commands to offer while the user is typing a slash command.

    Empty when the text is not a lone ``/word`` (so ordinary messages, ``//``
    escapes and ``/clear now`` get no popup), when nothing matches, or when the
    only match is exactly what is already typed (nothing left to suggest).
    """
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
        "`Enter` send · `Ctrl+J` new line · `Ctrl+Q` stop · `Ctrl+L` clear · `Ctrl+C` quit",
        "",
        "Type `/` to see suggestions: `↑`/`↓` or `Ctrl+K`/`Ctrl+J` choose, `Tab` complete, `Enter` run, `Esc` close.",
    ]
    return "\n".join(lines)
