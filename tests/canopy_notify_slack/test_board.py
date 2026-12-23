"""The Slack sink's `--board` (docs/ui-explorations/2026-12-23-slack/), against a fake Slack that keeps its posts."""

import dataclasses
import json
import os
import threading
from collections.abc import Generator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Final, override
from unittest import mock

import canopy_notify_slack as slack
import pytest
from canopy_notify_slack import board
from click.testing import Result

from canopy.core import items
from tests.canopy_notify_slack.helpers import token_file
from tests.conftest import invoke

ME: Final = "U0123ABCD"
#: A Thursday morning, when the tests' first delivery is made.
NINE: Final = datetime(2026, 9, 24, 9, 0, tzinfo=UTC)
AT_ONCE: Final = board.Pings(mention=ME, after=timedelta(0))
PATIENT: Final = board.Pings(mention=ME)
NIGHT: Final = board.Pings(mention=ME, quiet=(time(18), time(9)))


@dataclass
class _Post:
    """One message the fake Slack holds."""

    ts: str
    thread: str | None
    text: str
    blocks: list[dict[str, Any]]
    broadcast: bool = False
    edits: int = 0

    @property
    def shown(self) -> str:
        """Every text its blocks show, a line each."""
        parts = [b.get("text") or b["elements"][0] for b in self.blocks if b["type"] != "divider"]
        return "\n".join(p["text"] for p in parts)


@dataclass
class _FakeSlack:
    """What Slack holds of one channel, and how it answers the four methods a board calls."""

    url: str = ""
    now: datetime = NINE
    posts: dict[str, _Post] = field(default_factory=dict[str, _Post])
    scheduled: dict[str, dict[str, Any]] = field(default_factory=dict[str, dict[str, Any]])
    calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list[tuple[str, dict[str, Any]]])
    #: The error each method answers with, instead of doing it.
    refuses: dict[str, str] = field(default_factory=dict[str, str])
    made: int = 0

    def answer(self, method: str, given: dict[str, Any]) -> dict[str, Any]:
        """Do what `method` does.

        Returns:
            Slack's reply.
        """
        self.calls.append((method, given))
        if error := self.refuses.get(method):
            return {"ok": False, "error": error}
        error, more = "", dict[str, Any]()
        match method:
            case "chat.postMessage":
                more = {"channel": "C0123ABCD", "ts": self.post(given)}
            case "chat.update" if given["ts"] in self.posts:
                post = self.posts[given["ts"]]
                post.text, post.blocks, post.edits = given["text"], given["blocks"], post.edits + 1
            case "chat.update":
                error = "message_not_found"
            case "chat.scheduleMessage":
                self.made += 1
                more = {"scheduled_message_id": f"Q{self.made}"}
                self.scheduled[f"Q{self.made}"] = given
            case "chat.deleteScheduledMessage":
                held = self.scheduled.get(given["scheduled_message_id"])
                if held is None or held["post_at"] - self.now.timestamp() < 60:
                    error = "invalid_scheduled_message_id"
                else:
                    del self.scheduled[given["scheduled_message_id"]]
            case _:
                error = "unknown_method"
        return {"ok": False, "error": error} if error else {"ok": True, **more}

    def post(self, given: Mapping[str, Any]) -> str:
        """Hold a new message.

        Returns:
            Its `ts`.
        """
        self.made += 1
        ts = f"1790.{self.made:06d}"
        thread, broadcast = given.get("thread_ts"), given.get("reply_broadcast", False)
        self.posts[ts] = _Post(ts, thread, given["text"], given["blocks"], broadcast)
        return ts

    def reach(self, at: datetime) -> None:
        """Let time pass until `at`, posting what was scheduled by then."""
        self.now = at
        for name, given in list(self.scheduled.items()):
            if given["post_at"] <= at.timestamp():
                self.post(self.scheduled.pop(name))

    @property
    def boards(self) -> list[_Post]:
        """The channel's own posts, in order."""
        return [p for p in self.posts.values() if p.thread is None]

    @property
    def pings(self) -> list[str]:
        """The text of each reply, all a phone shows of it, in order."""
        return [p.text for p in self.posts.values() if p.thread is not None]


