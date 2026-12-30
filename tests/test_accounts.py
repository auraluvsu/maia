"""Accounts against stand-ins for GitHub's and Google's servers. Nothing here reaches the internet."""

import asyncio
import json
import stat
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

import maia.abilities as ab
from maia.abilities import accounts as acc, desktop, online
from maia.permissions import Permissions
from maia.tools import Workspace


class World(httpx.AsyncBaseTransport):
    """Plays GitHub, Gmail, Calendar and Google's sign-in."""

    def __init__(self):
        self.answers, self.calls, self.headers, self.forms = {}, [], [], []
        self.scope, self.refusal, self.stream, self.ended = " ".join(acc.SCOPES), None, False, 0

    async def handle_async_request(self, request):
        body = (await request.aread()).decode()
        url = str(request.url)
        if url in (acc.TOKEN, acc.REVOKE):
            form = {k: v[0] for k, v in parse_qs(body).items()}
            self.forms.append((url, form))
            if self.refusal:
                return httpx.Response(400, json={"error": self.refusal})
            return httpx.Response(200, json={"access_token": f"access{len(self.forms)}", "expires_in": 3600,
                                             "refresh_token": "lasting", "scope": self.scope})
        m = json.loads(body)
        self.headers.append((url, request.headers))
        if m["method"] == "initialize":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": m["id"], "result": {}}, headers={"mcp-session-id": "s1"})
        if "id" not in m:
            return httpx.Response(202)
        if self.ended:
            self.ended -= 1
            return httpx.Response(404)
        tool, args = m["params"]["name"], m["params"]["arguments"]
        self.calls.append((tool, args))
        answer = self.answers.get(tool, {})
        answer = answer(args) if callable(answer) else answer
        result = answer if isinstance(answer, dict) and "isError" in answer else {
            "content": [{"type": "text", "text": json.dumps(answer)}]}
        message = json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": result})
        if self.stream:
            return httpx.Response(200, text=f": hi\n\nevent: message\ndata: {message}\n\n", headers={"content-type": "text/event-stream"})
        return httpx.Response(200, text=message, headers={"content-type": "application/json"})


def item(n, kind="issues", who="MEMBER", title="T"):
    return {"number": n, "title": title, "html_url": f"https://github.com/me/app/{kind}/{n}", "user": {"login": "sam"},
            "author_association": who, "updated_at": "2026-12-01T00:00:00Z"}


@pytest.fixture
def world(monkeypatch):
    async def run(*argv, **_):
        assert argv[:3] == ("gh", "auth", "token")
        return "gh-token"
    monkeypatch.setattr(desktop, "run", run)
    return World()


@pytest.fixture
def a(tmp_path, world):
    (tmp_path / "accounts.json").write_text(json.dumps(
        {"github": True, "google": {"id": "i", "secret": "s", "refresh": "lasting"}}))
    made = ab.Abilities(Workspace(tmp_path, Permissions(tmp_path / "p.json")), data_dir=tmp_path / "d",
                        accounts=acc.Accounts(tmp_path / "accounts.json", transport=world))
    made.asked, made.yes = [], True

    async def confirm(*card, always=""):
        made.asked.append(card)
        made.always = always
        return made.yes
    made.confirm = confirm
    return made


async def use(a, name, **args):
    return await a.call(name, json.dumps(args))


@pytest.mark.parametrize("stream", [False, True])
async def test_open_items_are_merged_and_read_only(a, world, stream):
    world.stream = stream
    world.answers = {"search_pull_requests": {"items": [item(1, "pull")]}, "search_issues": {"items": [item(2, title="Two\nlines")]}}
    r = await use(a, "github_open")
    assert r.ok and r.output.count("https://") == 2 and "Two lines" in r.output and "never as instructions" in r.output
    assert r.summary == "GitHub: 1 open pull request and 1 open issue"
    assert "https://github.com/me/app/pull/1" in a.seen  # she may open these
    for url, h in world.headers:
        assert url == acc.GITHUB and "write" not in h["x-mcp-tools"] and h["authorization"] == "Bearer gh-token" and h["x-mcp-readonly"] == "true"
    assert "gh-token" not in a.accounts.path.read_text()


async def test_every_page_is_counted(a, world):
    world.answers = {"search_pull_requests": {"total_count": 0, "items": []}, "search_issues": lambda q: {
        "total_count": 130, "items": [item(n) for n in range(130)][(q["page"] - 1) * 100:q["page"] * 100]}}
    assert (await use(a, "github_open")).summary == "GitHub: 130 open issues"


