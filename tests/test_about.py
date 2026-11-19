"""about-me.md: free-form Markdown about the user, given to the model as written."""

from aurora.memory import ABOUT_HEADER, CUT_MARKER, AboutSource
from test_memory_app import reloaded, sys_prompt
from test_slash import Env, boot, say, settle, wait_for

SUMMARY = """\
# About me

- Runs **Fedora** with Hyprland.
- Building Aurora, a TUI for llama.cpp.

I like short answers with code first."""


def test_missing_or_empty_file_adds_nothing(tmp_path):
    assert AboutSource(tmp_path / "about-me.md").prompt_block(6000) == ""
    (tmp_path / "about-me.md").write_text("  \n\n")
    assert AboutSource(tmp_path / "about-me.md").prompt_block(6000) == ""


def test_text_is_passed_on_as_written(tmp_path):
    path = tmp_path / "about-me.md"
    path.write_text("\n" + SUMMARY + "\n\n")
    assert AboutSource(path).prompt_block(6000) == ABOUT_HEADER + "\n\n" + SUMMARY


def test_text_over_budget_is_cut_with_a_marker(tmp_path):
    path = tmp_path / "about-me.md"
    path.write_text("word " * 400)
    src = AboutSource(path, budget_chars=500)
    block = src.prompt_block(500)
    assert len(block) <= 500 and block.endswith(CUT_MARKER)
    assert not src.fits() and AboutSource(path).fits()


def test_write_is_atomic_and_normalises_the_end(tmp_path):
    src = AboutSource(tmp_path / "sub" / "about-me.md")
    src.write("  hello\n\n\n")
    assert src.path.read_text() == "hello\n"
    src.write("")
    assert src.read() == "" and [p.name for p in src.path.parent.iterdir()] == ["about-me.md"]


async def test_about_me_reaches_the_model_before_remembered_facts(tmp_path):
    env = Env(tmp_path)
    env.app.about.write(SUMMARY)
    env.app.memory.add("Has a cat called Miso")
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        prompt = sys_prompt(env.starts()[0])
        assert SUMMARY in prompt and "- Has a cat called Miso" in prompt
        assert prompt.index("Runs **Fedora**") < prompt.index("Miso")
        await say(pilot, "/remember Likes tea")  # rewrites memories.md, never about-me.md
        await reloaded(env, pilot, 2)
        assert env.app.about.read() == SUMMARY
        assert SUMMARY in sys_prompt(env.starts()[1])


async def test_memory_off_leaves_it_out(tmp_path):
    env = Env(tmp_path)
    env.app.cfg.memory = False
    env.app.memory_sources = []  # as built when memory = false at start
    env.app.about.write(SUMMARY)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        assert sys_prompt(env.starts()[0]) is None
