# Aurora: session recap

> **Historical.** This describes the terminal app, which the window replaced in December 2026.
> See the README for how Aurora works now.

Status as of 2026-11-15. Branch `master`, slash commands, suggestions and memory done, 108 tests passing.
See `README.md` for architecture, config and the full roadmap.

## Where things stand

Aurora is a Textual TUI over a private `llama server` (since #35; it drove `llama cli` over a
pty before, which the findings below describe). See "Engine on llama server" below.
It runs your Gemma 4 E4B Q4_K_M model and was checked end to end against the real
model, headlessly. It has not been looked at by eye in a real terminal yet.

```
(newest first at the top of `git log`; the memory work is the last four commits before the docs:
 memory store, commands with arguments, /remember /memories /forget, /learn /accept)
ebabe58 Move the suggestion highlight with Ctrl+K / Ctrl+J as well
f6e7f7f Add slash commands: /help /clear /stop /regen /quit
c6d5ee3 Render streamed replies on a timer so stalled streams still draw
29b8f85 Add session recap
0277879 fix: aurora status message            (yours)
ad357dc Add README with architecture, config and next steps
7652265 Chat layout: your messages right, model replies left
8c70473 Transparent terminal-native design with centered status
1613ae4 Rebind shortcuts: Ctrl+C quits, Ctrl+Q stops, Ctrl+L clears
7aac45f Show model thinking in a collapsible block
68d81dd Add Aurora, a Textual TUI that drives llama cli
```

## What was built, and key findings

- **Backend choice.** Started with an HTTP client for `llama serve`; switched to
  driving `llama cli --simple-io` in a pty because that is what was wanted. The `llama`
  binary lives at `~/.local/bin/llama` with subcommands `serve` and `cli`.
- **Turn protocol.** `llama cli` prints `> ` when ready; a reply ends with `\n\n> `.
  Turn end is detected as that marker plus 0.35 s of silence, confirmed by checking that
  `llama cli`'s main thread is blocked reading stdin (`/proc/<pid>/syscall`, issue #1).
- **Stop bug (fixed).** Cancelling the UI worker never reached the `ask()` generator
  while suspended at a `yield`, so the model kept generating into the next turn. Fix:
  explicit `engine.interrupt()` (SIGINT + drain to the next prompt), called by the app.
