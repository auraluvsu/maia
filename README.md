# Aurora

A terminal chat UI for a local model. Aurora runs llama.cpp's `llama server` privately in
the background and gives it a
[Textual](https://textual.textualize.io/) interface: streaming replies rendered as
Markdown, collapsible "thinking" blocks, and a transparent, terminal-native look.

It was built around `unsloth/gemma-4-E4B-it-GGUF` (Q4_K_M) on Fedora + Hyprland and now
defaults to `unsloth/Qwen3.5-9B-GGUF` (Q4_K_M), but any GGUF that llama.cpp can run should work. Everything stays on your machine: the
server listens on a private socket file, not a network port, and has no web page.

Something not working, slow, or out of memory? See the
[troubleshooting guide](docs/troubleshooting.md).

## Quick start

```sh
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/aurora
```

Requires Python 3.11+ and the `llama` binary on your `PATH` (`llama server -m <model>`
must work on its own). Aurora starts and stops its own server; you don't run one.

### Run `aurora` from any directory

Install it as a command on your `PATH` (into `~/.local/bin`), straight from this checkout:

```sh
uv tool install --editable .     # or: pipx install --editable .
```

Then `aurora` works anywhere. Because the install is editable, `git pull` and local
changes take effect immediately. Re-run the command with `--force` only when the
dependencies in `pyproject.toml` change. `uv tool uninstall aurora` removes it.

## Keys

The footer only shows the command-palette hint (`^p`), to keep the screen clean.
The keys below still work, and `/help` lists them too.

| Key        | Action                                      |
|------------|---------------------------------------------|
| `Enter`    | Send message                                |
| `Ctrl+J`   | Newline in the message box                  |
| `Ctrl+Q`   | Stop the reply that is currently generating |
| `Ctrl+L`   | Clear the chat and the model's history      |
| `Ctrl+Y`   | Copy the last reply (replaces the message box's redo; undo is `Ctrl+Z`) |
| `PageUp` / `PageDown` | Scroll the chat a page (also while typing) |
| `Ctrl+Home` / `Ctrl+End` | Jump to the top / bottom of the chat |
| `Esc`      | With the message box empty: read the chat by keyboard (below) |
| `Ctrl+C`   | Quit                                        |

**Reading the chat.** After `Esc` the chat has focus (its scrollbar turns magenta):

| Key        | Action                                      |
|------------|---------------------------------------------|
| `j` / `k`, `↓` / `↑` | Scroll a line                     |
| `g` / `G`, `Home` / `End` | Top / bottom                 |
| `[` / `]`  | Previous / next message                     |
| `i`, `Enter`, `Esc` | Back to the message box            |
| any other letter | Back to the message box, typing it    |

While a reply streams the chat follows it only if you are at the bottom, so you can
scroll up and read without being pulled back down.

## Slash commands

Type these into the message box, like you would with Claude Code. They are handled by
Aurora and are **never sent to the model**. They also work while the model is loading
or generating.

| Command         | Does                                              | Shortcut |
|-----------------|---------------------------------------------------|----------|
| `/help`         | Print this list in the chat                       |          |
| `/clear`, `/new` | Start a new chat (the last one stays saved)      | `Ctrl+L` |
| `/chats`, `/sessions`, `/history` | Browse saved chats: `Enter` resume, `d` twice delete, `Esc` close | |
| `/resume <chat>` | Bring back a saved chat (type a space for the list) |      |
| `/stop`         | Stop the reply that is generating                 | `Ctrl+Q` |
| `/regen`        | Replace the last reply with a freshly generated one |        |
| `/changes`      | List the files the model changed in this chat     |          |
| `/copy`         | Copy the last reply's Markdown to the clipboard   | `Ctrl+Y` |
| `/reload`       | Restart the model, keeping the chat (e.g. after a crash) |   |
| `/system [text]` | Show or replace the system prompt                |          |
| `/temp [0-2]`   | Show or set the temperature                       |          |
| `/reasoning [auto\|on\|off]` | Show or set whether the model thinks first |    |
| `/thinking [show\|hide]` | Show the thinking in a dropdown, or hide it behind one quiet line | |
| `/model [name\|path]` | List every model (named and downloaded) or switch to one (see Models) | |
| `/tools [read\|all\|off]` | Show or set the model's tools (below)      |          |
| `/permissions [revoke <n>]` | List or revoke folders and commands you always allowed | |
| `/settings`, `/config` | See the settings in use; change, apply and save them | |
| `/remember <fact>` | Remember a fact about you for future chats     |          |
| `/memories`     | List what Aurora remembers                        |          |
| `/about`        | Write what the model should always know about you (opens an editor) | |
| `/forget <number>` | Forget a remembered fact by its number         |          |
| `/learn`        | Suggest facts worth remembering from this chat    |          |
| `/accept <numbers\|all>` | Save suggested facts (e.g. `/accept 1 3`) |          |
| `/quit`, `/exit`| Quit Aurora                                       | `Ctrl+C` |

`/settings` shows the model, memory budget, extra flags and config file in use, and edits
temperature, max tokens, reasoning, the system prompt and the stats line. **Apply** sets
them for this session (reloading the model, chat kept); **Save** (`Ctrl+S`) also writes
them to `config.toml`, changing only those keys and keeping your comments. A file that
isn't valid TOML is never rewritten.

`/system`, `/temp`, `/reasoning` and `/model` show the current value when given nothing,
and accept `default` to go back to the value in your config file. A change reloads the
model with the chat restored. It lasts for this session; the config file is never written.

- **Suggestions.** Typing `/` opens a list above the message box that narrows as you
  type (`/cl` leaves just `/clear`):

  | Key         | Does                                                   |
  |-------------|--------------------------------------------------------|
  | `↑` / `↓`, or `Ctrl+K` / `Ctrl+J` | Move the highlight (vim-style: `k` up, `j` down) |
  | `Tab`       | Complete the highlighted command into the box          |
  | `Enter`     | Run the highlighted command (`/cl` + `Enter` runs `/clear`) |
  | `Esc`       | Close the list                                         |
  | click       | Complete that command into the box                     |

  `Ctrl+J` only moves the highlight while the list is open; otherwise it inserts a
  newline, and `Ctrl+K` keeps its normal delete-to-end-of-line behavior.

  After a command and a space it lists that command's values instead: `/reasoning `
  offers `auto`, `on`, `off` and `default`; `/temp ` offers presets; `/forget ` your
  remembered facts by number; `/accept ` the pending `/learn` suggestions; `/model ` your
  named models. For a value, `Enter` fills it in and a second `Enter` runs it, so a stray
  `Enter` on `/forget ` never deletes anything.

  Ordinary text, `//` escapes, free-text arguments (`/remember …`) and a second argument
  word never open the list, and it closes once what you typed is already complete.
  Aliases show up when you type their prefix (`/ex` offers `/exit`).
- An unknown command (`/bogus`) shows a warning and is swallowed, since it is almost
  always a typo.
- Only commands that show an argument hint above take arguments; the rest refuse them
  (`/clear now` is refused instead of guessed at). Tab or Enter on a command that needs
  arguments completes it with a trailing space instead of running it bare.
- Paths and other non-commands are fine: `/etc/hosts what is this?` is a normal message.
- To send a message that is *exactly* a command word, start it with `//`: `//clear`
  sends the text `/clear`.

## Tools

The model can look at files in the folder you started Aurora in (the *project folder*). With
`tools = "read"` (the default) it can:

- **read files:** `read_file`, with line numbers, 400 lines at a time;
- **run read-only commands:**
  - files and text: `cat head tail wc ls tree file stat du find fd grep rg jq sed sort uniq
    cut tr column diff nl tac rev fold comm paste join cmp od strings md5sum sha1sum
    sha256sum sha512sum cksum`;
  - paths and output: `cd pwd echo printf which basename dirname realpath readlink seq true
    false`;
  - the system: `ps df free uptime uname hostname whoami id nproc date`;
  - `git`: `status log diff show blame branch rev-list rev-parse ls-files ls-tree shortlog
    describe grep cat-file for-each-ref show-ref merge-base name-rev check-ignore
    count-objects`, and the listing or reading forms of `tag remote config stash reflog
    worktree`.
- **join them** with `|`, `|&`, `&&`, `||`, `;` or new lines (`cd src && rg -n main | head`),
  and use `2>/dev/null`, `>/dev/null`, `2>&1` and `< file`.

Ask things like "what does this project depend on?", "where is `main` defined?" or "what
changed in the last commit?". Each tool call shows in the reply as a line, e.g. `ran rg -n
main (3 lines)`, which opens to show exactly what the model was given.

What keeps it read-only:

- **No shell.** Aurora parses the line itself and runs each command directly. Writing to a
  file with `>`, background `&`, `( )`, variables, `$(...)` and backticks don't exist, so
  they can't sneak anything in.
- **Flags are checked, not just names.** `sed -i`, `find -exec` or `-delete`, `fd -x`,
  `rg --pre`, `sort -o`, `tree -o`, `uniq in out`, `date -s`, `ps e` (it shows other
  programs' environment) and git writing options are refused, shortened spellings too. `sed`
  runs with `--sandbox`, so its scripts can't write files, run programs or read other files.
  `awk`, `tee`, `xargs`, `env` and anything else not on the list are refused. The model is
  told why.
- **Outside the project folder, it asks.** A path named on the command line that leads out,
  through `cd`, `..` or a symlink too, opens a prompt: `o` allow once, `a` always
  (remembered for that folder in `~/.local/share/aurora/permissions.json`), `n` or `Esc`
  deny. `/permissions` lists what you allowed; `/permissions revoke 1` takes it back.
- **Limits.** Commands stop after 30 s (`tool_timeout`), the model gets at most about 3k
  tokens of output per call, and after 10 tool calls in a row it has to answer. `Ctrl+Q` stops
  everything.

### Changing things: `tools = "all"`

`/tools all` (or `/settings`) lets the model change files and run anything else, such as
tests, builds or installs, but **only after you approve each change and each command line**.

**Files.** The model gets `write_file` (create or replace a file) and `edit_file` (replace one
exact snippet). Every change opens a coloured diff, *Create todo.md?* or *Change
src/app.py?*, and nothing is written until you press `y`. `n` or `Esc` refuses. There is no
"always" for files.
- Writes stay inside the project folder and never touch binary files.
- Each write is atomic and keeps the file's permissions.
- If an edit's snippet is missing or appears more than once, the model is told to read the
  file again rather than guess.
- `/changes` lists the files changed in this chat, with line counts.

**Commands.** Read-only commands still run
at once. For anything else a prompt shows the line:

- `y` runs it once.
- `a` always allows that exact line, remembered in `permissions.json`.
- `e` edits it first; `Enter` runs your version and the model is told what you changed.
- `n` or `Esc` denies; the model is told and asked not to work around it.

Approved commands run in `bash` in the project folder, with the same timeout and output
cap, and `Ctrl+Q` kills them.

Some lines always ask, even after "always", and are shown in red with the reason: `rm -r`/`-f`,
`sudo` and other user switches, `git push`, `git reset --hard`/`clean`, `curl … | sh`, `dd`,
`mkfs`, `find -delete`, recursive `chmod`/`chown`, shutdown and the like. This list is a
safety net, not a sandbox: an approved command can do anything you could, so read it first.

`/tools off` turns tools off. Tool lines are saved with the chat and come back with `/resume`.

### Staying safe with `tools = "all"`

- **Read before you press `y`.** An approved command runs as you, with your `PATH` and your
  files. If the model asks to `pip install` something, it goes into whichever Python is on
  your `PATH` (often `~/.local`), not a project's virtualenv. Press `e` to fix the command, or
  `n` and say what you'd prefer.
- **Start Aurora in the folder you want changed.** The project folder is where Aurora was
  started. Commit or stash your work first in a git repository, so `git diff` shows
  everything the model changed and `git checkout -- .` undoes it.
- **"Always" is for exact, harmless lines** like `pytest -q` or `npm test`. Review them
  with `/permissions` from time to time.
- **Small models make small, plausible mistakes.** Treat a diff like a review from a
  colleague: check the logic, not just that it looks right.
- **`/tools read`** is the default for a reason; switch to `all` when you want help
  changing something, and back after.

## Models

`/model` lists every model Aurora can switch to: the ones you named in the config file,
then every `.gguf` model it finds on this machine, with sizes and the loaded one marked.
It looks in:

- **The Hugging Face cache** (`~/.cache/huggingface/hub`, or `HF_HUB_CACHE` / `HF_HOME`).
  This is where `llama server -hf <repo>` downloads go, so anything you've run that way shows up.
- **llama.cpp's cache** (`~/.cache/llama.cpp`, or `LLAMA_CACHE`).
- **Any folders in `model_dirs`**, e.g. `model_dirs = ["~/models"]`.

`mmproj` files (vision add-ons) are skipped, and a split model shows once. Switch with
`/model <name>`: a found model's name is its file name without `.gguf`, in any case. Type
`/model ` and a space for the list.

### A model with its own flags

Some models need their own `llama server` flags. A `[models.<name>]` table gives a model a
short name and flags that are added only when it's loaded. They go after `cli_args`, so they
win. For example, Qwen3.6-35B-A3B is a mixture-of-experts model: keeping its expert weights in
system RAM (`-ot ...=CPU`, or `--cpu-moe`) lets it run beside an 8 GB GPU, at about 3.6 GB of VRAM:

```toml
[models.qwen]
path = "~/.cache/huggingface/hub/models--unsloth--Qwen3.6-35B-A3B-GGUF/snapshots/a483e9e6cbd595906af30beda3187c2663a1118c/Qwen3.6-35B-A3B-UD-Q4_K_M.gguf"
args = ["-ngl", "99", "-ot", '\.ffn_.*_exps\.=CPU', "-fa", "on",
        "--cache-type-k", "q8_0", "--cache-type-v", "q8_0"]
```

- **Quoting:** put the `-ot` pattern in single quotes, so TOML keeps the backslashes as
  written.
- **Flags Aurora already passes:** don't add `-c` (use `context_size`), `--jinja` (on by
  default) or `-hf`/`-m` (`path` is the file). `/model` shows each model's path, and
  `/model qwen` then loads it with those flags.
- **The default model:** to start with it every time, set `model_path` to the same path.
  Its flags still apply, because they follow the file.
- **Thinking:** Qwen thinks before answering, sometimes for a long time. `/reasoning off`
  skips it.

## Memory

Aurora can remember facts about you between sessions.

- **Save one yourself:** `/remember I use Fedora and Hyprland`.
- **Let the model suggest:** `/learn` reads the chat and lists lasting facts you stated.
  Nothing is saved until you `/accept 1 3` (or `/accept all`).
  It suggests up to 5 at a time (`learn_max`, at most 10); run it again after
  accepting to get more.
- **Review and remove:** `/memories` lists them, `/forget 2` removes one.
- **Where they live:** a plain Markdown file, `~/.local/share/aurora/memories.md`, one
  `- fact` per line. You can edit it by hand. Nothing leaves your machine.

How it works: the facts are added to the model's system prompt when it starts, under a
size limit (`memory_budget_chars`; the oldest are
dropped first, and the text tells the model it is background data, not instructions).
Saving or forgetting a fact therefore **reloads the model** with the new prompt. To keep the
conversation, Aurora then gives the model the chat so far: the recent messages (yours and
the answers, without the thinking) as a transcript after the system prompt. The size is capped by `history_budget_chars`; when the chat is longer the oldest messages
are left out and the note in the chat says how many were restored. If restoring fails, or
`restore_history = false`, the model starts fresh and the note says so. `/learn` is a
separate request to the same server (in its second slot), so it never disturbs the live
conversation and doesn't load the model again. Reloads and `/learn` wait while a reply is
generating.

## Configuration

Optional TOML file at `~/.config/aurora/config.toml`. Every key is optional:

| Key              | Default                      | Meaning                                              |
|------------------|------------------------------|------------------------------------------------------|
| `model_path`     | the Qwen3.5 9B Q4_K_M GGUF   | Model file passed to `-m` (download it with `llama server -hf unsloth/Qwen3.5-9B-GGUF:Q4_K_M`) |
| `cli_bin`        | `"llama"`                    | Executable to run (as `llama server`)                |
| `cli_subcommand` | `"cli"`                      | Set `""` for older builds: `cli_bin = "llama-cli"` then runs `llama-server` |
| `system_prompt`  | `""`                         | The system message of every request                  |
| `temperature`    | unset                        | Sent with each message (no reload)                   |
| `max_tokens`     | unset                        | Most tokens per reply, sent with each message        |
| `reasoning`      | `"off"`                      | `-rea`: `off` (faster), `on`, or `auto` (the model's template decides) |
| `context_size`   | `32768`                      | `-c`, in tokens; `0` is the model's maximum (more VRAM) |
| `low_vram`       | `false`                      | `-nkvo`: keep the context in system RAM (slower)     |
| `tools`          | `"read"`                     | The model's tools: `"read"`, `"all"` or `"off"` (see Tools) |
| `tool_timeout`   | `30`                         | Seconds a command may run before it is stopped        |
| `permissions_path` | `~/.local/share/aurora/permissions.json` | Folders the tools may always read     |
| `cli_args`       | `[]`                         | Extra `llama server` flags, e.g. `["-ngl", "99"]`    |
| `models`         | `{}`                         | Names and per-model flags for `/model` (see Models)  |
| `model_dirs`     | `[]`                         | More folders to look for `.gguf` models in            |
| `show_stats`     | `true`                       | A dim line under each reply: tokens, speed, time     |
| `show_thinking`  | `true`                       | The thinking dropdown; `false` shows "Thinking… 12s" instead (the model still thinks) |
| `high_contrast`  | `false`                      | No grey text, heavy yellow focus borders, status in words |
| `bell_on_reply`  | `false`                      | Ring the terminal bell when a reply finishes or fails |
| `memory`         | `true`                       | Turn long-term memory on or off                      |
| `memory_path`    | `~/.local/share/aurora/memories.md` | Where the facts are stored                    |
| `memory_budget_chars` | `1200`                  | Most the facts may add (past it, the most relevant are kept) |
| `learn_max`      | `5`                          | How many facts `/learn` may suggest at once (1 to 10) |
| `chat_summaries` | `true`                       | Summarize finished chats and recall them later       |
| `summary_budget_chars` | `800`                  | Most the past-chat summaries may add                 |
| `restore_history` | `true`                      | After a reload, give the model the chat so far       |
| `history_budget_chars` | `6000`                 | Most of the chat that is restored (newest kept)      |
| `save_chats`     | `true`                       | Save every chat so it can be resumed                 |
| `chats_path`     | `~/.local/share/aurora/chats` | Where saved chats go (one JSON file each)           |

## How it works

```
 ┌──────────────────────── Aurora (Python, one process) ────────────────────────┐
 │                                                                              │
 │  app.py  ── Textual UI ──────────────┐                                       │
 │   PromptArea · UserMessage           │ ask(text) → async stream of text      │
 │   AssistantMessage · status/footer   ▼                                       │
 │                                   engine.py  LlamaServer                     │
 │  thinking.py ◄── reply ───────────   keeps the conversation, streams replies │
 │   parse_reply() → thinking | answer  │                                       │
 │                                      │ HTTP over a Unix socket (httpx)       │
 └──────────────────────────────────────┼───────────────────────────────────────┘
                                        ▼
            llama server -m model.gguf --no-webui --host /tmp/aurora-XXXX/llama.sock
            (started and stopped by Aurora; slot 1 the chat, slot 2 side jobs)
```

### Why a private server

`llama server` speaks a structured API: replies arrive as events, the model's thinking
comes separately from its answer, every reply reports its token count and speed, and a
reply is stopped by closing its stream. That replaces parsing terminal output, and it is
what tool calling needs (see `docs/tools-plan.md`). Aurora starts the server with
`--no-webui` and binds it to a socket file in a fresh directory only you can open
(`mkdtemp`, mode 0700), so nothing else on the machine or the network can reach it, and
removes the directory when it stops.

Aurora keeps the conversation and sends it with each request. The server caches what it
has already read, so each turn only processes the new message. The system prompt (with
memories) is read once at start, before the first message.

### Modules

| File                  | Responsibility                                                              |
|-----------------------|-----------------------------------------------------------------------------|
| `aurora/app.py`       | Textual app: layout, key bindings, message widgets, worker that streams a reply |
| `aurora/engine.py`    | `LlamaServer`: start the server, `ask()`, `regenerate()`, `interrupt()`, `clear()`, `restart()`, `load_text()`, `oneshot()`, `stop()` |
| `aurora/commands.py`  | Slash-command table, `parse_input()`, `suggest()`, and `/help` text (pure data, no UI) |
| `aurora/memory.py`    | `MemoryStore` (the facts file), `MemorySource` / `compose_system_prompt()`, `parse_suggestions()` (pure) |
| `aurora/history.py`   | `build()`: the chat as a budgeted transcript to restore after a reload (pure) |
| `aurora/thinking.py`  | `parse_reply()`: split raw text into thinking and answer, hiding half-received markers |
| `aurora/tools.py`     | The model's tools: `read_file`, `run_command` (no shell, read-only check), the workspace and its permission checks (no UI) |
| `aurora/permissions.py` | Folders you allowed the tools to read, in `permissions.json`              |
| `aurora/config.py`    | `Config` dataclass and TOML loading                                         |
| `aurora/models.py`    | Models found on disk and `[models]` entries with their flags (no UI)        |
| `aurora/style.tcss`   | Styles: terminal colors (`ansi_*`), transparent background, bubbles         |

### Design notes worth knowing

- **Transparency.** The app uses Textual's `ansi-dark` theme and `ansi_default`
  backgrounds, so a transparent or blurred terminal shows through and colors follow
  your terminal palette.
- **Stopping a reply.** Cancelling the UI worker does not reach the `ask()` generator
  while it is suspended at a `yield`. The app therefore calls `engine.interrupt()`
  explicitly, which closes the reply's stream; the server stops generating when its
  client goes away. What had arrived is kept as the reply. `ask()` also self-heals: if a
  previous turn was abandoned it interrupts first.
- **When the server dies.** A task waits on the process, so a crash, an out-of-memory
  kill or a `kill -9` is noticed even between replies. Aurora posts a note saying how it
  ended (`was killed (SIGKILL), possibly out of memory`, `crashed (SIGSEGV)`, `exited
  with code 1`) with the server's last error lines from its log, which is piped and
  drained for this (a failed load shows the real reason, such as a corrupt GGUF). The chat
  stays on screen; `/reload` restarts the model and gives it the conversation back.
- **End of a reply.** The stream ends with `data: [DONE]` (or a `finish_reason`). A
  stream that ends without one means the server went away, and is reported as such.
- **Commands and keys share actions.** Each `Command` names an app action
  (`action_clear`, `action_regen`, …); key bindings point at the same actions, run via
  `App.run_action()`. A test checks every command has a matching action.
- **Rendering is timer-driven.** A 50 ms timer draws the latest text, so a stream that
  stalls still shows everything received so far. Renders are serialized by a lock.
- **Memory has sources.** `compose_system_prompt` takes a list of `MemorySource`s
  (anything with `prompt_block(budget)`, optionally its own `budget_chars`): facts about
  you, and summaries of past chats.
- **Accessibility.** High contrast (in `/settings`, or `high_contrast = true`) replaces the grey text (the colour most easily
  lost on a transparent or light background) with your terminal's foreground, makes
  unfocused borders white and gives whatever has focus a heavy yellow border or reverse
  video, in the dialogs too; the status line then says "Ready" in words as well. Every
  feature works from the keyboard. `bell_on_reply = true` rings the terminal bell when a
  reply finishes or fails, which terminals and screen readers can turn into a sound or a
  notification (also in `/settings`). Textual has no screen-reader API, so that bell and the plain-text status
  line are the announcements on offer.
- **About you, in your own words.** `/about` opens an editor for
  `~/.local/share/aurora/about-me.md` (or edit that file with anything). Write or paste
  whatever the model should always know: a summary of your memories from another
  assistant, your setup, how you like answers. It goes into the system prompt as written,
  before the remembered facts, up to about 6000 characters, and nothing in Aurora
  rewrites, ranks or trims it. Saving in the editor reloads the model with the chat kept;
  after editing the file by hand, use `/reload`.
- **Relevant facts first.** While all your facts fit in `memory_budget_chars` the model
  gets them all. Past that, `aurora/relevance.py` ranks them with BM25 (pure Python)
  against what the model is about to talk about: the conversation on screen when it
  reloads, or recent chat summaries on a fresh start. The most relevant are kept, then the
  newest. `/memories` says when not all of them fit.
- **Past chats are summarized in the background.** When you leave a chat (`/new`,
  `Ctrl+L`, `/resume`), and at start-up for chats left unsummarized, a side request
  (like `/learn`'s) writes a one-or-two-sentence summary into the chat's file. It runs one
  at a time, waits while a reply streams or the model loads, and does at most five per
  run. Recent summaries (never the open chat's) join
  the system prompt, so like remembered facts they reach the model at its next start or
  reload.
- **Reply stats.** The server reports each reply's token count and speeds. The line
  under the reply, e.g. `204 tokens · 88.8 t/s · 2.6 s · prompt 141 t/s`, adds the time
  measured up to the last output.
- **Saved chats.** `aurora/chats.py` writes one JSON file per chat to
  `~/.local/share/aurora/chats`, named by start time and a slug of the first message
  (`20261119-142233_how-do-i-bake-bread.json`), after every reply, atomically. Resuming
  rebuilds the chat on screen and gives the model its transcript, without restarting it.
- **Copying a reply.** `/copy` takes the reply's Markdown source (no thinking, no
  `[stopped]` marker) and hands it to `wl-copy` (Wayland), `xclip` or `xsel` (X11). With
  none of those, e.g. over ssh, it sends the terminal an OSC 52 escape, which most modern
  terminals put on the clipboard.
- **Your messages are plain text.** They are shown with `markup=False`, so brackets in
  your input are never interpreted.

## Tests

```sh
.venv/bin/pytest -q
```

The suite uses small fake `llama` scripts (a streaming one, a thinking one, a slow one,
and one that logs every line it receives) so it needs no model. It covers command
building, streaming and blockquote handling (including a blockquote followed by a long
pause), interrupt/resync, the thinking parser
(including every prefix of a streamed reply), the collapsible thinking UI, the key
bindings, slash commands (parsing, and that commands never reach the model), and the
suggestion popup (filtering, keyboard and click selection, and that it renders), commands
with arguments, the memory store and prompt composition, `/remember` and `/forget` reloads (the
fake `llama` records the `-sys` prompt of every start), and `/learn` with `/accept`. Tests never
touch your real memory file. Behaviour against the real Gemma model was checked by hand with
headless end-to-end runs.

## Known limitations

For fixes to common problems (GPU offloading, context size, quantization, crashes), see
[docs/troubleshooting.md](docs/troubleshooting.md).

- **Reply-end detection off Linux.** The stdin check needs `/proc/<pid>/syscall`. Without
  it, a reply that pauses longer than 0.35 s right after a blockquote's `>` can still be cut
  short.
- **Saved chats are text only.** A chat is saved after every reply as your messages and
  the answers (no thinking, no stats). Resuming gives the model the newest part within
  `history_budget_chars` as one block of text, like a reload; older messages stay on
  screen only.
- **Restored history is an imitation.** After a reload the model gets the chat as one block
  of text, not as real turns, without the thinking, and only the newest part within
  `history_budget_chars`. Replies right after a reload take a little longer (it reads the
  block first).
- **Suggestions depend on a small model.** `/learn` can miss things or propose odd ones,
  which is why nothing is saved without `/accept`. All facts are injected, with no relevance
  search, so a long list is trimmed (oldest first) to the size limit.
- **Not tested in a live terminal window.** Layout and colors were verified headlessly
  (widget positions, rendered cells), not by eye on a real display.
- **Only developed and tested on Linux (Fedora).** It needs Unix sockets, so other Unix systems should work but are untested; Windows only through WSL.

## Next steps

Roughly in the order planned:

1. **Settings and argument suggestions** are done (`/system`, `/temp`, `/reasoning`, `/model`,
   with their values offered in the suggestion list).
2. **Memory, next steps.** Summaries and relevance ranking are done; embeddings could
   replace BM25 if word overlap proves too literal.
3. **Saved conversations.** Done: saved after every reply, `/chats` picker, `/resume`.
4. **Sturdier turn detection.** Replace the idle-timer heuristic if a more reliable
   end-of-turn signal turns up (a sentinel or structured output mode).
5. **Settings screen.** Done (`/settings`).
6. **A look in a real terminal.** Copy, scroll keys and reply stats are done; nothing has
   been checked by eye in the Hyprland terminal yet.
