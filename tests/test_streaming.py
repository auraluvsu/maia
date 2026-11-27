"""Redrawing a streaming reply cheaply, so the chat keeps scrolling smoothly."""

from textual.app import App
from textual.widgets import Markdown, Static

from aurora.app import AssistantMessage, AuroraApp, ChatLog

THINKING = "[Start thinking]\n\nfirst thought\n\n[End thinking]\n\n"


class Chat(App):
    """Only the chat and its styles: no model, no files."""

    CSS_PATH = AuroraApp.CSS_PATH

    def compose(self):
        yield ChatLog(id="chat")


async def new_reply(app):
    reply = AssistantMessage()
    await app.query_one(ChatLog).mount(reply)
    return reply


def spy(widget, name):
    """The arguments of every call to ``widget.name`` from now on."""
    calls = []
    real = getattr(widget, name)

    def wrapper(*args, **kwargs):
        calls.append(args[0])
        return real(*args, **kwargs)

    setattr(widget, name, wrapper)
    return calls


async def test_unchanged_thinking_is_not_redrawn():
    app = Chat()
    async with app.run_test() as pilot:
        reply = await new_reply(app)
        await reply.show(THINKING + "one")
        await pilot.pause()
        thought = reply.query_one(".thinking Markdown", Markdown)
        line = reply.query_one(".thinking-line", Static)
        redraws = spy(thought, "update") + spy(line, "update")
        for answer in ("one two", "one two three"):
            await reply.show(THINKING + answer)
        assert redraws == []
        assert thought.source == "first thought"
        assert str(line.render()).startswith("Thought for")


async def test_growing_thinking_is_still_redrawn():
    app = Chat()
    async with app.run_test() as pilot:
        reply = await new_reply(app)
        await reply.show("[Start thinking]\n\nfirst")
        await reply.show("[Start thinking]\n\nfirst and second")
        await pilot.pause()
        assert reply.query_one(".thinking Markdown", Markdown).source == "first and second"
        await reply.show("[Start thinking]\n\nfirst and second", stopped=True)
        assert str(reply.query_one(".thinking-line", Static).render()) == "Stopped while thinking"
