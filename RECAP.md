# Aurora: session recap

Status as of 2026-11-13. Branch `master`, slash commands and suggestions done, 58 tests passing.
See `README.md` for architecture, config and the full roadmap.

## Where things stand

Aurora is a Textual TUI that drives `llama cli` (not `llama serve`) over a pty.
It runs your Gemma 4 E4B Q4_K_M model and was checked end to end against the real
model, headlessly. It has not been looked at by eye in a real terminal yet.

```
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
  Turn end is detected as that marker plus 0.35 s of silence.
- **Stop bug (fixed).** Cancelling the UI worker never reached the `ask()` generator
  while suspended at a `yield`, so the model kept generating into the next turn. Fix:
  explicit `engine.interrupt()` (SIGINT + drain to the next prompt), called by the app.
- **Clear bug (fixed).** Ctrl+L during a reply crashed with `WorkerCancelled`.
- **Thinking.** Gemma emits `[Start thinking]` / `[End thinking]`. Shown in a collapsible
  block that stays open while thinking, then collapses to "Thought for Ns".
  `reasoning` defaults to `auto`; `off` hides thinking.
- **Transparency.** `ansi-dark` theme + `ansi_default` backgrounds; 2,999 of 3,000
  rendered cells used the terminal default background.
- **Layout.** User text is a right-aligned plain-text bubble (max 70% width); model
  replies are unboxed Markdown on the left.

## Keys

`Enter` send · `Ctrl+J` newline · `Ctrl+Q` stop · `Ctrl+L` clear · `Ctrl+C` quit

Slash commands (typed in the message box, never sent to the model): `/help`, `/clear`,
`/stop`, `/regen`, `/quit` (alias `/exit`). `//text` sends a literal leading slash.
Typing `/` opens a suggestion list: `↑`/`↓` or `Ctrl+K`/`Ctrl+J` (vim-style) choose, `Tab` complete,
`Enter` run, `Esc` close.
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

## Next steps

1. **Commands with arguments** (`/system`, `/temp`, `/reasoning`, `/model`). They change
   `llama cli` start-up flags, so they need an engine restart that keeps the chat visible.
   (The suggestion list while typing `/` is done; it would need to suggest values too.)
2. **Memory** (the bigger task). Decide before coding, ideally in plan mode:
   - what to store: facts about the user, past conversations, or both;
   - saving: model-extracted automatically, or only on request;
   - storage and recall: plain files or SQLite; keyword search or embeddings;
   - injection: `llama cli` cannot take extra context mid-chat, so most likely via the
     system prompt at startup, or by restarting the process with an updated prompt.
     The same restart mechanism would serve the argument commands above.
3. **Saved conversations** with a picker.
4. **Sturdier turn detection.** Known weakness: a reply with a Markdown blockquote can
   be cut short if the model pauses over 0.35 s right after the `>`.
5. **Polish and a real-terminal pass:** timing/token stats, copy last reply, scroll keys,
   and a visual check in the Hyprland terminal.

## How to resume

```sh
cd ~/projects/aurora
.venv/bin/aurora        # run the app
.venv/bin/pytest -q     # run the tests (no model needed)
```
