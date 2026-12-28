"""/claude, with a small script standing in for Claude Code."""

import json
import os
import subprocess
from pathlib import Path

import pytest

from maia.claude import Claude, ClaudeError, command
from test_core import core, events, until  # noqa: F401  (core is a fixture)

FAKE = r'''#!/usr/bin/env python3
import json, os, sys, time
task = sys.stdin.read()
with open(os.environ["FAKE_LOG"], "a") as f:
    f.write(json.dumps({"args": sys.argv[1:], "task": task, "cwd": os.getcwd(), "key": os.environ.get("ANTHROPIC_API_KEY")}) + "\n")
say = lambda **m: print(json.dumps(m), flush=True)
if "crash" in task:
    sys.exit("Invalid login")
say(type="system", subtype="init", session_id="s")
say(type="assistant", message={"content": [{"type": "tool_use", "name": "Edit", "input": {"file_path": "a.txt"}}]})
if "slow" in task:
    time.sleep(60)
if "limit" in task:
    say(type="result", is_error=True, result="You've hit your limit")
    sys.exit(1)
if "nothing" not in task:
    open("a.txt", "a").write(task + "\n")
    open("new.bin", "wb").write(bytes(range(256)))
if "server" in task:
    import subprocess
    subprocess.Popen(["sleep", "60"])
say(type="result", is_error=False, result="I changed a.txt.")
'''