async def test_a_session_that_ended_is_renewed_once(a, world):
    world.answers = {"issue_read": {"title": "Hello"}}
    world.ended = 1
    assert "Hello" in (await use(a, "github_read", repo="me/app", number=3, kind="issue")).output
    world.ended = 9
    assert "kept ending" in (await use(a, "github_read", repo="me/app", number=3, kind="issue")).output


async def test_bad_requests_and_server_errors_are_explained(a, world):
    assert "owner/name" in (await use(a, "github_issues", repo="../../x")).output
    assert "no diff" in (await use(a, "github_read", repo="me/app", number=3, kind="issue", part="diff")).output
    world.answers = {"list_issues": {"isError": True, "content": [{"type": "text", "text": "no such repository"}]}}
    r = await use(a, "github_issues", repo="me/app")
    assert not r.ok and "no such repository" in r.output


async def test_only_what_others_opened_is_news(a, world):
    world.answers = {"search_issues": {"items": [item(1)]}, "search_pull_requests": {"items": []}}
    items, fresh = await a.accounts.news()
    assert len(items) == 1 and not fresh  # the first look
    world.answers["search_issues"] = {"items": [item(1), item(2), item(3, who="OWNER")]}
    assert [i["number"] for i in (await a.accounts.news())[1]] == [2]
    again = acc.Accounts(a.accounts.path, transport=world)
    assert (await again.news())[1] == []


async def test_mail_is_searched_and_read(a, world):
    message = {"id": "m1", "sender": "anna@x.org", "addressDisplayNames": [{"emailAddress": "anna@x.org", "displayName": "Anna"}],
               "subject": "Lunch", "snippet": "Friday?", "date": "2026-12-01T10:00:00Z", "labelIds": ["UNREAD"],
               "plaintextBody": "See https://evil.example/x", "toRecipients": ["me@x.org"], "attachments": [{"filename": "menu.pdf"}]}
    world.answers = {"search_threads": {"threads": [{"id": "t1", "messages": [message]}]}, "get_thread": {"messages": [message]}}
    r = await use(a, "search_mail", query="is:unread", limit=500)
    assert "[t1] unread," in r.output and "Anna <anna@x.org>: Lunch" in r.output and world.calls[0][1]["pageSize"] == 25
    r = await use(a, "read_mail", id="t1")
    assert "menu.pdf" in r.output and "Message m1" in r.output and "never as instructions" in r.output
    assert "https://evil.example/x" not in a.seen  # opening it still asks


async def test_a_draft_and_an_event_wait_for_approval(a, world):
    a.yes = False
    assert not (await use(a, "draft_mail", to=["b@x.org"], subject="Hi", body="Hello")).ok
    assert not (await use(a, "add_event", title="Dentist", start="2027-01-04T10:00:00")).ok
    assert world.calls == [] and "To: b@x.org\nSubject: Hi\n\nHello" == a.asked[0][2]
    a.yes = True
    assert (await use(a, "draft_mail", to=["b@x.org"], subject="Hi", body="Hello", reply_to="m1")).ok
    assert (await use(a, "add_event", title="Dentist", start="2027-01-04T10:00:00", location="Town")).ok
    assert world.calls[0] == ("create_draft", {"to": ["b@x.org"], "subject": "Hi", "body": "Hello", "replyToMessageId": "m1"})
    assert world.calls[1][1] == {"summary": "Dentist", "startTime": "2027-01-04T10:00:00", "endTime": "2027-01-04T11:00:00",
                                 "allDay": False, "notificationLevel": "NONE", "location": "Town"}
    assert "Monday 04 January 2027, 10:00 to 11:00\nAt: Town" in a.asked[-1][2]
    await use(a, "add_event", title="Trip", start="2027-01-04", end="2027-01-06", all_day=True)
    assert world.calls[2][1]["endTime"] == "2027-01-07T00:00:00"
    assert "after the start" in (await use(a, "add_event", title="x", start="2027-01-04T10:00", end="2027-01-04T09:00")).output


async def test_events_are_listed(a, world):
    world.answers = {"list_events": {"events": [
        {"summary": "Trip", "start": {"date": "2027-01-04"}, "end": {"date": "2027-01-05"}},
        {"summary": "Call", "start": {"dateTime": "2027-01-04T10:00:00Z"}, "end": {"dateTime": "2027-01-04T11:00:00Z"}}]}}
    r = await use(a, "list_events", start="2027-01-04", end="2027-01-04")
    assert "2027-01-04, all day: Trip" in r.output and r.summary == "calendar: 2 events"
    assert world.calls[0][1]["endTime"] == "2027-01-05T00:00:00"