- **Clear bug (fixed).** Ctrl+L during a reply crashed with `WorkerCancelled`.
- **Crash recovery (#13).** The engine watches `llama cli` exit, records why
  (`describe_exit`) and its last stderr error lines (`error_lines`, ANSI stripped: the log
  is coloured even with `-co off`). The app shows a note and a red status; `/reload`
  restarts and restores the chat. Checked with the real model: `kill -9` mid-reply,
  `/reload` in about 3 s, and it still knew a fact from before the crash.
- **Thinking.** Gemma emits `[Start thinking]` / `[End thinking]`. Shown in a collapsible
  block that stays open while thinking, then collapses to "Thought for Ns".
  `reasoning` defaults to `auto`; `off` hides thinking.
- **Transparency.** `ansi-dark` theme + `ansi_default` backgrounds; 2,999 of 3,000
  rendered cells used the terminal default background.
- **Layout.** User text is a right-aligned plain-text bubble (max 70% width); model
  replies are unboxed Markdown on the left.

## Keys

`Enter` send · `Ctrl+J` newline · `Ctrl+Q` stop · `Ctrl+L` clear · `Ctrl+Y` copy last reply · `Ctrl+C` quit
· `PageUp`/`PageDown`, `Ctrl+Home`/`Ctrl+End` scroll the chat · `Esc` (empty box) focuses the chat
(`ChatLog`: `j`/`k`, `g`/`G`, `[`/`]`, `i` back), #7. Streaming follows only when at the bottom.

Slash commands (typed in the message box, never sent to the model): `/help`, `/clear`,
`/stop`, `/regen`, `/copy`, `/reload`, `/system`, `/temp`, `/reasoning`, `/model`, `/settings` (#12:
`SettingsScreen`; Save uses `config.update_config_file`, which edits keys in place and verifies), `/remember`, `/memories`, `/forget`, `/learn`, `/accept`, `/quit` (alias `/exit`). `//text` sends a literal leading slash.
Typing `/` opens a suggestion list: `↑`/`↓` or `Ctrl+K`/`Ctrl+J` (vim-style) choose, `Tab` complete,
`Enter` run, `Esc` close. After a command and a space it offers argument values (#10): static
ones from `Command.values`, state-dependent ones from `AuroraApp.argument_values`. For a value,
`Enter` fills it in before running it.
The footer only shows the `^p palette` hint; shortcuts are listed by `/help`.

## Decisions and notes to remember

- The status line is now "● · Aurora" in every state (the user's own `fix: aurora status
  message` commit made the post-reply status match). The earlier inconsistency is settled.
- `command.txt` (the scratch note with the `llama cli` command) no longer exists in the
  repo. It was deleted outside this session, so that question is closed.
- Commit convention requested: keep separate concerns in separate commits (commands,
  design, text, docs).
- **`llama cli` treats input that starts with `/exit`, `/clear`, `/regen`, `/read` or
  `/glob` as its own command** (even `/exit now please`). `encode_prompt` therefore pads a
  leading `/` with a space. Verified against the real model.
- Unknown `/foo` is sent to the model as text by `llama cli`, so Aurora intercepts it.
- `//word` is the escape for sending a literal leading slash.
- A flaky test was fixed by making it deterministic (the fake model now parks until
  released), and a real display bug was fixed (stalled streams were not redrawn).

## Memory (done: facts about you)

- Facts live in `~/.local/share/aurora/memories.md` (plain Markdown, editable by hand).
- `/remember <fact>`, `/memories`, `/forget <n>`; `/learn` asks a one-shot `llama cli` for
  candidate facts and `/accept 1 3|all` saves the ones you pick. Nothing is saved unasked.
- Facts reach the model through the system prompt (`compose_system_prompt`, size-capped).
  Changing them reloads `llama cli`. The chat stays on screen and is given back to the model
  through `/read` (see `aurora/history.py`, `restore_history`, `history_budget_chars`).
- Checked against the real model: after `/remember` mid-chat it still knew the dog's name and
  colour from before the reload, and the new fact.
- Checked against the real model headlessly: it used a remembered fact after a reload and in
  a new session, and `/learn` produced sensible suggestions in about 7 s.
- Accessibility (#14): `high_contrast` adds the `-high-contrast` class to the App (CSS at the end of
  `style.tcss`, reaches modals), `_ready_status()` says "Ready" in it; `bell_on_reply` rings `App.bell()`.
- `about-me.md` (#28): free-form Markdown about the user, `AboutSource`, passed verbatim first in the
  memory block; `/about` edits it in the app (`AboutScreen`). Made for users who won't edit TOML.
- Past chats are a second `MemorySource` (#4): `ChatSummarySource` reads summaries stored in
  chat files; `_summarize_pending` writes them with a one-shot (`SUMMARY_PROMPT`) when you
  leave a chat and at start-up. Checked with the real model: summary in about 8 s, recalled
  after a reload.

## Engine on llama server (#35)

- `LlamaServer` starts `llama server --no-webui --host <socket>` in a `mkdtemp` folder (0700),
  `-np 2 -kvu` (chat + one side job share one context pool), `-c` from `context_size` (32768;
  `0` = model max), `-nkvo` with `low_vram`. Talks HTTP over the socket with httpx.
- Measured (Gemma 4 E4B Q4_K_M, RTX 5060): weights 2884 MiB on GPU, KV 16 KiB/token (4 global
  layers) + 40 MiB sliding window. Old default (model max 131072) was ~5.2 GB; 32768 is ~3.6-3.9 GB.
- Aurora keeps `messages`; history after reload/resume goes after the system prompt; the system
  prompt is primed at start (a 1-token request) so it is cached. Thinking arrives as
  `reasoning_content` and is wrapped in the old `[Start thinking]` markers for `thinking.py`.
- Stop = close the stream (the server cancels). A stream without `[DONE]` = server gone.
- Temperature and max tokens go per request: no reload. Side jobs use the second slot: no
  second model load. Tests use `tests/fake_server.py` (Unix-socket HTTP fake); suite much faster.
- Tool calling (#36-#39) builds on this; plan in `docs/tools-plan.md`.

## Tools (#36)

- `aurora/tools.py`: `read_file` and `run_command`. No shell: `shlex` words, pipes wired by hand,
  `why_not_read_only` checks names and flags (sed -i/w/e, find -exec/-delete, fd -x, rg --pre,
  sort -o, tree -o, uniq out, git outside a read-only list). `Workspace` resolves paths (symlinks,
  `..`) and asks via a callback when one leaves the project folder (cwd at start).
- `aurora/permissions.py`: `permissions.json`, folders granted with "always". Tests redirect it.
- Engine: `tools` + `tool_runner`; yields `ToolCall`/`ToolDone`; 10 rounds, last without tools;
  `_finish_turn` keeps the message list valid when stopped. Fake server: `tool NAME {json}`, `loop`.
- App: tool lines (Collapsible `.tool`), `PermissionScreen` (o/a/n), `/tools`, `/permissions`,
  Tools in `/settings`; tool lines saved in chat JSON (`tools` per message) and restored on resume.
- Real model: answered dependency, code-search and git questions with tools in 5-18 s.

## Next steps

1. **Commands that change start-up flags** (#2): done. Session-only (`cfg_defaults` keeps the
   loaded values for `default`); `[models]` in the config names models for `/model`.
2. **Memory, next:** relevance is done (#5: `aurora/relevance.py`, BM25; `FactsSource(query=...)`
   ranks only when facts overflow; query = chat on screen, else recent summaries).
3. **Saved conversations** (#3): done. `aurora/chats.py` (`ChatStore`, JSON per chat), saved after
   every reply (`_save_chat`), `/new` alias of `/clear`, `/resume <id>` (clear + `/read`, no
   restart), `/chats` picker (`ChatPicker`). Tests use a temp folder (conftest), like memories.
4. **Sturdier turn detection.** Done for Linux (#1): a pause after a blockquote's `>` no
   longer ends the turn. Elsewhere timing alone still decides.
5. **Polish and a real-terminal pass:** copy (#8), scroll keys (#7) and reply stats (#9: `llama cli`'s
   speed line is parsed, `Timings`/`last_times` in the engine, `format_stats` in the app) are done.
   Still to do: a visual check in the Hyprland terminal (nothing has been looked at by eye yet).

Docs: `docs/troubleshooting.md` (#15) is the user-facing guide; keep its flags in step with
`llama server --help` when llama.cpp is updated.

## How to resume

```sh
cd ~/projects/aurora
.venv/bin/aurora        # run the app
.venv/bin/pytest -q     # run the tests (no model needed)
```
