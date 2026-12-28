"""Your accounts elsewhere: GitHub, and Gmail with Google Calendar.

Each is reached through its owner's own MCP server (Model Context Protocol, over HTTPS). Maia
offers the model a few short tools of its own (online.py) instead of the servers' lists:
those are long enough to fill a local model's memory, and their wording could change at any time.

* GitHub: signs in as the ``gh`` command does. The token is asked of ``gh`` when needed and never
  saved here. Reading goes over a connection that the server keeps read only. A second one has the
  few tools that change something, and online.py asks you before each use of it.
* Google: an OAuth client that you make for yourself, and the narrowest permissions that do the
  job. They allow making a draft, not sending one.

What has to be kept (the Google client and its refresh token) is in ``accounts.json``, readable
only by you.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import secrets
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

from . import desktop
from .store import write_json

GITHUB = "https://api.githubcopilot.com/mcp/"
GITHUB_TOOLS = ("search_issues", "search_pull_requests", "list_issues", "issue_read", "pull_request_read",
                "projects_list", "projects_get", "get_me")
GITHUB_WRITES = ("issue_write", "add_issue_comment", "create_pull_request", "merge_pull_request", "projects_write")
GMAIL = "https://gmailmcp.googleapis.com/mcp/v1"
CALENDAR = "https://calendarmcp.googleapis.com/mcp/v1"
AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
REVOKE = "https://oauth2.googleapis.com/revoke"
SCOPES = tuple(f"https://www.googleapis.com/auth/{s}" for s in (
    "gmail.readonly", "gmail.drafts.create", "calendar.events"))
SIGN_IN_TIME = 300
VERSION = "2025-06-18"


class AccountError(Exception):
    pass


class NoAnswer(AccountError):
    """Sent, but no answer came: it may have been done."""


class Mcp:
    """One MCP server over streamable HTTP: just enough to call a tool."""

    def __init__(self, url: str, token: Callable[[], Awaitable[str]], headers: dict | None = None,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.url, self.token, self.headers, self.transport = url, token, headers or {}, transport
        self.session: str | None = None  # None: not introduced yet
        self._ids = 0
        self._lock = asyncio.Lock()

    async def _post(self, method: str, params: dict | None = None, *, reply: bool = True) -> dict:
        body: dict = {"jsonrpc": "2.0", "method": method, "params": params or {}}
        if reply:
            self._ids += 1
            body["id"] = self._ids
        headers = {**self.headers, "Authorization": f"Bearer {await self.token()}",
                   "Accept": "application/json, text/event-stream", "MCP-Protocol-Version": VERSION}
        if self.session:
            headers["Mcp-Session-Id"] = self.session
        try:
            # Redirects are not followed, so the token goes to this address only.
            async with httpx.AsyncClient(timeout=30, transport=self.transport) as c:
                r = await c.post(self.url, json=body, headers=headers)
        except httpx.HTTPError as e:
            kind = AccountError if isinstance(e, (httpx.ConnectError, httpx.ConnectTimeout)) else NoAnswer
            raise kind(f"{urlsplit(self.url).hostname} did not answer ({type(e).__name__})") from None
        if r.status_code == 404 and self.session:
            self.session = None
            raise LookupError  # the session ended
        if r.status_code in (401, 403):
            raise AccountError("access was refused. Disconnect it in Settings and connect it again")
        if r.status_code >= 300:
            raise AccountError(f"{urlsplit(self.url).hostname} answered with error {r.status_code}")
        if method == "initialize":
            self.session = r.headers.get("mcp-session-id", "")
        if not reply:
            return {}
        for message in _messages(r):
            if message.get("id") == body["id"]:
                if "error" in message:
                    raise AccountError(str(message["error"].get("message", "it failed"))[:300])
                return message.get("result") or {}
        raise AccountError("the answer could not be read")

    async def call(self, tool: str, arguments: dict) -> object:
        """The tool's answer: parsed when it is JSON, otherwise text."""
        for last in (False, True):
            try:
                async with self._lock:
                    if self.session is None:
                        await self._post("initialize", {"protocolVersion": VERSION, "capabilities": {},
                                                        "clientInfo": {"name": "maia", "version": "1"}})
                        await self._post("notifications/initialized", reply=False)
                r = await self._post("tools/call", {"name": tool, "arguments": arguments})
                break
            except LookupError:
                if last:
                    raise AccountError("the connection kept ending") from None
        text = "\n".join(c.get("text", "") for c in r.get("content") or [] if c.get("type") == "text")
        if r.get("isError"):
            raise AccountError(text[:300] or "it failed")
        if isinstance(r.get("structuredContent"), dict):
            return r["structuredContent"]
        try:
            return json.loads(text)
        except ValueError:
            return text


