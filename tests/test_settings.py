"""/system, /temp and /reasoning: show the value, change it, reload with the chat kept."""

from test_memory_app import reloaded, sys_prompt
from test_slash import Env, boot, say, settle, wait_for


def flag(argv, name):
    return argv[argv.index(name) + 1] if name in argv else None


def last_note(app):
    notes = app.query(".note")
    return str(notes.last()._markdown) if notes else ""


async def test_temp_shows_sets_and_restores_the_default_without_a_reload(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "/temp")
        await wait_for(lambda: env.app.query(".note"), pilot)
        assert "**Temperature:** the model's default" in last_note(env.app)

        await say(pilot, "hello")
        await settle(env, pilot)
        await say(pilot, "/temp 0.7")
        await pilot.pause(0.2)
        assert env.app.cfg.temperature == 0.7 and len(env.starts()) == 1  # no reload
        await say(pilot, "next")
        await settle(env, pilot)
        assert env.requests()[-1][1]["temperature"] == 0.7  # sent with the message

        await say(pilot, "/temp default")
        await pilot.pause(0.2)
        await say(pilot, "last")
        await settle(env, pilot)
        assert "temperature" not in env.requests()[-1][1]
        assert len(env.starts()) == 1 and len(env.app.query(".user-row")) == 3


async def test_bad_or_unchanged_values_do_not_reload(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        for text in ("/temp hot", "/temp 3", "/reasoning maybe", "/reasoning off", "/system default"):
            await say(pilot, text)
            await pilot.pause(0.3)
        assert len(env.starts()) == 1
        assert env.app.cfg.temperature is None and env.app.cfg.reasoning == "off"


async def test_reasoning_switches_the_flag(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        assert flag(env.starts()[0], "-rea") == "off"  # off unless asked for
        await say(pilot, "/reasoning ON")
        await reloaded(env, pilot, 2)
        assert flag(env.starts()[1], "-rea") == "on"
        await say(pilot, "/reasoning")
        await wait_for(lambda: env.app.query(".note"), pilot)
        assert "**Reasoning:** on" in last_note(env.app)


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
        await say(pilot, "/reasoning on")  # needs a reload, so it waits
        await pilot.pause(0.3)
        assert len(env.starts()) == 1 and env.app.cfg.reasoning == "off"
        await pilot.press("ctrl+q")
        await settle(env, pilot)


async def test_model_switches_by_path_or_name_and_back(tmp_path):
    env = Env(tmp_path)
    first = env.app.cfg.model_path
    small = tmp_path / "small-q4.gguf"
    small.write_text("x")
    env.app.cfg.models = {"tiny": str(small)}
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "hello")
        await settle(env, pilot)
        await say(pilot, "/model tiny")
        await reloaded(env, pilot, 2)
        assert flag(env.starts()[1], "-m") == str(small)
        assert env.app.model_name == "tiny"
        await wait_for(lambda: "last 2 messages" in last_note(env.app), pilot)
        assert last_note(env.app).startswith("Switched to tiny.")

        await say(pilot, "/model")
        await wait_for(lambda: "**Model:** tiny" in last_note(env.app), pilot)
        assert "- `tiny`: " in last_note(env.app) and "**loaded**" in last_note(env.app)

        await say(pilot, "/model default")
        await reloaded(env, pilot, 3)
        assert flag(env.starts()[2], "-m") == first
        assert env.app.model_name == "m"  # the file stem when it has no name


async def test_model_refuses_missing_files_and_the_loaded_one(tmp_path):
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, f"/model {tmp_path}/nope.gguf")
        await pilot.pause(0.2)
        await say(pilot, f"/model {env.app.cfg.model_path}")
        await pilot.pause(0.3)
        assert len(env.starts()) == 1


async def test_model_lists_found_models_and_switches_with_their_flags(tmp_path):
    env = Env(tmp_path)
    folder = tmp_path / "models"
    folder.mkdir()
    (folder / "Qwen3.6-35B-A3B-UD-Q4_K_M.gguf").write_bytes(b"x" * 2_000_000)
    (folder / "mmproj-BF16.gguf").write_bytes(b"x")
    (folder / "gemma-Q4.gguf").write_bytes(b"x")
    env.app.cfg.model_dirs = [str(folder)]
    env.app.cfg.models = {
        "qwen": {"path": str(folder / "Qwen3.6-35B-A3B-UD-Q4_K_M.gguf"),
                 "args": ["--cpu-moe", "-fa", "on"]},
        "broken": {"args": []},
    }
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "/model")
        await wait_for(lambda: "Found on this machine" in last_note(env.app), pilot)
        note = last_note(env.app)
        assert "- `qwen`: 2 MB, flags `--cpu-moe -fa on`" in note
        assert "- `gemma-Q4`" in note and "mmproj" not in note
        assert "Qwen3.6" not in note.split("Found on this machine")[1]  # named, not repeated
        assert "broken needs a path" in note

        await say(pilot, "/model GEMMA-q4")  # found models switch by file name, any case
        await reloaded(env, pilot, 2)
        assert flag(env.starts()[1], "-m") == str(folder / "gemma-Q4.gguf")
        assert "--cpu-moe" not in env.starts()[1]

        await say(pilot, "/model qwen")
        await reloaded(env, pilot, 3)
        assert env.starts()[2][-3:] == ["--cpu-moe", "-fa", "on"]
        assert env.app.model_name == "qwen"
