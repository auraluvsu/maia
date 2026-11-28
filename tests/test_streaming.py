"""Redrawing a streaming reply cheaply, so the chat keeps scrolling smoothly."""

import asyncio
import random

import pytest
from textual.app import App
from textual.widgets import Markdown, Static

from aurora.app import AssistantMessage, AuroraApp, ChatLog
from aurora.streaming import LiveMarkdown, RedrawPacer
from test_slash import Env, boot, say, settle, wait_for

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
        redraws = [spy(thought, "update"), spy(thought, "append"), spy(line, "update")]
        for answer in ("one two", "one two three"):
            await reply.show(THINKING + answer)
        assert redraws == [[], [], []]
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


PROSE = "one two\nthree\n\nfour **bold** _it_ `code` [link](http://x)\n\n"
TABLE = "| a | **b** |\n|---|---|\n| 1 | `2` |\n| 3 | [4](u) |\n| 5 | 6 |\n"
DOCUMENTS = {
    "prose": PROSE * 3,
    "lists": "- a\n- b\n\n  more b\n- c\n\n1. x\n2. y\n   - z\n\nend",
    "code": "t\n\n```python\ndef f():\n\n    return 1\n```\n\n    indented\n\nafter",
    "code in a list": "- item\n\n  ```sh\n  ls\n\n  pwd\n  ```\n- next\n",
    "open code": "x\n\n```\na\nb\n",
    "table": "Intro\n\n" + TABLE + "\nafter\n",
    "table at the end": TABLE,
    "quote": "> q\nlazy\n\n> r\n> - s\n\nt\n",
    "headings": "Title\n=====\n\nSub\n---\n\n***\n## H\n- [ ] task\n",
    "html": "para\n\n<!-- note -->\n\nnext\n\n<div>\nhi\n</div>\n\nlast\n",
    "link definition": "See [the docs][d] now.\n\nMore.\n\n[d]: http://example.com\n",
    "windows breaks": "a\r\n\r\n- b\r\n- c\r\n\r\nd\r\n",
    "odd breaks": "a\u2028b\n\nc\x0cd\n\n- e\n\nf\n",
    "stopped": "```\nhalf\n\n*[stopped]*",
}


def pieces(text, seed):
    """``text`` as it might arrive: ever longer starts of it, in uneven steps."""
    rnd = random.Random(seed)
    end = 0
    while end < len(text):
        end += rnd.randint(1, 14)
        yield text[:end]


async def on_screen(app, pilot, widget):
    """What ``widget`` looks like: the text and style of every cell."""
    await pilot.pause(0.05)
    region = widget.region
    strips = app.screen._compositor.render_strips()
    return [
        [(segment.text, str(segment.style)) for segment in strips[y].crop(region.x, region.right)]
        for y in range(region.y, region.bottom)
    ]


async def fresh_markdown(app, pilot):
    chat = app.query_one(ChatLog)
    await chat.remove_children()
    markdown = LiveMarkdown()
    await chat.mount(markdown)
    await pilot.pause()
    return markdown


@pytest.mark.parametrize("name", DOCUMENTS)
async def test_streamed_markdown_looks_like_a_full_render(name):
    text = DOCUMENTS[name]
    app = Chat()
    async with app.run_test(size=(80, 100)) as pilot:
        full = await fresh_markdown(app, pilot)
        await full.update(text)
        wanted = await on_screen(app, pilot, full)
        assert len(wanted) > 1
        for seed in range(3):
            live = await fresh_markdown(app, pilot)
            for so_far in pieces(text, seed):
                await live.stream(so_far)
            await live.finish(text)
            assert live.source == text
            assert await on_screen(app, pilot, live) == wanted, seed


async def test_streaming_appends_instead_of_rebuilding():
    app = Chat()
    async with app.run_test() as pilot:
        live = await fresh_markdown(app, pilot)
        renders = spy(live, "update")
        text = PROSE * 5
        await live.stream(text[:20])
        first = live.children[0]
        for so_far in pieces(text, 1):
            if len(so_far) > 20:
                await live.stream(so_far)
        await live.finish(text)
        assert renders == []
        assert live.children[0] is first  # earlier blocks were left alone


async def test_only_a_reply_with_a_table_is_rendered_again_at_the_end():
    app = Chat()
    async with app.run_test() as pilot:
        live = await fresh_markdown(app, pilot)
        renders = spy(live, "update")
        for so_far in pieces(TABLE, 2):
            await live.stream(so_far)
        assert renders == []
        await live.finish(TABLE)
        await live.finish(TABLE)  # finished thinking is finished again on every redraw
        assert renders == [TABLE]
        assert live.query_one("MarkdownTable")


async def test_text_that_changed_further_up_is_rebuilt():
    app = Chat()
    async with app.run_test(size=(80, 60)) as pilot:
        live = await fresh_markdown(app, pilot)
        await live.stream("- a\n- b\n")
        await live.stream("```\ncode\n")
        await live.stream("```\ncode\nmore\n")  # appending works again afterwards
        shown = await on_screen(app, pilot, live)
        full = await fresh_markdown(app, pilot)
        await full.update("```\ncode\nmore\n")
        assert shown == await on_screen(app, pilot, full)


