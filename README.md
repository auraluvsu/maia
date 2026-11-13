# Aurora

A terminal chat UI for a local model. Aurora wraps `llama cli` (llama.cpp) in a
[Textual](https://textual.textualize.io/) interface: streaming replies rendered as
Markdown, collapsible "thinking" blocks, and a transparent, terminal-native look.

It was built around `unsloth/gemma-4-E4B-it-GGUF` (Q4_K_M) on Fedora + Hyprland,
but any GGUF that `llama cli` can run should work.

## Quick start

```sh
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/aurora
```

Requires Python 3.11+ and the `llama` binary on your `PATH` (`llama cli -m <model>`
must work on its own). Aurora starts `llama cli` itself, so don't run one alongside it.

## Keys

The footer only shows the command-palette hint (`^p`), to keep the screen clean.
The keys below still work, and `/help` lists them too.

| Key        | Action                                      |
|------------|---------------------------------------------|
| `Enter`    | Send message                                |
| `Ctrl+J`   | Newline in the message box                  |
| `Ctrl+Q`   | Stop the reply that is currently generating |
| `Ctrl+L`   | Clear the chat and the model's history      |
| `Ctrl+C`   | Quit                                        |

## Slash commands

Type these into the message box, like you would with Claude Code. They are handled by
Aurora and are **never sent to the model**. They also work while the model is loading
or generating.

| Command         | Does                                              | Shortcut |
|-----------------|---------------------------------------------------|----------|
| `/help`         | Print this list in the chat                       |          |
| `/clear`        | Clear the chat and the model's memory of it       | `Ctrl+L` |
| `/stop`         | Stop the reply that is generating                 | `Ctrl+Q` |
| `/regen`        | Replace the last reply with a freshly generated one |        |
| `/quit`, `/exit`| Quit Aurora                                       | `Ctrl+C` |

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

  The list only appears for a lone `/word`: ordinary text, `//` escapes and commands
  with arguments never open it, and it closes once what you typed is already complete.
  Aliases show up when you type their prefix (`/ex` offers `/exit`).
- An unknown command (`/bogus`) shows a warning and is swallowed. Without that,
  `llama cli` hands it to the model as ordinary text.
- Commands take no arguments yet; `/clear now` is refused instead of guessed at.
- Paths and other non-commands are fine: `/etc/hosts what is this?` is a normal message.
- To send a message that is *exactly* a command word, start it with `//`: `//clear`
  sends the text `/clear`.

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
| `aurora/engine.py`    | `LlamaCli`: spawn under a pty, wait for the prompt, `ask()`, `interrupt()`, `clear()`, `stop()` |
| `aurora/commands.py`  | Slash-command table, `parse_input()`, `suggest()`, and `/help` text (pure data, no UI) |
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
- **End-of-reply detection.** A turn is over when the output ends with `\n\n> ` and
  then goes quiet for 0.35 s (`IDLE` in `engine.py`).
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
- **Your messages are plain text.** They are shown with `markup=False`, so brackets in
  your input are never interpreted.

## Tests

```sh
.venv/bin/pytest -q
```

The suite uses small fake `llama` scripts (a streaming one, a thinking one, a slow one,
and one that logs every line it receives) so it needs no model. It covers command
building, streaming and blockquote handling, interrupt/resync, the thinking parser
(including every prefix of a streamed reply), the collapsible thinking UI, the key
bindings, slash commands (parsing, and that commands never reach the model), and the
suggestion popup (filtering, keyboard and click selection, and that it renders). Behaviour against the real Gemma model
was checked by hand with headless end-to-end runs.

## Known limitations

- **Reply-end detection can cut a reply short.** A reply containing a Markdown
  blockquote (`\n\n> …`) is only mis-detected if the model pauses longer than 0.35 s
  right after the `>`. Fast blockquotes are handled (tested), slow ones are not.
- **One conversation, in memory.** History lives inside the `llama cli` process and is
  gone when Aurora quits.
- **Not tested in a live terminal window.** Layout and colors were verified headlessly
  (widget positions, rendered cells), not by eye on a real display.
- **Only developed and tested on Linux (Fedora).** It uses Python's `pty`, so other Unix systems may work but are untested.

## Next steps

Roughly in the order planned:

1. **More slash commands.** The registry and `/help`, `/clear`, `/stop`, `/regen`,
   `/quit` are done. Next are commands that take arguments (`/system`, `/temp`,
   `/reasoning`, `/model`). Those change `llama cli` start-up flags, so they need an
   engine restart that keeps the chat on screen. The suggestion list while typing `/`
   is done; argument commands will need it to suggest argument values too.
2. **Memory.** Let Aurora remember things across sessions. Open design questions:
   what to store (facts about you, past conversations, or both), how memories are
   saved (model-extracted automatically or only on request), and how they are stored
   and recalled (plain files or SQLite; keyword search or embeddings). Because
   `llama cli` cannot be given extra context mid-conversation, recalled memories would
   most likely be injected through the system prompt at startup or by restarting the
   process with an updated prompt.
3. **Saved conversations.** Persist and reload chats, with a simple picker.
4. **Sturdier turn detection.** Replace the idle-timer heuristic if a more reliable
   end-of-turn signal turns up (a sentinel or structured output mode).
5. **Settings from inside the app.** Edit system prompt, temperature and reasoning
   without restarting.
6. **Polish.** Per-reply timing and token stats, copy-last-reply, scroll shortcuts,
   and a look at the interface in a real terminal.
