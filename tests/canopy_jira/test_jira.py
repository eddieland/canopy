"""canopy's Jira connector (DESIGN §30) and poster (§29, §46), against a local stand-in for Jira Cloud's REST API."""

import contextlib
import json
import os
import threading
import urllib.parse
from collections.abc import Callable, Generator, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar, Final, override
from unittest import mock

import canopy_jira
import pytest
from canopy_jira import Sites, connect, post

from canopy.core import config, conversation, db, observe, records, sql, workspace
from canopy.core.config import Source
from canopy.core.context import Context
from canopy.core.vocab import ConnectorRunStatus, DoneCommentStatus, TicketState
from canopy.infra import logs, procs
from canopy.loop import done_comments
from tests.canopy.helpers import done_and_merged
from tests.conftest import TRACKER_SOURCE, CanopyEnv, invoke

#: What the stand-in pages by: smaller than the connector asks for, so every read crosses a page.
PAGE: Final = 2
EMAIL: Final = "op@example.com"
TOKEN: Final = "ATATT-secret-token"  # noqa: S105
#: The id the stand-in gives the first comment posted on a ticket that holds none.
POSTED: Final = 10000


def doc(*paragraphs: str) -> dict[str, Any]:
    """An Atlassian Document Format document of plain paragraphs, as Jira's v3 API sends text."""
    content = [{"type": "paragraph", "content": [{"type": "text", "text": p}]} for p in paragraphs]
    return {"type": "doc", "version": 1, "content": content}


def labelled(at: str, added: Sequence[str], before: Sequence[str] = ()) -> dict[str, Any]:
    """A changelog entry adding `added` to the labels `before`."""
    item = {
        "field": "labels",
        "fieldtype": "jira",
        "fieldId": "labels",
        "fromString": " ".join(before),
        "toString": " ".join([*before, *added]),
    }
    return {"id": at, "created": at, "items": [item]}


@dataclass
class Comment:
    id: str
    created: str
    body: object = None
    author: str | None = "acc-alice"


@dataclass
class Issue:
    key: str
    summary: str = "Fix the build"
    description: object = None
    category: str = "indeterminate"
    labels: list[str] = field(default_factory=list[str])
    updated: str = "2026-10-18T09:00:00.000+0000"
    blocked_by: list[str] = field(default_factory=list[str])
    blocks: list[str] = field(default_factory=list[str])
    comments: list[Comment] = field(default_factory=list[Comment])
    history: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    #: Its resolution's name; None for none.
    resolution: str | None = None
    #: When its status's category last changed, and when it was resolved; None where Jira sends neither.
    category_changed: str | None = None
    resolved: str | None = None


@dataclass
class Jira:
    """Jira's state, and what each request should do.

    `query` is the keys the JQL search returns, in order. `inline` is how many changelog entries a fetch carries, the
    newest; None for all. `fail` maps a path to the HTTP status it answers with.
    """

    issues: dict[str, Issue] = field(default_factory=dict[str, Issue])
    query: list[str] = field(default_factory=list[str])
    inline: int | None = None
    #: Whether a fetch's changelog says how many entries the whole one has.
    totals: bool = True
    fail: dict[str, int] = field(default_factory=dict[str, int])
    #: How many requests next, to any path, are answered in full but have their replies cut off halfway.
    cuts: int = 0
    #: Each request: its method, path, query, Authorization header, and body.
    seen: list[tuple[str, str, dict[str, str], str | None, Any]] = field(
        default_factory=list[tuple[str, str, dict[str, str], str | None, Any]],
    )

    def add(self, *issues: Issue) -> None:
        for issue in issues:
            self.issues[issue.key] = issue

    def paths(self) -> list[str]:
        return [f"{method} {path}" for method, path, _, _, _ in self.seen]

    def handle(
        self,
        method: str,
        path: str,
        params: Mapping[str, str],
        body: Mapping[str, Any] | None,
    ) -> Mapping[str, Any]:
        if body is not None and (method, path) == ("POST", "/rest/api/3/search/jql"):
            start = int(body.get("nextPageToken") or 0)
            keys = self.query[start : start + PAGE]
            reply: dict[str, Any] = {"issues": [self.node(self.issues[k]) for k in keys]}
            if start + PAGE < len(self.query):
                reply["nextPageToken"] = str(start + PAGE)
            return reply
        if body is not None and (method, path) == ("POST", "/rest/api/3/issue/bulkfetch"):
            log = "changelog" in body.get("expand", [])
            found = [self.issues[k] for k in body["issueIdsOrKeys"] if k in self.issues]
            return {"issues": [self.node(i, changelog=log) for i in found], "issueErrors": []}
        key, _, what = path.removeprefix("/rest/api/3/issue/").partition("/")
        issue = self.issues[urllib.parse.unquote(key)]
        if body is not None and (method, what) == ("POST", "comment"):
            posted = Comment(str(POSTED + len(issue.comments)), "2026-12-03T10:00:00.000+0000", body["body"], "acc-op")
            issue.comments.append(posted)
            return self.comment(posted)
        start = int(params["startAt"])
        if what == "comment":
            ordered = sorted(issue.comments, key=lambda c: c.created, reverse=params.get("orderBy") == "-created")
            page = [self.comment(c) for c in ordered[start : start + PAGE]]
            return {"startAt": start, "maxResults": PAGE, "total": len(ordered), "comments": page}
        assert what == "changelog", path
        values = issue.history[start : start + PAGE]
        return {
            "startAt": start,
            "total": len(issue.history),
            "isLast": start + PAGE >= len(issue.history),
            "values": values,
        }

    def node(self, issue: Issue, *, changelog: bool = False) -> dict[str, Any]:
        blocks = {"name": "Blocks", "inward": "is blocked by", "outward": "blocks"}
        links = [{"type": blocks, "inwardIssue": {"key": k}} for k in issue.blocked_by]
        links += [{"type": blocks, "outwardIssue": {"key": k}} for k in issue.blocks]
        relates = {"name": "Relates", "inward": "relates to", "outward": "relates to"}
        links.append({"type": relates, "inwardIssue": {"key": "OTHER-1"}})
        found: dict[str, Any] = {
            "id": f"1{len(issue.key)}",
            "key": issue.key,
            "fields": {
                "summary": issue.summary,
                "description": issue.description,
                "status": {"name": "Whatever it is called", "statusCategory": {"key": issue.category}},
                "labels": issue.labels,
                "updated": issue.updated,
                "issuelinks": links,
                "resolution": None if issue.resolution is None else {"id": "1", "name": issue.resolution},
                "statuscategorychangedate": issue.category_changed,
                "resolutiondate": issue.resolved,
            },
        }
        if changelog:
            shown = issue.history if self.inline is None else issue.history[len(issue.history) - self.inline :]
            found["changelog"] = {"startAt": 0, "maxResults": len(shown), "histories": shown}
            if self.totals:
                found["changelog"]["total"] = len(issue.history)
        return found

    @staticmethod
    def comment(c: Comment) -> dict[str, Any]:
        found: dict[str, Any] = {"id": c.id, "created": c.created, "body": c.body}
        if c.author is not None:
            found["author"] = {"accountId": c.author, "displayName": "Alice"}
        return found


