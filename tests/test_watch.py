"""Noticing builds and branches, with real processes and real git repositories."""

import json
import subprocess
import sys

import pytest

import maia.core as module
from maia.abilities import watch
from test_core import core, events, until  # noqa: F401 (core is a fixture)
from test_nudges import desk  # noqa: F401


@pytest.mark.parametrize("line, name", [
    ("cargo test --release", "cargo test"), ("/usr/bin/cargo +nightly build", "cargo build"), ("cargo run", None),
    ("python -m pytest -q", "pytest"), ("/p/.venv/bin/python3.14 /p/.venv/bin/pytest -x", "pytest"), ("python -u app.py", None),
    ("node /p/node_modules/.bin/vite build", "vite build"), ("node /p/node_modules/.bin/vite", None),
    ("npm run build:prod", "npm build:prod"), ("npm run dev", None), ("npm test", "npm test"), ("npm start", None),
    ("make -j8", "make"), ("make serve", None), ("tsc -w", None), ("tsc -p .", "tsc"), ("vitest", None), ("vitest run", "vitest run"),
    ("bash ./gradlew assemble", "gradlew"), ("bash", None), ("python", None), ("vim make", None), ("", None)])
def test_what_counts_as_a_build(line, name):
    assert watch.job_name(line.split()) == name


def test_a_program_that_names_itself():
    assert watch.job_name(["npm run build"]) == "npm build"
    assert watch.job_name([]) is None


def test_how_long_it_took():
    assert [watch.took(s) for s in (42, 252, 3900)] == ["42 s", "4 min 12 s", "1 h 5 min"]


@pytest.fixture
def make(tmp_path):
    """Starts something called make in a folder, as another program's child."""
    (tmp_path / "make").symlink_to(sys.executable)
    started = []

    def start(folder, code="import time; time.sleep(60)"):
        folder.mkdir(parents=True, exist_ok=True)
        started.append(subprocess.Popen([tmp_path / "make", "-c", code], cwd=folder))
        return started[-1]
    yield start
    for p in started:
        p.kill()
        p.wait()


def test_a_long_build_is_noticed_when_it_ends(tmp_path, make, monkeypatch):
    monkeypatch.setattr(watch.Builds, "_part_of_another", staticmethod(lambda *_: False))
    builds, root = watch.Builds(), tmp_path / "projects"
    inside, outside = make(root / "app" / "src"), make(tmp_path / "elsewhere")
    assert builds.look(root) == [] and [j.project for j in builds.running.values()] == ["app"]
    for p in (inside, outside):
        p.kill()
        p.wait()
    monkeypatch.setattr(watch, "LONG", 0)
    [(job, seconds)] = builds.look(root)
    assert (job.name, job.project) == ("make", "app") and 0 <= seconds < 60
    assert builds.look(root) == []


def test_a_short_build_is_not_worth_a_word(tmp_path, make, monkeypatch):
    monkeypatch.setattr(watch.Builds, "_part_of_another", staticmethod(lambda *_: False))
    builds = watch.Builds()
    p = make(tmp_path / "app")
    builds.look(tmp_path)
    p.kill()
    p.wait()
    assert not builds.look(tmp_path) and not builds.running


def test_what_maia_or_another_build_started_is_left_out(tmp_path, make):
    make(tmp_path / "app")
    builds = watch.Builds()
    builds.look(tmp_path)
    assert not builds.running  # this process is its parent, as Maia is of her tools'
    procs = {5: {"ppid": 4}, 4: {"ppid": 3}, 3: {"ppid": 1}, 1: {"ppid": 0}}
    assert watch.Builds._part_of_another(5, procs, {3: "make"}) and not watch.Builds._part_of_another(5, procs, {5: "make"})


