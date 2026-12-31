# Maia's architecture

How the parts fit together, why they are split this way, and where to change things. For setup and
settings see the [README](../README.md); for problems see [troubleshooting](troubleshooting.md).

1. [Overview](#1-overview)
2. [Processes](#2-processes)
3. [Starting and stopping](#3-starting-and-stopping)
4. [The window and the core: messages](#4-the-window-and-the-core-messages)
5. [One message, from start to end](#5-one-message-from-start-to-end)
6. [The engine](#6-the-engine)
7. [Tools and approvals](#7-tools-and-approvals)
8. [Voice](#8-voice)
9. [Memory and the system prompt](#9-memory-and-the-system-prompt)
10. [What is stored where](#10-what-is-stored-where)
11. [Security boundaries](#11-security-boundaries)
12. [Sharing the graphics card](#12-sharing-the-graphics-card)
13. [Tests](#13-tests)
14. [Where to change what](#14-where-to-change-what)
15. [Known limits](#15-known-limits)

## 1. Overview

Maia is a desktop app in two halves. An Electron window (TypeScript, three.js) draws everything and
handles sound. A Python core holds the conversation, runs the tools and manages the model. The model
itself runs in llama.cpp's server, which the core starts and stops.

```mermaid
flowchart LR
  subgraph electron[Electron]
    page["Page<br/>window/ui"]
    main["Main process<br/>electron/main.cjs"]
    frame["Artifact frame<br/>sandboxed"]
  end
  subgraph python[Python core]
    bridge[bridge.py] --> core[core.py]
    core --> engine[engine.py]
    core --> abilities["abilities/ and tools.py"]
    core --> voice["voice.py and listen.py"]
  end
  page <-->|IPC| main
  main -->|"artifact://"| frame
  main <-->|"JSON lines, stdin and stdout"| bridge
  engine <-->|"HTTP on a Unix socket"| llama[llama server]
  voice <-->|"JSON lines, stdin and stdout"| qwen["maia.qwen<br/>optional"]
  abilities --> sandbox["bwrap sandbox"]
  abilities --> desktop["hyprctl, grim, playerctl…"]
  abilities --> web["Web search, pages, weather"]
```

Three ideas explain most of the design:

- **Nothing listens on a network port.** The processes talk over pipes and one private socket file.
- **The core decides, the window shows.** Tools, approvals, chats and settings live in Python. The
  page can be reloaded from one `hello` request.
- **What the model produces is not trusted.** Its code runs in a sandbox, its apps run in an isolated
  frame, and changes to your files need your click.

## 2. Processes

| Process | Started by | Lives | Job |
|---|---|---|---|
| `maia` (`app.py`) | You | Until it becomes Electron (`execv`) | Checks the setup, builds the page if its source changed |
| Electron main (`main.cjs`) | `app.py` | The whole session | The window, `app://` and `artifact://`, permissions, relaying messages |
| Page (`window/ui`) | Electron | The whole session | The interface, 3D core, playback, microphone |
| Core (`python -m maia.bridge`) | Electron main | The whole session; Reload starts it again if it died | Everything else |
| `llama server` | `engine.py` | While a model is loaded | The language model |
| `python -m maia.qwen` | `qwen.py` | While a "natural" voice is chosen | Speech that can crash, or be freed from VRAM, by itself |
| `bwrap`, commands, desktop helpers | The tools | One call | Work for a single tool call |
| `claude -p` | `claude.py` | One `/claude` job; ends with Maia | A coding job, in its own git worktree |

Kokoro, Parakeet, Whisper and the small listening models run on the CPU, in threads of the core.

## 3. Starting and stopping

1. `app.py` compares the newest file in `window/ui` with `window/dist/index.html`, runs
   `npm run build` if needed, then replaces itself with Electron.
2. Electron takes a single-instance lock. A second `maia` only focuses the open window, or with
   `--talk` starts or stops the microphone there.
3. The main process starts the core with the repo's `.venv/bin/python`, then opens the page.
4. The core loads the settings, picks the model and its flags, and starts its loops: telemetry,
   reminders, speech, GitHub and what she [brings up herself](#what-she-brings-up-herself).
5. A Qwen voice loads **before** the model, so that llama.cpp fits the model into the VRAM that is
   left. Then `llama server` starts, and the core polls `/health` for up to 5 minutes.
6. The system prompt and tool definitions are read ahead, so the first reply doesn't wait for them.

Closing the window closes the core's stdin. The core then stops the reply, the model and the voice.
If it has not ended after 8 seconds, Electron kills it.

If `llama server` dies by itself, a watcher sees it, and the window goes offline with the server's last
error lines. Reload starts it again and gives the conversation back as text.

## 4. The window and the core: messages

One JSON object per line. The page calls `window.maia.call(method, params)` (`preload.cjs`), which the
main process forwards with an `id`:

```json
{"id": 7, "method": "send", "params": {"text": "Hello"}}
{"id": 7, "result": true}
{"id": 7, "error": "The model is not running yet."}
{"event": "text", "data": {"text": "Hi"}}
```

`bridge.py` runs every request as its own task, so a slow one doesn't hold up the rest. It keeps the
real stdout for messages and points file descriptor 1 at stderr, so a library that prints can't corrupt
the stream.

**Requests** are the `do_*` methods of `Core`:

| Group | Methods |
|---|---|
| Chat | `hello`, `send`, `regenerate`, `stop`, `new_chat`, `open_chat` |
| Approvals | `answer` |
| Voice | `mic`, `live`, `transcribe`, `hush` (stop only the voice), `read` (a reply, aloud) |
| Lists | `add_task`, `update`, `remove`, `artifact` |
| Memory | `about` (read or write it), `suggest` (facts from this chat), `accept` (save facts), `learned` (answer a fact she found, or undo it), `pin`, `link_idea` |
| Accounts | `connect`, `disconnect` |
| Other | `set`, `reload`, `media`, `weather`, `briefing`, `focus`, `held` (tell what is held), `open_project` (in your editor) |

**Events** are handled by the `on` table in `main.ts`:

| Group | Events |
|---|---|
| State | `state`, `model`, `telemetry`, `notice`, `changed`, `reminder`, `learned`, `focus`, `idea_near` |
| A reply | `sent`, `thought`, `text`, `writing`, `tool`, `tool_done`, `turn_done`, `taken_back` |
| Approvals | `approval`, `approval_done` |
| Voice | `audio`, `hush`, `listen`, `duck`, `hearing` |

`talk` comes from the main process instead (`maia --talk`). The core also emits `voice_ready`, which
the page ignores. A background failure becomes one `notice`, with its details on stderr (`MAIA_DEBUG=1`).

The core's state is `booting`, `idle`, `thinking`, `working`, `speaking` or `offline`. The page adds
`listening` and combines it with what is being played, and that mood drives the 3D core.

## 5. One message, from start to end

```mermaid
sequenceDiagram
  participant P as Page
  participant C as Core
  participant E as Engine
  participant T as Tools
  P->>C: send
  C->>C: stop the previous turn
  C->>E: ask(text)
  loop until there is no tool call, or a limit is reached
    E-->>C: text and thinking
    C-->>P: text, thought, audio
    E-->>C: ToolCall
    C-->>P: tool
    E->>T: tool_runner(call)
    opt needs approval
      T->>C: ask
      C-->>P: approval
      P->>C: answer
    end
    T-->>E: Result
    E-->>C: ToolDone
    C-->>P: tool_done
  end
  C->>C: save the chat
  C-->>P: turn_done
```

- `Core._run_turn` turns the engine's stream into events and cuts it into sentences to speak.
- `Core._checked` guards against a small model's habit of claiming an action it never took. If a reply
  says "I've added…" but called no tool, the model is told so once and may call it then. If it still
  doesn't, you see a notice.
- `Core._on_screen` adds the active window's app and title to what the model gets, when it changed since it was last told. It
  goes with the message, about 60 tokens, because a system prompt that changes is read again from the start.
- `Core.halt` is the one way to stop: it silences speech, declines open approvals, closes the stream and
  cancels the turn. Sending a message, opening a chat and Reload all go through it.
- `_chat_lock` keeps two of those from overlapping.

## 6. The engine

`LlamaServer` (`engine.py`) owns the `llama server` process and the message list. It binds the server to
a socket file in a new directory with mode 0700, and streams `/v1/chat/completions`.

- **Two slots, one context pool** (`-np 2 -kvu`): the chat, and one side job such as summarising a
  finished chat. The model is never loaded twice.
- **Flags, in order:** Maia's own, `cli_args`, the ones `core.py` adds for this computer, then the
  model's own `args`. Later flags win.
- **Thinking** arrives separately and is put between markers, which `thinking.py` takes apart again.
- **Tool rounds** stop after `max_tool_steps` (40), and Maia asks whether to carry on. The same call
  with the same result gets a warning the third time and ends the turn the fifth time.
- **A full context** is trimmed and tried again. First to go is the history given back after a reload,
  then the oldest exchange, then older tool results of the current job (the newest three stay).
- **A stopped turn** still leaves a valid conversation: calls without a result get "Stopped by the user."

`models.py` lists the models: those named in the config, then GGUF files in the Hugging Face and
llama.cpp caches and in `model_dirs`.

## 7. Tools and approvals

The model sees up to 49 tools: 4 for files and commands (`tools.py`) and 45 abilities
(`abilities/__init__.py`). An ability is hidden when it can't work: `run_code` without `bwrap`,
`look_at_screen` and `watch_window` without the model's vision file, and the 17 for accounts until you connect one. Those 17 then load
[in groups](#tool-groups).

`@ability` registers a function with its JSON schema. `Abilities.call` checks the arguments, runs it, and
returns a `Result`: `output` for the model, `summary` for the chat, and `ok`. Errors become results
too, so the model can react to them.

| Module | What it does | Relies on |
|---|---|---|
| `tools.py` | `read_file`, `run_command`, `write_file`, `edit_file` | Permissions |
| `abilities/web.py` | Search, pages, weather | DuckDuckGo (`ddgs`), `trafilatura`, Open-Meteo |
| `abilities/sandbox.py` | Runs programs in six languages | `bwrap`, `prlimit`, the compilers |
| `abilities/desktop.py` | Apps, windows, media, volume, screen, telemetry | Hyprland and small command-line programs |
| `abilities/artifacts.py` | Artifacts and their versions | |
| `abilities/online.py` | GitHub, mail and calendar tools | `accounts.py` |
| `abilities/accounts.py` | Signing in, and a small MCP client | GitHub's and Google's MCP servers |
| `abilities/store.py` | JSON lists: tasks, reminders, ideas | |
| `abilities/watch.py` | Builds that end, new commits on a branch | `psutil`, `git` |

**A command takes one of two paths:**

1. **Read-only: at once, without a shell.** `tools.py` parses the line itself (pipes, `&&`, `||`, `;`,
   `cd` and harmless redirects), and checks each program and its flags against a list. Paths outside
   the project folder need permission.
2. **Anything else: in bash, after you approve the exact line.** You can edit it first. "Always" remembers
   that exact line, except for ones matched by `risky()`, which ask every time.

For GitHub comments, and for closing and reopening, "Always" covers the kind of action instead (`KINDS`), for
the GitHub tools and for `gh` alike. `gh_kinds` accepts plain text options only, and the line then runs
without a shell, so `$(...)`, a file as the text, or deleting still asks.

**Approvals** are futures. `Core._ask` shows a card and waits for `answer`. The kinds are `folder`,
`command`, `change` (with a diff), `link`, `memory`, `mail`, `event` and `github`. In a conversation you can decline by voice but
only approve with a click, because anyone in the room could say yes.

**Auto mode** (`auto.py`, the setting `approve`) answers some cards itself, in `Core._auto`. `YOURS` always go ahead. `SEEN` and file changes only until
`read_others` finds text by others in the chat, by the marks the tools put on it: a new tool that returns such text must mark it too. Commands
aren't covered, because `risky()` is only a short list for "Always" and lets `pip install` or `rm file` through. File contents don't count as text by
others, so a hostile file in a project can still mislead her into changing other files there; the old versions are kept.

**Accounts** are reached over MCP, but the model never sees the servers' own tool lists. One Google tool
is described in up to 26 KB, and a server could reword its list at any time. `online.py` has 17 short tools
instead, and calls the servers' tools itself. GitHub is reached twice: over a connection that the server
keeps read only, and over one with just the five tools that change something, used after an approval. A
merge names the commit that was on the card. Google's
permissions allow a draft but not sending. What is read is marked as data, and addresses in mail still ask
before they are opened.

### Tool groups

`GROUPS` in `online.py` has three: `github`, `mail` and `calendar`. `Abilities.load_for` loads a group when a message has
one of its words, and the model can call `more_tools` for the rest. `Core` then gives the engine the new list, which it looks up
before every request, so that a group loaded in the middle of a turn can be used in that turn.

Measured with Qwen3.6 35B-A3B on an 8 GB card:

- All definitions (46 then) are 5111 tokens, 29 without the accounts are 3220.
- A changed list is read again from the start, with the chat: 2 to 6 s in a new chat, 10 s with 6000 tokens of chat. So groups
  are only ever added, until a new chat.
- Of 14 requests, 10 loaded the right group by a word, or needed none. For the others the model called `more_tools` three times out of four.
- **Definitions given in a message don't work.** llama.cpp only lets the model call what is declared: 0 of 12 were right, and it reached
  for shell commands instead. Through a declared `use_tool(name, arguments)` it was 9 of 12, against 12 of 12 declared.
- The desktop and ideas tools always stay: they are short (900 tokens), and "skip this song" should not wait.

`Core._watch` looks at GitHub every 10 minutes and shows what others opened.

### What she brings up herself

Each is a loop in `core.py`; the work is in `nudges.py` and `abilities/watch.py`. `Core._nudge` shows, says and notifies.

| Loop | Every | Does |
|---|---|---|
| `_brief` | 5 s | From the set time on, once a day, when the model runs and the screen isn't locked (`desktop.locked`, so no idle daemon is needed) |
| `_meet` | 2 min | Asks the calendar what starts within 10 minutes, and ranks what Maia knows against it by BM25 |
| `_builds` | 5 s | Lists the processes. A known build program in the project folder that is gone after 30 s or more is told |
| `_window_done` | 10 s | Compares pictures of the window you asked about, and has the model look once nothing new shows for 30 s |
| `_release` | 10 s | Tells what was held, once you are no longer deep in work |
| `_branches` | 15 s | Compares the watched branches' tips, here and on the remotes as last fetched |

- **Any window can be seen without going there:** `grim -T` takes a window's `stableId` from `hyprctl clients -j`, in about 35 ms, on whatever
  workspace it is. A terminal on a hidden workspace was up to date; browsers may not be.
- **A watched window counts as still when it only shows pictures from before**, so a blinking cursor is no news.
- **Holding back:** `Focus` (`focus.py`) follows Hyprland's event socket (`.socket2.sock`), so the window in front isn't polled. While `active`,
  `_nudge` puts what isn't `urgent` in `held.json`, which survives a restart. New things to say should go through `_nudge`. Failures and
  approvals then also send a desktop notification (`_reach`), as Maia's window is likely behind another.
- **Talking to Maia doesn't end focus**, or one question would bring everything up.
- **The briefing is written without tools**, as a side job (`oneshot`), because mail and issues are other people's
  text. What it was made from goes into the conversation marked as information, so you can ask on.
- **`Core._between`** puts it in the chat only when no reply is being written. `/claude` reports use it too.
- **The briefing is staged** (`nudges.Briefing`): written 10 minutes ahead, good for 30, and gathered again while you are away. It is only put in
  words again when what it was made from changed.
- **An invitation is someone else's text.** Its links and the project its title names are only buttons, and the editor gets the folder that was found, without a shell.
- **Meetings are matched by shared words, not by meaning.** With 13 made-up titles both found 10 of 12 notes, but meaning added 10 wrong ones at the threshold used
  for chats, and words 1.
- **If a source fails** at the automatic briefing, everything is read once more after 20 seconds: the network is often
  not back yet when you unlock.
- **Builds that Maia started** (her tools, `/claude`) and those that are part of another build are left out. The other
  arguments of a command are never shown, as they may hold a password.

## 8. Voice

```mermaid
flowchart LR
  mic["Microphone<br/>echo cancelled"] -->|"16 kHz, 64 ms pieces"| L[Listener]
  L --> vad["Silero VAD<br/>is it speech?"]
  L --> name["Whisper tiny.en<br/>was it her name?"]
  L --> stt["Parakeet or Whisper small.en<br/>the words"]
  L --> turn["smart-turn<br/>are you done?"]
  L -->|heard| send[do_send]
  send --> S[Sentences] --> Q[speech queue] --> tts["Kokoro or Qwen3-TTS"]
  tts -->|audio events| play["Page plays it"]
```

`Listener` (`listen.py`) is a state machine that gets 32 ms of sound at a time:

- **off:** the microphone is closed.
- **wake:** waiting for "Maia". Sound that doesn't start with her name is dropped.
- **live:** in a conversation. It decides when you have finished and whether you are interrupting. It
  ignores "mm-hm", and her own voice coming back through the microphone.

A conversation ends with a goodbye, or after silence: 12 seconds if her name started it, 3 minutes if you
pressed `F4`. If you go on within 6 seconds and before she speaks, both parts become one message.

Hold-to-talk (`F2`) skips all this: the page records, then calls `transcribe`.

On the way out, `Sentences` leaves out code blocks and Markdown, and `take` groups sentences so that
speech flows without gaps. Every item carries a `speech_id`. Raising that number is how speech is
silenced, since anything older is dropped. If a Qwen voice fails, Kokoro takes over.

`voice_on` is the switch for all of it. Off, `Voice.switch_off` ends the Qwen process and drops Kokoro and the
transcriber, the listener closes, and requests that need speech are refused. Only the small listening models stay in
RAM. On again, `Core._voice_back` reloads the model only if the voice goes on the graphics card.

## 9. Memory and the system prompt

`Core._system` builds the prompt from these parts, in order:

1. The persona, that the "maia" project is her own code (`ITSELF`), the model she runs on, then your `system_prompt`
2. `about-me.md`, up to 6000 characters
3. Remembered facts (`memory_budget_chars`)
4. Summaries of past chats, newest first (`summary_budget_chars`)
5. How to use the tools, and the project folder
6. Your town and today's date

It is built again on a new or opened chat, after a reload, when the project folder or town changes, and
at the first message after midnight.

An opened or reloaded chat is given back as a transcript after the prompt (`history.py`), newest messages
first, up to `history_budget_chars`. A chat is summarised when you start a new one.

When the facts don't all fit, `relevance.py` ranks them against what the chat is about: what you
said in it or, before that, the summaries of recent chats. Ties go to the newest. Summaries of past chats that are
close enough to it (`CLOSE` in `memory.py`) go before newer ones. Both are chosen once more at the first message of a chat,
and then stay, so the model need not read its prompt again.

The ranking is by meaning: `embed.py` runs bge-small-en-v1.5 at 8 bits with onnxruntime on the CPU, 2 ms for a question. Shared
words (BM25) add a little, for names it doesn't know. With 25 made-up facts and 20 questions about them, the right fact
came first 16 times, against 5 with words alone. The model is loaded, and the first time downloaded, after the language
model. Until then, or if that fails, words alone decide.

### Learning by herself

`Core._learn` waits until there was no message for 2 minutes, then runs side jobs (`oneshot`) with the prompts in `learn.py`. A new
message cancels them, and what was not read yet is read the next time.

1. **Take out what isn't yours** (`own_words`): quotes, code, pasted text, and messages that ask to translate, summarise or correct something. This is
   code and not a prompt, because the model took such text for facts about the user however it was told not to, also when asked to check each one.
2. **Find** at most 3 lasting facts.
3. **Compare** each with the 5 nearest remembered ones (`NEAR`), if any. The model says `new`, `same` or `replaces N`; what can't be read is `same`.
   Similarity alone can't tell: "sister in Toronto" and "brother in Toronto" are at 0.88, and most real updates below 0.82.
4. **Ask**, or save, as the setting `learn` says. Facts you declined aren't asked again.

Measured with Qwen3.6 35B-A3B on made-up cases: all 17 facts taken from 35 messages were right. Of 23 pairs of facts, 20 were judged right and no two different
facts were merged; the misses keep a repeat, or let a vaguer fact replace a fuller one. The filters were adjusted on the same cases, so expect a little less in use.

`Core._connect_idea` compares each message with the idea board after the reply, or the idea that the reply saved, and shows a line from
`IDEA` (0.62) on. No model call is needed. Messages of under five words are left out, as they match too easily.

## 10. What is stored where

| Path | What | Written by |
|---|---|---|
| `~/.config/maia/config.toml` | Model, limits and paths (optional) | You |
| `~/.config/maia/jarvis.json` | The Settings view | `core.py` |
| `~/.local/share/maia/about-me.md` | About you, in your words | You, also with `/about` |
| `~/.local/share/maia/memories.md` | Remembered facts | `memory.py` |
| `~/.local/share/maia/memories.json` | Which are pinned, and when each was of use | `memory.py` |
| `~/.local/share/maia/learned.json` | Facts she found, and your answers | `core.py` |
| `~/.local/share/maia/permissions.json` | Folders, commands and kinds of action you always allow | `permissions.py` |
| `~/.local/share/maia/chats/` | One JSON file per chat | `chats.py` |
| `~/.local/share/maia/{tasks,reminders,ideas}.json` | Lists | `abilities/store.py` |
| `~/.local/share/maia/nudges.json` | The last briefing and the meetings already told | `nudges.py` |
| `~/.local/share/maia/held.json` | What waits until you are done working | `core.py` |
| `~/.local/share/maia/before/` | Files as they were before auto mode changed them | `auto.py` |
| `~/.local/share/maia/branches.json` | Watched git branches | `abilities/watch.py` |
| `~/.local/share/maia/artifacts/` | One JSON file each, with earlier versions | `abilities/artifacts.py` |
| `~/.local/share/maia/claude.json`, `claude/` | Open `/claude` jobs, and their git worktrees | `claude.py` |
| `~/.local/share/maia/embed/` | The embedding model | `embed.py`, which downloads it |
| `~/.local/share/maia/voice/` | Speech and listening models | You; Whisper downloads itself |

Maia was called Aurora until December 2026. `move_old_folders` (`config.py`) renames the old `aurora`
folders at the first start, unless the new ones already exist.

There is no database. Files Maia writes are replaced in one step (a temporary file, then a rename), so
a crash leaves the old version. A list that can't be read is moved aside as `.broken`.

## 11. Security boundaries

| Boundary | How it is kept |
|---|---|
| Page and internet | Requests other than `app:`, `artifact:`, `data:`, `blob:` and `devtools:` are cancelled, and a strict content security policy applies |
| Page and system | Context isolation, the Electron sandbox, no Node; only `call`, `open`, `save`, `quit` and `on` are exposed, and callers are checked to be `app://maia` |
| Artifacts and page | Their own `artifact://` origin in a sandboxed frame, with no network, storage or bridge. Pictures can't run scripts |
| What becomes a memory | Only your own words are read for it, and by default each fact waits for your answer |
| Model's code and computer | `bwrap` with no home folder, network or other processes; limits on time, memory and output |
| Model and your files | Writes only inside the project folder, each with a diff to approve or, in auto mode, a copy of the old file |
| Model and your shell | Read-only list, or your approval of the exact line |
| Web pages and private data | Addresses the model made up need approval. Only ones from you, a search or a page already read open freely |
| Web pages and local network | Every address and redirect must resolve to public IPs, and the connection goes to the IP that was checked (`PublicOnly`) |
| Text the model reads | Pages, files and the screen are labelled as data, not instructions |
| Other users and the model | The server's socket is in a 0700 directory |
| Claude and your files | It works in its own worktree. Your copy gets exactly the diff you approved, or nothing |

An approved command is **not** sandboxed. It runs as you, in the project folder. Neither is Claude: the worktree
keeps your copy apart, but its commands run as you, checked only by Claude Code's auto mode.

## 12. Sharing the graphics card

The model, a Qwen voice and the window compete for VRAM, and the defaults suit an 8 GB card.
`Core._pick_model` decides:

- The context is kept at 8 bits, which nearly halves it.
- llama.cpp leaves 512 MB free instead of 1 GB, unless you set your own fitting flags.
- The vision part of the model (an `mmproj*.gguf` beside it) runs on the CPU.
- A Qwen voice goes on the card if it fits beside the model with 4 GB to spare, or if the model is too big
  for the card anyway. Otherwise it runs on the CPU.
- A model bigger than the card gets larger batches, which reads prompts faster.

## 13. Tests

| Command | Covers | Needs |
|---|---|---|
| `.venv/bin/python -m pytest -q -n 6` | The core, against `tests/fake_server.py` | Nothing |
| `npm run check` | Types in the page | Nothing |
| `node tests/offline.mjs` | Every view, and attacks on the artifact frame | A desktop |
| `node tests/live.mjs a` or `b` | Voice, tools, artifacts and recovery | The model |
| `node tests/talk.mjs` | Her name, conversation and interrupting | The model, `pactl` |
| `node tests/voices.mjs` | Changing the voice and model | The model, the Qwen voices |
| `node tests/perf.mjs` | Frame times | The model |

Run the `npm` and `node` ones in `window/`.

`tests/conftest.py` redirects the config, memory, permissions and chat paths, so pytest never touches
your data. The window tests set `MAIA_DATA`, which moves everything the core saves to another folder.
`MAIA_NO_MODEL` starts it without a model. A script of your own that builds a `Core` needs the same
care.

GitHub runs pytest, `npm run check` and the window build on every pull request and on every push to
`master` (`.github/workflows/checks.yml`). The `node` tests need a desktop, and most need the model, so
run those yourself before opening a pull request.

## 14. Where to change what

| To… | Change |
|---|---|
| Add something Maia can do | An `@ability` function in `abilities/__init__.py`, and its label in `DOING` in `main.ts` |
| Add a sandbox language | `_LANGUAGES` in `abilities/sandbox.py` |
| Allow another read-only command | `READ_ONLY` and `why_not_read_only` in `tools.py`, with tests for flags that write |
| Make a command always ask | `_RISKY` in `tools.py` |
| Add a `/` command | `LIST` in `main.ts`; `commands.ts` draws the list and finds the command in what is typed |
| Load a tool only when needed | `GROUPS` in `abilities/online.py` |
| Let a tool work with `/tools read` | `READS` in `abilities/__init__.py` |
| Add a request | A `do_*` method on `Core` |
| Add an event | `self.emit(...)`, and a handler in `on` in `main.ts` |
| Add a setting to the window | `DEFAULTS` in `core.py`, and a row in `drawView` in `main.ts` |
| Add a setting to the file | A field of `Config` in `config.py`, and the table in the README |
| Add a kind of artifact | `KINDS` and `clean` in `artifacts.py`, `showArtifact` in `artifact.ts` |
| Give the model more background | A source with `prompt_block` (`memory.py`), added in `Core._system` |
| Change how the 3D core looks | `LOOKS` and the shaders in `scene.ts` |

## 15. Known limits

- **Linux and Hyprland.** Window control needs `hyprctl`, and screenshots need `grim`.
- **Runs from a checkout.** `app.py` expects `window/` and `.venv/` beside the package, so it must be
  installed with `--editable`.
- **Reminders ring only while Maia is open.** Missed ones are announced at the next start. The briefing, meetings, builds
  and branches also need Maia open.
- **Focus needs Hyprland**, and knows apps, not what you do in them: a terminal left in front counts as work until you lock the screen.
- **How a build ended is unknown.** Only its parent process gets the exit code.
- **`reasoning` in `config.toml` does nothing.** The Settings view decides whether the model thinks first.