async def test_appending_after_a_full_render_starts_again():
    app = Chat()
    async with app.run_test(size=(80, 60)) as pilot:
        live = await fresh_markdown(app, pilot)
        await live.finish("- a\n- b")
        await live.stream("- a\n- b\n- c")
        shown = await on_screen(app, pilot, live)
        full = await fresh_markdown(app, pilot)
        await full.update("- a\n- b\n- c")
        assert shown == await on_screen(app, pilot, full)


async def test_a_cancelled_redraw_still_finishes():
    """The redraw timer is stopped, cancelling its redraw, as a reply ends."""
    # The list is replaced as it grows: cancelled between the two, it would be gone.
    first, second = "- one", "- one\n- two\n\nthree\n\nfour"
    last = second + "\n\nfive"
    app = Chat()
    async with app.run_test(size=(80, 60)) as pilot:
        full = await new_reply(app)
        await full.show(last, final=True)
        wanted = await on_screen(app, pilot, full)
        for steps in range(1, 12):  # how far the redraw gets before it is cancelled
            await app.query_one(ChatLog).remove_children()
            reply = await new_reply(app)
            await reply.show(first)
            task = asyncio.create_task(reply.show(second))
            for _ in range(steps):
                await asyncio.sleep(0)
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            await reply.show(last, final=True)
            assert await on_screen(app, pilot, reply) == wanted, steps


async def test_html_never_hides_the_text_before_it():
    app = Chat()
    async with app.run_test() as pilot:
        live = await fresh_markdown(app, pilot)
        text = DOCUMENTS["html"]
        for end in range(1, len(text) + 1):
            await live.stream(text[:end])
            if end >= len("para"):
                assert str(live.children[0].render()) == "para", text[:end]


@pytest.mark.parametrize("tail", ["done", TABLE])
async def test_a_long_reply_ending_does_not_move_you(tail):
    """Even when the end renders it all again, which Textual does 200 blocks at a time."""
    app = Chat()
    async with app.run_test(size=(80, 20)) as pilot:
        reply = await new_reply(app)
        text = "".join(f"paragraph {i}\n\n" for i in range(260))
        await reply.show(text)
        await pilot.pause(0.5)
        chat = app.query_one(ChatLog)
        chat.scroll_to(y=chat.max_scroll_y - 30, animate=False)
        await pilot.pause(0.2)
        here = chat.scroll_y
        await reply.show(text + tail, final=True)
        await pilot.pause(0.5)
        assert chat.scroll_y == here


class Clock:
    now = 100.0

    def __call__(self):
        return self.now


def paced(took=0.0):
    """A pacer whose last redraw took ``took`` seconds, and a test of when it's due."""
    clock = Clock()
    pacer = RedrawPacer(clock)
    painted = pacer.start()
    started = clock.now
    clock.now += took
    painted()

    def due(after, away=False):
        clock.now = started + after
        return pacer.due(away)

    return due


def test_the_first_redraw_is_due_at_once():
    assert RedrawPacer(Clock()).due(away=False)
    assert RedrawPacer(Clock()).due(away=True)


def test_quick_redraws_come_with_every_tick():
    due = paced(took=0.005)
    assert not due(0.02)
    assert due(0.049)  # a timer firing a touch early


def test_slow_redraws_are_spaced_out():
    due = paced(took=0.1)
    assert not due(0.25)
    assert due(0.3)


def test_redraws_slow_down_while_you_read_further_up():
    due = paced(took=0.005)
    assert not due(0.2, away=True)
    assert due(0.25, away=True)
    assert due(0.2)  # back at the end: caught up at once


def test_redraws_never_stop():
    due = paced(took=30)
    assert due(1.0) and due(1.0, away=True)


async def redraws_during_a_slow_reply(tmp_path, scrolled_up):
    env = Env(tmp_path)
    async with env.app.run_test(size=(80, 20)) as pilot:
        await boot(env, pilot)
        await say(pilot, "slow one")
        await wait_for(lambda: env.app._generating, pilot)
        await pilot.pause(1.5)  # the reply grows past the screen
        chat = env.app.query_one(ChatLog)
        if scrolled_up:
            chat.scroll_home(animate=False)
            await pilot.pause(0.3)
        reply = env.app.query_one(AssistantMessage)
        redraws = spy(reply, "show")
        await pilot.pause(1.5)
        count = len(redraws)
        await pilot.press("ctrl+q")
        await settle(env, pilot)
        assert reply._answer.source.startswith("w0 w1")
        assert reply._answer.source.endswith("*[stopped]*")
        return count


async def test_a_reply_you_scrolled_away_from_is_redrawn_less_often(tmp_path):
    (tmp_path / "following").mkdir()
    (tmp_path / "away").mkdir()
    following = await redraws_during_a_slow_reply(tmp_path / "following", False)
    away = await redraws_during_a_slow_reply(tmp_path / "away", True)
    assert 1 <= away <= 8  # about 4 a second for 1.5 s
    assert following > away * 2