class _Api(BaseHTTPRequestHandler):
    jira: ClassVar[Jira]

    def do_GET(self) -> None:
        self._answer(None)

    def do_POST(self) -> None:
        self._answer(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))

    def _answer(self, body: Mapping[str, Any] | None) -> None:
        url = urllib.parse.urlsplit(self.path)
        params = dict(urllib.parse.parse_qsl(url.query))
        _Api.jira.seen.append((self.command, url.path, params, self.headers["Authorization"], body))
        status = _Api.jira.fail.get(url.path)
        if status is not None:
            self.send_response(status)
            self.end_headers()
            self.wfile.write(b'{"errorMessages": ["no"]}')
            return
        reply = json.dumps(_Api.jira.handle(self.command, url.path, params, body)).encode()
        # Jira answers a comment it made with 201.
        self.send_response(201 if self.command == "POST" and url.path.endswith("/comment") else 200)
        self.send_header("Content-Length", str(len(reply)))
        self.end_headers()
        if _Api.jira.cuts:
            _Api.jira.cuts -= 1
            self.wfile.write(reply[: len(reply) // 2])
            self.close_connection = True
            return
        self.wfile.write(reply)

    @override
    def log_message(self, format: str, *args: Any) -> None:
        del format, args


class _Redirect(BaseHTTPRequestHandler):
    to: ClassVar[str]

    def do_POST(self) -> None:
        self.send_response(302)
        self.send_header("Location", _Redirect.to)
        self.end_headers()

    @override
    def log_message(self, format: str, *args: Any) -> None:
        del format, args


class _Listener(BaseHTTPRequestHandler):
    heard: ClassVar[list[str | None]] = []

    def do_POST(self) -> None:
        _Listener.heard.append(self.headers["Authorization"])
        self.send_response(200)
        self.end_headers()

    @override
    def log_message(self, format: str, *args: Any) -> None:
        del format, args


@contextlib.contextmanager
def serving(handler: type[BaseHTTPRequestHandler]) -> Generator[str]:
    """Serve `handler` on a local port until the block ends. Yields its URL."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


@pytest.fixture
def jira() -> Generator[tuple[Jira, str]]:
    """A stand-in for Jira Cloud's REST API, holding no tickets. Yields it and its URL."""
    fake = Jira()
    _Api.jira = fake
    with mock.patch.object(canopy_jira, "RETRY_PAUSES", (0.0, 0.0)), serving(_Api) as url:
        yield fake, url


@pytest.fixture
def credentials(tmp_path: Path) -> Path:
    """A credentials file of the operator's, closed to others."""
    path = tmp_path / "jira-credentials"
    path.write_text(f"{EMAIL}:{TOKEN}\n")
    path.chmod(0o600)
    return path


@dataclass(frozen=True)
class Read:
    """One run of the connector: its exit code, the lines it printed, and its stderr."""

    code: int
    lines: Sequence[Mapping[str, Any]]
    err: str

    def kinds(self) -> list[tuple[str, str]]:
        """Each line's kind and subject: a ticket's key, a comment's id."""
        return [(line["kind"], line.get("key") or line.get("id") or "") for line in self.lines]

    def end(self) -> Mapping[str, Any]:
        assert self.lines[-1]["kind"] == "end"
        return self.lines[-1]

    def ticket(self, key: str) -> Mapping[str, Any]:
        return next(line for line in self.lines if line["kind"] == "ticket" and line["key"] == key)


def read(url: str, request: object, credentials: Path, *, site: str = "acme.atlassian.net") -> Read:
    """Run the connector for `request`, against the stand-in at `url`."""
    argv = ["--site", site, "--credentials-file", str(credentials)]
    result = invoke(connect.main, argv, stdin=json.dumps(request), obj=Sites(lambda _: url))
    return Read(result.exit_code, [json.loads(line) for line in result.stdout.splitlines()], result.stderr)


# Reading


def test_a_watched_ticket_prints_its_ticket_its_new_comments_then_the_query_its_blockers_and_the_end(
    jira: tuple[Jira, str],
    credentials: Path,
) -> None:
    fake, url = jira
    fake.add(
        Issue(
            "PROJ-1",
            summary="Fix  the\nbuild",
            description=doc("The build is red.", "See CI."),
            labels=["agent", "needs-human"],
            updated="2026-10-18T11:00:00.000+0200",
            blocked_by=["PROJ-9"],
            blocks=["PROJ-5"],
            comments=[
                Comment("101", "2026-10-18T08:00:00.000+0000", doc("old")),
                Comment("102", "2026-10-18T10:00:00.000+0000", doc("Which branch?")),
                Comment("103", "2026-10-18T10:30:00.000+0000", doc("main"), author=None),
            ],
            history=[
                labelled("2026-10-17T09:00:00.000+0000", ["agent"]),
                labelled("2026-10-18T09:30:00.000+0000", ["needs-human"], before=["agent"]),
            ],
        ),
        Issue("PROJ-2", labels=["agent"]),
        Issue("PROJ-3", category="done"),
        Issue("PROJ-9", summary="Upgrade the runner", category="done"),
    )
    fake.query = ["PROJ-2", "PROJ-1", "PROJ-3"]
    request = {"query": "project = PROJ", "tickets": [{"key": "PROJ-1", "comments_since": "2026-10-18T10:00:00Z"}]}

    found = read(url, request, credentials)

    assert (found.code, found.err) == (0, "")
    assert found.kinds() == [
        ("ticket", "PROJ-1"),
        ("comment", "102"),
        ("comment", "103"),
        ("ticket", "PROJ-2"),
        ("ticket", "PROJ-9"),
        ("end", ""),
    ]
    assert found.ticket("PROJ-1") == {
        "kind": "ticket",
        "key": "PROJ-1",
        "title": "Fix the build",
        "body": "The build is red.\nSee CI.",
        "state": "open",
        "labels": [
            {"name": "agent", "added_at": "2026-10-17T09:00:00+00:00"},
            {"name": "needs-human", "added_at": "2026-10-18T09:30:00+00:00"},
        ],
        "blockers": ["PROJ-9"],
        "updated_at": "2026-10-18T09:00:00+00:00",
    }
    assert found.lines[1:3] == [
        {
            "kind": "comment",
            "ticket": "PROJ-1",
            "id": "102",
            "author": "acc-alice",
            "time": "2026-10-18T10:00:00+00:00",
            "body": "Which branch?",
        },
        {
            "kind": "comment",
            "ticket": "PROJ-1",
            "id": "103",
            "author": "unknown",
            "time": "2026-10-18T10:30:00+00:00",
            "body": "main",
        },
    ]
    assert found.ticket("PROJ-2")["labels"] == [{"name": "agent"}], "a ticket only the query returned has no times"
    assert found.ticket("PROJ-9")["state"] == "closed"
    assert found.end() == {"kind": "end", "tickets": ["PROJ-1", "PROJ-2", "PROJ-9"], "query": ["PROJ-2", "PROJ-1"]}


@pytest.mark.parametrize(
    ("resolution", "closed_as"),
    [
        ("Done", "done"),
        ("Fixed", "done"),
        ("Won't Do", "declined"),
        ("Won\N{RIGHT SINGLE QUOTATION MARK}t Fix", "declined"),
        ("Duplicate", "declined"),
        ("Cannot Reproduce", "declined"),
        ("Shipped to staging", None),
        (None, None),
    ],
)
def test_a_closed_ticket_says_when_it_closed_and_how_where_its_resolution_says(
    jira: tuple[Jira, str],
    credentials: Path,
    resolution: str | None,
    closed_as: str | None,
) -> None:
    """A closed ticket's line has its close time, and done or declined only for a resolution canopy knows."""
    fake, url = jira
    fake.add(
        Issue(
            "PROJ-1",
            category="done",
            resolution=resolution,
            category_changed="2026-10-18T12:00:00.000+0200",
            resolved="2026-10-18T11:00:00.000+0000",
        ),
    )

    line = read(url, {"tickets": [{"key": "PROJ-1"}]}, credentials).ticket("PROJ-1")

    assert line["closed_at"] == "2026-10-18T10:00:00+00:00", "the time its category changed, not its resolution's"
    assert line.get("closed_as") == closed_as


def test_a_closed_tickets_time_falls_back_to_its_resolutions_and_an_open_one_says_neither(
    jira: tuple[Jira, str],
    credentials: Path,
) -> None:
    """Without a category change time a close is the resolution's; an open ticket's resolution is not a close."""
    fake, url = jira
    fake.add(
        Issue("PROJ-1", category="done", resolution="Done", resolved="2026-10-18T11:00:00.000+0000"),
        Issue("PROJ-2", category="done"),
        Issue("PROJ-3", resolution="Done", category_changed="2026-10-18T12:00:00.000+0000"),
    )

    found = read(url, {"tickets": [{"key": "PROJ-1"}, {"key": "PROJ-2"}, {"key": "PROJ-3"}]}, credentials)

    assert found.ticket("PROJ-1")["closed_at"] == "2026-10-18T11:00:00+00:00"
    assert "closed_at" not in found.ticket("PROJ-2"), "the read's own time stands in, in the journal"
    assert {"closed_at", "closed_as"}.isdisjoint(found.ticket("PROJ-3"))


def test_the_query_is_read_to_its_last_page(jira: tuple[Jira, str], credentials: Path) -> None:
    fake, url = jira
    keys = [f"PROJ-{n}" for n in range(1, 8)]
    fake.add(*(Issue(k) for k in keys))
    fake.query = keys

    found = read(url, {"query": "project = PROJ"}, credentials)

    assert found.end() == {"kind": "end", "tickets": keys, "query": keys}
    searches = [body for method, path, _, _, body in fake.seen if path.endswith("/search/jql")]
    assert [s.get("nextPageToken") for s in searches] == [None, "2", "4", "6"]
    assert all(s["jql"] == "project = PROJ" and "description" in s["fields"] for s in searches)


def test_a_query_past_its_bound_is_not_read_and_says_so(jira: tuple[Jira, str], credentials: Path) -> None:
    fake, url = jira
    fake.add(*(Issue(f"PROJ-{n}") for n in range(1, 5)))
    fake.query = list(fake.issues)

    with mock.patch.object(connect, "MAX_QUERY", 3):
        found = read(url, {"query": "project = PROJ"}, credentials)

    assert found.code == 1
    assert "query" not in found.end(), "a query cut short never reads as its result"
    assert "narrow tracker.query" in found.err


def test_comments_are_read_newest_first_and_stop_at_one_older_than_asked(
    jira: tuple[Jira, str],
    credentials: Path,
) -> None:
    fake, url = jira
    times = [f"2026-10-{day:02}T10:00:00.000+0000" for day in range(1, 11)]
    fake.add(Issue("PROJ-1", comments=[Comment(str(100 + n), t, doc(f"c{n}")) for n, t in enumerate(times)]))

    found = read(url, {"tickets": [{"key": "PROJ-1", "comments_since": "2026-10-08T10:00:00+00:00"}]}, credentials)

    assert [line["id"] for line in found.lines if line["kind"] == "comment"] == ["107", "108", "109"]
    comment_pages = [p for method, path, p, _, _ in fake.seen if path.endswith("/comment")]
    assert [p["startAt"] for p in comment_pages] == ["0", "2"], "it stops at the page holding an older comment"
    assert all(p["orderBy"] == "-created" for p in comment_pages)

    every = read(url, {"tickets": [{"key": "PROJ-1"}]}, credentials)
    assert len([line for line in every.lines if line["kind"] == "comment"]) == len(times)


def test_a_changelog_cut_short_in_the_fetch_is_read_whole_on_its_own(jira: tuple[Jira, str], credentials: Path) -> None:
    fake, url = jira
    noise: list[dict[str, Any]] = [
        {"id": str(n), "created": f"2026-10-0{n}T00:00:00.000+0000", "items": []} for n in range(2, 7)
    ]
    fake.add(Issue("PROJ-1", labels=["agent"], history=[labelled("2026-10-01T00:00:00.000+0000", ["agent"]), *noise]))
    fake.inline = 2

    found = read(url, {"tickets": [{"key": "PROJ-1"}]}, credentials)

    assert found.ticket("PROJ-1")["labels"] == [{"name": "agent", "added_at": "2026-10-01T00:00:00+00:00"}]
    assert "GET /rest/api/3/issue/PROJ-1/changelog" in fake.paths()


def test_a_changelog_that_does_not_say_its_length_is_read_whole_on_its_own(
    jira: tuple[Jira, str],
    credentials: Path,
) -> None:
    fake, url = jira
    fake.add(Issue("PROJ-1", labels=["agent"], history=[labelled("2026-10-01T00:00:00.000+0000", ["agent"])]))
    fake.totals = False
    fake.inline = 0

    found = read(url, {"tickets": [{"key": "PROJ-1"}]}, credentials)

    assert found.ticket("PROJ-1")["labels"] == [{"name": "agent", "added_at": "2026-10-01T00:00:00+00:00"}]


def test_a_ticket_without_labels_reads_no_changelog(jira: tuple[Jira, str], credentials: Path) -> None:
    fake, url = jira
    fake.add(Issue("PROJ-1", history=[{"id": "1", "created": "2026-10-01T00:00:00.000+0000", "items": []}]))
    fake.inline = 0

    read(url, {"tickets": [{"key": "PROJ-1"}]}, credentials)

    assert not [p for p in fake.paths() if p.endswith("/changelog")]


def test_a_ticket_jira_does_not_return_is_left_off_the_end_even_when_the_query_returns_it(
    jira: tuple[Jira, str],
    credentials: Path,
) -> None:
    fake, url = jira
    fake.add(Issue("PROJ-1"), Issue("PROJ-2", comments=[Comment("201", "2026-10-18T10:00:00.000+0000")]))
    fake.query = ["PROJ-2"]
    fake.fail["/rest/api/3/issue/PROJ-2/comment"] = 500
    request = {"query": "x", "tickets": [{"key": "PROJ-1"}, {"key": "PROJ-2"}, {"key": "GONE-1"}]}

    found = read(url, request, credentials)

    assert found.code == 1
    assert found.kinds() == [("ticket", "PROJ-1"), ("end", "")]
    assert found.end() == {"kind": "end", "tickets": ["PROJ-1"], "query": ["PROJ-2"]}
    assert "cannot read GONE-1: Jira did not return it" in found.err
    assert "cannot read PROJ-2: HTTP 500" in found.err
    assert fake.paths().count("GET /rest/api/3/issue/PROJ-2/comment") == 3, "a read Jira failed is sent again, twice"


def test_a_read_whose_reply_is_cut_off_is_sent_again(jira: tuple[Jira, str], credentials: Path) -> None:
    fake, url = jira
    fake.add(Issue("PROJ-1"))
    fake.cuts = 2

    found = read(url, {"tickets": [{"key": "PROJ-1"}]}, credentials)

    assert found.code == 0
    assert found.end() == {"kind": "end", "tickets": ["PROJ-1"]}
    assert fake.paths().count("POST /rest/api/3/issue/bulkfetch") == 3


def test_a_blocker_jira_does_not_return_is_named_and_its_ticket_still_read(
    jira: tuple[Jira, str],
    credentials: Path,
) -> None:
    fake, url = jira
    fake.add(Issue("PROJ-1", blocked_by=["PROJ-8", "PROJ-9"]), Issue("PROJ-8", blocked_by=["PROJ-7"]))

    found = read(url, {"tickets": [{"key": "PROJ-1"}]}, credentials)

    assert found.code == 1
    assert found.end()["tickets"] == ["PROJ-1", "PROJ-8"], "a blocker's own blockers are not followed"
    assert "cannot read blocker PROJ-9" in found.err


def test_a_search_that_fails_reads_the_tickets_asked_and_no_query(jira: tuple[Jira, str], credentials: Path) -> None:
    fake, url = jira
    fake.add(Issue("PROJ-1"))
    fake.fail["/rest/api/3/search/jql"] = 400

    found = read(url, {"query": "nonsense ((", "tickets": [{"key": "PROJ-1"}]}, credentials)

    assert found.code == 1
    assert found.end() == {"kind": "end", "tickets": ["PROJ-1"]}
    assert "cannot read the query: HTTP 400" in found.err


def test_nothing_is_written_to_jira(jira: tuple[Jira, str], credentials: Path) -> None:
    fake, url = jira
    fake.add(Issue("PROJ-1", labels=["agent"], blocked_by=["PROJ-2"]), Issue("PROJ-2"))
    fake.query = ["PROJ-1"]

    read(url, {"query": "x", "tickets": [{"key": "PROJ-1"}]}, credentials)

    posts = {path for method, path, _, _, _ in fake.seen if method == "POST"}
    assert posts == {"/rest/api/3/search/jql", "/rest/api/3/issue/bulkfetch"}, "its posts are searches"


# What canopy records of it


def test_canopy_records_every_line_it_prints(jira: tuple[Jira, str], credentials: Path, canopy_env: CanopyEnv) -> None:
    fake, url = jira
    fake.add(
        Issue(
            "PROJ-1",
            labels=["agent"],
            blocked_by=["PROJ-9"],
            comments=[Comment("101", "2026-10-18T10:00:00.000+0000", doc("Which branch?"))],
            history=[labelled("2026-10-17T09:00:00.000+0000", ["agent"])],
        ),
        Issue("PROJ-2", labels=["agent"]),
        Issue("PROJ-9", category="done", resolution="Won't Do", category_changed="2026-10-18T12:00:00.000+0000"),
    )
    fake.query = ["PROJ-1", "PROJ-2"]
    conn = canopy_env.journal()
    db.touch_ticket(conn, "PROJ-1", "repo")
    source = Source(
        kind="tracker",
        cmd=f"canopy-connect-jira --site acme.atlassian.net --credentials-file {credentials}",
    )
    request = observe.Request(query="project = PROJ", tickets=[observe.AskedTicket("PROJ-1")])

    found = observe.observe(
        conn,
        config.load(canopy_env.root, canopy_env.user_file),
        InProcess(url),
        source,
        request,
        log=logs.for_tick(None),
    )

    assert (found.status, found.refused, found.missed) == (ConnectorRunStatus.OK, {}, None)
    assert found.query_result == ["PROJ-1", "PROJ-2"]
    assert found.recorded == {"ticket": 3, "comment": 1}
    tickets = {
        t.key: t for t in records.fetch_all(conn, records.ObservedTicket, sql.select("*").from_("observed_tickets"))
    }
    assert tickets["PROJ-9"].state is TicketState.CLOSED
    assert json.loads(tickets["PROJ-1"].blockers) == ["PROJ-9"]


@dataclass(frozen=True)
class InProcess:
    """A runner that runs a Jira program in this process against the stand-in at `url`, as canopy would run it."""

    url: str

    def run(
        self,
        args: Sequence[str],
        *,
        cwd: Path | None = None,
        env: Mapping[str, str] | None = None,
        stdin: str | None = None,
        timeout: float | None = None,
        idle_timeout: float | None = None,  # noqa: ARG002
        on_start: Callable[[int], None] | None = None,
        on_line: Callable[[str], None] | None = None,
        on_err_line: Callable[[str], None] | None = None,
        stdout_to_file: bool = False,
        max_stdout: int | None = None,
        unset: Iterable[str] = (),
    ) -> procs.Result:
        del cwd, env, timeout, on_start, on_err_line, stdout_to_file, max_stdout, unset
        program = {"canopy-connect-jira": connect.main, "canopy-post-jira": post.main}[args[0]]
        result = invoke(program, args[1:], stdin=stdin or "", obj=Sites(lambda _: self.url))
        for line in result.stdout.splitlines(keepends=True):
            if on_line is not None:
                on_line(line)
        return procs.Result(tuple(args), result.exit_code, result.stdout, result.stderr)

    def spawn(self, args: Sequence[str], *, cwd: Path, log_path: Path) -> int:
        raise AssertionError(f"a connector is run, never spawned: {args}, {cwd}, {log_path}")


# Posting


def send(url: str, request: object, credentials: Path, *, site: str = "acme.atlassian.net") -> Read:
    """Run the poster for `request`, against the stand-in at `url`."""
    argv = ["--site", site, "--credentials-file", str(credentials)]
    result = invoke(post.main, argv, stdin=json.dumps(request), obj=Sites(lambda _: url))
    return Read(result.exit_code, [json.loads(line) for line in result.stdout.splitlines()], result.stderr)


def comment_posts(fake: Jira) -> list[tuple[str, Any]]:
    """Each comment the stand-in was sent: its path, and its body."""
    return [(path, body) for method, path, _, _, body in fake.seen if method == "POST" and path.endswith("/comment")]


#: Where the stand-in takes PROJ-1's comments.
COMMENTS: Final = "/rest/api/3/issue/PROJ-1/comment"
DONE: Final = "CANOPY: This looks done: https://github.com/acme/api/pull/7 has merged. It is left open for a person."


def test_a_comment_that_names_no_issue_goes_on_the_ticket_its_key_names(
    jira: tuple[Jira, str],
    credentials: Path,
) -> None:
    fake, url = jira
    fake.add(Issue("PROJ-1"), Issue("PROJ-2"))

    found = send(url, {"ticket": "PROJ-1", "body": f"{DONE}\n\nsent by canopy"}, credentials)

    page = f"https://acme.atlassian.net/browse/PROJ-1?focusedCommentId={POSTED}"
    assert (found.code, found.err) == (0, "")
    assert found.lines == [{"kind": "comment", "id": POSTED, "url": page}, {"kind": "end", "submitted": True}]
    assert fake.paths() == [f"POST {COMMENTS}"], "its one request is the comment"
    [comment] = fake.issues["PROJ-1"].comments
    assert canopy_jira.document_text(comment.body) == f"{DONE}\nsent by canopy"
    assert not fake.issues["PROJ-2"].comments


def test_a_draft_goes_on_the_ticket_whose_page_it_names(jira: tuple[Jira, str], credentials: Path) -> None:
    fake, url = jira
    fake.add(Issue("PROJ-1"))
    for issue in ("https://acme.atlassian.net/browse/PROJ-1", "https://ACME.atlassian.net/browse/PROJ-1/?focus=1"):
        found = send(url, {"issue": issue, "ticket": "PROJ-1", "body": "Which branch should this go on?"}, credentials)
        assert (found.code, found.end()) == (0, {"kind": "end", "submitted": True})
    texts = [canopy_jira.document_text(c.body) for c in fake.issues["PROJ-1"].comments]
    assert texts == ["Which branch should this go on?"] * 2


@pytest.mark.parametrize(
    ("request_", "message"),
    [
        ([], "stdin is not a JSON object"),
        ({"body": "x"}, "is not a Jira ticket's key"),
        ({"ticket": "PROJ-1/../PROJ-2", "body": "x"}, "is not a Jira ticket's key"),
        ({"ticket": "GH 1", "body": "x"}, "is not a Jira ticket's key"),
        ({"ticket": 1, "body": "x"}, "is not a Jira ticket's key"),
        ({"ticket": "PROJ-1"}, "the body must be text that is not blank"),
        ({"ticket": "PROJ-1", "body": " \n"}, "the body must be text that is not blank"),
        ({"ticket": "PROJ-1", "body": "x" * 32768}, "longer than Jira takes"),
        ({"issue": None, "ticket": "PROJ-1", "body": "x"}, "the issue must be the ticket's page"),
        (
            {"issue": "https://acme.atlassian.net/browse/PROJ-2", "ticket": "PROJ-1", "body": "x"},
            "is not PROJ-1's page",
        ),
        ({"issue": "https://evil.example/browse/PROJ-1", "ticket": "PROJ-1", "body": "x"}, "is not PROJ-1's page"),
        ({"issue": "http://acme.atlassian.net/browse/PROJ-1", "ticket": "PROJ-1", "body": "x"}, "is not PROJ-1's page"),
        ({"issue": "https://github.com/acme/api/issues/1", "ticket": "PROJ-1", "body": "x"}, "is not PROJ-1's page"),
    ],
)
def test_a_comment_it_cannot_post_is_refused_and_says_nothing_was_posted(
    jira: tuple[Jira, str],
    credentials: Path,
    request_: object,
    message: str,
) -> None:
    fake, url = jira
    fake.add(Issue("PROJ-1"), Issue("PROJ-2"))
    found = send(url, request_, credentials)
    assert (found.code, found.lines) == (2, [{"kind": "end", "submitted": False}])
    assert message in found.err
    assert not fake.seen


def test_a_poster_without_usable_credentials_posts_nothing(jira: tuple[Jira, str], tmp_path: Path) -> None:
    fake, url = jira
    fake.add(Issue("PROJ-1"))
    path = tmp_path / "jira-credentials"
    path.write_text(f"{EMAIL}:{TOKEN}")
    path.chmod(0o644)

    found = send(url, {"ticket": "PROJ-1", "body": DONE}, path)

    assert (found.code, found.lines) == (2, [{"kind": "end", "submitted": False}])
    assert "is readable by others" in found.err
    assert TOKEN not in found.err
    assert not fake.seen


@pytest.mark.parametrize("status", [400, 401, 403, 404])
def test_a_comment_jira_refuses_is_not_posted_and_says_so(
    jira: tuple[Jira, str],
    credentials: Path,
    status: int,
) -> None:
    fake, url = jira
    fake.add(Issue("PROJ-1"))
    fake.fail[COMMENTS] = status

    found = send(url, {"ticket": "PROJ-1", "body": DONE}, credentials)

    assert (found.code, found.lines) == (1, [{"kind": "end", "submitted": False}])
    assert f"cannot comment on PROJ-1: HTTP {status}" in found.err
    assert len(comment_posts(fake)) == 1


def test_a_comment_jira_may_have_taken_prints_no_end_and_is_not_sent_again(
    jira: tuple[Jira, str],
    credentials: Path,
) -> None:
    fake, url = jira
    fake.add(Issue("PROJ-1"))
    # A server error, then a reply that broke off after Jira made the comment.
    fake.fail[COMMENTS] = 500
    failed = send(url, {"ticket": "PROJ-1", "body": DONE}, credentials)
    del fake.fail[COMMENTS]
    fake.cuts = 1
    cut = send(url, {"ticket": "PROJ-1", "body": DONE}, credentials)

    for found in (failed, cut):
        assert (found.code, found.lines) == (1, [])
        assert "the outcome is unknown, PROJ-1 may hold the comment" in found.err
    assert len(comment_posts(fake)) == 2, "one request each, never a second try"
    assert len(fake.issues["PROJ-1"].comments) == 1


def test_a_reply_that_names_no_comment_still_says_it_posted(jira: tuple[Jira, str], credentials: Path) -> None:
    fake, url = jira
    fake.add(Issue("PROJ-1"))
    with mock.patch.object(Jira, "comment", autospec=True, return_value={"created": "2026-12-03T10:00:00.000+0000"}):
        found = send(url, {"ticket": "PROJ-1", "body": DONE}, credentials)
    assert (found.code, found.lines) == (0, [{"kind": "comment"}, {"kind": "end", "submitted": True}])


def test_the_posters_credentials_go_only_in_the_header_and_only_to_the_site(
    jira: tuple[Jira, str],
    credentials: Path,
) -> None:
    fake, url = jira
    fake.add(Issue("PROJ-1"))

    found = send(url, {"ticket": "PROJ-1", "body": DONE}, credentials)

    assert {auth for _, _, _, auth, _ in fake.seen} == {"Basic b3BAZXhhbXBsZS5jb206QVRBVFQtc2VjcmV0LXRva2Vu"}
    assert TOKEN not in json.dumps([fake.paths(), comment_posts(fake), found.lines]) + found.err


def test_a_post_that_is_redirected_is_refused_and_the_credentials_do_not_follow_it(credentials: Path) -> None:
    _Listener.heard.clear()
    with serving(_Listener) as elsewhere, serving(_Redirect) as url:
        _Redirect.to = f"{elsewhere}{COMMENTS}"
        found = send(url, {"ticket": "PROJ-1", "body": DONE}, credentials)
    assert (found.code, found.lines) == (1, [{"kind": "end", "submitted": False}])
    assert "HTTP 302" in found.err
    assert not _Listener.heard


def test_the_text_is_plain_paragraphs_with_each_url_a_link_to_itself() -> None:
    link = "https://github.com/acme/api/pull/7"
    wiki = "https://en.wikipedia.org/wiki/Jira_(software)"

    def linked(url: str) -> dict[str, Any]:
        return {"type": "text", "text": url, "marks": [{"type": "link", "attrs": {"href": url}}]}

    def said(words: str) -> dict[str, Any]:
        return {"type": "text", "text": words}

    body = f"Merged: {link}.\r\nSee ({link}, {wiki}).\n\n \n**not bold**\n"
    assert post.document(body) == {
        "type": "doc",
        "version": 1,
        "content": [
            {
                "type": "paragraph",
                "content": [
                    said("Merged: "),
                    linked(link),
                    said("."),
                    {"type": "hardBreak"},
                    said("See ("),
                    linked(link),
                    said(", "),
                    linked(wiki),
                    said(")."),
                ],
            },
            {"type": "paragraph", "content": [said("**not bold**")]},
        ],
    }
    assert canopy_jira.document_text(post.document(body)) == f"Merged: {link}.\nSee ({link}, {wiki}).\n**not bold**"


def test_the_posters_help_ends_before_stdin_is_read() -> None:
    helped = invoke(post.main, ["--help"], stdin="not JSON")
    assert helped.exit_code == 0
    assert helped.stdout.startswith("Usage: canopy-post-jira [OPTIONS]")
    assert "--site" in helped.stdout
    assert "--credentials-file" in helped.stdout


def test_canopy_posts_its_done_comment_through_the_poster_and_reads_it_back_as_a_workers(
    jira: tuple[Jira, str],
    credentials: Path,
    canopy_env: CanopyEnv,
) -> None:
    fake, url = jira
    fake.add(Issue("PROJ-1"))
    at_site = f"--site acme.atlassian.net --credentials-file {credentials}"
    source = {"kind": "tracker", "cmd": f"canopy-connect-jira {at_site}", "post_cmd": f"canopy-post-jira {at_site}"}
    canopy_env.configure(
        canopy_env.private_file,
        {"trust": {"done_comment": True}, "connect": {"sources": {TRACKER_SOURCE: source}}},
    )
    conn = canopy_env.journal()
    cfg = config.load(canopy_env.root, canopy_env.user_file)
    ctx = Context(config=cfg, conn=conn, runner=InProcess(url), ws=workspace.load(canopy_env.root))
    done_and_merged(conn)

    with db.transaction(conn):
        assert done_comments.note(ctx, "PROJ-1")
    assert done_comments.post(ctx, logs.for_tick(None)) == 1
    assert done_comments.post(ctx, logs.for_tick(None)) == 0

    [row] = records.select(records.DoneComment).all(conn)
    assert (row.status, row.comment_id) == (DoneCommentStatus.SENT, str(POSTED))
    assert row.url == f"https://acme.atlassian.net/browse/PROJ-1?focusedCommentId={POSTED}"
    assert [path for path, _ in comment_posts(fake)] == [COMMENTS], "posted once"
    # Read back by the connector, it carries the workers' marks, so nothing takes it for the operator's reply.
    back = read(url, {"tickets": [{"key": "PROJ-1"}]}, credentials)
    [comment] = [line for line in back.lines if line["kind"] == "comment"]
    assert comment["body"] == row.body
    assert conversation.worker_marked(comment["body"], cfg.trust.comment_prefix, cfg.trust.comment_suffix)


# The site, the credentials, and the request


def test_the_credentials_go_only_in_the_header_and_only_to_the_site(jira: tuple[Jira, str], credentials: Path) -> None:
    fake, url = jira
    fake.add(Issue("PROJ-1"))

    found = read(url, {"tickets": [{"key": "PROJ-1"}]}, credentials)

    assert {auth for _, _, _, auth, _ in fake.seen} == {"Basic b3BAZXhhbXBsZS5jb206QVRBVFQtc2VjcmV0LXRva2Vu"}
    assert all(TOKEN not in json.dumps([path, params, body]) for _, path, params, _, body in fake.seen)
    assert TOKEN not in json.dumps(found.lines) + found.err


def test_a_redirect_is_refused_and_the_credentials_do_not_follow_it(credentials: Path) -> None:
    _Listener.heard.clear()
    with serving(_Listener) as elsewhere, serving(_Redirect) as url:
        _Redirect.to = f"{elsewhere}/rest/api/3/search/jql"
        found = read(url, {"query": "x"}, credentials)
    assert found.code == 1
    assert "HTTP 302" in found.err
    assert not _Listener.heard


@pytest.mark.parametrize(
    ("site", "host"),
    [
        ("acme.atlassian.net", "acme.atlassian.net"),
        ("https://Acme.atlassian.net/", "acme.atlassian.net"),
        ("jira.example.com:8443", "jira.example.com:8443"),
    ],
)
def test_a_site_is_a_host(site: str, host: str) -> None:
    assert canopy_jira.parse_site(site) == host


@pytest.mark.parametrize(
    "site",
    [
        "http://acme.atlassian.net",
        "https://acme.atlassian.net/jira",
        "https://user@acme.atlassian.net",
        "acme.atlassian.net?x=1",
        "ftp://acme.atlassian.net",
        "",
    ],
)
def test_a_site_that_is_not_one_host_over_https_is_refused(
    jira: tuple[Jira, str],
    credentials: Path,
    site: str,
) -> None:
    fake, url = jira
    found = read(url, {"query": "x"}, credentials, site=site)
    assert (found.code, found.lines) == (2, [])
    assert "is not a Jira site" in found.err
    assert not fake.seen


@pytest.mark.parametrize(
    ("text", "mode", "message"),
    [
        (f"{EMAIL}:{TOKEN}", 0o644, "is readable by others; run: chmod 600"),
        (TOKEN, 0o600, "must hold one line, EMAIL:API_TOKEN"),
        (f"{EMAIL}:", 0o600, "must hold one line, EMAIL:API_TOKEN"),
        (f"{EMAIL}:{TOKEN} extra", 0o600, "must hold one line, EMAIL:API_TOKEN"),
        (f"{EMAIL}:{TOKEN}\n{EMAIL}:{TOKEN}", 0o600, "must hold one line, EMAIL:API_TOKEN"),
    ],
)
def test_a_credentials_file_that_is_not_usable_is_refused_unquoted(
    jira: tuple[Jira, str],
    tmp_path: Path,
    text: str,
    mode: int,
    message: str,
) -> None:
    fake, url = jira
    path = tmp_path / "jira-credentials"
    path.write_text(text)
    path.chmod(mode)

    found = read(url, {"query": "x"}, path)

    assert (found.code, found.lines) == (2, [])
    assert message in found.err
    assert TOKEN not in found.err
    assert not fake.seen


def test_a_missing_or_special_credentials_file_is_refused(jira: tuple[Jira, str], tmp_path: Path) -> None:
    _, url = jira
    assert "cannot read the credentials file" in read(url, {}, tmp_path / "none").err
    fifo = tmp_path / "fifo"
    os.mkfifo(fifo, 0o600)
    assert "is not a regular file" in read(url, {}, fifo).err


def test_the_credentials_file_defaults_to_the_operators_config(tmp_path: Path) -> None:
    with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(tmp_path)}):
        assert canopy_jira.default_credentials_file() == tmp_path / "canopy" / "jira-credentials"


