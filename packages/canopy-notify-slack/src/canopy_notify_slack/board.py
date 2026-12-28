"""The Slack sink's `--board`: one post a day that says what needs the operator, edited in place as that changes.

A prototype, off by default (docs/ui-explorations/2026-12-23-slack/). Each delivery edits the day's board with
`chat.update`, which notifies nobody. What stands still until the operator acts, such as a question or a plan to
approve, also gets a reply in the board's thread that mentions them, and that reply is the ping. A ping waits in
Slack's hands (`chat.scheduleMessage`) for `--ping-after` minutes, or until the quiet hours end, so asks close
together share one, and one settled first is taken back. What only waits for a convenient moment, such as a pull
request ready to merge, is on the board and never pings.

canopy sends what changed, not all that is open, so the sink remembers what it was told, in
`$XDG_STATE_HOME/canopy/slack-boards.json`, a part of it for each channel and repository. A delivery holds the file's
lock from its first read to its last write, so two sinks that share it take turns. canopy tells a refused delivery
again as it stands by then, so what a message says is kept only once all of it is done; what was already posted or
pinged is kept at once, so it is not done twice. If the file is lost, the next
delivery posts a new board, which counts what it no longer knows. If the post is gone, so does it, at once; if Slack
refuses the edit for another reason, at most once an hour. Everything here needs only the `chat:write` scope.
"""

from __future__ import annotations

import contextlib
import copy
import dataclasses
import fcntl
import json
import os
import re
import tempfile
from collections.abc import Generator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Final

import canopy_http

from canopy_notify_slack import (
    _GITHUB_PR,
    _TS,
    KEEP_DAYS,
    Block,
    SinkError,
    _context,
    _day_named,
    _dicts,
    _event_shown,
    _fingerprint,
    _lines,
    _linked,
    _needs_you,
    _open,
    _pr,
    _scopes,
    _section,
    blocks,
    escape,
    render,
)

#: What a run that starts answers.
_ANSWERED: Final = ("question", "plan", "broken", "limit", "untrusted", "flaky")
#: What each attention reason asks of the operator, an event that tells the same need first named with it. `stuck` is
#: one that says so only in canopy's words. A reason not here waits for a convenient moment.
_SLOTS: Final[Mapping[str, str]] = {
    "awaiting_reply": "question",
    "run_question": "question",
    "plan_review": "plan",
    "worker_failed": "broken",
    "crashed": "broken",
    "unknown_result": "broken",
    "unpushed": "broken",
    "attempt_limit": "limit",
    "untrusted_review": "untrusted",
    "untrusted_artifact_comment": "untrusted",
    "flaky_rerun": "flaky",
    "ready_to_merge": "merge",
    "needs_reviewer": "reviewer",
    "disk_low": "disk",
    **dict.fromkeys(
        (
            "canopy_unavailable",
            "check_in_refused",
            "chore_failed",
            "epic_changed",
            "epic_drift",
            "epic_plan_failed",
            "exploration_sources",
            "exploration_stuck",
            "model_list_failed",
            "model_missing",
            "review_failed",
            "review_late",
            "review_limit",
            "review_rebuttal",
            "runtime_failing",
        ),
        "stuck",
    ),
}
#: What stands still for nobody meanwhile: shown on the board, and never pinged.
_CALM: Final = frozenset({"merge", "reviewer", "finding", "later"})
#: What can be open for each of a ticket's repositories at once.
_PER_REPO: Final = frozenset({"merge", "reviewer", "untrusted", "limit"})
#: How `_ALIKE` or more asks of one kind read as one.
_TOGETHER: Final[Mapping[str, str]] = {
    "question": "Answer {} questions",
    "plan": "Approve {} plans",
    "broken": "See why {} runs broke",
    "limit": "Grant {} tickets another try",
    "untrusted": "Decide on {} comments",
    "flaky": "Rerun {} checks",
}
_ALIKE: Final = 3
#: How many asks, and how many lines of a list, the board shows before it counts the rest.
_SHOWN_ASKS: Final = 12
_SHOWN_LINES: Final = 8
#: How much of an ask's own words is shown: enough to decide by, and short enough for a phone.
_MAX_DETAIL: Final = 500
#: How many of the day's notes, such as follow-ups filed, the board keeps.
_NOTES: Final = 3
#: The kinds of event the board tells in its state, or not at all.
_TOLD: Final = frozenset(
    {"run.started", "run.ended", "plan.proposed", "plan.approved", "ci.flaky", "loop.failing", "loop.recovered"},
)
_ROUTINE: Final = frozenset({"review.ended"})
_NOTED: Final = frozenset({"follow_ups.filed", "epic.changed", "ci.kicked"})
#: A pull request's address in an item's detail, on any GitHub.
_PULL: Final = re.compile(r"https?://[^\s<>|]+/pull/\d+")
#: Slack's error for a post it no longer has.
_GONE: Final = "message_not_found"
#: Slack's errors for a post it has and will not edit: another app's or token's, or past the workspace's edit window.
_FROZEN: Final = frozenset({"cant_update_message", "edit_window_closed", "block_mismatch"})
#: How long a board that cannot be edited stands before a new one replaces it.
_FROZEN_FOR: Final = timedelta(hours=1)
#: The nearest future a post is scheduled in: sooner than this it is posted at once.
_SOON: Final = timedelta(seconds=15)
#: Slack refuses to take back a post this close to its time, with a margin for a clock that differs.
_TOO_LATE: Final = timedelta(seconds=90)
#: The boards file's format.
_VERSION: Final = 1
_QUIET: Final = re.compile(r"([01]?\d|2[0-3]):([0-5]\d)-([01]?\d|2[0-3]):([0-5]\d)")
#: A person's Slack user id: `U...`, or `W...` on an Enterprise Grid.
_USER: Final = re.compile(r"[UW][A-Z0-9]{2,30}")


