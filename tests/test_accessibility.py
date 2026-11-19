"""high_contrast: no grey text, clear focus, state in words; bell_on_reply."""

from textual.color import Color

from test_slash import Env, boot, say, settle, wait_for

GREY = Color.parse("ansi_bright_black")


def colour(widget):
    return widget.styles.color


async def test_default_look_is_unchanged(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "/help")
        await wait_for(lambda: env.app.query(".note"), pilot)
        assert not env.app.has_class("-high-contrast")
        assert colour(env.app.query_one(".note")) == GREY


async def test_high_contrast_drops_grey_text_and_marks_focus(tmp_path):
    env = Env(tmp_path)
    env.app.cfg.high_contrast = True
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        assert env.app.has_class("-high-contrast")
        await say(pilot, "hello")
        await settle(env, pilot)
        await say(pilot, "/help")
        await wait_for(lambda: env.app.query(".note"), pilot)
        for widget in (env.app.query_one(".note"), env.app.query_one("#status"),
                       env.app.query_one(".stats")):
            assert colour(widget) != GREY, widget
        prompt = env.app.query_one("#prompt")
        assert prompt.styles.border_top[0] == "heavy"  # focused: heavy yellow
        await pilot.press("escape")  # read the chat: it gets a heavy edge too
        await pilot.pause(0.1)
        assert env.app.query_one("#chat").styles.border_left[0] == "heavy"
        assert prompt.styles.border_top[0] == "round"


async def test_high_contrast_reaches_the_dialogs(tmp_path):
    env = Env(tmp_path)
    env.app.cfg.high_contrast = True
    async with env.app.run_test(size=(110, 40)) as pilot:
        await boot(env, pilot)
        await say(pilot, "/about")
        await wait_for(lambda: env.app.screen.query("#about"), pilot)
        assert colour(env.app.screen.query_one("#about-intro")) != GREY
        assert env.app.screen.query_one("#about").styles.border_top[0] == "heavy"
        await pilot.press("escape")


def status(app):
    return str(app.query_one("#status").render())


async def test_status_says_ready_in_words_in_high_contrast(tmp_path):
    env = Env(tmp_path)
    env.app.cfg.high_contrast = True
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await wait_for(lambda: status(env.app) == "● Ready · Aurora", pilot)
        await say(pilot, "slow one")
        await wait_for(lambda: env.app._generating, pilot)
        assert "generating" in status(env.app)
        await pilot.press("ctrl+q")
        await settle(env, pilot)
        assert status(env.app) == "● Ready · Aurora"


async def test_default_status_is_unchanged(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await wait_for(lambda: status(env.app) == "● · Aurora", pilot)


async def test_bell_rings_when_a_reply_finishes_but_not_when_stopped(tmp_path):
    env = Env(tmp_path)
    env.app.cfg.bell_on_reply = True
    rings = []
    env.app.bell = lambda: rings.append(1)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "hello")
        await settle(env, pilot)
        assert len(rings) == 1
        await say(pilot, "slow one")
        await wait_for(lambda: env.app._generating, pilot)
        await pilot.press("ctrl+q")
        await settle(env, pilot)
        assert len(rings) == 1  # you stopped it: no bell


async def test_no_bell_by_default(tmp_path):
    env = Env(tmp_path)
    rings = []
    env.app.bell = lambda: rings.append(1)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "hello")
        await settle(env, pilot)
        assert rings == []


async def test_high_contrast_and_bell_can_be_switched_in_settings(tmp_path):
    from textual.widgets import Select

    from aurora.app import SettingsScreen

    env = Env(tmp_path)
    env.app.config_path = tmp_path / "config.toml"
    async with env.app.run_test(size=(110, 50)) as pilot:
        await boot(env, pilot)
        await say(pilot, "/settings")
        await wait_for(lambda: isinstance(env.app.screen, SettingsScreen), pilot)
        env.app.screen.query_one("#high_contrast", Select).value = True
        env.app.screen.query_one("#bell_on_reply", Select).value = True
        await pilot.pause(0.1)
        await pilot.press("ctrl+s")
        await wait_for(lambda: env.app.has_class("-high-contrast"), pilot)
        assert env.app.cfg.bell_on_reply is True
        assert status(env.app) == "● Ready · Aurora"
        assert len(env.starts()) == 1  # no reload needed
        text = env.app.config_path.read_text()
        assert "high_contrast = true" in text and "bell_on_reply = true" in text
