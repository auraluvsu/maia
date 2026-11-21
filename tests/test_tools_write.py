"""write_file and edit_file: every change is shown as a diff and needs your approval."""

import os
import stat

from aurora.permissions import Permissions
from aurora.tools import Workspace, call, edit_file, specs, unified_diff, write_file


class Reviewer:
    def __init__(self, accept=True):
        self.accept = accept
        self.seen = []

    async def __call__(self, path, diff, new):
        self.seen.append((path, diff, new))
        return self.accept


def workspace(tmp_path, accept=True, run_any=True):
    root = tmp_path / "project"
    root.mkdir(exist_ok=True)
    reviewer = Reviewer(accept)
    ws = Workspace(root, Permissions(tmp_path / "p.json"), review=reviewer)
    ws.run_any = run_any
    return ws, reviewer


async def test_write_creates_a_file_after_showing_it(tmp_path):
    ws, reviewer = workspace(tmp_path)
    result = await write_file(ws, "src/new.py", "print('hi')\n")
    assert result.ok and result.summary == "created src/new.py (1 line)"
    assert (ws.root / "src" / "new.py").read_text() == "print('hi')\n"
    (path, diff, new), = reviewer.seen
    assert path == ws.root / "src" / "new.py" and new
    assert "+print('hi')" in diff
    assert ws.changes["src/new.py"].created


async def test_write_replaces_and_keeps_the_files_permissions(tmp_path):
    ws, reviewer = workspace(tmp_path)
    script = ws.root / "run.sh"
    script.write_text("echo old\n")
    script.chmod(0o755)
    result = await write_file(ws, "run.sh", "echo new\n")
    assert result.summary == "wrote run.sh (+1 -1)"
    assert script.read_text() == "echo new\n" and stat.S_IMODE(script.stat().st_mode) == 0o755
    assert not reviewer.seen[0][2]  # not new
    assert not [f for f in os.listdir(ws.root) if f.endswith(".aurora")]  # no temp files left


async def test_a_refused_change_writes_nothing(tmp_path):
    ws, _ = workspace(tmp_path, accept=False)
    (ws.root / "a.txt").write_text("keep\n")
    result = await write_file(ws, "a.txt", "gone\n")
    assert not result.ok and "did not accept" in result.output
    assert (ws.root / "a.txt").read_text() == "keep\n" and ws.changes == {}


async def test_edit_replaces_one_exact_snippet(tmp_path):
    ws, reviewer = workspace(tmp_path)
    (ws.root / "a.py").write_text("def f():\n    return 1\n\ndef g():\n    return 2\n")
    result = await edit_file(ws, "a.py", "    return 1\n", "    return 10\n")
    assert result.ok and result.summary == "edited a.py (+1 -1)"
    assert (ws.root / "a.py").read_text() == "def f():\n    return 10\n\ndef g():\n    return 2\n"
    assert "-    return 1\n+    return 10" in reviewer.seen[0][1]
    assert "The diff:" in result.output


async def test_edit_fails_clearly_when_the_text_is_missing_or_not_unique(tmp_path):
    ws, reviewer = workspace(tmp_path)
    (ws.root / "a.py").write_text("x = 1\nx = 1\n")
    missing = await edit_file(ws, "a.py", "y = 1", "y = 2")
    assert not missing.ok and "not found" in missing.output and "exactly" in missing.output
    twice = await edit_file(ws, "a.py", "x = 1", "x = 2")
    assert not twice.ok and "appears 2 times" in twice.output
    nofile = await edit_file(ws, "b.py", "x", "y")
    assert not nofile.ok and "write_file" in nofile.output
    assert reviewer.seen == []  # never asked about a change that can't happen


async def test_writes_stay_inside_the_project_and_away_from_binary_files(tmp_path):
    ws, reviewer = workspace(tmp_path)
    outside = await write_file(ws, "../escape.txt", "x")
    assert not outside.ok and "outside the project" in outside.output
    assert not (tmp_path / "escape.txt").exists()
    (ws.root / "img.png").write_bytes(b"\x89PNG\0\0data")
    binary = await write_file(ws, "img.png", "text")
    assert not binary.ok and "binary" in binary.output
    (ws.root / "dir").mkdir()
    assert not (await write_file(ws, "dir", "x")).ok
    assert reviewer.seen == []


async def test_changes_add_up_per_file(tmp_path):
    ws, _ = workspace(tmp_path)
    await write_file(ws, "a.txt", "one\n")
    await edit_file(ws, "a.txt", "one\n", "one\ntwo\n")
    change = ws.changes["a.txt"]
    assert (change.added, change.removed, change.created) == (2, 0, True)


async def test_file_tools_only_exist_with_tools_all(tmp_path):
    ws, reviewer = workspace(tmp_path, run_any=False)
    result = await call(ws, "write_file", '{"path": "a.txt", "content": "x"}')
    assert not result.ok and "no tool called write_file" in result.output
    assert not (ws.root / "a.txt").exists()
    assert [s["function"]["name"] for s in specs("read")] == ["read_file", "run_command"]
    assert [s["function"]["name"] for s in specs("all")] == [
        "read_file", "run_command", "write_file", "edit_file"]


async def test_unchanged_content_needs_no_approval(tmp_path):
    ws, reviewer = workspace(tmp_path)
    (ws.root / "a.txt").write_text("same\n")
    result = await write_file(ws, "a.txt", "same\n")
    assert result.ok and "nothing changed" in result.output and reviewer.seen == []


def test_diff_marks_a_missing_final_newline():
    assert "\\ No newline at end of file" in unified_diff("a", "x\n", "y")