def _messages(r: httpx.Response) -> list[dict]:
    """The JSON-RPC messages in a plain or an event-stream answer."""
    if "text/event-stream" in r.headers.get("content-type", ""):
        blocks = r.text.replace("\r\n", "\n").split("\n\n")
        texts = ["\n".join(line[5:].strip() for line in b.split("\n") if line.startswith("data:")) for b in blocks]
    else:
        texts = [r.text]
    out: list[dict] = []
    for text in texts:
        try:
            data = json.loads(text)
        except ValueError:
            continue
        out += [m for m in (data if isinstance(data, list) else [data]) if isinstance(m, dict)]
    return out


class Accounts:
    def __init__(self, path: Path, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.path = path
        self.transport = transport  # for tests
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        self.data: dict = data if isinstance(data, dict) else {}
        self._access, self._until = "", 0.0
        self._refreshing = asyncio.Lock()
        self._signing: asyncio.Future | None = None
        self._open()

    def _open(self) -> None:
        self.github = Mcp(GITHUB, self._github_token, {
            "X-MCP-Readonly": "true", "X-MCP-Tools": ",".join(GITHUB_TOOLS)}, self.transport)
        self.github_writes = Mcp(GITHUB, self._github_token, {"X-MCP-Tools": ",".join(GITHUB_WRITES)}, self.transport)
        self.me = ""  # your GitHub name
        self.gmail = Mcp(GMAIL, self._google_token, transport=self.transport)
        self.calendar = Mcp(CALENDAR, self._google_token, transport=self.transport)

    def _save(self) -> None:
        write_json(self.path, self.data)  # made readable by its owner only

    def on(self, name: str) -> bool:
        return bool(self.data.get("github") if name == "github" else (self.data.get("google") or {}).get("refresh"))

    def view(self) -> dict[str, bool]:
        return {n: self.on(n) for n in ("github", "google")}

    # ---- GitHub -------------------------------------------------------------------------
    async def _github_token(self) -> str:
        try:
            token = await desktop.run("gh", "auth", "token", "--hostname", "github.com")
        except desktop.DesktopError:
            token = ""
        if not token:
            raise AccountError("Maia signs in to GitHub with the gh command. Install it and run “gh auth login” first")
        return token

    async def login(self) -> str:
        if not self.me:
            r = await self.github.call("get_me", {})
            self.me = str(r.get("login") or "") if isinstance(r, dict) else ""
            if not self.me:
                raise AccountError("GitHub did not say who you are")
        return self.me

    async def waiting(self) -> list[dict]:
        """Open pull requests and issues in your repositories, or that wait for you elsewhere."""
        fields = ["number", "title", "html_url", "user", "draft", "created_at", "updated_at", "author_association", "repository_url"]
        asks = [("search_pull_requests", "is:open archived:false user:@me"),
                ("search_pull_requests", "is:open archived:false review-requested:@me"),
                ("search_issues", "is:open archived:false user:@me"),
                ("search_issues", "is:open archived:false assignee:@me")]

        async def every(tool: str, query: str) -> list[dict]:
            got: list[dict] = []
            for page in range(1, 6):  # up to 500
                r = await self.github.call(tool, {"query": query, "sort": "updated", "order": "desc",
                                                  "perPage": 100, "page": page, "fields": fields})
                if not isinstance(r, dict) or not isinstance(r.get("items"), list):
                    raise AccountError("GitHub's answer could not be read")
                got += r["items"]
                if not r["items"] or len(got) >= int(r.get("total_count") or 0):
                    break
            return got

        found = await asyncio.gather(*(every(tool, q) for tool, q in asks))
        items: dict[str, dict] = {}
        for (tool, _), answer in zip(asks, found):
            for i in answer:
                url = str(i.get("html_url") or "")
                if url and url not in items:
                    items[url] = {
                        "kind": "pull request" if tool == "search_pull_requests" else "issue", "url": url,
                        "repo": "/".join(urlsplit(url).path.split("/")[1:3]), "number": i.get("number"),
                        "title": str(i.get("title") or ""), "by": (i.get("user") or {}).get("login", ""),
                        "draft": bool(i.get("draft")), "created": str(i.get("created_at") or "")[:10],
                        "updated": str(i.get("updated_at") or "")[:10],
                        "yours": i.get("author_association") == "OWNER"}
        return list(items.values())

    # ---- Google ---------------------------------------------------------------------------
    async def _exchange(self, **form) -> dict:
        try:
            async with httpx.AsyncClient(timeout=30, transport=self.transport) as c:
                r = await c.post(TOKEN, data=form)
            data = r.json()
        except (httpx.HTTPError, ValueError) as e:
            raise AccountError(f"Google's sign-in did not answer ({type(e).__name__})") from None
        if r.status_code != 200 or not isinstance(data, dict) or not data.get("access_token"):
            why = data.get("error", "") if isinstance(data, dict) else ""
            if why == "invalid_grant":
                raise AccountError("Google's sign-in has ended. Disconnect Google in Settings and connect it again")
            raise AccountError(f"Google refused the sign-in ({why or r.status_code})")
        self._access, self._until = data["access_token"], time.monotonic() + int(data.get("expires_in", 3600)) - 60
        return data

    async def _google_token(self) -> str:
        async with self._refreshing:
            if time.monotonic() >= self._until:
                g = self.data.get("google") or {}
                if not g.get("refresh"):
                    raise AccountError("Google is not connected")
                await self._exchange(grant_type="refresh_token", refresh_token=g["refresh"],
                                     client_id=g["id"], client_secret=g["secret"])
            return self._access

    async def _sign_in(self, id_: str, secret: str) -> None:
        """Google's sign-in in the browser, which then comes back to a port on this computer."""
        if self._signing and not self._signing.done():
            self._signing.set_exception(AccountError("Another sign-in was started"))
        came = self._signing = asyncio.get_running_loop().create_future()
        state, proof = secrets.token_urlsafe(24), secrets.token_urlsafe(48)

        async def answer(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            try:
                line = (await asyncio.wait_for(reader.readline(), 10)).decode("latin-1").split(" ")
                q = {k: v[0] for k, v in parse_qs(urlsplit(line[1]).query).items()} if len(line) > 1 else {}
                ours = secrets.compare_digest(q.get("state", "").encode(), state.encode())
                text = "You can close this tab and go back to Maia." if ours else "This is not a sign-in Maia started."
                writer.write((f"HTTP/1.1 {'200 OK' if ours else '400 Bad Request'}\r\nContent-Type: text/plain; "
                              f"charset=utf-8\r\nContent-Length: {len(text)}\r\nConnection: close\r\n\r\n{text}").encode())
                await writer.drain()
                if ours and not came.done():
                    came.set_result(q)
            except (OSError, ValueError, asyncio.TimeoutError):
                pass
            finally:
                writer.close()

        server = await asyncio.start_server(answer, "127.0.0.1", 0)
        try:
            back = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
            challenge = base64.urlsafe_b64encode(hashlib.sha256(proof.encode()).digest()).rstrip(b"=").decode()
            await desktop.launch("xdg-open", f"{AUTH}?" + urlencode({
                "client_id": id_, "redirect_uri": back, "response_type": "code", "scope": " ".join(SCOPES),
                "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
                "access_type": "offline", "prompt": "consent"}))
            try:
                q = await asyncio.wait_for(came, SIGN_IN_TIME)
            except asyncio.TimeoutError:
                raise AccountError("The sign-in took too long. Try again") from None
        finally:
            server.close()
        if "code" not in q:
            raise AccountError(f"Google did not sign you in ({q.get('error', 'no reason given')})")
        got = await self._exchange(grant_type="authorization_code", code=q["code"], redirect_uri=back,
                                   code_verifier=proof, client_id=id_, client_secret=secret)
        if missing := set(SCOPES) - set(str(got.get("scope", "")).split()):
            self._until = 0.0
            raise AccountError("Maia needs every box ticked on Google's page. Missing: "
                               + ", ".join(sorted(s.rsplit("/", 1)[1] for s in missing)))
        if not got.get("refresh_token"):
            self._until = 0.0
            raise AccountError("Google gave no lasting sign-in. Make the client of type “Desktop app”")
        self.data["google"] = {"id": id_, "secret": secret, "refresh": got["refresh_token"]}

    # ---- both --------------------------------------------------------------------------------
    async def connect(self, name: str, id: str = "", secret: str = "") -> None:
        if name == "github":
            items = await self.waiting()  # so that a problem shows now
            self.data |= {"github": True, "known": [i["url"] for i in items]}
        elif name == "google":
            if not id.strip() or not secret.strip():
                raise AccountError("Fill in the client ID and the client secret")
            await self._sign_in(id.strip(), secret.strip())
        else:
            raise AccountError(f"no such account: {name}")
        self._save()

    async def disconnect(self, name: str) -> None:
        """Forget an account. Google is also told to end the sign-in, if it can be reached."""
        old = self.data.pop(name, None)
        if name == "github":
            self.data.pop("known", None)
        self._save()
        self._open()
        if name == "google":
            self._access, self._until = "", 0.0
            if isinstance(old, dict) and old.get("refresh"):
                try:
                    async with httpx.AsyncClient(timeout=10, transport=self.transport) as c:
                        await c.post(REVOKE, data={"token": old["refresh"]})
                except httpx.HTTPError:
                    pass

    async def news(self) -> tuple[list[dict], list[dict]]:
        """(everything open, what others opened since the last look)."""
        items = await self.waiting()
        known = self.data.get("known")
        fresh = [] if known is None else [i for i in items if i["url"] not in known and not i["yours"]]
        if self.on("github") and known != (urls := [i["url"] for i in items]):
            self.data["known"] = urls
            self._save()
        return items, fresh


def count(items: list[dict]) -> str:
    """“2 open pull requests and 1 open issue”"""
    parts = []
    for kind in ("pull request", "issue"):
        if n := sum(i["kind"] == kind for i in items):
            parts.append(f"{n} open {kind}{'s' if n > 1 else ''}")
    return " and ".join(parts) or "nothing open"
