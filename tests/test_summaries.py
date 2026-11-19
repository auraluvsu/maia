"""Past chats are summarized in the background and recalled in later chats."""

from datetime import datetime

from aurora.chats import ChatStore
from test_memory_app import reloaded, sys_prompt
from test_slash import Env, boot, say, settle, wait_for


def store(env):
    return ChatStore(env.app.cfg.chats_path)


def summaries(env):
    return {c.title: c.summary for c in store(env).all()}


async def test_leaving_a_chat_summarizes_it_and_later_starts_recall_it(tmp_path):
    env = Env(tmp_path)
    env.set_learn("The user asked how to bake sourdough bread.")
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "about bread")
        await settle(env, pilot)
        assert env.oneshots() == []  # not while the chat is open
        await say(pilot, "/new")
        await wait_for(lambda: summaries(env).get("about bread"), pilot)
        argv = env.oneshots()[-1]
        assert argv[argv.index("-p") + 1] == "Summary:"
        assert "<conversation>" in argv[argv.index("-sys") + 1]
        assert "User: about bread" in argv[argv.index("-sys") + 1]

        await say(pilot, "/reload")  # summaries reach the model at its next start
        await reloaded(env, pilot, 2)
        prompt = sys_prompt(env.starts()[1])
        assert "Summaries of earlier conversations" in prompt
        assert "The user asked how to bake sourdough bread." in prompt


async def test_the_open_chat_is_neither_summarized_nor_recalled(tmp_path):
    env = Env(tmp_path)
    env.set_learn("The user talked about cats.")
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "about cats")
        await settle(env, pilot)
        await say(pilot, "more cats")
        await settle(env, pilot)
        await say(pilot, "/reload")
        await reloaded(env, pilot, 2)
        assert env.oneshots() == []
        assert "Summaries of earlier" not in (sys_prompt(env.starts()[1]) or "")


async def test_unsummarized_chats_are_caught_up_at_start(tmp_path):
    env = Env(tmp_path)
    env.set_learn("The user planned a trip to Kyoto.")
    old = store(env).new("trip to kyoto", now=datetime(2026, 11, 1, 9, 0, 0))
    store(env).save(old, [("user", "trip to kyoto"), ("assistant", "sure")])
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await wait_for(lambda: summaries(env).get("trip to kyoto"), pilot)
        assert summaries(env)["trip to kyoto"] == "The user planned a trip to Kyoto."
        await pilot.pause(0.5)
        assert len(env.oneshots()) == 1  # done once, not again


async def test_nothing_worth_keeping_is_not_asked_again(tmp_path):
    env = Env(tmp_path)  # the fake answers "- none" by default
    old = store(env).new("hi", now=datetime(2026, 11, 1, 9, 0, 0))
    store(env).save(old, [("user", "hi"), ("assistant", "hello")])
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await wait_for(lambda: not store(env).all()[0].needs_summary, pilot)
        assert store(env).all()[0].summary == ""
        await say(pilot, "/new")
        await pilot.pause(0.5)
        assert len(env.oneshots()) == 1


async def test_summaries_can_be_turned_off(tmp_path):
    env = Env(tmp_path)
    env.app.cfg.chat_summaries = False
    old = store(env).new("hi", now=datetime(2026, 11, 1, 9, 0, 0))
    store(env).save(old, [("user", "hi"), ("assistant", "hello")])
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "/new")
        await pilot.pause(0.8)
        assert env.oneshots() == []
        store(env).set_summary(old.id, "The user said hi.", 2)
        await say(pilot, "/reload")
        await reloaded(env, pilot, 2)
        assert "Summaries of earlier" not in (sys_prompt(env.starts()[1]) or "")


async def test_reload_keeps_the_facts_that_matter_to_the_conversation(tmp_path):
    env = Env(tmp_path)
    env.app.cfg.memory_budget_chars = 400
    env.app.memory.add("Has a cat called Miso")  # oldest: dropped first without relevance
    for i in range(20):
        env.app.memory.add(f"Filler fact number {i} about nothing in particular")
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        assert "Miso" not in sys_prompt(env.starts()[0])
        await say(pilot, "my cat seems unwell today")
        await settle(env, pilot)
        await say(pilot, "/reload")
        await reloaded(env, pilot, 2)
        prompt = sys_prompt(env.starts()[1])
        assert "- Has a cat called Miso" in prompt


async def test_memories_says_when_facts_do_not_all_fit(tmp_path):
    env = Env(tmp_path)
    env.app.cfg.memory_budget_chars = 300
    for i in range(12):
        env.app.memory.add(f"Filler fact number {i} about nothing in particular")
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "/memories")
        await wait_for(lambda: env.app.query(".note"), pilot)
        note = str(env.app.query(".note").last()._markdown)
        assert "of 12 fit in `memory_budget_chars` (300)" in note
        env.app.cfg.memory_budget_chars = 5000
        await say(pilot, "/memories")
        await wait_for(lambda: len(env.app.query(".note")) == 2, pilot)
        assert "fit in" not in str(env.app.query(".note").last()._markdown)
