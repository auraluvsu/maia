"""/system, /temp and /reasoning: show the value, change it, reload with the chat kept."""

from test_memory_app import reloaded, sys_prompt
from test_slash import Env, boot, say, settle, wait_for


def flag(argv, name):
    return argv[argv.index(name) + 1] if name in argv else None


def last_note(app):
    return str(app.query(".note").last()._markdown)


async def test_temp_shows_sets_and_restores_the_default(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "/temp")
        await wait_for(lambda: env.app.query(".note"), pilot)
        assert "**Temperature:** the model's default" in last_note(env.app)

        await say(pilot, "hello")
        await settle(env, pilot)
        await say(pilot, "/temp 0.7")
        await reloaded(env, pilot, 2)
        assert flag(env.starts()[1], "--temp") == "0.7"
        assert len(env.app.query(".user-row")) == 1  # chat kept
        await wait_for(lambda: "last 2 messages" in last_note(env.app), pilot)
        assert last_note(env.app).startswith("Temperature set to 0.7. The model was reloaded.")

        await say(pilot, "/temp default")
        await reloaded(env, pilot, 3)
        assert flag(env.starts()[2], "--temp") is None


async def test_bad_or_unchanged_values_do_not_reload(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        for text in ("/temp hot", "/temp 3", "/reasoning maybe", "/reasoning auto", "/system default"):
            await say(pilot, text)
            await pilot.pause(0.3)
        assert len(env.starts()) == 1
        assert env.app.cfg.temperature is None and env.app.cfg.reasoning == "auto"


async def test_reasoning_switches_the_flag(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        assert flag(env.starts()[0], "-rea") == "auto"
        await say(pilot, "/reasoning OFF")
        await reloaded(env, pilot, 2)
        assert flag(env.starts()[1], "-rea") == "off"
        await say(pilot, "/reasoning")
        await wait_for(lambda: env.app.query(".note"), pilot)
        assert "**Reasoning:** off" in last_note(env.app)


async def test_system_prompt_replaced_shown_and_reset_with_memories_kept(tmp_path):
    env = Env(tmp_path)
    env.app.memory.add("Uses Fedora")
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "/system Answer like a pirate.")
        await reloaded(env, pilot, 2)
        prompt = sys_prompt(env.starts()[1])
        assert prompt.startswith("Answer like a pirate.") and "- Uses Fedora" in prompt
        await say(pilot, "/system")
        await wait_for(lambda: env.app.query(".note"), pilot)
        assert "Answer like a pirate." in last_note(env.app)
        await say(pilot, "/system default")
        await reloaded(env, pilot, 3)
        assert not sys_prompt(env.starts()[2]).startswith("Answer like")
        assert "- Uses Fedora" in sys_prompt(env.starts()[2])


async def test_settings_wait_for_a_reply_to_finish(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "slow one")
        await wait_for(lambda: env.app._generating, pilot)
        await say(pilot, "/temp 0.5")
        await pilot.pause(0.3)
        assert len(env.starts()) == 1 and env.app.cfg.temperature is None
        await pilot.press("ctrl+q")
        await settle(env, pilot)
