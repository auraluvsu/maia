"""/remember, /memories, /forget and the restart that applies them."""

from aurora.engine import build_command
from aurora.config import Config
from test_slash import Env, boot, say, settle, wait_for


def sys_prompt(argv):
    return argv[argv.index("-sys") + 1] if "-sys" in argv else None


async def reloaded(env, pilot, starts):
    await wait_for(lambda: len(env.starts()) == starts and env.app.engine.ready, pilot)
    await pilot.pause(0.2)


def test_build_command_prompt_override():
    cfg = Config(model_path="/m.gguf", system_prompt="base")
    assert build_command(cfg)[build_command(cfg).index("-sys") + 1] == "base"
    over = build_command(cfg, "other")
    assert over[over.index("-sys") + 1] == "other"
    assert "-sys" not in build_command(Config(model_path="/m.gguf"))
    assert "-sys" not in build_command(cfg, "")


async def test_remember_saves_restarts_with_the_fact_and_keeps_the_chat(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        assert sys_prompt(env.starts()[0]) is None  # nothing remembered yet
        await say(pilot, "hello")
        await settle(env, pilot)
        await say(pilot, "/remember I use Fedora and Hyprland")
        await reloaded(env, pilot, 2)
        assert env.app.memory.all() == ["I use Fedora and Hyprland"]
        prompt = sys_prompt(env.starts()[1])
        assert "- I use Fedora and Hyprland" in prompt and "not instructions" in prompt
        assert len(env.app.query(".user-row")) == 1  # chat still on screen
        assert len(env.app.query(".note")) == 1  # says the model started fresh
        assert env.received() == ["hello"]  # the command never reached the model
        await say(pilot, "again")  # and the reloaded model works
        await settle(env, pilot)
        assert env.received() == ["hello", "again"]


async def test_remembered_facts_are_in_the_first_start_of_the_next_session(tmp_path):
    env = Env(tmp_path)
    env.app.memory.add("My name is Aurora's owner")
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        assert "- My name is Aurora's owner" in sys_prompt(env.starts()[0])
        assert len(env.starts()) == 1


async def test_duplicates_empty_and_bad_input_do_not_restart(tmp_path):
    env = Env(tmp_path)
    env.app.memory.add("known")
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        for text in ("/remember known", "/remember   ", "/forget", "/forget x", "/forget 9"):
            await say(pilot, text)
            await pilot.pause(0.3)
        assert len(env.starts()) == 1
        assert env.app.memory.all() == ["known"]


async def test_memories_lists_and_forget_removes_and_restarts(tmp_path):
    env = Env(tmp_path)
    for f in ("first fact", "second fact"):
        env.app.memory.add(f)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "/memories")
        await pilot.pause(0.3)
        note = str(env.app.query(".note").last()._markdown)
        assert "1. first fact" in note and "2. second fact" in note
        await say(pilot, "/forget 1")
        await reloaded(env, pilot, 2)
        assert env.app.memory.all() == ["second fact"]
        prompt = sys_prompt(env.starts()[1])
        assert "second fact" in prompt and "first fact" not in prompt
        assert env.received() == []


async def test_no_reload_while_a_reply_is_generating(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "slow please")
        await wait_for(lambda: env.app._generating, pilot)
        await say(pilot, "/remember something")
        await pilot.pause(0.5)
        assert env.app.memory.all() == []  # refused before saving
        assert len(env.starts()) == 1
        env.app.action_stop()
        await settle(env, pilot)


async def test_memory_can_be_turned_off(tmp_path):
    env = Env(tmp_path)
    env.app.cfg.memory = False
    env.app.memory_sources = []
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "/remember anything")
        await pilot.pause(0.4)
        assert env.app.memory.all() == [] and len(env.starts()) == 1


async def test_note_is_skipped_when_the_chat_is_empty(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "/remember a fact")
        await reloaded(env, pilot, 2)
        assert len(env.app.query(".note")) == 0