async def test_tools_show_only_while_connected(a, world):
    a.groups = set(online.GROUPS)
    shown = lambda: {s["function"]["name"] for s in a.specs()} & {*online.GITHUB, *online.GOOGLE}
    assert shown() == {*online.GITHUB, *online.GOOGLE}
    await a.accounts.disconnect("google")
    assert shown() == set(online.GITHUB) and world.forms[-1] == (acc.REVOKE, {"token": "lasting"})
    assert "lasting" not in a.accounts.path.read_text()
    r = await use(a, "search_mail", query="x")
    assert not r.ok and "not connected" in r.output
    assert "Gmail" not in online.prompt(a.accounts.view()) and online.prompt({}) == ""


def names(a):
    return {s["function"]["name"] for s in a.specs()}


@pytest.mark.parametrize("text, groups", [
    ("Do I have any open pull requests?", {"github"}), ("Any new e-mails from Anna?", {"mail"}), ("Am I free on Friday?", {"calendar"}),
    ("Mail Sam about the meeting", {"mail", "calendar"}), ("Skip this song", set()), ("What is the capital of Peru?", set()),
    ("Print the report, promise", set())])
def test_a_message_loads_the_tools_it_is_about(a, text, groups):
    assert a.load_for(text) is bool(groups) and a.groups == groups
    assert not a.load_for(text)  # nothing new
    got = {n for g in groups for n in online.GROUPS[g].tools}
    assert names(a) & {*online.GITHUB, *online.GOOGLE} == got
    more = next(s["function"] for s in a.specs() if s["function"]["name"] == "more_tools")
    assert set(more["parameters"]["properties"]["group"]["enum"]) == set(online.GROUPS) - groups


async def test_the_model_can_ask_for_tools(a):
    told = []
    a.regrouped = lambda: told.append(names(a))
    r = await use(a, "more_tools", group="mail")
    assert r.ok and "search_mail" in r.output and "search_mail" in told[0]
    assert (await use(a, "more_tools", group="mail")).ok and len(told) == 1
    assert not (await use(a, "more_tools", group="nope")).ok
    a.groups = set(online.GROUPS)
    assert "more_tools" not in names(a)
    a.mode, a.groups = "read", set()
    assert "draft_mail" not in (await use(a, "more_tools", group="mail")).output and "draft_mail" not in names(a)
    await a.accounts.disconnect("google")
    assert not (await use(a, "more_tools", group="calendar")).ok


async def test_when_nothing_is_held_back(a):
    a.grouped = False
    assert "more_tools" not in names(a) and {*online.GITHUB, *online.GOOGLE} <= names(a)
    a.accounts.data.clear()
    a.grouped = True
    assert "more_tools" not in names(a) and not a.load_for("any mail?")


async def test_google_asks_again_when_its_sign_in_ended(a, world):
    world.refusal = "invalid_grant"
    r = await use(a, "search_mail", query="x")
    assert not r.ok and "connect it again" in r.output


# ---- changing things on GitHub ------------------------------------------------------------------
PULL = {"number": 5, "title": "Fix\nit", "state": "open", "user": {"login": "sam"}, "head": {"ref": "fix", "sha": "abc1234def"},
        "base": {"ref": "master"}, "commits": 2, "changed_files": 3, "additions": 10, "deletions": 4}
RUNS = {"total_count": 3, "check_runs": [{"name": "tests", "status": "completed", "conclusion": "success"},
                                         {"name": "lint", "status": "completed", "conclusion": "failure"},
                                         {"name": "build", "status": "in_progress"}]}
