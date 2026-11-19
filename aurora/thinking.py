"""Split a raw reply into the model's thinking and its answer.

The engine streams the model's thinking first, between markers::

    [Start thinking]

    ...thoughts...
    [End thinking]

    ...answer...

The parser is fed the *whole reply so far* on every update, so it must cope with
the markers arriving in pieces and never show half a marker to the user.
"""

from __future__ import annotations

from dataclasses import dataclass

START = "[Start thinking]"
END = "[End thinking]"


@dataclass(frozen=True)
class Parsed:
    thinking: str | None  # None => this reply has no thinking block (yet)
    answer: str
    thinking_done: bool  # True once [End thinking] has been seen


def _strip_partial_suffix(text: str, marker: str) -> str:
    """Drop a trailing fragment that could be the start of ``marker``."""
    for k in range(min(len(marker) - 1, len(text)), 0, -1):
        if text.endswith(marker[:k]):
            return text[:-k]
    return text


def parse_reply(raw: str) -> Parsed:
    s = raw.lstrip("\n")
    if s and len(s) < len(START) and START.startswith(s):
        return Parsed(None, "", False)  # might be the start of a thinking block
    if not s.startswith(START):
        return Parsed(None, raw, False)
    rest = s[len(START):]
    i = rest.find(END)
    if i < 0:
        thinking = _strip_partial_suffix(rest, END)
        return Parsed(thinking.strip("\n"), "", False)
    return Parsed(rest[:i].strip("\n"), rest[i + len(END):].lstrip("\n"), True)
