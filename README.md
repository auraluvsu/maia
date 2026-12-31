# Maia

**M**odular **A**utonomous **I**ntelligent **A**ssistant: a local AI in a holographic window: talk or type to it, watch it think, and let it do things.
The model, the speech and the graphics all run on this computer. Only web searches, web pages
and the weather go online, and Whisper and a small model for [memory](#what-she-remembers) once, to download themselves. So do two things you choose to use:
[GitHub and Google accounts](#connect-your-accounts), and [`/claude`](#hand-a-job-to-claude), which sends
code to Anthropic.

It runs llama.cpp's `llama server` privately (on a socket file, not a port) with
`unsloth/Qwen3.6-35B-A3B-GGUF` (Q4_K_M) by default, and is built and tested on Fedora + Hyprland with
an 8 GB GPU. Something not working, slow, or out of memory? See
[troubleshooting](docs/troubleshooting.md). To see how it works inside, read the
[architecture](docs/architecture.md).

    maia            # open it
    maia --talk     # tell the open window to listen, or to stop and answer

To talk from anywhere, bind the second one in `hyprland.lua`, for example:

    hl.bind(mainMod .. " + J", hl.dsp.exec_cmd("maia --talk"))

| Key | Does |
|---|---|
| `Enter` / `Shift+Enter` | Send / new line |
| say "Maia" | Start a conversation, or go straight on: "Maia, what's the weather?" |
| `F4`, or click the sound wave | Start or end a conversation without her name |
| hold `F2`, or click the mic | Say one thing |
| `F3` | Stop only her voice, or read the last reply again |
| `Esc` | Stop the reply, end the conversation, or close what is open |
| `Ctrl+1` to `Ctrl+6` | Core, Artifacts, Ideas, History, Memory, Settings |
| `/` | Jump to the message box. At the start of a message: list the [commands](#commands) |
| `Ctrl+L` / `Ctrl+Y` / `Ctrl+Q` | New chat / copy the last reply / stop the reply |
| `Ctrl+C` twice, with nothing selected | Quit |
| `/claude` | Hand a coding job to [Claude](#hand-a-job-to-claude) |
| `F11` | Full screen |

In a conversation you just talk. She answers when you finish, and stops when you talk over her.
"Stop" quiets her; "goodbye", or 12 seconds of silence (3 minutes if you started it with `F4`), ends
it. Things that need approval still need a click, so that nobody else in the room can say yes.

Waiting for her name keeps the microphone open. What it hears is checked on this computer and
dropped unless it starts with her name. Settings, Answer to "Maia" turns it off.

### Turn the voice off

`/voice off`, or Settings, Voice on, unloads the speech models. With a natural voice on the graphics card that
frees 2 to 3 GB of VRAM at once. The mic and conversation buttons turn red and do nothing, Maia stops listening
for her name, and you type instead. It stays off until `/voice on`, also after a restart. A natural voice on the
card then reloads the model, which keeps the chat. To keep the microphone but have silent replies, turn off
Speak replies instead.

**Ask / Theory / Project** above the message box: *Theory* asks Maia to test a claim, estimate how
likely it is and save it to the idea board. *Project* turns an idea into a plan.

## Commands

Type `/` at the start of a message for the list, or `/help` to print it. `↑` `↓` choose, `Enter` runs, `Tab` only
fills in, `Esc` closes. After a command and a space, the list shows what can follow it: chats, models, numbers.

| Command | Does |
|---|---|
| `/clear`, `/new` | Start a new chat |
| `/chats`, `/sessions`, `/history` | Browse saved chats: `Enter` opens, `d` twice deletes |
| `/resume <chat>` | Bring back a saved chat |
| `/stop`, `/regen`, `/copy` | Stop the reply, replace it, copy it as Markdown |
| `/briefing` | [What matters today](#what-she-brings-up-herself), now |
| `/focus [on\|auto\|off]` | Hold back [what can wait](#while-you-are-deep-in-work) from now on, after 30 minutes of work, or never |
| `/reload` | Restart the model, keeping the chat |
| `/model [name\|path]` | Switch model, by name or to any `.gguf` file; `default` is the one in the config file |
| `/reasoning [auto\|on\|off]` | Whether the model thinks first; `auto` leaves it to the model |
| `/tools [all\|read\|off]` | `all`: also change things, when you approve. `read`: only look things up. `off`: none |
| `/auto [on\|off]` | Let her make changes [without asking each time](#auto-mode) |
| `/voice [on\|off]` | Turn the voice [off](#turn-the-voice-off) to free memory, or on again. Alone: switch |
| `/system [text]` | Show or replace your own system prompt. It is added to Maia's |
| `/about` | Write what Maia should always know about you |
| `/memories`, `/forget <number>` | List what is remembered, forget one |
| `/accept [numbers\|all]` | Alone: suggest facts from this chat to remember. With numbers: save those |
| `/permissions [revoke <n>]` | See or take back what is always allowed |
| `/settings`, `/config` | The settings |
| `/claude` | Hand over a [coding job](#hand-a-job-to-claude) |
| `/quit`, `/exit` | Quit |

These settings are kept between sessions, in `jarvis.json`.

## Set up

Needs Linux, Python 3.11+, Node, [uv](https://docs.astral.sh/uv/) and `llama` on your `PATH`.
`bwrap` runs the sandbox; without it Maia can't run code. The desktop abilities use `hyprctl`
(windows), `grim` (the screen), `playerctl` (media), `wpctl` (volume), `gtk-launch` and `xdg-open`
(apps and links), `notify-send` (reminders) and `nvidia-smi` (the GPU dial). If one is missing, only
its ability stops working.

```sh
uv venv --python 3 .venv && uv pip install --python .venv/bin/python -e '.[dev]'
npm --prefix window install && node window/node_modules/electron/install.js
uv tool install --editable .          # the `maia` command, from any folder
```

- **The model:** `llama server -hf unsloth/Qwen3.6-35B-A3B-GGUF:Q4_K_M` downloads it once. If its path
  differs from the default, set `model_path` (below). To look at the screen, it needs its vision file
  (`mmproj*.gguf`) in the same folder.
- **The voice:** save `kokoro-v1.0.onnx` and `voices-v1.0.bin` from the kokoro-onnx releases as
  `kokoro.onnx` and `voices.bin` in `~/.local/share/maia/voice`. Whisper, which
  listens, downloads itself the first time.
- **Quicker listening** (recommended for conversations; without it Whisper does the work, more slowly):

  ```sh
  cd ~/.local/share/maia/voice && mkdir -p parakeet
  curl -L https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8.tar.bz2 | tar xj -C parakeet --strip-components=1
  curl -Lo smart-turn.onnx https://huggingface.co/pipecat-ai/smart-turn-v3/resolve/f766f81d3cfdf7737ac64aad813d91bbfd56bf93/smart-turn-v3.2-cpu.onnx
  ```

- **A more natural voice** (optional; an NVIDIA card): Qwen3-TTS 0.6B, which
  starts speaking sooner than Kokoro. Then choose one of the "natural" voices in Settings:

  ```sh
  uv pip install --python .venv/bin/python -e '.[qwen-voice]'
  mkdir -p ~/.local/share/maia/voice/qwen && cd ~/.local/share/maia/voice/qwen
  from=https://huggingface.co/Serveurperso/Qwen3-TTS-GGUF/resolve/main
  curl -Lo tokenizer.gguf $from/qwen-tokenizer-12hz-Q8_0.gguf
  curl -Lo base.gguf $from/qwen-talker-0.6b-base-Q8_0.gguf                # Emma and Heart
  curl -Lo customvoice.gguf $from/qwen-talker-0.6b-customvoice-Q8_0.gguf  # the others
  ```

  It needs 2 to 3 GB of VRAM. When that would push part of the model off the card, it runs on the CPU instead.

The window is built on first start, and again whenever its source changes.

## What it can do

| Free | Asks you first |
|---|---|
| Search the web, read pages, weather | Change or create a file (you see the diff) |
| Run Python, C, C++, Rust, Go or JavaScript in a sandbox (no files, no internet) | Run any command that isn't read-only |
| Read files in the project folder | Read outside the project folder |
| Open apps and links, switch windows, media, volume | Open a web address it came up with itself |
| Look at the screen, or any window or workspace, when you ask | Remember a fact about you, unless you let her save by itself |
| Tasks, reminders, ideas, artifacts, watching a git branch | Save a mail draft or add a calendar event |
| | Create, comment on or close an issue; open or merge a pull request; change a project board |
| Read your GitHub, Gmail and calendar, once connected; `gh` commands that only read | |

Artifacts are documents, apps, charts, diagrams, SVG pictures and code. Apps run in a sandboxed
frame with no network and no access to the rest of the window. The last 30 earlier versions are kept.

She always knows which window you used last, by its app and title, so "what's wrong in this file?" works when an editor shows
the file's name. That stays on this computer. It isn't shown or saved in the chat, though a reply can repeat it, and she
isn't told while the screen is locked.

### Auto mode

`/auto on`, or Settings, Approve by itself. Off at first. "Auto mode" shows above the message box while it is on, and each thing she did is a
step in the chat, as always.

| Goes ahead | Goes ahead until the chat has read something by others | Always asks |
|---|---|---|
| Calendar events (they invite nobody) | Changing and creating files in the project folder | Commands that aren't read-only |
| Mail drafts (they aren't sent) | GitHub: issues, comments, opening pull requests, boards | Merging a pull request |
| | | Addresses she came up with, reading elsewhere, hidden files, remembering a fact, `/claude accept` |

A web page, a mail or an issue can contain text that tries to give her orders. So once a chat has read one, or looked at your screen, changes to
files and things others can see ask again, until you start a new chat. Before she changes a file by herself, the old one is copied to
`~/.local/share/maia/before` (the last 200). In a conversation anyone in the room can ask for what goes ahead.

An approved command runs as you, with everything you could do, so read it first. The project
folder is in Settings. Risky commands (`rm -r` or `rm -f`, `sudo`, `git push` and the like) always
ask, even after "Always allow". To take back an "Always allow", remove it at the end of Settings.

The window draws at your screen's refresh rate. That takes some of the graphics card from the
model: at 280 Hz, replies came about 10% slower than at 70 frames a second. Settings, Frame rate,
Save power goes back to 60 to 120.

## What she brings up herself

Each of these shows in the window and as a desktop notification, and is spoken when the voice is on. They work
only while Maia is open.

- **The daily briefing**, at 09:00. If Maia is closed or the screen is locked then, it comes as soon as you are
  back. She writes it ten minutes ahead, so it is there at once. It covers the rest of today's calendar, unread mail that Gmail marks as important, open GitHub work, tasks that
  are due, reminders and the weather, as far as they are connected or set. Settings, Daily briefing changes the
  time, or turns it off when empty. `/briefing` gives one at any time.
- **Before a meeting:** ten minutes ahead, she looks for past chats, remembered facts, tasks, ideas and open
  GitHub items that share words with its title, description or guests, and puts what she finds in Artifacts, with the
  event's links. When its title names a project in the project folder, the notice has a button that opens it in your editor. Nothing opens before
  you click.
- **Builds and tests** that ran for over 30 seconds in the project folder, in any terminal: she says that they ended
  and how long they took. Only the shell knows whether they passed. `cargo`, `make`, `npm`, `pytest` and others
  are known; add more in `_PROGRAMS` in `maia/abilities/watch.py`.
- **A window:** "tell me when the download in Firefox is done". She compares pictures of the window, also on another workspace, and when
  nothing new shows for 30 seconds the model looks whether it is over. One window at a time, for 4 hours at most, and not
  while the screen is locked. A hidden browser may stop drawing, so keep that one visible.
- **Git branches:** ask her to "watch main in website" and she tells you about new commits there. She doesn't fetch,
  so what others push shows after you do.

The first three can be turned off in Settings. For a window or a branch, ask her to stop.

### While you are deep in work

After 30 minutes in your work apps, only **approvals, failures and the end of builds** (and of a window you asked her to
watch) interrupt you. Everything else is held: reminders and timers, meetings, GitHub, branches, the briefing and `/claude` jobs that went
well. Looking something up elsewhere for under 2 minutes doesn't end it. A longer break or locking the screen does, and
then you get it all in one message, with the times.

**So a reminder or a meeting can come too late.** `/focus off` before something that can't be missed. "Focus, 3 held" above
the message box shows what is held when you click it.

`/focus on` holds things back at once, until `/focus auto` or `/focus off`. Which apps count as work is in Settings: terminals
and editors at first.

## Hand a job to Claude

For coding that is too much for a local model, type `/claude`, the project and the job:

    /claude website add a page for spare parts, with tests

It needs [Claude Code](https://claude.com/claude-code), logged in, and a git project in the project folder.
Your words go to Claude as you typed them. It works in the background on its own copy of the project (a git
worktree of your last commit, so not your uncommitted changes), and Maia tells you when it is done.

| | |
|---|---|
| `/claude and also…` | Go on with the last job |
| `/claude status` | How it is going |
| `/claude diff` | What it changed |
| `/claude accept` | See the diff on a card, and put it in your project once you approve. Nothing is committed |
| `/claude stop`, `/claude discard` | Stop it; delete its work |

This is not local: Claude sends what it reads in the project to Anthropic, and it counts towards your Claude
plan. An API key in the environment is not used. Claude Code runs commands as you, in its auto mode, which refuses
what looks risky; it can't ask you, and `git push` is off.

## Connect your accounts

Both are off until you connect them in Settings, Accounts. Maia uses GitHub's and Google's own MCP servers.

**GitHub.** Install [`gh`](https://cli.github.com), run `gh auth login`, then press Connect. She reads issues,
pull requests and project boards, says at start what is open, and looks every 10 minutes for what others
opened. When you ask, she can create issues, comment, close or reopen issues, open and merge pull requests,
create boards, put things on them, set a field such as Status, and post status updates. You approve each
one on a card. For comments, and for closing and reopening, one "Always allow" covers them all, also when she
uses `gh`; the rest asks every time. A merge covers only the version on the card: if someone pushes after that, it fails.

`gh` itself may do more than this, such as delete things. It is Maia, not GitHub, that keeps to the list.

**Gmail and Calendar.** Google wants everyone to make their own client for this:

1. Press "Make a Google client". On Google's page, create a project, keep the type **Desktop app** and
   "Use this client for an AI-powered agent", and continue.
2. Paste the client ID and secret into Settings and press Connect.
3. Sign in on the page that opens, and tick every box.

She can search and read mail, and read your calendar. Drafts and events wait for your approval. She has no
permission to send mail, and events she adds invite nobody.

What she reads stays on this computer, and becomes part of the saved chat. Your Google sign-in is kept in
`~/.local/share/maia/accounts.json`, readable only by you. Disconnect deletes it and ends it at Google.

### Tools that load when needed

The tools for GitHub, mail and the calendar take about 1900 tokens of the model's memory together. She gets them only
once a chat needs them: at once when a message mentions, say, a pull request or your inbox, and otherwise
when the model asks for them. They stay until you start a new chat.

The model has to read everything again when its tools change. With Qwen3.6 35B on an 8 GB card that takes 2 to 6
seconds, once per kind and chat, or about 10 in the middle of a long chat. If you would rather give up the memory than
wait, set `tool_groups = false` in `config.toml`.

## What she remembers

When the remembered facts don't all fit in the prompt, she picks those closest in meaning to what you talk about, so
"what should I feed my pet?" finds "Has a cat". The same goes for summaries of past chats: the latest one, then those
about the same thing, then the newest. The choice is made at a chat's first message.

**Pin** a fact in the Memory view and she always keeps it in mind; pinned facts take up to half the room. Facts that chats
were about lately win near ties. Nothing is ever forgotten by itself.

**She also learns from your chats.** Two minutes after your last message, she looks in what you wrote for lasting facts:
your work, tools, preferences, decisions. What she finds waits in the Memory view, with a number on its tab, until you
press Remember or No. A fact that updates an older one says which it would replace. Settings, Learn about you can
change this to saving by itself, with an undo, or turn it off.

She reads only your own messages, and not quotes, code, pasted text or what you want translated or corrected, so a web page or
a mail can't plant a memory. What you wrote in the last two minutes before closing Maia is not looked at.

**Ideas connect.** When what you say is close to a theory or project on your idea board, a line under the reply says so, once a chat.
*Link* adds what you said to its notes, or links the two when she has just saved yours as an idea of its own.

This uses a small model (bge-small, 34 MB) on the CPU, no VRAM. It downloads itself from Hugging Face once, to
`~/.local/share/maia/embed`. Nothing you write is sent there. Without it, shared words decide.

## Add an ability

Add a function to `maia/abilities/__init__.py`. That is all; the model sees it next start.

```python
@ability("Flip a coin.", ("times",), times=I)
async def flip_coin(a: Abilities, times: int) -> Result:
    heads = sum(random.random() < 0.5 for _ in range(times))
    return Result(f"{heads} heads of {times}", f"flipped {times} coins")   # for the model, for the chat
```

If it changes something of the user's, ask first: `await a.confirm("kind", "Title", "details")`.

The sandbox offers the languages whose compilers are installed. To add one, add a line to
`_LANGUAGES` in `maia/abilities/sandbox.py`.

## Settings

Voice, speed, model, thinking, project folder, town and graphics are in the Settings view (saved in
`~/.config/maia/jarvis.json`). The rest is an optional file, `~/.config/maia/config.toml`, read
at start:

| Key | Default | Meaning |
|---|---|---|
| `model_path` | the Qwen3.5 9B Q4_K_M GGUF | The model file |
| `cli_bin` | `"llama"` | Run as `llama server` |
| `cli_subcommand` | `"cli"` | `""` for older builds: `cli_bin = "llama-cli"` then runs `llama-server` |
| `system_prompt` | `""` | Added to Maia's own, unless you set another with `/system` |
| `temperature` | `0.3` | Higher made the model claim things it had not done |
| `max_tokens` | unset | Most tokens per reply |
| `context_size` | `32768` | In tokens; `0` is the model's maximum (more VRAM) |
| `low_vram` | `false` | Keep the context in system RAM (slower) |
| `cli_args` | `[]` | Extra `llama server` flags, e.g. `["-ngl", "99"]` |
| `models` | `{}` | Names for models, and flags for one model only, below |
| `model_dirs` | `[]` | More folders to look for models in, besides the Hugging Face and llama.cpp caches |
| `tool_timeout` | `30` | Seconds a command may run |
| `tool_groups` | `true` | Give the model the GitHub, mail and calendar tools only in [chats that need them](#tools-that-load-when-needed) |
| `editor` | `["alacritty", "-e", "nvim"]` | How to open a project from a meeting's notice; its folder is added at the end |
| `max_tool_steps` | `40` | Most tool steps for one message; then she stops and asks whether to carry on |
| `memory`, `memory_budget_chars` | `true`, `1200` | Remembered facts, and the most they may add to the prompt |
| `chat_summaries`, `summary_budget_chars` | `true`, `800` | Summaries of past chats, likewise |
| `save_chats`, `history_budget_chars` | `true`, `6000` | Saved chats, and how much of one is given back |
| `memory_path`, `about_path`, `chats_path`, `permissions_path` | in `~/.local/share/maia` | Where these live |

Write anything the model should always know about you in `~/.local/share/maia/about-me.md`.

Maia always passes `-fa on -ctk q8_0 -ctv q8_0`: the context at 8 bits, which nearly halves its
VRAM. Your own flags come later, so they win. A model that needs its own flags gets a table:

```toml
[models.qwen]
path = "~/models/Qwen3.6-35B-A3B-UD-Q4_K_M.gguf"
args = ["-ngl", "99", "-ot", '\.ffn_.*_exps\.=CPU']   # single quotes keep the backslashes
```

## How it fits together

An Electron window starts a Python core and talks to it over stdin and stdout. The core runs
`llama server` on a private socket file. [The architecture document](docs/architecture.md) covers the
processes, messages, approvals, voice and security, and where to change what.

    maia/app.py         the `maia` command: builds and opens the window
    window/electron/      the window's main process, and its bridge to the page
    window/ui/            the page: main.ts (interface), scene.ts (3D core), hud.ts (dials),
                          audio.ts (sound), artifact.ts, dom.ts
    maia/bridge.py      started by the window; messages over stdin and stdout, no port
    maia/core.py        the chat, approvals, reminders and speech
    maia/engine.py      runs `llama server`, streams its replies and runs the tool rounds
    maia/thinking.py    separates the model's thinking from its answer
    maia/models.py      finds the models on this computer
    maia/tools.py       files and commands, with the read-only checks
    maia/permissions.py what you have always allowed
    maia/abilities/     what else Maia can do: web, sandbox, desktop, artifacts, tasks, ideas
    maia/voice.py       Kokoro speaks, Parakeet or Whisper writes down what you say
    maia/qwen.py        the natural voices, in a process of their own
    maia/listen.py      the open microphone: her name, when you are done, when you interrupt
    maia/focus.py       whether you are deep in work
    maia/nudges.py      the daily briefing, and notes before a meeting
    maia/memory.py, chats.py, history.py, relevance.py, embed.py   what it remembers
    maia/config.py      the settings file

What it saves is in `~/.local/share/maia`: chats, memories, tasks, ideas and artifacts are
plain files. Settings are in `~/.config/maia`. Maia used to be called Aurora: the
first start moves the old `aurora` folders to these.

## Tests

```sh
.venv/bin/python -m pytest -q -n 6     # no model needed
cd window && npm run check
node tests/offline.mjs                 # the window and the artifact sandbox, no model needed
node tests/live.mjs a                  # voice, reminders, theories, with the real model
node tests/live.mjs b                  # building an app, seeing the screen, crash recovery
node tests/talk.mjs                    # her name and a conversation, on a speaker and mic of its own
node tests/voices.mjs                  # changing the voice and the model; needs the Qwen voices
node tests/perf.mjs                    # frame times in each state
```

They use throwaway data, never yours. `MAIA_DEBUG=1 maia` prints the core's log.