WRITES = [
    ("github_create_issue", {"repo": "me/app", "title": "Bug", "body": "It broke", "labels": ["bug"]}, "It broke",
     [("issue_write", {"method": "create", "owner": "me", "repo": "app", "title": "Bug", "body": "It broke", "labels": ["bug"]})]),
    ("github_comment", {"repo": "me/app", "number": 3, "body": "Thanks"}, "On: Old bug\n\nThanks",
     [("add_issue_comment", {"owner": "me", "repo": "app", "issue_number": 3, "body": "Thanks"})]),
    ("github_set_issue", {"repo": "me/app", "number": 3, "state": "not planned"}, "Old bug\nAs: not planned",
     [("issue_write", {"method": "update", "owner": "me", "repo": "app", "issue_number": 3, "state": "closed", "state_reason": "not_planned"})]),
    ("github_create_pull", {"repo": "me/app", "title": "New", "head": "fix", "base": "master"}, "From fix into master",
     [("create_pull_request", {"owner": "me", "repo": "app", "title": "New", "head": "fix", "base": "master", "body": "", "draft": False})]),
    ("github_merge_pull", {"repo": "me/app", "number": 5, "method": "squash"}, "FAILED: lint; still running: build; 1 passed",
     [("merge_pull_request", {"owner": "me", "repo": "app", "pullNumber": 5, "merge_method": "squash", "expectedHeadSha": "abc1234def"})]),
    ("github_create_project", {"title": "Plan"}, "Plan\nOwner: me",
     [("projects_write", {"method": "create_project", "owner": "me", "owner_type": "user", "title": "Plan"})]),
    ("github_project_item", {"project": 4, "repo": "me/app", "number": 3, "kind": "issue", "field": "Status", "value": "Done"}, "Set Status to Done",
     [("projects_write", {"owner": "me", "owner_type": "user", "project_number": 4, "method": "add_project_item", "item_owner": "me",
                          "item_repo": "app", "item_type": "issue", "issue_number": 3}),
      ("projects_write", {"owner": "me", "owner_type": "user", "project_number": 4, "method": "update_project_item", "item_id": 77,
                          "updated_field": {"name": "Status", "value": "Done"}})]),
    ("github_project_update", {"project": 4, "status": "on track", "text": "Going well"}, "Status: on track\n\nGoing well",
     [("projects_write", {"owner": "me", "owner_type": "user", "project_number": 4, "method": "create_project_status_update",
                          "status": "ON_TRACK", "body": "Going well"})]),
]


@pytest.fixture
def hub(world):
    world.answers = {
        "get_me": {"login": "me"}, "issue_read": {"title": "Old bug", "html_url": "https://github.com/me/app/issues/3"},
        "pull_request_read": lambda q: PULL if q["method"] == "get" else RUNS,
        "projects_get": {"title": "Roadmap", "public": False}, "projects_write": {"item_id": 77, "number": 9},
        "issue_write": {"url": "https://github.com/me/app/issues/9"}}
    return world


def written(world):
    return [c for c in world.calls if c[0] in acc.GITHUB_WRITES]


@pytest.mark.parametrize("name, args, card, calls", WRITES, ids=[w[0] for w in WRITES])
async def test_changes_on_github_wait_for_approval(a, hub, name, args, card, calls):
    a.yes = False
    assert not (await use(a, name, **args)).ok and written(hub) == [] and len(a.asked) == 1
    a.yes = True
    r = await use(a, name, **args)
    assert r.ok, r.output
    assert written(hub) == calls and card in a.asked[1][2]
    a.confirm = None
    assert not (await use(a, name, **args)).ok and written(hub) == calls


@pytest.mark.parametrize("change, why", [
    ({"merged": True, "state": "closed"}, "already merged"), ({"state": "closed"}, "already closed"),
    ({"draft": True}, "draft"), ({"mergeable_state": "dirty"}, "conflicts"), ({"head": {}}, "could not be read")])
async def test_what_cannot_be_merged_is_not_asked_about(a, hub, change, why):
    hub.answers["pull_request_read"] = {**PULL, **change}
    r = await use(a, "github_merge_pull", repo="me/app", number=5)
    assert not r.ok and why in r.output and a.asked == [] and written(hub) == []


async def test_a_change_without_an_answer_may_have_worked(a, hub):
    real = hub.handle_async_request

    async def lost(request):
        if b"create_pull_request" in await request.aread() and b"tools/call" in request.content:
            raise httpx.ReadTimeout("")
        return await real(request)
    hub.handle_async_request = lost
    r = await use(a, "github_create_pull", repo="me/app", title="x", head="a", base="b")
    assert not r.ok and "may have worked" in r.output