@pytest.mark.parametrize(
    ("request_", "message"),
    [
        ([], "stdin is not a JSON object"),
        ({"query": "  "}, "the query must be JQL"),
        ({"tickets": "PROJ-1"}, "tickets must be a list"),
        ({"tickets": [{"key": "PROJ 1"}]}, "is not a ticket's key"),
        ({"tickets": ["PROJ-1"]}, "is not a ticket's key"),
        ({"tickets": [{"key": "PROJ-1", "comments_since": "yesterday"}]}, "is not an ISO 8601 time"),
        ({"tickets": [{"key": f"P-{n}"} for n in range(1001)]}, "at most 1000"),
    ],
)
def test_a_request_it_cannot_use_is_refused(
    jira: tuple[Jira, str],
    credentials: Path,
    request_: object,
    message: str,
) -> None:
    fake, url = jira
    found = read(url, request_, credentials)
    assert (found.code, found.lines) == (2, [])
    assert message in found.err
    assert not fake.seen


def test_an_empty_request_reads_nothing_and_ends(jira: tuple[Jira, str], credentials: Path) -> None:
    fake, url = jira
    found = read(url, {"prs": ["https://github.com/acme/api/pull/7"]}, credentials)
    assert (found.code, found.lines) == (0, [{"kind": "end", "tickets": []}])
    assert not fake.seen


