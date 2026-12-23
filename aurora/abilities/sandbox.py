"""Running the model's Python without asking: in a bubblewrap sandbox.

It sees the system's Python and an empty temporary folder: no home folder, no network,
no other processes, and limits on time, memory and output. Without ``bwrap`` nothing runs.
"""

from __future__ import annotations

import asyncio
import importlib.util
import os
import shutil
from pathlib import Path

from .. import tools as _tools

TIMEOUT = 20
_LIMITS = ["--as=2147483648", f"--cpu={TIMEOUT}", "--nproc=256", "--fsize=33554432"]
_BOOT = ("import sys; sys.path.insert(0, '/site')\n"
         "exec(compile(sys.stdin.read(), 'code.py', 'exec'), {'__name__': '__main__'})")


def available() -> bool:
    return bool(shutil.which("bwrap") and shutil.which("prlimit"))


def command() -> list[str]:
    cmd = ["bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
           "--setenv", "HOME", "/tmp", "--setenv", "PATH", "/usr/bin",
           "--setenv", "OPENBLAS_NUM_THREADS", "2", "--ro-bind", "/usr", "/usr"]
    for link in ("lib", "lib64", "bin"):
        if Path("/", link).is_symlink():
            cmd += ["--symlink", f"usr/{link}", f"/{link}"]
        elif Path("/", link).is_dir():
            cmd += ["--ro-bind", f"/{link}", f"/{link}"]
    cmd += ["--proc", "/proc", "--dev", "/dev", "--size", "67108864", "--tmpfs", "/tmp",
            "--chdir", "/tmp"]
    spec = importlib.util.find_spec("numpy")  # offered when Aurora itself has it
    if spec and spec.origin:
        site = Path(spec.origin).parent.parent
        for name in ("numpy", "numpy.libs"):
            if (site / name).is_dir():
                cmd += ["--ro-bind", str(site / name), f"/site/{name}"]
    return [*cmd, "prlimit", *_LIMITS, "/usr/bin/python3", "-I", "-c", _BOOT]


async def run_python(code: str) -> _tools.Result:
    if not available():
        return _tools.Result("Error: the sandbox (bwrap) is not installed.", "no sandbox", ok=False)
    loop = asyncio.get_running_loop()
    out, err, status, cut = await _tools._run_one(
        command(), code.encode(), Path(os.sep), loop.time() + TIMEOUT)
    if status is None and not cut:
        return _tools.Result(f"Error: stopped after {TIMEOUT} s.", "python timed out", ok=False)
    text = (out + (b"\n" if out and err else b"") + err).decode("utf-8", "replace").strip()
    ok = status == 0
    return _tools.Result(
        _tools.cap(text or "(no output: print() what you want to see)"),
        "ran Python in the sandbox" if ok else "Python failed", ok=ok)
