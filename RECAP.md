# Aurora: session recap

Status as of 2026-11-11. Branch `master`, 6 commits, 16 tests passing.
See `README.md` for architecture, config and the full roadmap.

## Where things stand

Aurora is a Textual TUI that drives `llama cli` (not `llama serve`) over a pty.
It runs your Gemma 4 E4B Q4_K_M model and was checked end to end against the real
model, headlessly. It has not been looked at by eye in a real terminal yet.

```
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

## Decisions and notes to remember

- The status text "Loading Aurora…" / "● · Aurora" was changed by the user on purpose.
  It was accidentally included in commit `7aac45f` (the thinking commit) because
  `git add aurora` staged it. After the first reply the status switches to
  "● ready · <model>", so the two styles are inconsistent. **Open question:** pick one
  style for the whole session.
- `command.txt` (the user's scratch note with the `llama cli` command) is untracked.
  **Open question:** commit it, or add it to `.gitignore`.
- Commit convention requested: keep commands, design and text changes as separate
  commits.

## Next steps

1. **Slash commands** (`/clear`, `/stop`, `/quit`, `/help`, later `/system`, `/temp`,
   `/model`). Share one action registry with the key bindings.
2. **Memory** (the bigger task). Decide before coding, ideally in plan mode:
   - what to store: facts about the user, past conversations, or both;
   - saving: model-extracted automatically, or only on request;
   - storage and recall: plain files or SQLite; keyword search or embeddings;
   - injection: `llama cli` cannot take extra context mid-chat, so most likely via the
     system prompt at startup, or by restarting the process with an updated prompt.
3. **Saved conversations** with a picker.
4. **Sturdier turn detection.** Known weakness: a reply with a Markdown blockquote can
   be cut short if the model pauses over 0.35 s right after the `>`.
5. **In-app settings** (system prompt, temperature, reasoning).
6. **Polish and a real-terminal pass:** timing/token stats, copy last reply, scroll keys,
   and a visual check in the Hyprland terminal.

## How to resume

```sh
cd ~/projects/aurora
.venv/bin/aurora        # run the app
.venv/bin/pytest -q     # run the tests (no model needed)
```
