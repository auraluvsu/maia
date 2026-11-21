"""/settings: see the settings, change them, apply (and save) them."""

from textual.widgets import Input, Select, TextArea

from aurora.app import SettingsScreen
from test_memory_app import reloaded, sys_prompt
from test_settings import flag
from test_slash import Env, boot, say, settle, wait_for


def screen(app):
    return app.screen if isinstance(app.screen, SettingsScreen) else None


async def open_settings(env, pilot, command="/settings"):
    await say(pilot, command)
    await wait_for(lambda: screen(env.app), pilot)
    return screen(env.app)


async def test_settings_show_current_values(tmp_path):
    env = Env(tmp_path)
    env.app.cfg.temperature = 0.6
    env.app.cfg.system_prompt = "Be brief."
    async with env.app.run_test(size=(110, 50)) as pilot:
        await boot(env, pilot)
        s = await open_settings(env, pilot, "/config")  # the alias
        assert s.query_one("#temperature", Input).value == "0.6"
        assert s.query_one("#max_tokens", Input).value == ""
        assert s.query_one("#reasoning", Select).value == "off"
        assert s.query_one("#system_prompt", TextArea).text == "Be brief."
        assert s.query_one("#show_stats", Select).value is True
        info = str(s.query_one("#settings-info").render())
        assert "Model: m" in info and "Config file:" in info
        await pilot.press("escape")
        await wait_for(lambda: screen(env.app) is None, pilot)
        assert len(env.starts()) == 1


async def test_apply_changes_and_reloads_with_the_chat_kept(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(110, 50)) as pilot:
        await boot(env, pilot)
        await say(pilot, "hello")
        await settle(env, pilot)
        s = await open_settings(env, pilot)
        s.query_one("#temperature", Input).value = "0.4"
        s.query_one("#max_tokens", Input).value = "512"
        s.query_one("#reasoning", Select).value = "on"
        s.query_one("#system_prompt", TextArea).load_text("Answer like a pirate.")
        await pilot.click("#apply")
        await reloaded(env, pilot, 2)
        argv = env.starts()[1]
        assert flag(argv, "-rea") == "on"
        assert sys_prompt(argv).startswith("Answer like a pirate.")
        assert len(env.app.query(".user-row")) == 1  # chat kept
        await say(pilot, "next")  # temperature and length go with each message
        await settle(env, pilot)
        body = env.requests()[-1][1]
        assert body["temperature"] == 0.4 and body["max_tokens"] == 512


async def test_context_size_and_low_vram_restart_the_server(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(110, 50)) as pilot:
        await boot(env, pilot)
        assert flag(env.starts()[0], "-c") == "32768"
        s = await open_settings(env, pilot)
        s.query_one("#context_size", Select).value = 8192
        s.query_one("#low_vram", Select).value = True
        await pilot.click("#apply")
        await reloaded(env, pilot, 2)
        assert flag(env.starts()[1], "-c") == "8192" and "-nkvo" in env.starts()[1]


async def test_temperature_alone_applies_without_a_reload(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(110, 50)) as pilot:
        await boot(env, pilot)
        s = await open_settings(env, pilot)
        s.query_one("#temperature", Input).value = "0.6"
        await pilot.pause(0.1)
        await pilot.click("#apply")
        await wait_for(lambda: screen(env.app) is None, pilot)
        await pilot.pause(0.3)
        assert env.app.cfg.temperature == 0.6 and len(env.starts()) == 1


async def test_display_only_changes_do_not_reload(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(110, 50)) as pilot:
        await boot(env, pilot)
        s = await open_settings(env, pilot)
        s.query_one("#show_stats", Select).value = False
        await pilot.click("#apply")
        await wait_for(lambda: screen(env.app) is None, pilot)
        await pilot.pause(0.3)
        assert env.app.cfg.show_stats is False and len(env.starts()) == 1


async def test_bad_values_keep_the_screen_open_with_a_message(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(110, 50)) as pilot:
        await boot(env, pilot)
        s = await open_settings(env, pilot)
        for field, text, says in (("#temperature", "hot", "Temperature"),
                                  ("#temperature", "3", "between 0 and 2"),
                                  ("#max_tokens", "0", "Max tokens")):
            s.query_one("#temperature", Input).value = ""
            s.query_one(field, Input).value = text
            await pilot.pause(0.1)  # let the value change land before clicking
            await pilot.click("#apply")
            await pilot.pause(0.1)
            assert screen(env.app) is s
            assert says in str(s.query_one("#settings-error").render())
        await pilot.press("escape")
        await wait_for(lambda: screen(env.app) is None, pilot)
        assert env.app.cfg.temperature is None and len(env.starts()) == 1


async def test_save_writes_the_config_file_keeping_what_was_there(tmp_path):
    env = Env(tmp_path)
    env.app.config_path = tmp_path / "config.toml"
    env.app.config_path.write_text("# mine\ncli_args = [\"-c\", \"8192\"]\ntemperature = 0.9\n")
    env.app.cfg.temperature = 0.9
    env.app.cfg.tools = "read"  # the built-in default, so Save leaves it out
    async with env.app.run_test(size=(110, 50)) as pilot:
        await boot(env, pilot)
        s = await open_settings(env, pilot)
        s.query_one("#temperature", Input).value = "0.3"
        s.query_one("#reasoning", Select).value = "on"
        await pilot.pause(0.1)
        await pilot.press("ctrl+s")
        await reloaded(env, pilot, 2)
        assert env.app.config_path.read_text() == (
            "# mine\ncli_args = [\"-c\", \"8192\"]\ntemperature = 0.3\nreasoning = \"on\"\n"
        )  # built-in defaults (no max tokens, stats shown, empty prompt) are not written
        assert env.app.cfg.temperature == 0.3
        assert env.app.cfg_defaults.temperature == 0.3  # "/temp default" means the saved one


async def test_a_failed_save_applies_nothing(tmp_path):
    env = Env(tmp_path)
    env.app.config_path = tmp_path / "config.toml"
    env.app.config_path.write_text("temperature = [broken\n")
    async with env.app.run_test(size=(110, 50)) as pilot:
        await boot(env, pilot)
        s = await open_settings(env, pilot)
        s.query_one("#temperature", Input).value = "0.3"
        await pilot.pause(0.1)
        await pilot.click("#save")
        await wait_for(lambda: screen(env.app) is None, pilot)
        await pilot.pause(0.3)
        assert env.app.config_path.read_text() == "temperature = [broken\n"
        assert env.app.cfg.temperature is None and len(env.starts()) == 1


async def test_tools_can_be_turned_off_in_settings(tmp_path):
    env = Env(tmp_path)
    env.app.cfg.tools = "read"
    async with env.app.run_test(size=(110, 50)) as pilot:
        await boot(env, pilot)
        s = await open_settings(env, pilot)
        assert s.query_one("#tools", Select).value == "read"
        s.query_one("#tools", Select).value = "off"
        await pilot.click("#apply")
        await reloaded(env, pilot, 2)
        assert env.app.cfg.tools == "off" and env.app.engine.tools is None


async def test_thinking_can_be_hidden_in_settings_without_a_reload(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(110, 50)) as pilot:
        await boot(env, pilot)
        s = await open_settings(env, pilot)
        assert s.query_one("#show_thinking", Select).value is True
        s.query_one("#show_thinking", Select).value = False
        await pilot.click("#apply")
        await wait_for(lambda: screen(env.app) is None, pilot)
        await pilot.pause(0.2)
        assert env.app.cfg.show_thinking is False and env.app.has_class("-hide-thinking")
        assert len(env.starts()) == 1