async def test_the_end_of_a_build_is_told(core, desk, monkeypatch):
    monkeypatch.setattr(module, "BUILDS_EVERY", 0.01)
    ended = [[(watch.Job("cargo test", "app", 0), 252)]]
    monkeypatch.setattr(watch.Builds, "look", lambda *_: ended.pop() if ended else [])
    core.job(core._builds())
    await until(lambda: desk.told)
    assert desk.told == [("app", "cargo test in app has ended, after 4 min 12 s.")]
    assert "cargo test" in events(core, "notice")[0]["text"]


# ---- branches ---------------------------------------------------------------------------------------
def git(folder, *args):
    return subprocess.run(["git", "-C", folder, "-c", "user.name=Sam", "-c", "user.email=s@x.org", *args],
                          check=True, capture_output=True, text=True).stdout.strip()


def commit(folder, text):
    git(folder, "commit", "-q", "--allow-empty", "-m", text)


@pytest.fixture
def repo(core):
    """A project with a remote, in the project folder."""
    there, here = core.ws.root.parent / "there.git", core.ws.root / "app"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", there], check=True)
    subprocess.run(["git", "init", "-q", "-b", "main", here], check=True)
    commit(here, "First")
    git(here, "remote", "add", "origin", there)
    git(here, "push", "-q", "origin", "main")
    return here


async def ask(core, **args):
    return await core.can.call("watch_branch", json.dumps(args))


async def test_new_commits_on_a_watched_branch(core, repo, tmp_path):
    assert (await ask(core, project="App", branch="main")).ok
    look = core.can.branches.look
    assert await look() == []
    commit(repo, "Second")
    commit(repo, "Third")
    [(w, commits)] = await look()
    assert w["branch"] == "main" and commits == ["Sam: Third", "Sam: Second"] and await look() == []
    git(repo, "push", "-q", "origin", "main")
    assert await look() == []  # the same commits, now on the remote too
    subprocess.run(["git", "clone", "-q", tmp_path / "there.git", tmp_path / "other"], check=True)
    commit(tmp_path / "other", "From someone else")
    git(tmp_path / "other", "push", "-q", "origin", "main")
    assert await look() == []  # not fetched yet
    git(repo, "fetch", "-q")
    assert [c for _, c in await look()] == [["Sam: From someone else"]]


async def test_going_back_is_no_news(core, repo):
    commit(repo, "Second")
    await ask(core, project="app", branch="main")
    git(repo, "reset", "-q", "--hard", "HEAD~1")
    assert await core.can.branches.look() == []
    [w] = core.can.branches.store.all()
    core.can.branches.store.update(w["id"], tips={"refs/heads/main": "1" * 40})  # a commit that is gone
    assert await core.can.branches.look() == []
    commit(repo, "Another second")
    assert [c for _, c in await core.can.branches.look()] == [["Sam: Another second"]]


async def test_watching_is_listed_and_stopped(core, repo):
    await ask(core, project="app", branch="main")
    assert "already" in (await ask(core, project="app", branch="main")).output
    assert (await ask(core)).output == "- main in app"
    assert (await ask(core, project="app", branch="main", stop=True)).ok and "No branches" in (await ask(core)).output
    assert not (await ask(core, project="app", branch="main", stop=True)).ok


@pytest.mark.parametrize("args, why", [
    ({"project": "app"}, "both"), ({"project": "nope", "branch": "main"}, "no git project"), ({"project": "app", "branch": "nope"}, "no branch"),
    ({"project": "app", "branch": "--output=x"}, "not the name"), ({"project": "app", "branch": "*"}, "not the name")])
async def test_what_cannot_be_watched(core, repo, args, why):
    r = await ask(core, **args)
    assert not r.ok and why in r.output and not core.can.branches.store.all()


async def test_new_commits_are_told(core, repo, desk, monkeypatch):
    monkeypatch.setattr(module, "BRANCHES_EVERY", 0.01)
    await ask(core, project="app", branch="main")
    commit(repo, "Second")
    core.job(core._branches())
    await until(lambda: desk.told)
    assert desk.told == [("app", "main in app has 1 new commit.\nSam: Second")]
