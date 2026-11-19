import stat
import sys

from aurora import clipboard


def fake_tool(bin_dir, name, out, code=0):
    exe = bin_dir / name
    exe.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        f"open({str(out)!r}, 'w').write(repr(sys.argv[1:]) + '\\n' + sys.stdin.read())\n"
        f"sys.exit({code})\n"
    )
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)


def test_tools_follow_the_display_server(tmp_path, monkeypatch):
    for name in ("wl-copy", "xclip", "xsel"):
        fake_tool(tmp_path, name, tmp_path / "out")
    monkeypatch.setenv("PATH", str(tmp_path))
    names = lambda env: [t[0] for t in clipboard.tools(env)]  # noqa: E731
    assert names({"WAYLAND_DISPLAY": "wayland-1", "DISPLAY": ":0"}) == ["wl-copy", "xclip", "xsel"]
    assert names({"DISPLAY": ":0"}) == ["xclip", "xsel"]
    assert names({}) == []  # e.g. over ssh: only the terminal can help


async def test_copy_uses_the_first_working_tool(tmp_path, monkeypatch):
    out = tmp_path / "out"
    fake_tool(tmp_path, "wl-copy", out)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-1")
    monkeypatch.delenv("DISPLAY", raising=False)
    sent = []
    assert await clipboard.copy("héllo\n```py\nx = 1\n```", sent.append) == "wl-copy"
    assert out.read_text() == "['--type', 'text/plain']\nhéllo\n```py\nx = 1\n```"
    assert sent == []


async def test_failing_tools_fall_back_to_the_terminal(tmp_path, monkeypatch):
    fake_tool(tmp_path, "xclip", tmp_path / "out", code=1)  # e.g. no X server reachable
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setenv("DISPLAY", ":0")
    sent = []
    assert await clipboard.copy("text", sent.append) == "terminal"
    assert sent == ["text"]


async def test_no_tools_at_all_falls_back(monkeypatch):
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.delenv("DISPLAY", raising=False)
    sent = []
    assert await clipboard.copy("text", sent.append) == "terminal"
    assert sent == ["text"]
