"""The `aurora` command: what it checks before it opens the window."""

import os

import pytest

from aurora import app


@pytest.fixture
def window(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "ROOT", tmp_path)
    monkeypatch.setattr(app, "WINDOW", tmp_path / "window")
    for f in ("window/package.json", "window/ui/main.ts", "window/dist/index.html", ".venv/bin/python",
              "window/node_modules/electron/dist/electron"):
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / f).write_text("x")
    return tmp_path


def test_opens_the_window_and_passes_arguments_on(window, monkeypatch):
    ran = []
    monkeypatch.setattr(app.os, "execv", lambda program, argv: ran.append(argv))
    monkeypatch.setattr(app.subprocess, "run", lambda *a, **k: pytest.fail("built for nothing"))
    monkeypatch.setattr(app.sys, "argv", ["aurora", "--talk"])
    app.main()
    assert ran == [[str(app.electron()), str(app.WINDOW), "--talk"]]


def test_builds_again_when_the_source_is_newer(window, monkeypatch):
    built = []

    class Done:
        returncode, stdout, stderr = 0, "", ""

    monkeypatch.setattr(app.shutil, "which", lambda name: name)
    monkeypatch.setattr(app.subprocess, "run", lambda *a, **k: built.append(a) or Done)
    page = window / "window/dist/index.html"
    os.utime(page, (1, 1))
    app.build()
    page.unlink()
    app.build()
    assert len(built) == 2
    Done.returncode, Done.stderr = 1, "bad code"
    with pytest.raises(SystemExit, match="bad code"):
        app.build()


def test_says_how_to_set_up_when_something_is_missing(window):
    assert app.problem() is None
    app.electron().unlink()
    assert "npm --prefix window install" in app.problem()
    (window / "window/package.json").unlink()
    assert "--editable" in app.problem()
