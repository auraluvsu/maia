# Aurora troubleshooting guide

Aurora runs llama.cpp's `llama server` privately in the background (on a socket file,
with no web page) and talks to it. Most problems are really llama.cpp problems: it can't
find the model, it runs out of memory, or it is slow. This
guide goes from "it won't start" to "it's slow", then covers memory and where files live.

Flags and defaults below were checked against llama.cpp build 10826 (`llama --version`).
Run `llama server --help` to see your own build's options.

## Contents

1. [Changing settings without editing TOML](#1-changing-settings-without-editing-toml)
2. [What the status line and error notes mean](#2-what-the-status-line-and-error-notes-mean)
3. [Aurora can't find `llama` or the model](#3-aurora-cant-find-llama-or-the-model)
4. [GPU offloading](#4-gpu-offloading)
5. [Out of memory, and the context window](#5-out-of-memory-and-the-context-window)
6. [Choosing a quantization for Gemma 4](#6-choosing-a-quantization-for-gemma-4)
7. [Replies that stop early or never finish](#7-replies-that-stop-early-or-never-finish)
8. [Memory, saved chats and your files](#8-memory-saved-chats-and-your-files)
9. [Reporting a problem](#9-reporting-a-problem)

---

## 1. Changing settings without editing TOML

Most settings can be changed from inside Aurora:

| You want to… | Do this |
|---|---|
| Change temperature, max tokens, reasoning, system prompt, context size, Low VRAM, stats, high contrast, the bell | `/settings`, then **Apply** (this session) or **Ctrl+S** (also saves to the config file) |
| Tell the model about yourself permanently | `/about`, paste or type, **Ctrl+S** |
| Remember one fact | `/remember I use Fedora` |
| Switch model for this session | `/model ~/models/other.gguf` |
| Restart the model and keep the chat | `/reload` |

The config file is only needed for things `/settings` doesn't show, mainly **extra
`llama server` flags** (`cli_args`), the **default model** (`model_path`) and **model names**
(`models`). It lives at `~/.config/aurora/config.toml` and doesn't exist until you or
`/settings` create it. Copy the snippets below as they are. Lines starting with `#` are
comments.

```toml
# Which model to load at start-up.
model_path = "~/models/gemma-4-E4B-it-Q4_K_M.gguf"

# Extra flags for llama server, as a list of strings: every flag and every value in quotes.
cli_args = ["-ngl", "all"]

# Short names for /model (this table goes at the end of the file).
[models]
small = "~/models/a-smaller-model-Q4_K_M.gguf"
```

Changes to the config file take effect the next time Aurora starts. `/reload` reuses the
settings Aurora already has in memory and doesn't re-read the file.

## 2. What the status line and error notes mean

| You see | It means | Try |
|---|---|---|
| `◌ Loading Aurora…` for a long time | The server is loading the model; the first load reads the whole file from disk | Wait. Aurora gives up after 5 minutes with "timed out waiting for llama server" |
| `'llama' not found in PATH` | Aurora can't run `llama` | [Section 3](#3-aurora-cant-find-llama-or-the-model) |
| `model not found: …` | The `.gguf` path doesn't exist | [Section 3](#3-aurora-cant-find-llama-or-the-model) |
| A note `llama server exited with code 1` with error lines under it | The server refused to start; the lines are its own errors | Read the lines. `invalid magic characters … expected 'GGUF'` means the file is not a (complete) GGUF: download it again |
| `llama server was killed (SIGKILL), possibly out of memory` | Linux's out-of-memory killer stopped it | [Section 5](#5-out-of-memory-and-the-context-window) |
| `llama server crashed (SIGSEGV)` | The server itself crashed | Try fewer GPU layers or a smaller context; update llama.cpp; report it with the lines from the note |

After any crash your chat stays on screen. Fix the cause, then type `/reload`. The model
restarts and is given the conversation back.

## 3. Aurora can't find `llama` or the model

Aurora runs `llama server -m <model> …`, the `server` subcommand of the `llama` program.

- **Check the binary.** In a terminal: `which llama`, then `llama --version`. If `which`
  finds nothing, Aurora won't either. Put `llama` on your `PATH` (e.g. `~/.local/bin`) or
  give its full path in the config:
  ```toml
  cli_bin = "/home/you/llama.cpp/build/bin/llama"
  ```
- **Older llama.cpp builds** have separate `llama-cli` and `llama-server` programs. Point
  Aurora at the first and it runs the second from the same folder:
  ```toml
  cli_bin = "llama-cli"
  cli_subcommand = ""
  ```
- **Check the model path.** `ls -lL <path>` must show a file of several GB (`-L` follows the
  symlinks Hugging Face downloads use). `~` is fine in Aurora's settings.
- **Run what Aurora runs.** If Aurora only says "exited", run it by hand to see everything:
  ```sh
  llama cli -m ~/path/to/model.gguf
  ```
  Type a message. If this doesn't work, Aurora can't either. To see the server's own log,
  run `llama server -m ~/path/to/model.gguf` and read what it prints while loading.
- **Unix only.** The server listens on a Unix socket file, so Aurora runs on Linux (or
  another Unix), and on Windows only inside WSL.

## 4. GPU offloading

`-ngl` (`--n-gpu-layers`) sets how many of the model's layers live in VRAM. Current
builds default to `auto`, which fits as many as your free VRAM allows, so most people
need nothing.

- **See your GPU:** `llama server --list-devices` (e.g. `CUDA0: NVIDIA GeForce RTX 5060 (7765 MiB, 7101 MiB free)`).
  If no GPU is listed, your llama.cpp build has no GPU support (rebuild it with CUDA,
  Vulkan, ROCm or Metal), and everything runs on the CPU.
- **Everything on the GPU** (fastest, if it fits): `cli_args = ["-ngl", "all"]`.
- **Not enough VRAM:** lower the number, e.g. `cli_args = ["-ngl", "20"]`. The rest runs on
  the CPU, which is slower but works.
- **Check what happened:** the stats line under each reply shows generation speed. A
  sudden drop after a change usually means layers moved to the CPU.
- **Flash attention** (`-fa`) defaults to `auto`. Leave it, unless your build's notes say
  to turn it off for your GPU (`cli_args = ["-fa", "off"]`).

Other programs using the GPU (games, browsers with hardware acceleration, a second
Aurora) reduce what's free. `/learn` and the background chat summaries use the same
server as the chat, so they need no extra memory.

## 5. Out of memory, and the context window

Memory goes to two things: the model's weights (about the size of the `.gguf` file) and
the **context**, the model's working memory for the conversation (the KV cache), which
grows with the context size.

- **Context size** is set in `/settings` (`context_size`, default 32768 tokens). The
  context's VRAM is reserved up front, whether used or not. Measured on an 8 GB RTX 5060,
  model included:

  | Context size | Qwen3.5 9B Q4_K_M (default) | Gemma 4 E4B Q4_K_M |
  |---|---|---|
  | 8192 | 5.5 GB | 3.1 GB |
  | 16384 | | 3.3 GB |
  | 32768 (default) | 6.1 GB | 3.6–3.9 GB |
  | model maximum | 6.2 GB (`--fit` trims it to what fits) | 5.2 GB (131072) |

  Gemma 4 E4B reserves 16 KiB per token of context. Qwen3.5 keeps most of its layers'
  memory a fixed size, so its context grows slowly; the weights are most of its 6 GB.
  `8192` is plenty for chat; raise it if you paste long documents or use tools a lot.
- **Mixture-of-experts models** such as Qwen3.6-35B-A3B are bigger than VRAM, but only a
  few "experts" work on each token. Keep the experts in system RAM and the rest on the GPU,
  with flags for that model only (see the README's Models section):
  `args = ["-ngl", "99", "-ot", '\.ffn_.*_exps\.=CPU', "-fa", "on"]`, or `--cpu-moe`. On
  the RTX 5060 that ran at about 50 tokens/s in 3.6 GB of VRAM, with the 21 GB of experts
  in RAM.
- **Low VRAM** (`/settings`, or `low_vram = true`) keeps the context in system RAM instead
  (`-nkvo`). It frees the context's share of VRAM; replies get slower, more so as the
  conversation grows.
- **Shrink the cache further:** `cli_args = ["-ctk", "q8_0", "-ctv", "q8_0"]`
  stores it at 8 bits (quantizing the V cache needs flash attention, which `-fa auto`
  normally enables).
- **When the context fills up** the oldest part of the conversation is no longer seen by
  the model. `/new` starts a fresh chat (the old one stays saved, and its summary is
  remembered).

### What Aurora itself adds to the context

Each of these is part of every conversation:

| Setting | Default | What it is |
|---|---|---|
| `system_prompt` | empty | Your system prompt |
| `about-me.md` | ~6000 characters max | What you wrote in `/about` |
| `memory_budget_chars` | 1200 | Remembered facts (the most relevant are kept when they don't all fit) |
| `summary_budget_chars` | 800 | Summaries of recent past chats |
| `history_budget_chars` | 6000 | After `/reload`, a settings change or `/resume`: how much of the chat is given back |

Roughly 4 characters make a token. If replies right after a reload are slow to start, or
you use a small context, lower `history_budget_chars`. Older messages stay on screen
either way.

### What tools add to the context

Tools cost no VRAM of their own: they run in Aurora, on the CPU. They use context space:

| Use | Tokens, about |
|---|---|
| Describing the tools to the model (every request while on) | 600–1000 |
| One `read_file` (400 lines at most) | 2–5k |
| One command's output (capped at 12000 characters) | up to 3k |
| A `write_file` or `edit_file`, with its diff | 0.5–3k |

A few rounds of reading files fill an 8k context quickly; 32k is comfortable. When it does
fill, the oldest exchanges are dropped first. `/new` starts a fresh chat.

## 6. Choosing a quantization for Gemma 4

A GGUF's name ends in its quantization: how many bits each weight is stored in. Fewer bits
mean a smaller file and less memory, at some cost in quality.

| Quantization | Use it when |
|---|---|
| `Q4_K_M` | The usual choice: good quality for its size. Gemma 4 E4B at Q4_K_M is a 4.7 GB file and fits on an 8 GB GPU with room for a moderate context |
| `Q5_K_M`, `Q6_K` | You have memory to spare and want a little more quality |
| `Q8_0` | Near the original quality; about twice the size of Q4 |
| `Q3_K_M`, `IQ3_*`, `Q2_K` | Memory is very tight; quality drops noticeably below Q4 |

Rules of thumb on Linux:

- Leave room beyond the file size: the context, the desktop and other programs need VRAM
  too. On an 8 GB card a 4.7 GB model plus a 16k context is comfortable; the model's
  full default context may not be.
- A smaller model at Q4 usually beats a bigger model squeezed to Q2.
- On CPU only, speed depends mostly on memory bandwidth. Smaller quantizations are faster,
  and `-t` (`--threads`) set to your number of physical cores can help.
- Unsloth and others publish several quantizations of the same model. Download the one you
  want and use `/model <path>` to try it before making it the default.

## 7. Replies that stop early or never finish

- **A reply that ends mid-sentence:** it may have hit `max_tokens` (in `/settings`; empty
  means no limit), or the context is full: see section 5.
- **A reply that never finishes**: press `Ctrl+Q` to stop it. If the status stays on
  "generating", type `/reload`.
- **Thinking that never ends**: some prompts make the model think for a long time. `Ctrl+Q`
  stops it; `/reasoning off` turns thinking off.

## 8. Memory, saved chats and your files

Everything is plain files you can read, back up or delete:

| File | What | Change it with |
|---|---|---|
| `~/.local/share/aurora/about-me.md` | Your own text about you | `/about`, or any editor (then `/reload`) |
| `~/.local/share/aurora/memories.md` | Remembered facts, one `- fact` per line | `/remember`, `/forget`, `/memories` |
| `~/.local/share/aurora/permissions.json` | Folders the tools may always read, and commands that run without asking | `/permissions`, or answering "always" |
| `~/.local/share/aurora/chats/*.json` | Saved chats (and their summaries) | `/chats` (`d` twice deletes) |
| `~/.config/aurora/config.toml` | Settings | `/settings` → Ctrl+S, or any editor |

- To **start over**, delete the files you want gone while Aurora is closed.
- To stop saving chats: `save_chats = false`. To stop summarizing them:
  `chat_summaries = false`. To turn memory off entirely: `memory = false`.
- Memory reaches the model through its system prompt when it starts. After editing these
  files by hand, `/reload`.

## 9. Reporting a problem

Please include:

- `llama --version` and the model file name.
- The error note Aurora showed (it includes the server's own error lines), or what the
  status line said.
- Whether it works when run by hand (`llama cli -m <model>`).
- Your `cli_args`, if you set any.

Don't include your `about-me.md`, memories or chats unless you mean to share them.