@dataclass(frozen=True)
class Pings:
    """When a ping goes out, and whom it names."""

    #: The operator's Slack user id. Without one, a ping is shown in the channel instead.
    mention: str | None = None
    #: How long an ask waits for company, or to be settled, before it pings.
    after: timedelta = timedelta(minutes=10)
    #: The local hours that hold pings back until they end: their start and end.
    quiet: tuple[time, time] | None = None

    def due(self, at: datetime) -> datetime:
        """When a ping wanted at `at`, a local time, goes out.

        Returns:
            `at` plus the wait, or the end of the quiet hours that falls in.
        """
        when = at + self.after
        if self.quiet is None:
            return when
        start, end = self.quiet
        # `at` has a fixed offset, so on the two nights a year the clocks change, morning is an hour out.
        clock = when.time().replace(tzinfo=None)
        inside = start <= clock < end if start < end else clock >= start or clock < end
        if not inside:
            return when
        ends = datetime.combine(when.date(), end, when.tzinfo)
        return ends if clock < end else ends + timedelta(days=1)


def check_mention(mention: str) -> str:
    """Refuse a `--mention` that is not a Slack user id.

    Returns:
        `mention`.

    Raises:
        SinkError: It is not one.
    """
    if not _USER.fullmatch(mention):
        raise SinkError(f"--mention {mention!r} is not a Slack member id, such as U0123ABCD")
    return mention


def parse_quiet(quiet: str) -> tuple[time, time]:
    """Read `--quiet`, such as `18:00-09:00`.

    Returns:
        The local times the quiet hours start and end.

    Raises:
        SinkError: It is not two different times.
    """
    match = _QUIET.fullmatch(quiet)
    start, end = (time(int(match[1]), int(match[2])), time(int(match[3]), int(match[4]))) if match else (None, None)
    if start is None or end is None or start == end:
        raise SinkError(f"--quiet {quiet!r} is not two different times, such as 18:00-09:00")
    return start, end


def default_boards_file() -> Path:
    """`$XDG_STATE_HOME/canopy/slack-boards.json`, or `~/.local/state/canopy/slack-boards.json`.

    Returns:
        The path, whether or not the file exists.
    """
    base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(base).expanduser() / "canopy" / "slack-boards.json"


class RefusedError(Exception):
    """Slack answered a call with `"ok": false`, or not at all."""

    def __init__(self, error: str, reply: str) -> None:
        """Keep Slack's `error`, empty when it gave none, and the whole `reply`."""
        super().__init__(reply)
        self.error = error


