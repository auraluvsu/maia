"""The ``aurora`` command: opens the window (``window/``), which starts the core (``bridge.py``).

``aurora --talk`` tells a window that is already open to listen, or to stop and answer.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WINDOW = ROOT / "window"
SETUP = "Set it up once (see README.md):\n\n    cd {root}\n    uv venv --python 3 .venv && uv pip install --python .venv/bin/python -e '.[dev]'\n    npm --prefix window install && node window/node_modules/electron/install.js"


def newest(folder: Path) -> float:
    return max((f.stat().st_mtime for f in folder.rglob("*") if f.is_file()), default=0.0)


def problem() -> str | None:
    """What is missing before the window can open."""
    if not (WINDOW / "package.json").exists():
        return "Aurora's window is not here: install it from a checkout with `--editable`."
    if not electron().exists() or not (ROOT / ".venv/bin/python").exists():
        return SETUP.format(root=ROOT)
    return None


def electron() -> Path:
    return WINDOW / "node_modules/electron/dist/electron"


def build() -> None:
    """Build the interface if it was never built or its source changed since."""
    page = WINDOW / "dist/index.html"
    if page.exists() and page.stat().st_mtime >= newest(WINDOW / "ui"):
        return
    if not shutil.which("npm"):
        sys.exit("aurora: npm is needed to build the window.")
    print("Building Aurora's window…")
    done = subprocess.run(["npm", "run", "build"], cwd=WINDOW, capture_output=True, text=True)
    if done.returncode:
        sys.exit(f"aurora: the window did not build.\n{done.stdout}{done.stderr}")


def main() -> None:
    if why := problem():
        sys.exit(f"aurora: {why}")
    build()
    program = str(electron())
    os.execv(program, [program, str(WINDOW), *sys.argv[1:]])


if __name__ == "__main__":
    main()
