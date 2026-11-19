# Aurora

A terminal chat UI for a local model. Aurora wraps `llama cli` (llama.cpp) in a
[Textual](https://textual.textualize.io/) interface: streaming replies rendered as
Markdown, collapsible "thinking" blocks, and a transparent, terminal-native look.

It was built around `unsloth/gemma-4-E4B-it-GGUF` (Q4_K_M) on Fedora + Hyprland,
but any GGUF that `llama cli` can run should work.

Something not working, slow, or out of memory? See the
[troubleshooting guide](docs/troubleshooting.md).

## Quick start

```sh
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/aurora
```

Requires Python 3.11+ and the `llama` binary on your `PATH` (`llama cli -m <model>`
must work on its own). Aurora starts `llama cli` itself, so don't run one alongside it.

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
| `/copy`         | Copy the last reply's Markdown to the clipboard   | `Ctrl+Y` |
| `/reload`       | Restart the model, keeping the chat (e.g. after a crash) |   |
| `/system [text]` | Show or replace the system prompt                |          |
| `/temp [0-2]`   | Show or set the temperature                       |          |
| `/reasoning [auto\|on\|off]` | Show or set whether the model thinks first |    |
| `/model [name\|path]` | Show or switch the model (`[models]` names or a `.gguf` path) | |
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
- An unknown command (`/bogus`) shows a warning and is swallowed. Without that,
  `llama cli` hands it to the model as ordinary text.
- Only commands that show an argument hint above take arguments; the rest refuse them
  (`/clear now` is refused instead of guessed at). Tab or Enter on a command that needs
  arguments completes it with a trailing space instead of running it bare.
- Paths and other non-commands are fine: `/etc/hosts what is this?` is a normal message.
- To send a message that is *exactly* a command word, start it with `//`: `//clear`
  sends the text `/clear`.

## Memory

Aurora can remember facts about you between sessions.

- **Save one yourself:** `/remember I use Fedora and Hyprland`.
- **Let the model suggest:** `/learn` reads the chat and lists lasting facts you stated.
  Nothing is saved until you `/accept 1 3` (or `/accept all`).
- **Review and remove:** `/memories` lists them, `/forget 2` removes one.
- **Where they live:** a plain Markdown file, `~/.local/share/aurora/memories.md`, one
  `- fact` per line. You can edit it by hand. Nothing leaves your machine.

How it works: `llama cli` cannot be handed extra context mid-chat, so the facts are added to
its system prompt when it starts, under a size limit (`memory_budget_chars`; the oldest are
dropped first, and the text tells the model it is background data, not instructions).
Saving or forgetting a fact therefore **reloads the model** with the new prompt. To keep the
conversation, Aurora then gives the model the chat so far: it writes the recent messages
(yours and the answers, without the thinking) to a temporary file and loads it with
`llama cli`'s built-in `/read`, which adds text to the context without generating a reply.
The size is capped by `history_budget_chars`; when the chat is longer the oldest messages
are left out and the note in the chat says how many were restored. If restoring fails, or
`restore_history = false`, the model starts fresh and the note says so. `/learn` runs in a
separate one-shot `llama cli`, so it never disturbs the live conversation, but it loads the
model a second time and takes a few seconds. Reloads and `/learn` wait while a reply is
generating.

## Configuration

Optional TOML file at `~/.config/aurora/config.toml`. Every key is optional:

| Key              | Default                      | Meaning                                              |
|------------------|------------------------------|------------------------------------------------------|
| `model_path`     | the Gemma 4 E4B Q4_K_M GGUF  | Model file passed to `-m`                            |
| `cli_bin`        | `"llama"`                    | Executable to run                                    |
| `cli_subcommand` | `"cli"`                      | Subcommand (set `""` to call `llama-cli` directly)   |
| `system_prompt`  | `""`                         | Passed as `-sys`                                     |
| `temperature`    | unset                        | Passed as `--temp`                                   |
| `max_tokens`     | unset                        | Passed as `-n`                                       |
| `reasoning`      | `"auto"`                     | `-rea`: `auto`, `on`, or `off` (hide thinking)       |
| `cli_args`       | `[]`                         | Extra flags, e.g. `["-c", "8192", "-ngl", "99"]`     |
| `models`         | `{}`                         | Names for `/model`: `[models]` then `small = "~/m/small.gguf"` |
| `show_stats`     | `true`                       | A dim line under each reply: tokens, speed, time     |
| `high_contrast`  | `false`                      | No grey text, heavy yellow focus borders, status in words |
| `bell_on_reply`  | `false`                      | Ring the terminal bell when a reply finishes or fails |
| `memory`         | `true`                       | Turn long-term memory on or off                      |
| `memory_path`    | `~/.local/share/aurora/memories.md` | Where the facts are stored                    |
| `memory_budget_chars` | `1200`                  | Most the facts may add (past it, the most relevant are kept) |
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
 │                                   engine.py  LlamaCli                        │
 │  thinking.py ◄── raw reply ──────   pty + asyncio reader + turn detection    │
 │   parse_reply() → thinking | answer  │                                       │
 │                                      │ stdin/stdout over a pseudo-terminal   │
 └──────────────────────────────────────┼───────────────────────────────────────┘
                                        ▼
                        llama cli -m model.gguf --simple-io ...
                        (keeps the conversation history itself)
```

### Why a pty and not an HTTP server?

Aurora drives the same `llama cli` you would use by hand rather than `llama serve`.
There is no network port and no second protocol. The trade-off is that the "API" is
the CLI's terminal output, so the engine has to parse it (below).

### The `llama cli` protocol (observed with `--simple-io`)

- When it is waiting for input it prints `> ` at the start of a line.
- A reply streams as plain text and finishes with `\n\n> `.
- `/clear` resets history and returns to the prompt. `SIGINT` aborts generation and
  also returns to the prompt.
- With reasoning on, a reply looks like
  `[Start thinking]\n\n…thoughts…\n[End thinking]\n\n…answer…`.
- Multi-line input is sent with a trailing `\` on each line except the last.

### Modules

| File                  | Responsibility                                                              |
|-----------------------|-----------------------------------------------------------------------------|
| `aurora/app.py`       | Textual app: layout, key bindings, message widgets, worker that streams a reply |
| `aurora/engine.py`    | `LlamaCli`: spawn under a pty, wait for the prompt, `ask()`, `interrupt()`, `clear()`, `restart()`, `oneshot()`, `stop()` |
| `aurora/commands.py`  | Slash-command table, `parse_input()`, `suggest()`, and `/help` text (pure data, no UI) |
| `aurora/memory.py`    | `MemoryStore` (the facts file), `MemorySource` / `compose_system_prompt()`, `parse_suggestions()` (pure) |
| `aurora/history.py`   | `build()`: the chat as a budgeted transcript to restore after a reload (pure) |
| `aurora/thinking.py`  | `parse_reply()`: split raw text into thinking and answer, hiding half-received markers |
| `aurora/config.py`    | `Config` dataclass and TOML loading                                         |
| `aurora/style.tcss`   | Styles: terminal colors (`ansi_*`), transparent background, bubbles         |

### Design notes worth knowing

- **Transparency.** The app uses Textual's `ansi-dark` theme and `ansi_default`
  backgrounds, so a transparent or blurred terminal shows through and colors follow
  your terminal palette.
- **Stopping a reply.** Cancelling the UI worker does not reach the `ask()` generator
  while it is suspended at a `yield`. The app therefore calls `engine.interrupt()`
  explicitly, which sends `SIGINT` and drains output to the next prompt. `ask()`
  also self-heals: if a previous turn was abandoned it interrupts first.
- **When `llama cli` dies.** A task waits on the process, so a crash, an out-of-memory
  kill or a `kill -9` is noticed even between replies. Aurora posts a note saying how it
  ended (`was killed (SIGKILL), possibly out of memory`, `crashed (SIGSEGV)`, `exited
  with code 1`) with `llama cli`'s last error lines from stderr, which is piped and
  drained for this (a failed load shows the real reason, such as a corrupt GGUF). The chat
  stays on screen; `/reload` restarts the model and gives it the conversation back.
- **End-of-reply detection.** A turn is over when the output ends with `\n\n> `, then
  goes quiet for 0.35 s (`IDLE` in `engine.py`), and `llama cli` is really waiting for
  input: its main thread is blocked in `read` on stdin, as seen in `/proc/<pid>/syscall`
  (while generating it polls instead). This keeps a reply that pauses right after a
  Markdown blockquote's `>` from being cut short. Where `/proc` can't be read, timing alone
  decides.
- **Commands and keys share actions.** Each `Command` names an app action
  (`action_clear`, `action_regen`, …); key bindings point at the same actions, run via
  `App.run_action()`. A test checks every command has a matching action.
- **A user message can never be a `llama cli` command.** `llama cli` treats any input
  that *starts with* `/exit`, `/clear`, `/regen`, `/read` or `/glob` as its own command
  (verified: `/exit now please` quits it, `/read file` reads a file). `encode_prompt`
  puts a space before a leading `/`, which makes it ordinary text. Only the engine's own
  `clear()` and `regenerate()` send real commands.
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
  `Ctrl+L`, `/resume`), and at start-up for chats left unsummarized, a one-shot `llama cli`
  (like `/learn`'s) writes a one-or-two-sentence summary into the chat's file. It runs one
  at a time, waits while a reply streams or the model loads, and does at most five per
  run. Each one loads the model a second time for a few seconds, so turn
  `chat_summaries` off if memory is tight. Recent summaries (never the open chat's) join
  the system prompt, so like remembered facts they reach the model at its next start or
  reload.
- **Reply stats.** `llama cli` runs with its timings on and ends each reply with
  `[ Prompt: X t/s | Generation: Y t/s ]`. The engine holds that line back while streaming
  (so it never flashes on screen), keeps it out of the reply, and stores the speeds. The
  line under the reply, e.g. `~204 tokens · 88.8 t/s · 2.6 s · prompt 141 t/s`, adds times
  measured up to the last output. The token count is an estimate (speed × time), since
  `llama cli` reports no counts.
- **Saved chats.** `aurora/chats.py` writes one JSON file per chat to
  `~/.local/share/aurora/chats`, named by start time and a slug of the first message
  (`20261119-142233_how-do-i-bake-bread.json`), after every reply, atomically. Resuming
  rebuilds the chat on screen, then sends `llama cli` `/clear` and `/read`s the transcript
  into the running process, so the model is not restarted.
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
- **Only developed and tested on Linux (Fedora).** It uses Python's `pty`, so other Unix systems may work but are untested.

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