@dataclass(frozen=True)
class Api:
    """The Web API methods the board calls, all of them `chat:write`'s."""

    client: canopy_http.Client
    #: Where `chat.postMessage` is, the other methods beside it.
    url: str
    channel: str
    #: `username` and `icon_emoji`, those given: only `chat.postMessage` takes them.
    posing: Mapping[str, str]

    def post(
        self,
        text: str,
        shown: list[Block],
        *,
        thread: str | None = None,
        broadcast: bool = False,
    ) -> tuple[str, str]:
        """Post a message, or with `thread` a reply, also shown in the channel with `broadcast`.

        Returns:
            The channel's id and the post's `ts`, which together name it to `edit`.

        Raises:
            RefusedError: Slack did not take it, or did not say which post it made.
        """
        payload = {
            "channel": self.channel,
            "text": text,
            "blocks": shown,
            **self.posing,
            **_threaded(thread, broadcast),
        }
        reply = self._call("chat.postMessage", payload)
        channel, ts = reply.get("channel"), reply.get("ts")
        if not isinstance(ts, str) or not _TS.fullmatch(ts):
            raise RefusedError("", f"Slack named no ts for the post: {json.dumps(reply)}")
        return channel if isinstance(channel, str) else self.channel, ts

    def edit(self, channel: str, ts: str, text: str, shown: list[Block]) -> None:
        """Replace a post's text and blocks.

        Raises:
            RefusedError: Slack did not.
        """
        # Both always: `text` alone would drop the blocks.
        self._call("chat.update", {"channel": channel, "ts": ts, "text": text, "blocks": shown})

    def schedule(
        self,
        under: tuple[str, str | None],
        at: datetime,
        text: str,
        shown: list[Block],
        *,
        broadcast: bool,
    ) -> str:
        """Leave Slack a reply to post at `at`, `under` a post named by its channel and `ts`, or in that channel.

        Returns:
            Its id, for `unschedule`.

        Raises:
            RefusedError: Slack did not take it, or gave it no id.
        """
        channel, thread = under
        payload = {"channel": channel, "post_at": int(at.timestamp()), "text": text, "blocks": shown}
        reply = self._call("chat.scheduleMessage", {**payload, **_threaded(thread, broadcast)})
        name = reply.get("scheduled_message_id")
        if not isinstance(name, str):
            raise RefusedError("", f"Slack gave the scheduled post no id: {json.dumps(reply)}")
        return name

    def unschedule(self, channel: str, name: str) -> None:
        """Take back a scheduled reply.

        Raises:
            RefusedError: Slack did not, such as when it posts within a minute or has.
        """
        self._call("chat.deleteScheduledMessage", {"channel": channel, "scheduled_message_id": name})

    def _call(self, method: str, payload: Mapping[str, object]) -> dict[str, object]:
        url = f"{self.url.rsplit('/', 1)[0]}/{method}"
        try:
            text = self.client.send("POST", url, body=dict(payload)).text
        except canopy_http.HttpError as e:
            raise RefusedError("", str(e)) from e
        try:
            parsed: object = json.loads(text)
        except json.JSONDecodeError:
            parsed = None
        reply = {str(k): v for k, v in parsed.items()} if isinstance(parsed, dict) else {}
        if reply.get("ok") is not True:
            raise RefusedError(str(reply.get("error") or ""), text)
        return reply


@dataclass
class Need:
    """One thing the operator is asked for."""

    slot: str
    ticket: str
    title: str
    #: The words to decide by, as canopy sent them.
    detail: str
    pr: str
    page: str
    reason: str
    #: When it was asked for, an ISO time.
    since: str
    #: Which asking this is, such as the run that asked: the same need asked again with another one pings again.
    asking: str
    #: The attention items that say it, each `_item_key`; none while only an event has.
    items: list[str] = field(default_factory=list[str])

    @property
    def name(self) -> str:
        """The PR's short name, or the ticket's key."""
        match = _GITHUB_PR.fullmatch(self.pr)
        return f"{match[1]}/{match[2]}#{match[3]}" if match else self.ticket

    def asked(self) -> str:
        """What is asked, a verb first.

        Returns:
            The words, unescaped.
        """
        words = {
            "question": f"Answer {self.ticket}",
            "plan": f"Approve the plan for {self.ticket}",
            "broken": f"See why {self.ticket} broke",
            "limit": f"Grant {self.ticket} another try",
            "untrusted": f"Decide on a comment on {self.name}",
            "flaky": f"Rerun a check for {self.ticket}",
            "merge": f"Merge {self.name}",
            "disk": "Free some disk",
            "loop": "The loop is failing",
        }
        return words.get(self.slot) or f"{self.ticket or 'canopy'}: {self.reason.replace('_', ' ')}"

    def said(self) -> str:
        """The words to decide by, cut short.

        Returns:
            The words on one line, unescaped.
        """
        flat = " ".join(self.detail.split())
        return flat if len(flat) <= _MAX_DETAIL else flat[: _MAX_DETAIL - 1] + "…"

    def link(self) -> str:
        """The one place to go: the PR where that is what to look at, else canopy's page.

        Returns:
            The Slack link, or nothing.
        """
        of_pr = self.pr if self.slot in {"merge", "untrusted", "flaky"} else ""
        return _pr(of_pr) if of_pr else _open(self.page)


