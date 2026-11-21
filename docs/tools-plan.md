# Plan: giving Aurora's model tools

> **Status: done.** Phase 1 was #40, phase 2 #41 (#36). Phase 3 (#37), phase 4 (#38) and
> phase 5 (#39) were the last three PRs. The README's Tools section describes what was built;
> this page is kept as the reasoning behind it.

Goal: let the model **read files**, **run shell commands** and **write or edit code** in the
directory you started Aurora from, with your approval before anything runs or changes.
Web search is out of scope for now.

---

## 1. What tools cost in VRAM

Measured on your RTX 5060 with Gemma 4 E4B Q4_K_M and llama.cpp build 10826:

| Part | VRAM | Notes |
|---|---|---|
| Model weights on the GPU | 2884 MiB | Another 2208 MiB (per-layer embeddings) is memory-mapped in system RAM already |
| Context (KV cache), sliding-window layers | 40 MiB | Fixed, whatever the context size |
| Context (KV cache), global layers | **16 KiB per token** of `-c` | 4 of the model's layers keep the whole context |
| Compute buffer | 110–230 MiB | Grows a little with `-c` |

Aurora doesn't set `-c` today, so `llama cli` uses the model's maximum, **131072 tokens**:

- 2884 (weights) + 2048 (global KV) + 40 (window KV) + 230 (compute) ≈ **5.2 GB**, which is the
  5–5.5 GB you see.
- Most of that is room reserved for a 128k-token conversation you will rarely fill.

| `-c` | Context and compute VRAM | Total, about |
|---|---|---|
| 131072 (today) | ~2.3 GB | 5.2 GB |
| 32768 | ~0.7 GB | **3.6 GB** |
| 16384 | ~0.4 GB | 3.3 GB |
| 8192 | ~0.3 GB | 3.1 GB |

### The tools themselves cost no VRAM

- The tools are ordinary Python code inside Aurora. They run on your **CPU and use system RAM**,
  as Aurora's Python process already does, so the "run tool calls from RAM" part you asked for is
  already how it works.
- The GPU's only part is the model deciding to call a tool and then reading the result.
- What tools do use is **context space**. VRAM for the context is reserved up front for the full
  `-c`, so a fuller context doesn't use more VRAM; it just runs out sooner.

| Tool use | Context tokens | Equivalent VRAM, if it needed new space |
|---|---|---|
| Describing the 6 tools to the model (always present) | ~600–1000 | ~10–16 MiB |
| Reading a 200-line source file | ~2–3k | ~40 MiB |
| Reading a 1000-line file | ~10–15k | ~200 MiB |
| `ls`/`git status`-style command output | ~100–500 | negligible |
| Writing or editing code (the model's own output plus a diff) | ~0.5–3k | ~10–50 MiB |

**Recommendation:**
- Set `-c 32768` as Aurora's default. That's plenty for reading several files, and the whole
  setup drops to **~3.6 GB, about 1.6 GB less than today, with tools included**.
- Aurora caps how much of a tool result reaches the model (for example 8k tokens per result,
  with `read_file` taking line ranges) so one big file can't fill the context.

### If VRAM is still tight: move the context to system RAM

`-nkvo` (`--no-kv-offload`) keeps the KV cache in system RAM (you have 31 GB) instead of VRAM.
It saves the whole context column above. Generation gets slower, more so as the context fills.

- It's worth offering as a **Low VRAM** switch in `/settings`.
- It's not worth making the default, because at `-c 32768` the context is only ~0.5 GB.

---

## 2. How tool calling would work

### Switch from `llama cli` to `llama server` (the big change)

`llama cli` is a text chat. It has no way to tell Aurora "the model wants to call
`read_file`".

`llama server` (same `llama` binary, already installed) speaks the OpenAI chat API:
- Aurora sends the tool definitions with each request.
- The server uses the model's own chat template (Jinja, on by default) to turn Gemma 4's native
  function-calling output into structured `tool_calls`.
- Aurora runs the tool, sends the result back, and the model continues.

This also helps beyond tools:
- **No more pty or turn detection.** The prompt-marker, idle-timer and `/proc/<pid>/syscall`
  machinery (#1) is replaced by a clean "message finished" event.
- **Reasoning arrives separately** (`reasoning_content`), with no parsing of thinking blocks.
- **Stats come back in each response** (tokens, tok/s).
- **Changing settings needs no reload**, because temperature, system prompt and so on are
  sent with each request.
- **History is under Aurora's control**, which replaces `/read` replays after `/reload`.

Shape:

- **Same TUI, still fully local.** You keep using Aurora in the terminal exactly as now; the
  server is a hidden background process Aurora starts and stops itself. Started with
  `--no-webui` (no browser page) and `--host $XDG_RUNTIME_DIR/aurora-<pid>.sock`, it listens on
  a **Unix socket file** only you can open, not a network port, so nothing else on the machine
  or the network can talk to it.
- `aurora/server.py`: start `llama server --no-webui --host <socket> -m … -c 32768`, wait for
  `/health`, delete the socket on exit. Keep the existing exit watcher and stderr capture (#13).
- `aurora/engine.py`: same public interface (`start`, `send`, `stop`, events for text,
  reasoning, stats, finished, error), but implemented as a streaming
  `POST /v1/chat/completions`. Aurora keeps the message list itself.
- Background summaries and `/learn` send requests to the same server instead of loading the
  model a second time. That's **less** VRAM than today's second `llama cli`.
- HTTP client: `httpx` (one new dependency), which talks over the Unix socket directly.

llama server also has experimental built-in tools (`--tools read_file,exec_shell_command,…`). We
won't use them: they run without asking you, and Aurora couldn't show approval prompts or limit
them to one folder.

### The tools

Revised in #36: instead of separate `list_files` and `grep` tools, the model runs real
commands, which a small model already knows how to write. Read-only ones (`cat`, `rg`, `jq`,
`sed -n`, `find`, `git log`…) run without asking; see the README's Tools section for the
list and the flags that are refused.

| Tool | What it does | Needs approval |
|---|---|---|
| `read_file(path, start_line, end_line)` | Reads a text file, up to a size cap, with line numbers | No (inside the working directory) |
| `run_command(command)` | Runs a command without a shell, with a timeout; returns output and exit code (capped) | No for read-only commands; others **yes** (#37) |
| `write_file(path, content)` | Creates or overwrites a file | **Yes**, after showing the content or a diff |
| `edit_file(path, old, new)` | Replaces one exact snippet | **Yes**, after showing a diff |

### Safety rules

- **Working directory boundary.** All paths are resolved, symlinks included. Inside the folder
  Aurora was started in, reading needs no approval. Outside it, Aurora asks, and approving with
  "always" is **remembered across sessions** for that folder
  (`~/.local/share/aurora/permissions.json`), so it never asks again there. Grants are listed
  and revocable in a `/permissions` screen.
- **Approval prompt** (a modal, like `/settings`):
  - It shows the exact command, or the diff.
  - Keys: `y` once · `a` always allow (remembered in `permissions.json`, like folder grants) ·
    `n` deny · `e` edit the command first.
  - A denial is sent to the model as the tool result, so it can change course.
- **Never auto-approved:** `rm -rf`, `sudo`, `git push`, `curl | sh` and the like. A short
  denylist always prompts, even when "always" was chosen. File writes always show a diff.
- **Limits:** a timeout (default 30 s) and an output cap on commands, plus a cap on tool-call
  rounds per message (for example 10) so a confused model can't loop forever. `Ctrl+Q` stops a
  tool run the same way it stops a reply.
- **Settings:** `tools = "off" | "read" | "all"` (default `"read"`: listing, reading and
  searching only), and `tool_timeout`, both in `/settings`.

### In the chat

- Each tool call shows as a compact, collapsible line, for example `▸ read_file aurora/app.py
  (1–120)` and `▸ ran: pytest -q (exit 0)`. Expand it to see the output.
- Tool calls and results are saved with the chat, so `/resume` restores them.

---

## 3. What to expect from a 4B model

Gemma 4 E4B supports function calling, and reading files and running simple commands should
work well:
- "what does this project do"
- "find where X is defined"
- "run the tests and tell me what failed"

Writing code will be hit-and-miss: small edits and single functions are realistic, but
multi-file refactors aren't.
- The approval-with-diff step is what makes this safe to try.
- Because Aurora talks to `llama server` through a standard API, a bigger model later is just a
  `/model` switch.

---

## 4. Phases, as issues and PRs

1. **Engine on `llama server`, no tools yet.** Replace the pty engine with the HTTP one:
   - Move summaries and `/learn` onto the shared server.
   - Default `-c 32768`, plus a "Context size" field and a "Low VRAM (`-nkvo`)" switch in
     `/settings`.
   - Remove the turn-detection code.
   - Tests: a fake server script in place of the fake `llama` scripts.
   - This is the largest PR, and it should change nothing visible except lower VRAM.
2. **Read-only tools:** `list_files`, `read_file`, `grep`, the working-directory boundary, result
   caps, the round limit, tool lines in the chat, and saving them in chats.
3. **Approval prompt and `run_command`:** the modal, the allowlist and denylist, the timeout,
   and `Ctrl+Q` cancelling.
4. **`write_file` and `edit_file`:** the diff preview, plus a per-chat log of changed files
   (`/changes`).
5. **Docs:** a README section, troubleshooting notes on `-c` and `-nkvo`, and safety guidance.

Each phase leaves Aurora working, so they can be merged one at a time.

---

## 5. Decisions

- `httpx` is the HTTP client.
- `tools` defaults to `"read"`.
- Reading outside the working directory asks first; "always" is remembered across sessions.
