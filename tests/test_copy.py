"""/copy and Ctrl+Y: the last reply's Markdown reaches the clipboard."""

from test_clipboard import fake_tool
from test_slash import Env, boot, say, settle, wait_for


def use_fake_wl_copy(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    out = tmp_path / "clip"
    fake_tool(bin_dir, "wl-copy", out)
    monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin")
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-1")
    monkeypatch.delenv("DISPLAY", raising=False)
    return out


def copied(out):
    return out.read_text().split("\n", 1)[1] if out.exists() else None


async def test_copy_takes_the_last_reply_by_command_and_key(tmp_path, monkeypatch):
    out = use_fake_wl_copy(tmp_path, monkeypatch)
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "/copy")
        await pilot.pause(0.3)
        assert copied(out) is None  # nothing to copy yet
        await say(pilot, "one")
        await settle(env, pilot)
        await say(pilot, "two")
        await settle(env, pilot)
        await say(pilot, "/copy")
        await wait_for(lambda: copied(out) == "first:two", pilot)
        out.unlink()
        await say(pilot, "three")
        await settle(env, pilot)
        await pilot.press("ctrl+y")
        await wait_for(lambda: copied(out) == "first:three", pilot)
        assert "/copy" not in env.received()  # never sent to the model


async def test_copy_leaves_out_the_stopped_marker_and_waits_for_a_reply(tmp_path, monkeypatch):
    out = use_fake_wl_copy(tmp_path, monkeypatch)
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "slow one")
        await wait_for(lambda: env.app._generating, pilot)
        await pilot.pause(0.3)
        await pilot.press("ctrl+y")  # refused mid-reply
        await pilot.pause(0.3)
        assert copied(out) is None
        await pilot.press("ctrl+q")
        await settle(env, pilot)
        await pilot.press("ctrl+y")
        await wait_for(lambda: copied(out) is not None, pilot)
        assert copied(out).startswith("w0 w1") and "stopped" not in copied(out)


async def test_without_tools_the_terminal_gets_it(tmp_path, monkeypatch):
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.delenv("DISPLAY", raising=False)
    env = Env(tmp_path)
    async with env.app.run_test(size=(100, 30)) as pilot:
        await boot(env, pilot)
        await say(pilot, "hello")
        await settle(env, pilot)
        await say(pilot, "/copy")
        await wait_for(lambda: env.app.clipboard == "first:hello", pilot)