def test_help_ends_before_stdin_is_read() -> None:
    for flag in ("--help", "-h"):
        helped = invoke(connect.main, [flag], stdin="not JSON")
        assert helped.exit_code == 0
        assert helped.stdout.startswith("Usage: canopy-connect-jira [OPTIONS]")
        assert "--credentials-file" in helped.stdout


def test_a_command_line_it_cannot_use_is_a_usage_error_and_sends_nothing(
    jira: tuple[Jira, str],
    credentials: Path,
) -> None:
    fake, url = jira
    missing = invoke(connect.main, stdin="{}", obj=Sites(lambda _: url))
    assert missing.exit_code == 2
    assert "Missing option '--site'" in missing.stderr
    unknown = ["--site", "acme.atlassian.net", "--credentials-file", str(credentials), "--token", "x"]
    refused = invoke(connect.main, unknown, stdin="{}", obj=Sites(lambda _: url))
    assert refused.exit_code == 2
    assert "No such option '--token'" in refused.stderr
    assert not fake.seen


# Jira's rich text


def test_a_documents_text_keeps_its_blocks_lists_mentions_and_links() -> None:
    document = {
        "type": "doc",
        "content": [
            {
                "type": "paragraph",
                "content": [
                    {"type": "text", "text": "Ask ", "marks": [{"type": "strong"}]},
                    {"type": "mention", "attrs": {"id": "acc-1", "text": "@Alice"}},
                    {"type": "text", "text": " about"},
                    {"type": "hardBreak"},
                    {"type": "inlineCard", "attrs": {"url": "https://example.com/x"}},
                    {"type": "emoji", "attrs": {"shortName": ":tada:", "text": "🎉"}},
                ],
            },
            {
                "type": "bulletList",
                "content": [
                    {
                        "type": "listItem",
                        "content": [{"type": "paragraph", "content": [{"type": "text", "text": "a"}]}],
                    },
                    {
                        "type": "listItem",
                        "content": [{"type": "paragraph", "content": [{"type": "text", "text": "b"}]}],
                    },
                ],
            },
            {"type": "codeBlock", "content": [{"type": "text", "text": "make all"}]},
            {"type": "paragraph", "content": [{"type": "date", "attrs": {"timestamp": "1792281600000"}}]},
            {"type": "rule"},
            {"type": "mediaSingle", "content": [{"type": "media", "attrs": {"id": "x"}}]},
        ],
    }
    assert canopy_jira.document_text(document) == (
        "Ask @Alice about\nhttps://example.com/x🎉\n- a\n- b\nmake all\n2026-10-18\n---"
    )


def test_a_documents_text_is_cut_and_a_string_is_taken_as_it_is() -> None:
    assert canopy_jira.document_text(doc("x" * (canopy_jira.MAX_BODY + 10))) == "x" * canopy_jira.MAX_BODY
    assert canopy_jira.document_text("h1. wiki text") == "h1. wiki text"
    assert canopy_jira.document_text(None) == ""
    deep: dict[str, Any] = {"type": "text", "text": "deep"}
    for _ in range(100):
        deep = {"type": "blockquote", "content": [deep]}
    assert canopy_jira.document_text(deep) == ""