@dataclass
class Pending:
    """The one ping Slack holds."""

    id: str
    #: When it posts, in seconds since the epoch, and the board it replies under.
    at: float
    thread: str
    #: The needs it names, each key's `asking`.
    needs: dict[str, str]
    #: Whether Slack was asked to take it back, and may have.
    recalled: bool = False


@dataclass
class Known:
    """What canopy's messages have said, for as long as it may still hold."""

    #: The local day the counts and notes are of.
    day: str = ""
    needs: dict[str, Need] = field(default_factory=dict[str, Need])
    #: The attention items heard of and still open, each `_item_key`.
    items: list[str] = field(default_factory=list[str])
    #: How many canopy said are open: more than those in `items`, or fewer, when a message left some out.
    open: int = 0
    #: Each ticket a run is working on, to the day it started.
    working: dict[str, str] = field(default_factory=dict[str, str])
    #: The tickets whose first pull request the day saw.
    opened: list[str] = field(default_factory=list[str])
    settled: int = 0
    notes: list[str] = field(default_factory=list[str])


@dataclass
class Board:
    """What the sink remembers for one channel and repository."""

    path: Path
    #: The channel and repository, as a JSON list: the key of this record's part of the file.
    scope: str
    #: As of the last delivery that was done whole.
    known: Known = field(default_factory=Known)
    #: The board's local day, the channel and `ts` Slack gave it, and when it was posted, in seconds since the epoch.
    day: str = ""
    channel: str = ""
    ts: str = ""
    posted_at: float = 0
    #: The needs a ping was made for, each key's `asking`.
    told: dict[str, str] = field(default_factory=dict[str, str])
    pending: Pending | None = None
    #: The time a ping taken back, or held by quiet hours, is still to go.
    due: float | None = None
    #: Fingerprints of the events a delivery that is not done yet has posted by themselves.
    posted: list[str] = field(default_factory=list[str])

    def save(self) -> None:
        """Replace this scope in the file, leaving the others. Whoever calls holds the file's lock.

        Raises:
            SinkError: The file cannot be read or written.
        """
        mine = {k: v for k, v in dataclasses.asdict(self).items() if k not in {"path", "scope"}}
        scopes = _scopes(self.path) | {self.scope: mine}
        tmp: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                "w",
                encoding="utf-8",
                dir=self.path.parent,
                prefix=".slack-boards-",
                delete=False,
            ) as f:
                tmp = Path(f.name)
                json.dump({"version": _VERSION, "scopes": dict(sorted(scopes.items()))}, f)
                f.write("\n")
            tmp.replace(self.path)
        except OSError as e:
            if tmp is not None:
                tmp.unlink(missing_ok=True)
            raise SinkError(f"cannot write the boards file {self.path}: {e.strerror or e}") from e


@contextlib.contextmanager
def boards(path: Path, channel: str, repo: str) -> Generator[Board]:
    """Hold the boards file for one delivery, waiting for another sink's to end.

    Yields:
        The part of `channel` and `repo`: a new one if the file is missing or not what this sink wrote.

    Raises:
        SinkError: The file is there but cannot be read, or its directory cannot be written.
    """
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        lock = os.open(path.with_name(path.name + ".lock"), os.O_CREAT | os.O_RDWR, 0o600)
    except OSError as e:
        raise SinkError(f"cannot write the boards file {path}: {e.strerror or e}") from e
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        scope = json.dumps([channel, repo])
        yield _read(path, scope, _scopes(path).get(scope))
    finally:
        os.close(lock)


def deliver(message: Mapping[str, object], api: Api, board: Board, pings: Pings, now: datetime) -> None:
    """Take in one canopy message at `now`, a local time: edit the day's board, and ping for what newly needs it.

    Raises:
        RefusedError: Slack refused a call that has no way around it. canopy tells the message again.
    """
    known = _heard(board.known, message, now)
    repo = Path(str(message.get("repo") or "")).name or "canopy"
    _post_apart(board, message, api, pings, now)
    _show(board, known, repo, api, now)
    _ping(board, known, api, pings, now)
    board.known = known
    board.posted.clear()
    board.save()


