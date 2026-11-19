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


async def make_two_chats(env, pilot):
    await say(pilot, "about bread")
    await settle(env, pilot)
    await say(pilot, "more bread")
    await settle(env, pilot)
    await say(pilot, "/new")
    await pilot.pause(0.3)
    await say(pilot, "about cats")
    await settle(env, pilot)
    return {c.title: c for c in saved(env)}


async def test_resume_brings_a_chat_back_on_screen_and_to_the_model(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        chats = await make_two_chats(env, pilot)
        bread = chats["about bread"]
        await say(pilot, f"/resume {bread.id}")
        await wait_for(lambda: any("Resumed" in str(n._markdown) for n in env.app.query(".note")), pilot)
        note = str(env.app.query(".note").last()._markdown)
        assert note == "Resumed “about bread” (4 messages). The model was given all of it."
        assert env.app.history() == bread.messages  # on screen
        loaded = env.loaded()[-1]
        assert "User: about bread" in loaded and "Assistant: first:more bread" in loaded
        assert "about cats" not in loaded
        assert env.received()[-2] == "/clear"  # no restart: cleared, then /read
        assert env.received()[-1].startswith("/read ")
        assert len(env.starts()) == 1
        await say(pilot, "and baguettes?")
        await settle(env, pilot)
        again = {c.title: c for c in saved(env)}
        assert len(again) == 2 and len(again["about bread"].messages) == 6  # same file grew


async def test_resume_offers_saved_chats_and_refuses_unknown_ones(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        chats = await make_two_chats(env, pilot)
        from aurora.commands import find
        offered = env.app.argument_values(find("resume"))
        assert [v for v, _ in offered] == [chats["about cats"].id, chats["about bread"].id]
        assert offered[1][1].startswith("about bread · ") and offered[1][1].endswith("· 4 messages")
        before = env.app.history()
        for bad in ("/resume", "/resume nope", "/resume ../../etc/passwd"):
            await say(pilot, bad)
            await pilot.pause(0.2)
        assert env.app.history() == before


async def test_resume_waits_for_a_reply_to_finish(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        chats = await make_two_chats(env, pilot)
        await say(pilot, "slow one")
        await wait_for(lambda: env.app._generating, pilot)
        await say(pilot, f"/resume {chats['about bread'].id}")
        await pilot.pause(0.3)
        assert env.app.history()[0] == ("user", "about cats")
        await pilot.press("ctrl+q")
        await settle(env, pilot)


def picker(app):
    from aurora.app import ChatPicker

    return app.screen if isinstance(app.screen, ChatPicker) else None


def picker_rows(app):
    box = picker(app).query_one("#picker-list")
    return [str(box.get_option_at_index(i).prompt) for i in range(box.option_count)]


async def test_chats_picker_lists_and_resumes(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await make_two_chats(env, pilot)
        await say(pilot, "/chats")
        await wait_for(lambda: picker(env.app), pilot)
        rows = picker_rows(env.app)
        assert rows[0].startswith("about cats") and "(open)" in rows[0]
        assert rows[1].startswith("about bread") and "4 messages" in rows[1]
        await pilot.press("down", "enter")
        await wait_for(lambda: picker(env.app) is None, pilot)
        await wait_for(lambda: env.app.history()[:1] == [("user", "about bread")], pilot)
        assert env.app.chat.title == "about bread"


async def test_chats_picker_deletes_after_a_second_press_and_escape_closes(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await make_two_chats(env, pilot)
        await say(pilot, "/history")  # an alias
        await wait_for(lambda: picker(env.app), pilot)
        await pilot.press("d")
        await pilot.pause(0.1)
        assert "press d again" in picker_rows(env.app)[0]
        assert len(saved(env)) == 2  # not yet
        await pilot.press("d")
        await pilot.pause(0.1)
        assert [c.title for c in saved(env)] == ["about bread"]
        assert picker_rows(env.app)[0].startswith("about bread")
        await pilot.press("escape")
        await wait_for(lambda: picker(env.app) is None, pilot)
        assert env.app.chat is None  # the open chat's file is gone: the next reply saves anew
        assert env.app.history()[0] == ("user", "about cats")  # still on screen
        await say(pilot, "still here?")
        await settle(env, pilot)
        assert sorted(c.title for c in saved(env)) == ["about bread", "about cats"]


async def test_chats_picker_when_empty(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "/chats")
        await wait_for(lambda: picker(env.app), pilot)
        assert picker_rows(env.app) == ["No saved chats yet."]
        await pilot.press("d", "enter", "escape")
        await wait_for(lambda: picker(env.app) is None, pilot)
