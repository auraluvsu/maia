"""Chats are saved as you go, and can be resumed."""

from aurora.chats import ChatStore
from test_slash import Env, boot, say, settle, wait_for


def saved(env):
    return ChatStore(env.app.cfg.chats_path).all()


async def test_each_reply_saves_the_chat(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        assert saved(env) == []
        await say(pilot, "How do I bake bread?")
        await settle(env, pilot)
        [chat] = saved(env)
        assert chat.title == "How do I bake bread?" and chat.id.endswith("_how-do-i-bake-bread")
        assert chat.messages == [("user", "How do I bake bread?"), ("assistant", "first:How do I bake bread?")]
        await say(pilot, "and rye?")
        await settle(env, pilot)
        [chat] = saved(env)  # the same file, grown
        assert len(chat.messages) == 4 and chat.model == env.app.model_name


async def test_new_and_clear_start_another_chat_and_keep_the_old(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "first chat")
        await settle(env, pilot)
        await say(pilot, "/new")
        await pilot.pause(0.3)
        await say(pilot, "second chat")
        await settle(env, pilot)
        await pilot.press("ctrl+l")
        await pilot.pause(0.3)
        await say(pilot, "third chat")
        await settle(env, pilot)
        assert sorted(c.title for c in saved(env)) == ["first chat", "second chat", "third chat"]
        assert all(len(c.messages) == 2 for c in saved(env))


async def test_a_stopped_reply_is_saved_without_the_marker(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "slow one")
        await wait_for(lambda: env.app._generating, pilot)
        await pilot.pause(0.3)
        await pilot.press("ctrl+q")
        await settle(env, pilot)
        [chat] = saved(env)
        role, text = chat.messages[-1]
        assert role == "assistant" and text.startswith("w0") and "stopped" not in text


async def test_saving_can_be_turned_off(tmp_path):
    env = Env(tmp_path)
    env.app.cfg.save_chats = False
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "private")
        await settle(env, pilot)
        assert saved(env) == []


async def test_an_unwritable_folder_is_reported_once_and_chat_goes_on(tmp_path):
    env = Env(tmp_path)
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("x")
    env.app.chats = ChatStore(blocker / "chats")
    errors = []
    env.app.notify = lambda msg, **kw: errors.append(msg) if kw.get("severity") == "error" else None
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        for text in ("one", "two"):
            await say(pilot, text)
            await settle(env, pilot)
        assert len(errors) == 1 and errors[0].startswith("Could not save the chat")
        assert env.received() == ["one", "two"]