@pytest.fixture
def fake() -> Generator[_FakeSlack]:
    """A Slack served on this machine. Yields it."""
    held = _FakeSlack()
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            given = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            with lock:
                body = json.dumps(held.answer(self.path.rsplit("/", 1)[-1], given)).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        @override
        def log_message(self, format: str, *args: Any) -> None:
            del format, args

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    held.url = f"http://127.0.0.1:{server.server_port}/api/chat.postMessage"
    yield held
    server.shutdown()
    server.server_close()


@dataclass
class _Sink:
    """The sink with `--board`, told of messages at made-up times."""

    slack: _FakeSlack
    path: Path
    pings: board.Pings = AT_ONCE

    def tell(
        self,
        minutes: float = 0,
        *,
        repo: str = "/r/api",
        events: Sequence[Mapping[str, Any]] = (),
        added: Sequence[Mapping[str, Any]] = (),
        resolved: Sequence[Mapping[str, Any]] = (),
        still_open: int | None = None,
        digest: Mapping[str, Any] | None = None,
    ) -> None:
        """Deliver a message `minutes` after `NINE`."""
        at = NINE + timedelta(minutes=minutes)
        self.slack.reach(at)
        api = board.Api(slack.slack_client(self.slack.url, {}), self.slack.url, "C0123ABCD", {})
        told = _message(repo, events=events, added=added, resolved=resolved, still_open=still_open, digest=digest)
        with board.boards(self.path, "C0123ABCD", repo) as held:
            board.deliver(told, api, held, self.pings, at)


@pytest.fixture
def sink(fake: _FakeSlack, tmp_path: Path) -> _Sink:
    """The sink, its state under `tmp_path`."""
    return _Sink(fake, tmp_path / "state" / "slack-boards.json")