def _heard(known: Known, message: Mapping[str, object], now: datetime) -> Known:
    """What is known once `message` is told, on the day `now` is in.

    Returns:
        A copy of `known`, brought up to date.
    """
    out = copy.deepcopy(known)
    today = now.date().isoformat()
    if out.day != today:
        _new_day(out, now)
        out.day = today
    before = {k: n.asking for k, n in out.needs.items() if n.slot != "reviewer"}
    given = message.get("attention")
    attention: dict[str, object] = {str(k): v for k, v in given.items()} if isinstance(given, dict) else {}
    # What was resolved first: a run that broke again since has an event, and its new item is yet to come.
    for r in _dicts(attention.get("resolved")):
        _hear_resolved(out, r)
    for e in _dicts(message.get("events")):
        _hear_event(out, e, now)
    for a in _dicts(attention.get("added")):
        _hear_added(out, a, now)
    count = attention.get("open")
    out.open = count if isinstance(count, int) else len(out.items)
    out.settled += sum(k not in out.needs or out.needs[k].asking != asking for k, asking in before.items())
    return out


def _new_day(known: Known, now: datetime) -> None:
    """Forget the day's counts, and what no message will ever say has ended."""
    known.opened, known.settled, known.notes = list[str](), 0, list[str]()
    yesterday = (now - timedelta(days=1)).isoformat()
    known.working = {t: day for t, day in known.working.items() if day >= yesterday[:10]}
    # An attention item is resolved in time. What only an event told has one by the next tick, or was dealt with before
    # that; but a question on a ticket has none, and the loop says itself when it recovers.
    week = (now - timedelta(days=KEEP_DAYS)).isoformat()
    known.needs = {
        k: n
        for k, n in known.needs.items()
        if n.items or n.since >= (week if n.slot in {"question", "loop"} else yesterday)
    }


def _apart(e: Mapping[str, object]) -> bool:
    # A task's or a chore's result, a reply's receipt, a failing sink, the budget, or a kind this sink does not know:
    # nothing says when it stops being so, so it is a message, not a state.
    return e.get("kind") not in _TOLD | _ROUTINE | _NOTED


def _hear_event(known: Known, e: Mapping[str, object], now: datetime) -> None:
    kind, ticket = e.get("kind"), str(e.get("ticket") or "")
    match kind:
        case "run.started":
            known.working[ticket] = now.date().isoformat()
            _answered(known, ticket, _ANSWERED)
        case "run.ended":
            _hear_ended(known, e, now)
        case "plan.proposed":
            _ask(known, "plan", e, "", now)
        case "plan.approved":
            _answered(known, ticket, ("plan",))
        case "ci.flaky" if not _lines(e.get("kicked")):
            _ask(known, "flaky", e, str(e.get("estimate") or ""), now, pr=next(iter(_lines(e.get("prs"))), ""))
        case "loop.failing":
            _ask(known, "loop", e, f"{e.get('count')} ticks in a row ended other than ok.", now)
        case "loop.recovered":
            _answered(known, "", ("loop",))
        case _ if kind in _NOTED:
            known.notes = [*known.notes, _event_shown(e).lines[0]][-_NOTES:]
        case _:
            pass


def _hear_ended(known: Known, e: Mapping[str, object], now: datetime) -> None:
    ticket, status = str(e.get("ticket") or ""), e.get("status")
    known.working.pop(ticket, None)
    if e.get("pr") and e.get("run_kind") == "implement" and ticket not in known.opened:
        known.opened.append(ticket)
    if status == "blocked":
        _ask(known, "question", e, str(e.get("question") or e.get("summary") or ""), now)
    # A run that was stopped, the operator stopped.
    elif status not in {"done", "stopped"}:
        _ask(known, "broken", e, str(e.get("summary") or f"Its {e.get('run_kind')} run ended {status}."), now)


def _hear_resolved(known: Known, r: Mapping[str, object]) -> None:
    item, key = _item_key(r), _need_key(_slot(r), r)
    known.items = [i for i in known.items if i != item]
    if (need := known.needs.get(key)) is not None:
        need.items = [i for i in need.items if i != item]
        if not need.items:
            del known.needs[key]


def _hear_added(known: Known, a: Mapping[str, object], now: datetime) -> None:
    slot, detail, item, key = _slot(a), str(a.get("detail") or ""), _item_key(a), _need_key(_slot(a), a)
    found = _PULL.search(detail)
    pr = found[0] if found else ""
    # What these say beside their first line is only the PR's address, which their link is.
    said = "" if slot in {"plan", "merge", "reviewer"} else detail
    if slot == "untrusted" and pr:
        said = said.replace(f" on {pr}", "")
    if (need := known.needs.get(key)) is None:
        need = _ask(known, slot, a, said, now, pr=pr)
    if item not in need.items:
        need.items.append(item)
    if item not in known.items:
        known.items.append(item)


