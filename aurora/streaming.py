"""Markdown that grows while a reply streams, redrawing only what is new.

``Markdown.update`` rebuilds every block, so redrawing a long reply that way takes
long enough to stall scrolling. ``Markdown.append`` re-reads only the last block, but
it matches a full render only for text that grows at the end and avoids a few
constructs, so :class:`LiveMarkdown` falls back to a full render for the rest.
"""

from __future__ import annotations

import re

from markdown_it.token import Token
from textual.await_complete import AwaitComplete
from textual.widgets import Markdown
from textual.widgets.markdown import MarkdownBlock

# Characters Python counts as line breaks and the Markdown parser doesn't: appending
# finds the last block by line number, so after one of these it loses its place.
_ODD_BREAKS = re.compile("[\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029]")
# "[name]: url" changes links anywhere above it, which appending never revisits.
_LINK_DEFINITION = re.compile(r"^ {0,3}\[[^\]\n]+\]:", re.MULTILINE)


class LiveMarkdown(Markdown):
    """A ``Markdown`` given the whole text so far, again and again, as it grows.

    Call :meth:`stream` while more is coming and :meth:`finish` once it is complete.
    Neither may be cancelled partway (see ``AssistantMessage.show``).
    """

    def __init__(self) -> None:
        super().__init__("")
        self._whole = False  # appending can't show this text: always render all of it
        self._can_append = True  # no full render since it was last empty
        self._rendered: str | None = None  # what the last full render showed

    def update(self, markdown: str) -> AwaitComplete:
        # Appending can follow an empty document, never a full render: it would read
        # on from the last line instead of the start of the last block.
        self._can_append = not markdown
        self._rendered = None
        return super().update(markdown)

    def unhandled_token(self, token: Token) -> MarkdownBlock | None:
        # Raw HTML isn't shown, and appending after it overwrites the block before.
        if token.type == "html_block":
            self._whole = True
        return super().unhandled_token(token)

    async def stream(self, text: str) -> None:
        """Show ``text``, which usually starts with what is already shown."""
        if text == self.source and (self._can_append or self._rendered == text):
            return
        if _ODD_BREAKS.search(text):
            self._whole = True
        if not self._whole:
            if not (self._can_append and text.startswith(self.source)):
                await self.update("")  # it changed further up: start again
            self._rendered = None
            await self.append(text[len(self.source) :])
        if self._whole:  # known beforehand, or found while appending
            await self._render_whole(text)

    async def finish(self, text: str) -> None:
        """Show the complete ``text`` exactly as a full render would."""
        if text == self.source and self._rendered == text:
            return
        if self.source:
            await self.stream(text)
            # Appended table cells look right but don't open links.
            if not (_LINK_DEFINITION.search(text) or self.query("MarkdownTable")):
                return
        if self._rendered != text:
            await self._render_whole(text)

    async def _render_whole(self, text: str) -> None:
        await self.update(text)
        self._rendered = text