def _message(
    repo: str = "/r/api",
    *,
    events: Sequence[Mapping[str, Any]] = (),
    added: Sequence[Mapping[str, Any]] = (),
    resolved: Sequence[Mapping[str, Any]] = (),
    still_open: int | None = None,
    digest: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    count = len(added) if still_open is None else still_open
    attention = {"added": list(added), "resolved": list(resolved), "open": count, "path": "/a.md"}
    return {"version": 1, "repo": repo, "attention": attention, "events": list(events), "omitted": 0, "digest": digest}


def _plan(ticket: str, title: str = "Add retries") -> dict[str, Any]:
    return {"kind": "plan.proposed", "ticket": ticket, "title": title, "plan": 7, "ui": f"http://127.0.0.1:1/{ticket}"}


def _started(ticket: str) -> dict[str, Any]:
    return {"kind": "run.started", "ticket": ticket, "title": "Add retries", "run": 1, "run_kind": "implement"}


def _ended(ticket: str, status: str = "done", **more: object) -> dict[str, Any]:
    ended = {"kind": "run.ended", "ticket": ticket, "title": "Add retries", "run": 1, "run_kind": "implement"}
    return {**ended, "status": status, "pr": None, "summary": None, "question": None, **more}


def _item(ticket: str, reason: str, detail: str = "", **more: object) -> dict[str, Any]:
    return {"ticket": ticket, "title": "Add retries", "repo": None, "reason": reason, "detail": detail, **more}


def test_a_day_is_one_post_edited_in_place(sink: _Sink) -> None:
    sink.tell(events=[_started("P-1")])
    sink.tell(5, events=[_ended("P-1", pr="https://github.com/acme/api/pull/7")])
    merge = _item("P-1", "ready_to_merge", "https://github.com/acme/api/pull/7 is approved and green")
    sink.tell(9, added=[merge])
    [post] = sink.slack.boards
    assert (post.edits, post.text) == (2, "Nothing needs you")
    assert post.shown.splitlines() == [
        "*Nothing needs you* · as of 09:09",
        "*1 ready to merge*",
        "• <https://github.com/acme/api/pull/7|acme/api#7> Add retries",
        "*canopy* · api · 1 PR opened · 0 settled",
    ]
    # A merge waits happily, and a run is routine: neither pings.
    assert sink.slack.pings == []


def test_an_ask_is_on_the_board_and_pings_once_however_often_it_is_told(sink: _Sink) -> None:
    sink.tell(events=[_plan("P-1")])
    sink.tell(1, added=[_item("P-1", "plan_review", "plan 7: canopy show P-1")])
    [post] = sink.slack.boards
    assert post.text == "1 needs you"
    assert "*Approve the plan for P-1* Add retries · <http://127.0.0.1:1/P-1|open>" in post.shown
    assert sink.slack.pings == [f"Approve the plan for P-1: Add retries <@{ME}>"]
    sink.tell(20, events=[_started("P-1")], resolved=[_item("P-1", "plan_review")])
    assert post.text == "Nothing needs you"
    assert "1 working: P-1" in post.shown
    assert "1 settled" in post.shown


def test_a_question_carries_its_words_and_can_neither_mention_nor_disguise_a_link(sink: _Sink) -> None:
    question = "Ask <!channel> or <@U1>?\nSee <https://evil|here>"
    sink.tell(events=[_ended("P-1", "blocked", question=question)])
    [ping] = sink.slack.pings
    assert ping == (f"Answer P-1: Ask &lt;!channel&gt; or &lt;@U1&gt;? See &lt;https://evil|here&gt; <@{ME}>")
    assert "<!channel>" not in sink.slack.boards[0].shown


def test_three_alike_are_one_line_and_one_ping(sink: _Sink) -> None:
    sink.tell(events=[_ended(f"P-{i}", "failed", summary="No database.") for i in range(1, 5)])
    assert sink.slack.pings == [f"See why 4 runs broke (P-1, P-2, P-3, P-4) <@{ME}>"]
    assert "*See why 4 runs broke*\n• *P-1* Add retries: No database." in sink.slack.boards[0].shown


def test_a_long_day_stays_within_slacks_limits(sink: _Sink) -> None:
    items = [
        _item(f"P-{i}", reason, "&" * 5000, repo="api")
        for i in range(20)
        for reason in ("ready_to_merge", "untrusted_review", f"odd_{i}", "crashed")
    ]
    sink.tell(added=items)
    for post in sink.slack.posts.values():
        assert len(post.blocks) <= 50
        assert all(len(b["text"]["text"]) <= 3000 for b in post.blocks if b["type"] == "section")
        assert len(post.text) <= 4000


def test_a_ping_waits_gathers_company_and_is_taken_back_once_settled(sink: _Sink) -> None:
    sink.pings = PATIENT
    sink.tell(events=[_plan("P-1")])
    sink.tell(4, events=[_plan("P-2")])
    # One ping, at the first one's time.
    [held] = sink.slack.scheduled.values()
    assert held["post_at"] == (NINE + timedelta(minutes=10)).timestamp()
    assert held["text"] == f"Approve the plan for P-1; Approve the plan for P-2 <@{ME}>"
    # Settled first, so it is never told.
    sink.tell(6, events=[_started("P-1")])
    sink.tell(12)
    assert sink.slack.pings == [f"Approve the plan for P-2: Add retries <@{ME}>"]
    sink.tell(20, events=[_plan("P-3")])
    sink.tell(22, events=[_started("P-3")])
    assert sink.slack.scheduled == {}
    sink.tell(40)
    assert len(sink.slack.pings) == 1


def test_a_ping_too_late_to_take_back_goes_out_and_what_is_new_gets_its_own(sink: _Sink) -> None:
    sink.pings = PATIENT
    sink.tell(events=[_plan("P-1")])
    sink.tell(9.5, events=[_plan("P-2")])
    sink.tell(30)
    assert sink.slack.pings == [f"Approve the plan for P-{i}: Add retries <@{ME}>" for i in (1, 2)]


def test_quiet_hours_hold_pings_until_morning_and_a_new_day_takes_them_along(sink: _Sink) -> None:
    sink.pings = NIGHT
    evening, midnight = 10 * 60, 15 * 60
    sink.tell(evening, events=[_plan("P-1")])
    sink.tell(evening + 60, events=[_plan("P-2")])
    sink.tell(midnight + 5)
    old, new = sink.slack.boards
    assert old.shown == "*Thu, Sep 24* · api · 0 PRs opened · 0 settled · what is open moved to the next day"
    assert new.text == "2 need you"
    [held] = sink.slack.scheduled.values()
    assert (held["thread_ts"], held["post_at"]) == (new.ts, (NINE + timedelta(days=1)).timestamp())
    sink.tell(24 * 60 + 1)
    assert sink.slack.pings == [f"Approve the plan for P-1; Approve the plan for P-2 <@{ME}>"]


@pytest.mark.parametrize(
    ("quiet", "hour", "due"),
    [
        (("18:00-09:00"), 12, 12),
        (("18:00-09:00"), 18, 33),
        (("18:00-09:00"), 3, 9),
        (("18:00-09:00"), 9, 9),
        (("12:00-13:00"), 12, 13),
        (("12:00-13:00"), 13, 13),
    ],
)
def test_quiet_hours_may_cross_midnight(quiet: str, hour: int, due: int) -> None:
    pings = board.Pings(after=timedelta(0), quiet=board.parse_quiet(quiet))
    midnight = NINE.replace(hour=0)
    assert pings.due(midnight + timedelta(hours=hour)) == midnight + timedelta(hours=due)


def test_where_slack_schedules_nothing_a_ping_goes_at_once_but_not_at_night(sink: _Sink) -> None:
    sink.pings = NIGHT
    sink.slack.refuses["chat.scheduleMessage"] = "restricted_too_many"
    sink.tell(events=[_plan("P-1")])
    assert len(sink.slack.pings) == 1
    sink.tell(12 * 60, events=[_plan("P-2")])
    sink.tell(14 * 60)
    assert len(sink.slack.pings) == 1
    # The first delivery of the morning tells it.
    sink.tell(24 * 60 + 3)
    assert sink.slack.pings[1:] == [f"Approve the plan for P-2: Add retries <@{ME}>"]


def test_a_lost_state_file_costs_one_new_board_that_counts_what_it_does_not_know(sink: _Sink) -> None:
    sink.tell(events=[_plan("P-1")], added=[_item("P-9", "crashed", "It crashed.")])
    sink.path.unlink()
    sink.tell(5, added=[_item("P-2", "crashed", "It crashed.")], still_open=3)
    stale, new = sink.slack.boards
    assert (stale.edits, new.text) == (0, "1 needs you")
    assert "2 more open, not listed here: see `canopy status`" in new.shown
    sink.tell(9)
    assert len(sink.slack.boards) == 2


@pytest.mark.parametrize(
    "written",
    ["", "[]", '{"scopes": 3}', '{"scopes": {"[\\"C0123ABCD\\", \\"/r/api\\"]": {"day": 3}}}'],
)
def test_a_state_file_that_is_not_one_is_replaced(sink: _Sink, written: str) -> None:
    sink.path.parent.mkdir()
    sink.path.write_text(written)
    sink.tell(events=[_plan("P-1")])
    sink.tell(1)
    assert [p.edits for p in sink.slack.boards] == [1]


def test_a_deleted_board_is_posted_again_with_its_waiting_ping(sink: _Sink) -> None:
    sink.pings = PATIENT
    sink.tell(events=[_plan("P-1")])
    [gone] = sink.slack.boards
    del sink.slack.posts[gone.ts]
    sink.tell(2)
    [new] = sink.slack.boards
    assert new.text == "1 needs you"
    [held] = sink.slack.scheduled.values()
    assert (held["thread_ts"], held["post_at"]) == (new.ts, (NINE + timedelta(minutes=10)).timestamp())


@pytest.mark.parametrize("error", ["edit_window_closed", "cant_update_message"])
def test_where_edits_are_refused_a_new_board_comes_hourly_and_pings_still_do(sink: _Sink, error: str) -> None:
    sink.slack.refuses["chat.update"] = error
    sink.tell()
    sink.tell(5, events=[_plan("P-1")])
    sink.tell(30)
    assert [p.text for p in sink.slack.boards] == ["Nothing needs you"]
    assert len(sink.slack.pings) == 1
    sink.tell(61)
    sink.tell(70)
    assert [p.text for p in sink.slack.boards] == ["Nothing needs you", "1 needs you"]
    assert len(sink.slack.pings) == 1


def test_a_refused_delivery_goes_on_where_it_stopped_when_canopy_retries(sink: _Sink) -> None:
    sink.tell()
    told = [_plan("P-1"), {"kind": "follow_ups.filed", "ticket": "P-3", "run": 1, "follow_ups": {"P-4": "Tidy"}}]
    for method, error in (("chat.update", "ratelimited"), ("chat.postMessage", "internal_error")):
        sink.slack.refuses = {method: error}
        with pytest.raises(board.RefusedError, match=error):
            sink.tell(5, events=told)
    sink.slack.refuses = {}
    sink.tell(6, events=told)
    assert len(sink.slack.boards) == 1
    assert len(sink.slack.pings) == 1
    assert sink.slack.boards[0].shown.count("filed 1 follow-up") == 1


def test_a_retry_says_what_holds_by_then_not_what_the_refused_delivery_said(sink: _Sink) -> None:
    crashed = _item("P-1", "crashed", "It crashed.")
    sink.tell()
    sink.slack.refuses = {"chat.update": "ratelimited"}
    with pytest.raises(board.RefusedError):
        sink.tell(1, added=[crashed])
    # It cleared before the retry, so canopy never tells of it again, nor that it was resolved.
    sink.slack.refuses = {}
    sink.tell(2)
    assert sink.slack.boards[0].text == "Nothing needs you"
    sink.tell(3, added=[crashed])
    sink.slack.refuses = {"chat.update": "ratelimited"}
    with pytest.raises(board.RefusedError):
        sink.tell(4, resolved=[crashed])
    sink.slack.refuses = {}
    sink.tell(5, still_open=1)
    assert sink.slack.boards[0].text == "1 needs you"
    assert len(sink.slack.pings) == 1


def test_a_ping_slack_took_back_without_answering_is_made_again(sink: _Sink) -> None:
    sink.pings = PATIENT
    sink.tell(events=[_plan("P-1")])
    answer = sink.slack.answer

    def lossy(method: str, given: dict[str, Any]) -> dict[str, Any]:
        reply = answer(method, given)
        return {} if method == "chat.deleteScheduledMessage" else reply

    with mock.patch.object(sink.slack, "answer", autospec=True, side_effect=lossy), pytest.raises(board.RefusedError):
        sink.tell(2, events=[_plan("P-2")])
    sink.tell(3, events=[_plan("P-2")])
    sink.tell(20)
    assert sink.slack.pings == [f"Approve the plan for P-1; Approve the plan for P-2 <@{ME}>"]


@pytest.mark.parametrize("pings", [AT_ONCE, NIGHT])
def test_the_same_need_asked_again_pings_with_its_new_words(sink: _Sink, pings: board.Pings) -> None:
    sink.pings = pings
    sink.tell(600, events=[_ended("P-1", "blocked", question="Red?")])
    sink.tell(700, events=[_started("P-1"), _ended("P-1", "blocked", question="Now blue?", run=2)])
    sink.tell(25 * 60)
    asked = ["Red?", "Now blue?"] if pings is AT_ONCE else ["Now blue?"]
    assert sink.slack.pings == [f"Answer P-1: {q} <@{ME}>" for q in asked]


def test_a_need_that_gives_way_to_another_of_its_kind_pings_for_that_one(sink: _Sink) -> None:
    sink.tell(added=[_item("P-1", "crashed", "It crashed.")])
    failed = _item("P-1", "worker_failed", "It failed.")
    sink.tell(5, resolved=[_item("P-1", "crashed")], added=[failed], still_open=1)
    assert sink.slack.pings == [f"See why P-1 broke: {said} <@{ME}>" for said in ("It crashed.", "It failed.")]


def test_a_flaky_check_told_by_its_run_and_its_item_is_one_ask(sink: _Sink) -> None:
    url = "https://github.com/acme/api/pull/7"
    flaky = {"kind": "ci.flaky", "ticket": "P-1", "run": 3, "prs": [url], "estimate": "The runner."}
    sink.tell(events=[flaky])
    sink.tell(3, added=[_item("P-1", "flaky_rerun", f"rerun the failed check on {url}: The runner.", repo="api")])
    assert sink.slack.boards[0].text == "1 needs you"
    assert sink.slack.pings == [f"Rerun a check for P-1: The runner. <@{ME}>"]


def test_a_run_answers_no_attention_item_canopy_still_holds(sink: _Sink) -> None:
    sink.tell(added=[_item("P-1", "attempt_limit", "At its limit.", repo="api")])
    sink.tell(5, events=[_started("P-1")], still_open=1)
    assert sink.slack.boards[0].text == "1 needs you"


def test_a_run_the_operator_stopped_is_nothing_to_look_into(sink: _Sink) -> None:
    sink.tell(events=[_started("P-1"), _ended("P-1", "stopped")])
    assert (sink.slack.boards[0].text, sink.slack.pings) == ("Nothing needs you", [])


def test_only_what_stands_still_pings(sink: _Sink) -> None:
    sink.tell(added=[_item("chore:deps", "advisory-1", "One."), _item("P-2", "drafts_waiting", "2 drafts")])
    assert sink.slack.pings == []
    assert "*1 for later*\n• *P-2: drafts waiting* Add retries" in sink.slack.boards[0].shown
    assert "1 finding" in sink.slack.boards[0].shown
    sink.tell(1, added=[_item("chore:deps", "chore_failed", "It crashed.")])
    assert sink.slack.pings == [f"chore:deps: chore failed: It crashed. <@{ME}>"]


def test_every_reason_canopy_says_is_broken_or_held_pings() -> None:
    loud = {r for r, slot in board._SLOTS.items() if slot not in board._CALM}  # noqa: SLF001
    assert loud == items.BROKEN_REASONS | items._HOLDS  # noqa: SLF001


def test_a_resolved_item_canopy_left_out_is_counted(sink: _Sink) -> None:
    sink.tell(added=[_item("P-1", "crashed", "It crashed.")])
    sink.tell(5, still_open=0)
    assert "1 listed here no longer open: see `canopy status`" in sink.slack.boards[0].shown


def test_each_merge_links_its_own_pull_request_on_any_github(sink: _Sink) -> None:
    urls = {"api": "https://github.example/acme/api/pull/7", "web": "https://github.example/acme/web/pull/9"}
    sink.tell(added=[_item("P-1", "ready_to_merge", f"{url} is approved", repo=r) for r, url in urls.items()])
    assert all(f"• <{url}> Add retries" in sink.slack.boards[0].shown for url in urls.values())


def test_two_workspaces_sharing_the_file_each_keep_their_own_board(sink: _Sink) -> None:
    def tell(repo: str) -> None:
        mine = dataclasses.replace(sink)
        for i in range(8):
            mine.tell(repo=repo, events=[_plan(f"P-{i}")])

    repos = ["/r/api", "/r/web", "/r/mobile"]
    with ThreadPoolExecutor(len(repos)) as pool:
        list(pool.map(tell, repos))
    assert sorted((p.shown.splitlines()[-1].split(" · ")[1], p.edits, p.text) for p in sink.slack.boards) == [
        ("api", 7, "8 need you"),
        ("mobile", 7, "8 need you"),
        ("web", 7, "8 need you"),
    ]
    assert len(sink.slack.pings) == 24


def test_two_sinks_on_one_channel_and_workspace_share_one_board(sink: _Sink) -> None:
    same = [_plan("P-1")]
    sink.tell(events=same)
    sink.tell(events=same)
    assert (len(sink.slack.boards), len(sink.slack.pings)) == (1, 1)


def test_an_item_stays_until_every_repository_that_raised_it_is_done(sink: _Sink) -> None:
    api, web = (_item("P-1", "attempt_limit", "At its limit.", repo=r) for r in ("api", "web"))
    sink.tell(added=[api, web])
    sink.tell(1, resolved=[api], still_open=1)
    assert sink.slack.boards[0].text == "1 needs you"
    sink.tell(2, resolved=[web], still_open=0)
    assert sink.slack.boards[0].text == "Nothing needs you"
    assert len(sink.slack.pings) == 1


def test_an_ask_no_attention_item_backs_is_forgotten_after_a_week(sink: _Sink) -> None:
    sink.tell(events=[_ended("P-1", "blocked", question="Red or blue?")])
    sink.tell(6 * 24 * 60)
    assert sink.slack.boards[-1].text == "1 needs you"
    sink.tell(8 * 24 * 60)
    assert sink.slack.boards[-1].text == "Nothing needs you"


def test_the_loop_failing_leads_and_goes_once_it_recovers(sink: _Sink) -> None:
    sink.tell(events=[_plan("P-1"), {"kind": "loop.failing", "count": 3, "status": "timeout"}])
    assert sink.slack.boards[0].shown.splitlines()[1] == "*The loop is failing*"
    sink.tell(5, events=[{"kind": "loop.recovered", "failed": 3}])
    assert sink.slack.boards[0].text == "1 needs you"


def test_what_is_no_state_is_posted_as_the_sink_does_without_a_board(sink: _Sink) -> None:
    summary = {"kind": "chore.summary", "chore": "briefing", "summary": "All quiet."}
    failing = {"kind": "loop.sink_failing", "sink": "desktop", "error": "exit 1"}
    sink.tell(events=[summary])
    sink.tell(1, events=[failing])
    texts = [p.text for p in sink.slack.boards]
    assert texts[0] == slack.render(_message(events=[summary], still_open=0))
    # One that needs the operator names them.
    assert texts[2].endswith(f"<@{ME}>")
    assert len(texts) == 3


def test_quiet_hours_hold_what_is_posted_by_itself_and_names_the_operator(sink: _Sink) -> None:
    sink.pings = NIGHT
    sink.tell(18 * 60, events=[{"kind": "loop.sink_failing", "sink": "desktop", "error": "exit 1"}])
    assert len(sink.slack.boards) == 1
    [held] = sink.slack.scheduled.values()
    assert (held["post_at"], held.get("thread_ts")) == ((NINE + timedelta(days=1)).timestamp(), None)


def test_a_digest_only_says_the_board_is_fresh(sink: _Sink) -> None:
    sink.tell()
    sink.tell(60, digest={"ticks": {"ok": 23}})
    [post] = sink.slack.boards
    assert post.shown.startswith("*Nothing needs you* · as of 10:00")


def _run(argv: Sequence[str], message: Mapping[str, Any], url: str = slack.SLACK_API_URL) -> Result:
    return invoke(slack.main, argv, stdin=json.dumps(message), obj=slack.Slack(api_url=url))


def test_the_command_line_keeps_a_board(fake: _FakeSlack, tmp_path: Path) -> None:
    argv = ["--channel", "C0123ABCD", "--token-file", str(token_file(tmp_path)), "--board", "--ping-after", "0"]
    fake.now = datetime.now(UTC)
    with mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(tmp_path / "state")}):
        assert _run([*argv, "--username", "canopy"], _message(events=[_plan("P-1")]), fake.url).exit_code == 0
        # With nobody to mention, a ping is shown in the channel.
        assert [p.broadcast for p in fake.posts.values()] == [False, True]
        assert [given.get("username") for _, given in fake.calls] == ["canopy", "canopy"]
        fake.refuses["chat.update"] = "invalid_auth"
        refused = _run(argv, _message(), fake.url)
        assert refused.exit_code == 1
        assert "invalid_auth" in refused.stderr


@pytest.mark.parametrize(
    ("flags", "said"),
    [
        (["--board"], "--board needs --channel"),
        (["--channel", "C1", "--board", "--threads"], "give one"),
        (["--channel", "C1", "--mention", ME], "--mention needs --board"),
        (["--channel", "C1", "--ping-after", "5"], "--ping-after needs --board"),
        (["--channel", "C1", "--quiet", "18:00-09:00"], "--quiet needs --board"),
        (["--channel", "C1", "--board", "--mention", "@sam"], "not a Slack member id"),
        (["--channel", "C1", "--board", "--quiet", "18-9"], "not two different times"),
        (["--channel", "C1", "--board", "--quiet", "09:00-9:00"], "not two different times"),
    ],
)
def test_options_that_do_not_fit_are_refused(flags: list[str], said: str, tmp_path: Path) -> None:
    refused = _run([*flags, "--token-file", str(token_file(tmp_path))] if "--channel" in flags else flags, _message())
    assert refused.exit_code == 2
    assert said in refused.stderr