def _ask(known: Known, slot: str, item: Mapping[str, object], said: str, now: datetime, *, pr: str = "") -> Need:
    """Record what `item`, an event or an attention item, asks for, in place of what was asked before it.

    Returns:
        The need: the one there already when `item` is of the same asking.
    """
    # The run, plan, or tick an event is of, or what an item says and since when.
    by = next((f"{k} {item[k]}" for k in ("plan", "run", "tick") if item.get(k) is not None), None)
    asking = by or f"{item.get('reason') or slot} {item.get('since')}"
    key = _need_key(slot, item)
    before = known.needs.get(key)
    if before is not None and before.asking == asking:
        return before
    need = known.needs[key] = Need(
        slot=slot,
        ticket=str(item.get("ticket") or ""),
        title=str(item.get("title") or ""),
        detail=said,
        pr=pr,
        page=str(item.get("ui") or ""),
        reason=str(item.get("reason") or slot),
        since=now.isoformat(),
        asking=asking,
        items=before.items if before is not None else list[str](),
    )
    return need


def _answered(known: Known, ticket: str, slots: Sequence[str]) -> None:
    # One an attention item backs stays until canopy resolves that: it may be another repository's, and is told once.
    known.needs = {k: n for k, n in known.needs.items() if n.items or n.ticket != ticket or n.slot not in slots}


def _slot(item: Mapping[str, object]) -> str:
    reason = str(item.get("reason"))
    return _SLOTS.get(reason) or ("finding" if str(item.get("ticket") or "").startswith("chore:") else "later")


def _need_key(slot: str, item: Mapping[str, object]) -> str:
    repo = item.get("repo") if slot in _PER_REPO or not item.get("ticket") else None
    reason = item.get("reason") if slot in {"finding", "later", "stuck"} else None
    return json.dumps([slot, item.get("ticket"), repo if slot != "loop" else None, reason])


def _item_key(item: Mapping[str, object]) -> str:
    return json.dumps([item.get("ticket"), item.get("repo"), item.get("reason")])


def _post_apart(board: Board, message: Mapping[str, object], api: Api, pings: Pings, now: datetime) -> None:
    """Post what is no part of a board as the sink posts it without one, naming the operator if it needs them.

    One that names them waits for quiet hours to end.
    """
    events = [e for e in _dicts(message.get("events")) if _apart(e) and _fingerprint(e) not in board.posted]
    asking = [e for e in events if pings.mention and _needs_you(e)]
    for some, me in ((asking, f"<@{pings.mention}>"), ([e for e in events if e not in asking], "")):
        if not some:
            continue
        cut: dict[str, object] = {**message, "attention": {}, "events": some, "digest": None, "omitted": 0}
        text, shown = f"{render(cut)} {me}".strip(), blocks(cut)
        if me:
            shown = [*shown[:49], _context(me)]
        waits = pings.due(now - pings.after) if me else now
        if waits - now > _SOON:
            api.schedule((api.channel, None), waits, text, shown, broadcast=False)
        else:
            api.post(text, shown)
        board.posted += [_fingerprint(e) for e in some]
        board.save()


def _show(board: Board, known: Known, repo: str, api: Api, now: datetime) -> None:
    """Edit the day's board, or post one: for a new day, or in place of one that is gone or can no longer be edited.

    Raises:
        RefusedError: Slack refused for another reason.
    """
    today = now.date().isoformat()
    if board.ts and board.day == today:
        try:
            api.edit(board.channel, board.ts, *_drawn(known, repo, now))
        except RefusedError as e:
            if e.error != _GONE and e.error not in _FROZEN:
                raise
            if e.error != _GONE and now.timestamp() - board.posted_at < _FROZEN_FOR.total_seconds():
                return
        else:
            return
    elif board.ts and board.day < today:
        # A past board that cannot be folded is only a stale post: today's says what is still open.
        with contextlib.suppress(RefusedError):
            api.edit(board.channel, board.ts, *_folded(board, repo))
    board.channel, board.ts = api.post(*_drawn(known, repo, now))
    board.day, board.posted_at = today, now.timestamp()
    board.save()


