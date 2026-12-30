"""Noticing builds and branches, with real processes and real git repositories."""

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
