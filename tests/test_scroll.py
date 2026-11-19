"""Keyboard scrolling, and the chat not yanking you down while you read back."""

from textual.containers import VerticalScroll

from test_slash import Env, boot, say, settle, wait_for


def chat(app):
    return app.query_one("#chat", VerticalScroll)


async def fill(env, pilot, n=8):
    for i in range(n):
        await say(pilot, f"message {i}")
        await settle(env, pilot)


async def test_streaming_reply_does_not_pull_you_back_down(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(80, 20)) as pilot:
        await boot(env, pilot)
        await fill(env, pilot)
        await say(pilot, "slow one")
        await wait_for(lambda: env.app._generating, pilot)
        await pilot.pause(0.3)
        assert chat(env.app).max_scroll_y > 5
        chat(env.app).scroll_home(animate=False)
        await pilot.pause(0.5)  # ten redraws of new text
        assert chat(env.app).scroll_y == 0
        await pilot.press("ctrl+q")
        await settle(env, pilot)
        assert chat(env.app).scroll_y == 0


async def test_streaming_reply_is_followed_from_the_bottom(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(80, 20)) as pilot:
        await boot(env, pilot)
        await fill(env, pilot, 4)
        await say(pilot, "slow one")
        await wait_for(lambda: env.app._generating, pilot)
        await pilot.pause(1.5)  # the reply grows past the screen
        c = chat(env.app)
        assert c.max_scroll_y > 0 and c.max_scroll_y - c.scroll_y <= 1
        await pilot.press("ctrl+q")
        await settle(env, pilot)


async def test_page_and_jump_keys_scroll_the_chat_while_typing(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(80, 20)) as pilot:
        await boot(env, pilot)
        await fill(env, pilot, 10)
        await pilot.press(*"half-typed")
        c = chat(env.app)
        await pilot.pause(0.2)
        bottom = c.max_scroll_y
        assert c.scroll_y == bottom > 0
        await pilot.press("pageup")
        await pilot.pause(0.1)
        assert 0 <= c.scroll_y < bottom
        await pilot.press("ctrl+home")
        await pilot.pause(0.1)
        assert c.scroll_y == 0
        await pilot.press("pagedown")
        await pilot.pause(0.1)
        assert c.scroll_y > 0
        await pilot.press("ctrl+end")
        await pilot.pause(0.1)
        assert c.scroll_y == bottom
        assert env.app.focused is env.app.query_one("#prompt")  # never left the box
        assert env.app.query_one("#prompt").text == "half-typed"