def _drawn(known: Known, repo: str, now: datetime) -> tuple[str, list[Block]]:
    """The day's board: what needs the operator, what can wait for them, then the rest in small type.

    Returns:
        The notification text, and the blocks.
    """
    needs = known.needs.values()
    asks = _in_order([n for n in needs if n.slot not in _CALM])
    head = f"{len(asks)} need{'s' if len(asks) == 1 else ''} you" if asks else "Nothing needs you"
    out = [_section(f"*{head}* · as of {now:%H:%M}"), *_listed(asks)]
    for slot, named in (("merge", "ready to merge"), ("later", "for later")):
        if some := [n for n in needs if n.slot == slot]:
            lines = [_calmly(n) for n in some[:_SHOWN_LINES]]
            lines += [f"and {len(some) - _SHOWN_LINES} more"] if len(some) > _SHOWN_LINES else []
            out += [{"type": "divider"}, _section(f"*{len(some)} {named}*", *lines)]
    out.append({"type": "divider"})
    if rest := _rest(known):
        out.append(_context(" · ".join(rest)))
    out += [_context(note) for note in known.notes]
    out.append(_context(" · ".join([f"*canopy* · {escape(repo)}", *_tally(known)])))
    return head, out


def _calmly(n: Need) -> str:
    if n.slot == "merge":
        return f"• {n.link() or escape(n.ticket)} {escape(n.title)}"
    link = n.link()
    return f"• *{escape(n.asked())}* {escape(n.title)}" + (f" · {link}" if link else "")


def _rest(known: Known) -> list[str]:
    readers, findings = (sum(n.slot == s for n in known.needs.values()) for s in ("reviewer", "finding"))
    working = escape(", ".join(sorted(known.working)[:_SHOWN_LINES]))
    unheard = known.open - len(known.items)
    parts = [
        f"{len(known.working)} working: {working}" if known.working else "",
        f"{readers} with a reviewer" if readers else "",
        f"{findings} finding{'s' if findings != 1 else ''}" if findings else "",
        f"{unheard} more open, not listed here: see `canopy status`" if unheard > 0 else "",
        f"{-unheard} listed here no longer open: see `canopy status`" if unheard < 0 else "",
    ]
    return [p for p in parts if p]


def _folded(board: Board, repo: str) -> tuple[str, list[Block]]:
    named = _day_named(board.day)
    line = " · ".join([f"*{named}* · {escape(repo)}", *_tally(board.known), "what is open moved to the next day"])
    return named, [_context(line)]


def _tally(known: Known) -> list[str]:
    opened = len(known.opened)
    return [f"{opened} PR{'s' if opened != 1 else ''} opened", f"{known.settled} settled"]


def _in_order(needs: Sequence[Need]) -> list[Need]:
    return sorted(needs, key=lambda n: (n.slot not in {"loop", "disk"}, n.since))


def _listed(needs: Sequence[Need], first: str = "") -> list[Block]:
    """Each ask in full, but `_ALIKE` or more of one kind as one with a line for each.

    Returns:
        The blocks, the first one's first line ending in `first`.
    """
    out: list[Block] = []
    for slot, alike in _by_slot(needs):
        if len(alike) < _ALIKE or slot not in _TOGETHER:
            out += [_one(n, first if not out and i == 0 else "") for i, n in enumerate(alike)]
            continue
        lines = [_brief(n) for n in alike[:_SHOWN_LINES]]
        lines += [f"and {len(alike) - _SHOWN_LINES} more"] if len(alike) > _SHOWN_LINES else []
        head = f"*{_TOGETHER[slot].format(len(alike))}*"
        out.append(_section(" · ".join(x for x in (head, "" if out else first) if x), *lines))
    if len(out) > _SHOWN_ASKS:
        return [*out[:_SHOWN_ASKS], _context(f"and {len(out) - _SHOWN_ASKS} more")]
    return out


def _by_slot(needs: Sequence[Need]) -> list[tuple[str, list[Need]]]:
    return [(slot, [n for n in needs if n.slot == slot]) for slot in dict.fromkeys(n.slot for n in needs)]


def _one(n: Need, first: str) -> Block:
    head = " · ".join(x for x in (f"*{escape(n.asked())}* {escape(n.title)}".strip(), n.link(), first) if x)
    return _section(head, f"> {_linked(n.said())}" if n.detail else "")


def _brief(n: Need) -> str:
    # Eight of these share a section's 3000 characters.
    said = f": {_linked(n.said()[:200])}" if n.detail else ""
    link = n.link()
    return f"• *{escape(n.ticket)}* {escape(n.title)}{said}" + (f" · {link}" if link else "")


