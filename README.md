# Jarvis

A holographic desktop for [Aurora](../aurora): talk or type to a local model, watch it think, and
let it do things. The model, the speech and the graphics all run on this computer. Only web
searches, web pages and the weather go online.

    ./jarvis            # start (builds the window the first time)
    ./jarvis --talk     # tell the running window to listen, or to stop and answer

To talk from anywhere, bind the second one in `hyprland.lua`, for example:

    hl.bind(mainMod .. " + J", hl.dsp.exec_cmd("~/projects/jarvis/jarvis --talk"))

| Key | Does |
|---|---|
| `Enter` / `Shift+Enter` | Send / new line |
| hold `F2`, or click the mic | Talk |
| `Esc` | Stop the reply, or close what is open |
| `Ctrl+1` to `Ctrl+6` | Core, Artifacts, Ideas, History, Memory, Settings |
| `/` | Jump to the message box |
| `F11` | Full screen |

**Ask / Theory / Project** above the message box: *Theory* asks Aurora to test a claim, estimate how
likely it is and save it to the idea board. *Project* turns an idea into a plan.

## What it can do

| Free | Asks you first |
|---|---|
| Search the web, read pages, weather | Change or create a file (you see the diff) |
| Run Python, C, C++, Rust, Go or JavaScript in a sandbox (no files, no internet) | Run any command that isn't read-only |
| Read files in the project folder | Read outside the project folder |
| Open apps and links, switch windows, media, volume | Open a web address it came up with itself |
| Look at the screen when you ask | Remember a fact about you |
| Tasks, reminders, ideas, artifacts | |

Artifacts are documents, apps, charts, diagrams, SVG pictures and code. Apps run in a sandboxed
frame with no network and no access to the rest of the window. Every version is kept.

## Add an ability

Add a function to `../aurora/aurora/abilities/__init__.py`. That is all; the model sees it next start.

```python
@ability("Flip a coin.", ("times",), times=I)
async def flip_coin(a: Abilities, times: int) -> Result:
    heads = sum(random.random() < 0.5 for _ in range(times))
    return Result(f"{heads} heads of {times}", f"flipped {times} coins")   # for the model, for the chat
```

If it changes something of the user's, ask first: `await a.confirm("kind", "Title", "details")`.

## How it fits together

    electron/   the window; starts the core and passes messages over its stdin and stdout (no port)
    ui/         the interface: scene.ts (3D core), hud.ts (dials), audio.ts, artifact.ts, main.ts
    core/       jarvis_core: the chat, approvals, reminders and voice, on top of Aurora
    ../aurora/aurora/abilities/   the tools themselves

Aurora's data stays in `~/.local/share/aurora` (chats and memories are shared with the terminal app),
the voice models in its `voice` folder, and this app's settings in `~/.config/aurora/jarvis.json`.
Don't run it next to the terminal app: two models don't fit in 8 GB of VRAM.

The sandbox offers the languages whose compilers are installed. To add one, add a line to
`_LANGUAGES` in `../aurora/aurora/abilities/sandbox.py`.

## Tests

    npm run check && npm run build
    (cd core/tests && ../../.venv/bin/python -m pytest -q)
    node tests/offline.mjs     # views and the artifact sandbox, no model needed
    node tests/live.mjs a      # voice, reminders, theories, with the real model
    node tests/live.mjs b      # building an app, seeing the screen, crash recovery
    node tests/perf.mjs        # frame times in each state

They use throwaway data, never yours. `JARVIS_DEBUG=1 ./jarvis` prints the core's log.

## Set up again from scratch

    npm install && node node_modules/electron/install.js
    uv venv --python /usr/bin/python3 .venv
    uv pip install --python .venv/bin/python -e '../aurora[abilities]' faster-whisper kokoro-onnx numpy pytest pytest-asyncio

The voice is `kokoro-v1.0.onnx` and `voices-v1.0.bin` from the kokoro-onnx releases, saved as
`kokoro.onnx` and `voices.bin`. Whisper downloads itself the first time.

## Later

Wake word ("Hey Aurora"): the microphone code is in `ui/audio.ts`; it needs a small always-on
detector (openWakeWord fits) that calls the same `talk()`.