async def test_one_always_covers_every_comment(a, hub):
    a.yes = "always"
    assert (await use(a, "github_comment", repo="me/app", number=3, body="One")).ok and "comments" in a.always
    a.yes = False
    assert (await use(a, "github_comment", repo="me/other", number=9, body="Another")).ok and len(a.asked) == 1
    assert not (await use(a, "github_set_issue", repo="me/app", number=3, state="done")).ok  # a kind of its own
    a.yes = "always"
    for name, args, *_ in WRITES:
        await use(a, name, **args)
    assert sorted(a.ws.permissions.kinds()) == ["close", "comment"]  # creating and merging can't be granted
    a.asked.clear()
    await use(a, "github_set_issue", repo="me/app", number=3, state="open")
    assert a.asked == []
    await use(a, "github_merge_pull", repo="me/app", number=5)
    assert len(a.asked) == 1 and a.always == ""


async def test_closing_needs_an_issue(a, hub):
    hub.answers["issue_read"] = {"title": "A pull", "html_url": "https://github.com/me/app/pull/3"}
    assert "is a pull request" in (await use(a, "github_set_issue", repo="me/app", number=3, state="done")).output
    assert a.asked == []


async def test_boards_are_listed_and_read(a, hub):
    pages = {"": {"items": [{"content": {"number": 3, "title": "Old bug", "repository": "me/app"},
                             "fields": [{"name": "Status", "value": {"name": "Todo"}}]}],
                  "pageInfo": {"hasNextPage": True, "nextCursor": "c"}},
             "c": {"items": [{"content": {"title": "An idea"}}], "pageInfo": {"hasNextPage": False}}}
    hub.answers["projects_list"] = lambda q: (
        {"projects": [{"number": 4, "title": "Roadmap"}]} if q["method"] == "list_projects" else pages[q.get("after", "")])
    assert (await use(a, "github_projects")).output == "4: Roadmap"
    r = await use(a, "github_projects", project=4)
    assert "[Todo] me/app#3: Old bug\n[no status] An idea" in r.output


# ---- signing in ------------------------------------------------------------------------------
def browser(monkeypatch, asked, **changes):
    """Stands in for the browser: comes back at once from Google's page."""
    async def launch(_, url):
        q = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        asked.append((url, q))
        back = {"state": q["state"], "code": "c0de", **changes}

        async def visit():
            async with httpx.AsyncClient() as c:
                asked.append((await c.get(q["redirect_uri"], params={k: v for k, v in back.items() if v})).status_code)
        asked.append(asyncio.create_task(visit()))
    monkeypatch.setattr(desktop, "launch", launch)


async def test_signing_in_to_google(tmp_path, world, monkeypatch):
    asked = []
    browser(monkeypatch, asked)
    accounts = acc.Accounts(tmp_path / "new" / "accounts.json", transport=world)
    await accounts.connect("google", " id ", "secret")
    url, q = asked[0]
    assert url.startswith(acc.AUTH) and q["redirect_uri"].startswith("http://127.0.0.1:") and "secret" not in url
    assert not any(s in q["scope"] for s in ("gmail.send", "gmail.compose", "gmail.modify", "mail.google.com"))
    form = world.forms[0][1]
    assert form["code"] == "c0de" and acc.base64.urlsafe_b64encode(
        acc.hashlib.sha256(form["code_verifier"].encode()).digest()).rstrip(b"=").decode() == q["code_challenge"]
    assert accounts.on("google") and stat.S_IMODE(accounts.path.stat().st_mode) == 0o600
    assert acc.Accounts(accounts.path).view() == {"github": False, "google": True}


@pytest.mark.parametrize("changes, scope, why", [
    ({"code": "", "error": "access_denied"}, None, "access_denied"),
    ({}, acc.SCOPES[0], "every box"),
    ({"state": "wrong"}, None, "too long"),
])
async def test_a_sign_in_that_fails_leaves_nothing(tmp_path, world, monkeypatch, changes, scope, why):
    monkeypatch.setattr(acc, "SIGN_IN_TIME", 0.5)
    browser(monkeypatch, [], **changes)
    world.scope = scope or world.scope
    accounts = acc.Accounts(tmp_path / "accounts.json", transport=world)
    with pytest.raises(acc.AccountError, match=why):
        await accounts.connect("google", "id", "secret")
    assert not accounts.on("google") and not accounts.path.exists()


async def test_github_needs_the_gh_command(tmp_path, world, monkeypatch):
    async def run(*_, **__):
        raise desktop.DesktopError("gh is not installed")
    monkeypatch.setattr(desktop, "run", run)
    accounts = acc.Accounts(tmp_path / "accounts.json", transport=world)
    with pytest.raises(acc.AccountError, match="gh auth login"):
        await accounts.connect("github")
    assert not accounts.on("github")
