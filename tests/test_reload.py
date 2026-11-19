"""/reload, and how Aurora reports and recovers from llama cli dying."""

from test_memory_app import reloaded
from test_slash import Env, boot, say, settle, wait_for


async def test_reload_restarts_the_model_and_keeps_the_chat(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "hello")
        await settle(env, pilot)
        await say(pilot, "/reload")
        await reloaded(env, pilot, 2)
        assert len(env.app.query(".user-row")) == 1  # chat still on screen
        await wait_for(lambda: len(env.app.query(".note")) == 1, pilot)
        note = str(env.app.query(".note").last()._markdown)
        assert note.startswith("The model was restarted.") and "last 2 messages" in note
        assert "hello" in env.loaded()[-1]  # and given back to the model
        await say(pilot, "again")
        await settle(env, pilot)
        assert env.received()[-1] == "again"


async def test_reload_is_refused_while_generating(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "slow one")
        await wait_for(lambda: env.app._generating, pilot)
        await say(pilot, "/reload")
        await pilot.pause(0.3)
        assert len(env.starts()) == 1
        await pilot.press("ctrl+q")
        await settle(env, pilot)
