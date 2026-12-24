"""A fake `llama server` for tests: the same Unix-socket HTTP API, canned replies.

Run as ``python fake_server.py LOG <server args...>``. It logs every start (its
arguments) to ``LOG.args`` and every chat request to ``LOG.requests``, so tests can see
exactly what reached the model. What it answers depends on the last user message:

- ``slow ...``: streams ``w0 w1 ...`` for about 12 s, stopping when the client goes away
- ``die ...``: streams a little, then kills itself (as the out-of-memory killer would)
- ``think:X``: thinks "hmm", waits for the file ``LOG.gate``, then answers ``Done: X``
- ``chatty``: writes a lot to stderr first (it must be drained)
- ``tool NAME {json}`` (when tools are offered): calls that tool, then answers
  ``saw:<the tool's result>``; ``loop`` calls run_command every time it may
- ``cutoff``: calls run_command, but is cut off halfway while "OLD" is in the conversation
- anything else: ``first:<message>``, or ``again:<message>`` for the same conversation a
  second time (a regenerated reply)

A conversation longer than ``-c`` characters is refused, as the real server refuses one
longer than its context. A request without streaming is a side job: it answers with ``LOG.learn`` (or ``- none``).
"""

from __future__ import annotations

import json
import os
import signal
import socketserver
import sys
import time
from http.server import BaseHTTPRequestHandler

LOG = sys.argv[1]
ARGS = sys.argv[2:]
# The context size, counted in characters here: -c, or 0 for no limit.
CONTEXT = int(ARGS[ARGS.index("-c") + 1]) if "-c" in ARGS else 0
CONTEXT = CONTEXT or 10**9
SEEN: set[str] = set()  # conversations already answered
TIMINGS = {"prompt_per_second": 140.9, "predicted_per_second": 88.8}


def chunk(delta: dict, **extra) -> bytes:
    data = {"choices": [{"index": 0, "delta": delta, "finish_reason": None}], **extra}
    return b"data: " + json.dumps(data).encode() + b"\n\n"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args) -> None:  # no client address on a Unix socket
        pass

    def address_string(self) -> str:
        return "local"

    def _head(self, status: int = 200, ctype: str = "application/json") -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Connection", "close")
        self.end_headers()

    def do_GET(self) -> None:
        self._head()
        self.wfile.write(b'{"status":"ok"}')

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        with open(LOG + ".requests", "a") as f:
            f.write(json.dumps({"start": START, "body": body}) + "\n")
        if sum(len(m["content"] or "") for m in body["messages"]) > CONTEXT:
            self._head(400)
            self.wfile.write(json.dumps({"error": {
                "code": 400, "type": "exceed_context_size_error",
                "message": "request exceeds the available context size",
            }}).encode())
            return
        users = [m["content"] for m in body["messages"] if m["role"] == "user"]
        text = users[-1] if users else ""
        if not body.get("stream"):
            answer = "ok"
            if not (body.get("max_tokens") == 1 and body.get("temperature") == 0):  # not a prime
                learn = LOG + ".learn"
                answer = open(learn).read() if os.path.exists(learn) else "- none"
            self._head()
            self.wfile.write(json.dumps(
                {"choices": [{"message": {"role": "assistant", "content": answer}}]}
            ).encode())
            return
        key = json.dumps(body["messages"])
        again = key in SEEN
        SEEN.add(key)
        self._head(ctype="text/event-stream")
        try:
            last = body["messages"][-1]
            if body.get("tools") and (text.startswith("tool ") or text == "loop"):
                if last["role"] == "user" or text == "loop":
                    self._tool_call(text)
                    return
            if text == "cutoff" and last["role"] == "user":
                self._tool_call('tool run_command {"command": "ls"}', cut="OLD" in key)
                return
            if last["role"] == "tool":
                text = "saw:" + last["content"]
            self._stream(text, again)
        except (BrokenPipeError, ConnectionResetError):
            pass  # the client stopped the reply

    def _send(self, data: bytes) -> None:
        self.wfile.write(data)
        self.wfile.flush()

    def _tool_call(self, text: str, cut: bool = False) -> None:
        """"tool NAME {json}" calls that tool; "loop" calls run_command every time."""
        name, args = ("run_command", '{"command": "ls"}') if text == "loop" else (
            text.split(" ", 2)[1:] + ["{}"])[:2]
        self._send(chunk({"role": "assistant", "content": None}))
        self._send(chunk({"reasoning_content": "use a tool"}))
        self._send(chunk({"tool_calls": [{"index": 0, "id": "call-1", "type": "function",
                                          "function": {"name": name, "arguments": ""}}]}))
        args = args[:8] if cut else args
        for i in range(0, len(args), 5):  # the arguments arrive in pieces
            self._send(chunk({"tool_calls": [{"index": 0, "function": {"arguments": args[i:i + 5]}}]}))
        self._send(b"data: " + json.dumps({
            "choices": [{"index": 0, "delta": {}, "finish_reason": "length" if cut else "tool_calls"}],
            "timings": {**TIMINGS, "predicted_n": 7},
        }).encode() + b"\n\n")
        self._send(b"data: [DONE]\n\n")

    def _stream(self, text: str, again: bool = False) -> None:
        self._send(chunk({"role": "assistant", "content": None}))
        out = []
        if text.startswith("slow"):
            for i in range(600):
                self._send(chunk({"content": f"w{i} "}))
                time.sleep(0.02)
        elif text.startswith("die"):
            self._send(chunk({"content": "half a rep"}))
            time.sleep(0.1)
            os.kill(os.getpid(), signal.SIGKILL)
        elif text.startswith("think:"):
            for word in ("h", "mm"):
                self._send(chunk({"reasoning_content": word}))
            while not os.path.exists(LOG + ".gate"):
                time.sleep(0.02)
            out = ["Done: ", text[len("think:"):]]
        else:
            if text == "chatty":
                for _ in range(2000):
                    sys.stderr.write("0.1.2.3 I " + "x" * 200 + "\n")
                sys.stderr.flush()
            out = [text] if text.startswith("saw:") else ["again:" if again else "first:", text]
        for piece in out:
            self._send(chunk({"content": piece}))
        n = len("".join(out).split())
        self._send(b"data: " + json.dumps({
            "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
            "timings": {**TIMINGS, "predicted_n": n},
        }).encode() + b"\n\n")
        self._send(b"data: [DONE]\n\n")


class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True


if __name__ == "__main__":
    with open(LOG + ".args", "a") as f:
        f.write(repr(ARGS) + "\n")  # one line per start
    with open(LOG + ".args") as f:
        START = len(f.read().splitlines()) - 1
    Server(ARGS[ARGS.index("--host") + 1], Handler).serve_forever()