def _ping(board: Board, known: Known, api: Api, pings: Pings, now: datetime) -> None:
    """Leave Slack one ping for all that is owed one, and for what the ping it holds names and still needs it.

    Raises:
        RefusedError: Slack did not answer.
    """
    loud = {k: n.asking for k, n in known.needs.items() if n.slot not in _CALM}
    if board.pending is not None and not _taken_back(board, board.pending, loud, api, now):
        return
    board.told = {k: asking for k, asking in board.told.items() if loud.get(k) == asking}
    owed = {k: asking for k, asking in loud.items() if k not in board.told}
    if not owed:
        board.due = None
        return
    text, shown = _pinged(_in_order([known.needs[k] for k in owed]), pings)
    due = pings.due(now) if board.due is None else datetime.fromtimestamp(board.due, now.tzinfo)
    aloud = pings.mention is None
    if due - now > _SOON:
        try:
            name = api.schedule((board.channel, board.ts), due, text, shown, broadcast=aloud)
        except RefusedError as e:
            if not e.error:
                raise
            if pings.due(now - pings.after) > now:
                # Quiet hours, and Slack will not wait for their end: the first delivery after it posts the ping.
                board.due = due.timestamp()
                return
        else:
            board.pending = Pending(name, due.timestamp(), board.ts, owed)
            board.told |= owed
            board.due = None
            return
    api.post(text, shown, thread=board.ts, broadcast=aloud)
    board.told |= owed
    board.due = None


def _taken_back(board: Board, held: Pending, loud: Mapping[str, str], api: Api, now: datetime) -> bool:
    """Take back the ping Slack holds if it no longer says what it should, so what it named is owed one again.

    Returns:
        Whether a ping may be made now: False when the one Slack holds is still right.

    Raises:
        RefusedError: Slack did not answer.
    """
    # Past its time, it has gone out.
    if held.at > now.timestamp():
        right = all(loud.get(k) == asking for k, asking in held.needs.items())
        if right and held.thread == board.ts and all(board.told.get(k) == asking for k, asking in loud.items()):
            return False
        asked, held.recalled = held.recalled, True
        board.save()
        try:
            api.unschedule(board.channel, held.id)
        except RefusedError as e:
            if not e.error:
                raise
            # Too late, or done already by a try whose answer never came. Slack refuses only in the last minute, so
            # before that it no longer has it; and if it was asked, a ping too many is better than one lost.
            gone = asked or held.at - now.timestamp() > _TOO_LATE.total_seconds()
        else:
            gone = True
        if gone:
            board.told = {k: asking for k, asking in board.told.items() if k not in held.needs}
            board.due = held.at
    board.pending = None
    board.save()
    return True


def _pinged(needs: Sequence[Need], pings: Pings) -> tuple[str, list[Block]]:
    """The reply that pings for `needs`: the ask itself when there is one, else what they are together.

    Returns:
        The notification text, all a phone shows, and the blocks.
    """
    me = f"<@{pings.mention}>" if pings.mention else ""
    if len(needs) == 1:
        [n] = needs
        words = f"{n.asked()}: {n.said() or n.title}" if n.detail or n.title else n.asked()
    else:
        parts: list[str] = []
        for slot, alike in _by_slot(needs):
            if len(alike) < _ALIKE or slot not in _TOGETHER:
                parts += [n.asked() for n in alike]
            else:
                parts.append(f"{_TOGETHER[slot].format(len(alike))} ({', '.join(n.ticket for n in alike[:4])})")
        words = "; ".join(parts)
    return f"{escape(words)} {me}".strip(), _listed(needs, me)


def _threaded(thread: str | None, broadcast: bool) -> dict[str, object]:  # noqa: FBT001  (two values of one reply)
    if thread is None:
        return {}
    return {"thread_ts": thread, **({"reply_broadcast": True} if broadcast else {})}


def _read(path: Path, scope: str, given: object) -> Board:
    """A board as the file records it, or a new one when any of it is not what `Board.save` writes.

    Returns:
        The board.
    """
    if not isinstance(given, dict):
        return Board(path, scope)
    mine = {str(k): v for k, v in given.items()}
    try:
        known, pending = dict(mine["known"]), mine["pending"]
        known["needs"] = {str(k): Need(**n) for k, n in known["needs"].items()}
        board = Board(
            path,
            scope,
            known=Known(**known),
            day=str(mine["day"]),
            channel=str(mine["channel"]),
            ts=str(mine["ts"]),
            posted_at=float(mine["posted_at"]),
            told={str(k): str(v) for k, v in mine["told"].items()},
            pending=None if pending is None else Pending(**pending),
            due=None if mine["due"] is None else float(mine["due"]),
            posted=list(map(str, mine["posted"])),
        )
    except (KeyError, TypeError, ValueError, AttributeError):
        return Board(path, scope)
    return board if not board.ts or _TS.fullmatch(board.ts) else Board(path, scope)
