"""Running the model's code without asking: in a bubblewrap sandbox.

It sees the system's compilers and an empty temporary folder: no home folder, no network,
no other processes, and limits on time, memory and output. Compiling happens in there too.
Without ``bwrap`` nothing runs.
"""

from __future__ import annotations

import asyncio
import functools
import importlib.util
import os
import shutil
import subprocess
from pathlib import Path

from .. import tools as _tools

TIMEOUT, BUILD_TIMEOUT = 20, 40
_COMMON = f"--cpu={TIMEOUT} --nproc=256"
# Python and native programs get 2 GB of address space. Go, Node and the compilers reserve
# far more than they use, so for them it is what they can write to that is limited.
_RUN = f"prlimit --as=2147483648 {_COMMON} --fsize=33554432"
_RUN_DATA = f"prlimit --data=2147483648 {_COMMON} --fsize=33554432"
_BUILD = f"prlimit --data=4294967296 --cpu={BUILD_TIMEOUT * 4} --nproc=512 --fsize=268435456"
_BOOT = ("import sys; sys.path.insert(0, '/site')\n"
         "exec(compile(sys.stdin.read(), 'code.py', 'exec'), {'__name__': '__main__'})")
# language: (program it needs, source file, build command, run command)
_LANGUAGES = {
    "python": ("/usr/bin/python3", "", "", ""),
    "c": ("gcc", "main.c", "gcc -std=gnu17 -O2 -Wall -o main main.c -lm -pthread", f"{_RUN} ./main"),
    "c++": ("g++", "main.cpp", "g++ -std=c++23 -O2 -Wall -o main main.cpp -pthread", f"{_RUN} ./main"),
    "rust": ("rustc", "main.rs", "rustc --edition 2024 -O -o main main.rs", f"{_RUN} ./main"),
    "go": ("go", "main.go", "go build -o main main.go", f"{_RUN_DATA} ./main"),
    "javascript": ("node", "main.mjs", "", f"{_RUN_DATA} node --max-old-space-size=1024 main.mjs"),
}


def available() -> bool:
    return bool(shutil.which("bwrap") and shutil.which("prlimit"))


@functools.cache
def _toolchain(language: str) -> tuple[str, Path] | None:
    """(where it goes in the sandbox, its folder here), or None if it is not installed."""
    program = shutil.which(_LANGUAGES[language][0])
    if not program:
        return None
    if language == "rust":  # rustup's rustc is a stand-in; the real one is in a folder of its own
        try:
            r = subprocess.run([program, "--print", "sysroot"], cwd="/", capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            return None
        root = Path(r.stdout.strip() or "/missing")
    else:
        real = Path(program).resolve()
        root = real.parent.parent if real.parent.name == "bin" else Path("/usr")
    if root == Path("/usr") or root.is_relative_to("/usr"):
        return str(root), root
    # Outside /usr only a self-contained toolchain is shared, never something like ~/.local
    marker = {"rust": "lib/rustlib", "go": "pkg/tool", "javascript": "include/node"}.get(language)
    return ("/toolchain", root) if marker and (root / marker).is_dir() else None


def languages() -> list[str]:
    return [n for n in _LANGUAGES if _toolchain(n)] if available() else []


def command(language: str = "python") -> list[str]:
    where, root = _toolchain(language) or ("/usr", Path("/usr"))
    path = "/usr/bin" if where == "/usr" else f"{where}/bin:/usr/bin"
    cmd = ["bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
           "--setenv", "HOME", "/tmp", "--setenv", "PATH", path,
           "--setenv", "OPENBLAS_NUM_THREADS", "2", "--ro-bind", "/usr", "/usr"]
    for link in ("lib", "lib64", "bin"):
        if Path("/", link).is_symlink():
            cmd += ["--symlink", f"usr/{link}", f"/{link}"]
        elif Path("/", link).is_dir():
            cmd += ["--ro-bind", f"/{link}", f"/{link}"]
    if Path("/etc/alternatives").is_dir():  # links only; on some systems ``ld`` goes through it
        cmd += ["--ro-bind", "/etc/alternatives", "/etc/alternatives"]
    if where == "/toolchain":
        cmd += ["--ro-bind", str(root), where]
    size = 67108864 if language == "python" else 536870912  # compilers need room to work
    cmd += ["--proc", "/proc", "--dev", "/dev", "--size", str(size), "--tmpfs", "/tmp",
            "--chdir", "/tmp"]
    if language != "python":
        _, source, build, run = _LANGUAGES[language]
        if language == "go":
            cmd += ["--setenv", "GOTOOLCHAIN", "local", "--setenv", "GOTELEMETRY", "off",
                    "--setenv", "CGO_ENABLED", "0"]
        steps = [f"cat > {source}"]
        if build:
            # Its own time limit, so that a slow build does not eat the program's time.
            steps.append(f"{{ timeout {BUILD_TIMEOUT} {_BUILD} {build} || {{ echo '(it did not compile)' >&2; exit 1; }}; }}")
        return [*cmd, "sh", "-c", " && ".join([*steps, f"exec timeout {TIMEOUT} {run}"])]
    spec = importlib.util.find_spec("numpy")  # offered when Aurora itself has it
    if spec and spec.origin:
        site = Path(spec.origin).parent.parent
        for name in ("numpy", "numpy.libs"):
            if (site / name).is_dir():
                cmd += ["--ro-bind", str(site / name), f"/site/{name}"]
    return [*cmd, *_RUN.split(), "/usr/bin/python3", "-I", "-c", _BOOT]


async def run(code: str, language: str = "python") -> _tools.Result:
    if not available():
        return _tools.Result("Error: the sandbox (bwrap) is not installed.", "no sandbox", ok=False)
    if language not in languages():
        return _tools.Result(f"Error: {language} is not available. Use one of: {', '.join(languages())}.",
                             "language not available", ok=False)
    name = {"c++": "C++", "javascript": "JavaScript"}.get(language, language.capitalize())
    limit = TIMEOUT + (BUILD_TIMEOUT if _LANGUAGES[language][2] else 0) + (language != "python")
    loop = asyncio.get_running_loop()
    out, err, status, cut = await _tools._run_one(
        command(language), code.encode(), Path(os.sep), loop.time() + limit)
    if (status is None and not cut) or (status == 124 and language != "python"):
        text = (out + err).decode("utf-8", "replace").strip()
        return _tools.Result(_tools.cap(f"Error: stopped after {TIMEOUT} s.\n{text}".strip()),
                             f"{name} timed out", ok=False)
    text = (out + (b"\n" if out and err else b"") + err).decode("utf-8", "replace").strip()
    ok = status == 0
    if not ok and not text:
        text = f"(it failed with exit code {status} and printed nothing)"
    return _tools.Result(
        _tools.cap(text or "(no output: print what you want to see)"),
        f"ran {name} in the sandbox" if ok else f"{name} failed", ok=ok)