def run(folder, *args):
    return subprocess.run(["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                          check=True, capture_output=True, text=True).stdout


@pytest.fixture
def site(core, tmp_path, monkeypatch):  # noqa: F811
    """A project called site in the project folder, and a fake Claude."""
    fake = tmp_path / "bin" / "claude"
    fake.parent.mkdir()
    fake.write_text(FAKE)
    fake.chmod(0o755)
    monkeypatch.setenv("FAKE_LOG", str(tmp_path / "log"))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret")
    core.claude.program = str(fake)
    core.log = lambda: [json.loads(x) for x in (tmp_path / "log").read_text().splitlines()]
    folder = core.ws.root / "site"
    folder.mkdir()
    run(folder, "init", "-q", "-b", "main")
    (folder / "a.txt").write_text("one\n")
    run(folder, "add", ".")
    run(folder, "commit", "-qm", "first")
    return folder


async def tell(core, text):  # noqa: F811
    await core.do_send(text)
    await core.turn
    return core.turns[-1][1]


async def finish(core):  # noqa: F811
    await until(lambda: not core.claude._running and "Claude" in core.turns[-1][1] and core.turns[-2][0] == "assistant", 10)
    return core.turns[-1][1]


async def approve(core, answer="once"):  # noqa: F811
    await core.do_send("/claude accept")
    await until(lambda: core.waiting)
    card = next(iter(core.waiting.values()))[0]
    await core.do_answer(card["id"], answer)
    await core.turn
    return card


def test_command():
    assert command("/claude site do it") == "site do it"
    assert command("  /Claude\nsite do\nit ") == "site do\nit"
    assert command("/claude") == ""
    assert command("/claudette hi") is None
    assert command("ask /claude") is None
    assert command("") is None


async def test_a_job_changes_your_copy_only_after_you_approve(core, site):  # noqa: F811
    core.engine.ready = False  # it needs no local model
    assert "**site**" in await tell(core, "/claude site add two")
    assert "I changed a.txt." in await finish(core)
    assert (site / "a.txt").read_text() == "one\n" and not (site / "new.bin").exists()
    call, = core.log()
    assert call["task"] == "add two" and "add two" not in call["args"] and call["key"] is None
    assert Path(call["cwd"]) != site

    card = await approve(core, "deny")
    assert "+add two" in card["detail"] and not card["always"]
    assert (site / "a.txt").read_text() == "one\n"
    await approve(core)
    assert (site / "a.txt").read_text() == "one\nadd two\n"
    assert (site / "new.bin").read_bytes() == bytes(range(256))
    assert run(site, "log", "--oneline").count("\n") == 1  # nothing committed for you
    assert "claude/" not in run(site, "branch") and not Path(call["cwd"]).exists()
    assert "no open jobs" in await tell(core, "/claude status")


async def test_a_second_message_goes_on_in_the_same_session(core, site):  # noqa: F811
    await tell(core, "/claude site add two")
    await finish(core)
    assert "going on" in await tell(core, "/claude add three")
    await finish(core)
    first, second = core.log()
    assert first["cwd"] == second["cwd"]
    assert second["args"][second["args"].index("--resume") + 1] == first["args"][first["args"].index("--session-id") + 1]


async def test_a_change_that_no_longer_fits_is_refused_whole(core, site):  # noqa: F811
    await tell(core, "/claude site add two")
    await finish(core)
    (site / "a.txt").write_text("mine\n")
    await approve(core)
    assert "nothing was changed" in core.turns[-1][1]
    assert (site / "a.txt").read_text() == "mine\n" and not (site / "new.bin").exists()
    assert core.claude.find("site")  # kept


async def test_commits_and_merges_by_claude_are_no_problem(core, site):  # noqa: F811
    await tell(core, "/claude site add two")
    await finish(core)
    tree = Path(core.claude.find()["tree"])
    run(tree, "add", "-A")
    run(tree, "commit", "-qm", "work")
    (site / "b.txt").write_text("b\n")
    run(site, "add", ".")
    run(site, "commit", "-qm", "yours")
    run(tree, "merge", "-q", "main", "-m", "merge")
    run(site, "config", "diff.noprefix", "true")
    diff = (await core.claude.diff(core.claude.find())).decode()
    assert "b.txt" not in diff
    await approve(core)
    assert (site / "a.txt").read_text() == "one\nadd two\n"


async def test_stop_and_discard(core, site):  # noqa: F811
    await tell(core, "/claude site slow")
    await until(lambda: "a.txt" in "".join(core.claude.doing.values()), 10)
    assert "Edit: a.txt" in await tell(core, "/claude status")
    assert "still working" in await tell(core, "/claude accept")
    assert "still working" in await tell(core, "/claude site more")
    await tell(core, "/claude stop")
    await until(lambda: not core.claude._running, 10)
    assert "stopped" in await tell(core, "/claude status")
    await tell(core, "/claude discard")
    assert not core.claude.jobs.all() and "claude/" not in run(site, "branch")


async def test_a_server_left_running_does_not_hold_it_up(core, site):  # noqa: F811
    await tell(core, "/claude site start a server")
    assert "finished" in await finish(core)


@pytest.mark.parametrize("task, why", [("limit", "hit your limit"), ("crash", "Invalid login")])
async def test_failures_say_why(core, site, task, why):  # noqa: F811
    await tell(core, f"/claude site {task}")
    said = await finish(core)
    assert "could not finish" in said and why in said and "accept" not in said


async def test_what_can_not_be_started(core, site):  # noqa: F811
    assert "Start with the project's name" in await tell(core, "/claude ../site do it")
    assert "Say what" in await tell(core, "/claude site")
    assert "no open job" in await tell(core, "/claude accept")
    core.claude.program = "no-such-claude"
    assert "not installed" in await tell(core, "/claude site do it")


async def test_the_model_knows_but_is_not_asked_again(core, site):  # noqa: F811
    await tell(core, "/claude site add two")
    assert not await core.do_regenerate()
    await finish(core)
    assert not await core.do_regenerate()
    assert core.engine.asked == []
    assert [m["role"] for m in core.engine.messages] == ["user", "assistant"] * 2
    assert "I changed a.txt." in core.engine.messages[-1]["content"]


async def test_done_while_another_chat_is_open(core, site):  # noqa: F811
    await tell(core, "/claude site add two")
    await core.do_new_chat()
    await until(lambda: any("finished" in n["text"] for n in events(core, "notice")), 10)
    assert core.turns == []


async def test_closing_maia_stops_claude_and_keeps_the_job(core, site):  # noqa: F811
    await tell(core, "/claude site slow")
    await until(lambda: "a.txt" in "".join(core.claude.doing.values()), 10)
    pid = next(iter(core.claude._running.values())).pid
    await core.stop()

    def gone():
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
    await until(gone)
    again = Claude(core.claude.trees.parent, lambda: core.ws.root)
    assert "stopped" in again.status()
    with pytest.raises(ClaudeError):
        again.stop(again.find())
