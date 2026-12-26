"""What canopy's connectors saw of the world (DESIGN §29, §30, ROADMAP M36), recorded from each whole read.

A connector is a command of the operator's config, `canopy-connect-github` for the `vcs` source unless they name
another, run through `procs` with a request on stdin naming what to observe. It prints one JSON line per observation
and last an `end` line naming the subjects it read whole: tickets, PRs, and repositories. Each line is validated and
bounded here before anything is written. A line of a kind its source does not own, or of no kind canopy reads, is
skipped; one that does not validate is refused and counted, and its subject is not whole this run, whatever `end` says.
A subject read whole has its rows replaced in one transaction; one not read whole keeps its old rows and their age, so
a cut-off read never looks like a check, review, or branch gone. Each completed check run is also kept by its run id
across reads, so a re-run at the same head is told from the run it repeats (§35). Each comment, review, review
comment, comment on a PR's conversation, and completed check run takes its journal number when first observed, and
keeps it across reads (`item_numbers`): what a cursor passes. A run with no `end` line records nothing.

An observation is a dated copy of what a connector saw, never authority (DESIGN §22): in M36 it decides which thread a
draft answers and what the PR's page shows, and nothing the overseer or a worker is told to do. Each comment is also
recorded in its ticket's conversation when first observed, as data (§35), and what a read sees of a follow-up's labels
and close is recorded with it, as its fate (§18). A comment `connect.ignore_comments` names is recorded marked ignored,
and every reader that derives from review items or hands them to an agent reads them through `heeded`.
"""

from __future__ import annotations

import json
import re
import sqlite3
import time
from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Annotated, Final, Literal, Self, assert_never, cast

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError, model_validator

from canopy.core import connector_runs, contract, conversation, db, item_numbers, records, sql
from canopy.core.config import REPO_NAME_RE, notify_words
from canopy.core.vocab import (
    CheckConclusion,
    CheckStatus,
    ClosedAs,
    ConnectorRunStatus,
    MergeState,
    NumberedItem,
    PrState,
    ReviewDecision,
    ReviewItem,
    ReviewState,
    SourceKind,
    TicketState,
)
from canopy.infra import logs, procs

if TYPE_CHECKING:
    from collections.abc import Set as AbstractSet

    from canopy.core.config import Config, Source

#: How much of a connector's stderr a run keeps.
MAX_STDERR: Final = 300
#: Allow late updates to a terminal PR and a bounded reread when a dispatch needs it.
TERMINAL_PR_GRACE: Final = timedelta(minutes=15)
#: A connector's stdout past this is cut off: the run fails and records nothing.
MAX_OUTPUT: Final = 16 * 1024 * 1024
#: A line longer than this is refused unread.
MAX_LINE: Final = 1024 * 1024
#: A title is cut to this, on one line; a body, as a comment's is, to `conversation.MAX_COMMENT`.
MAX_TITLE: Final = 200
#: More labels or blockers than this refuse the line: a list cut short would read as one removed.
MAX_LIST: Final = 100
#: The longest name, path, or URL a line may carry; a longer one refuses the line, since a cut would change it.
MAX_NAME: Final = 200
MAX_PATH: Final = 1000
#: The most paths a watched PR's line names: canopy's GitHub reader names its first 100 and marks the line when it
#: changes more.
MAX_WATCHED_PATHS: Final = 100
MAX_URL: Final = 2000
#: The kinds each kind of source owns: a line of another kind is skipped, so one source never writes another's facts.
#: An `artifacts` source owns none of these: its feed is read past a cursor, in `artifact_feed`, never whole. Nor
#: does a `slack` source: what it reads is the operator's messages, recorded in `slack_replies`.
OWNS: Final[Mapping[SourceKind, frozenset[str]]] = {
    SourceKind.TRACKER: frozenset({"ticket", "comment"}),
    SourceKind.VCS: frozenset({"pr", "review", "check", "branch", "watched"}),
    SourceKind.ARTIFACTS: frozenset(),
    SourceKind.SLACK: frozenset(),
}
#: How a completed CI context ends red: what holds a unit at `ci_red`, and what makes a failed check a feedback plan's
#: item (DESIGN §32).
FAILED: Final[AbstractSet[CheckConclusion]] = frozenset(
    {
        CheckConclusion.FAILURE,
        CheckConclusion.ERROR,
        CheckConclusion.CANCELLED,
        CheckConclusion.TIMED_OUT,
        CheckConclusion.ACTION_REQUIRED,
        CheckConclusion.STARTUP_FAILURE,
    },
)
#: How a completed CI context passes. One `stale` neither passes nor fails: GitHub left it for a newer run.
PASSED: Final[AbstractSet[CheckConclusion]] = frozenset(
    {CheckConclusion.SUCCESS, CheckConclusion.NEUTRAL, CheckConclusion.SKIPPED},
)


@dataclass(frozen=True)
class AskedTicket:
    """A ticket a `tracker` source is asked about, with the time of the newest tracker comment the journal holds."""

    key: str
    comments_since: str | None = None


@dataclass(frozen=True)
class Repository:
    """A repository of the map a `vcs` source is asked about: its name, and its clone URL without credentials."""

    name: str
    url: str | None = None


@dataclass(frozen=True)
class Request:
    """What one run of a source is asked to observe (DESIGN §30). A field left None is not asked, and not sent."""

    query: str | None = None
    tickets: Sequence[AskedTicket] | None = None
    prs: Sequence[str] | None = None
    repositories: Sequence[Repository] | None = None
    branch_prefix: str | None = None
    review_query: str | None = None
    #: For a `vcs` source, `review.watch`'s search (DESIGN §21): its PRs are read as facts alone, `watched` lines.
    watch: str | None = None
    #: For an `artifacts` source, the feed's cursor: the `through` its last run's `end` line named, 0 at first.
    since: int | None = None
    #: For a `slack` source, the workspace as canopy's messages to the sink name it, which files the sink's threads.
    repo: str | None = None
    #: For a `slack` source, its `operators`: the only Slack user ids whose replies the connector is asked to print.
    operators: Sequence[str] | None = None
    #: The tickets among those asked whose title and description canopy keeps whole, as printed, for a tracker epic
    #: (DESIGN §43): `Observed.texts` holds them. The connector is not told, and prints every ticket alike.
    whole_texts: AbstractSet[str] = frozenset()

    def to_json(self) -> dict[str, object]:
        """The request as the connector reads it on stdin.

        Returns:
            One JSON object, holding only the keys asked.
        """
        found: dict[str, object] = {}
        if self.query is not None:
            found["query"] = self.query
        if self.tickets is not None:
            found["tickets"] = [
                {"key": t.key, **({"comments_since": t.comments_since} if t.comments_since else {})}
                for t in self.tickets
            ]
        if self.prs is not None:
            found["prs"] = list(self.prs)
        if self.repositories is not None:
            found["repositories"] = [{"name": r.name, **({"url": r.url} if r.url else {})} for r in self.repositories]
        plain = {
            "branch_prefix": self.branch_prefix,
            "review_query": self.review_query,
            "watch": self.watch,
            "since": self.since,
            "repo": self.repo,
        }
        found |= {key: value for key, value in plain.items() if value is not None}
        if self.operators is not None:
            found["operators"] = list(self.operators)
        return found


@dataclass(frozen=True)
class Whole:
    """The subjects one run read whole: their old rows were replaced by what it read."""

    tickets: frozenset[str] = frozenset()
    prs: frozenset[str] = frozenset()
    repositories: frozenset[str] = frozenset()
    #: The watch's PRs whose `watched` line was read: apart from `prs`, which are read whole, every item of them.
    watched: frozenset[str] = frozenset()


@dataclass(frozen=True)
class TicketText:
    """A ticket's title and description as its connector printed them: text, never authority (TRUST_MODEL T1)."""

    title: str
    body: str


@dataclass(frozen=True)
class Observed:
    """How one run of a source ended: its status, what it read whole, and what it did not."""

    status: ConnectorRunStatus
    started_at: str
    ended_at: str
    whole: Whole = field(default_factory=Whole)
    #: The lines recorded, and refused, of each kind.
    recorded: Mapping[str, int] = field(default_factory=dict[str, int])
    refused: Mapping[str, int] = field(default_factory=dict[str, int])
    #: The comments and reviews recorded as ignored: `connect.ignore_comments` names their text.
    ignored: int = 0
    #: The harness's words for what the run did not read; None when it read everything asked.
    missed: str | None = None
    #: Both ends of its stderr, kept within `MAX_STDERR` at word boundaries where possible.
    stderr: str = ""
    #: The query's and the review query's results, in order, when the run read them to the end.
    query_result: Sequence[str] | None = None
    review_query_result: Sequence[str] | None = None
    #: The title and description, as printed, of each of `Request.whole_texts` it read whole, by ticket.
    texts: Mapping[str, TicketText] = field(default_factory=dict[str, TicketText])
    #: The seconds its connector took to print what it read; None when it printed nothing to record.
    fetch_seconds: float | None = None
    #: The seconds canopy took to check and record what it printed; None when nothing was recorded.
    record_seconds: float | None = None
    #: The rows of each kind the read left different from what the journal held, new and removed ones among them;
    #: None when nothing was recorded.
    changed: Mapping[str, int] | None = None
    rate_limit_until: str | None = None
    #: Whether the connector process exited cleanly, independently of the completeness of its output.
    exited_ok: bool = True


def observe(
    conn: sqlite3.Connection,
    config: Config,
    runner: procs.Runner,
    source: Source,
    request: Request,
    *,
    log: logs.TickAdapter,
    name: str | None = None,
) -> Observed:
    """Run `source`'s connector for `request` and record each subject it read whole, replacing what was there.

    A connector that cannot start, times out, prints more than `MAX_OUTPUT`, or ends without its `end` line records
    nothing and is `failed`; one that read less than it was asked is `partial`. Either is logged.

    Returns:
        How the run ended.
    """
    if name is not None and (held := rate_limit_skip(conn, SourceKind(source.kind), name)) is not None:
        return held
    return recorded(conn, config, source, request, run(runner, source, request, log=log), log=log, name=name)


def rate_limit_skip(conn: sqlite3.Connection, kind: SourceKind, source: str) -> Observed | None:
    """Return a skipped read while the journal holds this source for its rate limit."""
    now = db.now()
    until = connector_runs.held_until(conn, kind, source, now)
    if until is None:
        return None
    return Observed(
        ConnectorRunStatus.PARTIAL,
        now,
        now,
        missed=f"skipped for rate limit until {until}",
        rate_limit_until=until,
    )


def recorded(
    conn: sqlite3.Connection,
    config: Config,
    source: Source,
    request: Request,
    ran: Printed | Observed,
    *,
    log: logs.TickAdapter,
    name: str | None = None,
) -> Observed:
    """Record what `source`'s connector printed for `request`, `ran` as `run` gave it, as `observe` does.

    `run` touches no journal, so the tick runs its sources side by side and records each here, on its own thread.

    Returns:
        How the run ended: `ran` itself when it failed.
    """
    if isinstance(ran, Observed):
        return ran
    started, stderr = ran.started_at, ran.stderr
    began = time.monotonic()
    kind = SourceKind(source.kind)
    read = _read(ran.stdout, kind, request.branch_prefix or config.trust.branch_prefix)
    until = _hold_rate_limit(conn, kind, name, read, ran)
    if read.end is None:
        failure = failed(log, started, "it ended without its end line", stderr, read.refused)
        return replace(failure, rate_limit_until=until)
    named = read.whole(read.end)
    # A source reads whole only the subjects of the kinds it owns.
    match kind:
        case SourceKind.TRACKER:
            whole = Whole(tickets=named.tickets)
        case SourceKind.VCS:
            # A `watched` line is a watch's answer: a run that asked for none records none.
            watched = named.watched if request.watch is not None else frozenset[str]()
            whole = Whole(prs=named.prs, repositories=named.repositories, watched=watched)
        case SourceKind.ARTIFACTS | SourceKind.SLACK:
            # A feed is read past a cursor (`artifact_feed`), and replies are messages (`slack_replies`): neither has a
            # subject read whole.
            whole = Whole()
        case _:
            assert_never(kind)
    watch = list(read.end.watch) if request.watch is not None and read.end.watch is not None else None
    recorded, ignored, changed = _record(
        conn,
        config,
        kind,
        read,
        whole,
        operators=frozenset(source.operators),
        # With `review.watch` gone from the config, nothing is watched, whatever the run was asked: what it left goes.
        watch=frozenset() if config.review.watch is None else None if watch is None else frozenset(watch),
    )
    query = list(read.end.query) if request.query is not None and read.end.query is not None else None
    review = (
        list(read.end.review_query) if request.review_query is not None and read.end.review_query is not None else None
    )
    missed = _missed(request, whole, query_read=query is not None, review_read=review is not None, watch=watch)
    if until is not None:
        limited = f"rate limited until {until}"
        missed = limited if missed is None else f"{limited}. {missed}"
    status = ConnectorRunStatus.OK if missed is None else ConnectorRunStatus.PARTIAL
    if missed is not None:
        log.warning("connector read less than it was asked", extra={"missed": missed, "refused": read.refused})
    return Observed(
        status=status,
        started_at=started,
        ended_at=db.now(),
        whole=whole,
        recorded=recorded,
        refused=dict(read.refused),
        ignored=ignored,
        missed=missed,
        stderr=stderr,
        texts={
            line.key: TicketText(line.title, line.body)
            for line in read.lines
            if isinstance(line, _Ticket) and line.key in request.whole_texts & whole.tickets
        },
        query_result=query,
        review_query_result=review,
        fetch_seconds=ran.seconds,
        record_seconds=time.monotonic() - began,
        changed=changed,
        rate_limit_until=until,
    )


def _hold_rate_limit(
    conn: sqlite3.Connection,
    kind: SourceKind,
    name: str | None,
    read: _Output,
    ran: Printed,
) -> str | None:
    """Keep a named source's rate limit, together with other failures in its output.

    Returns:
        The reset, capped when the source's hold is recorded.
    """
    until = read.rate_limit_until
    if until is None or name is None:
        return until
    other: list[str] = []
    if read.end is None:
        other.append("The connector ended without its end line")
    if read.refused:
        other.append(f"Canopy refused {sum(read.refused.values())} output line(s)")
    return connector_runs.hold(
        conn,
        kind,
        name,
        until=until,
        stderr=ran.stderr,
        started=ran.started_at,
        other_failure=". ".join(other) or None,
    )


@dataclass(frozen=True)
class Printed:
    """What a connector printed, having run to its end within its timeout and `MAX_OUTPUT`."""

    started_at: str
    stdout: str
    #: Both ends of its stderr, kept within `MAX_STDERR` at word boundaries where possible.
    stderr: str
    #: The seconds it ran.
    seconds: float = 0.0
    exited_ok: bool = True


def run(runner: procs.Runner, source: Source, request: Request, *, log: logs.TickAdapter) -> Printed | Observed:
    """Run `source`'s connector for `request`, the request on its stdin, under its timeout and `MAX_OUTPUT`.

    Returns:
        What it printed; or, when it did not start, timed out, or printed more than `MAX_OUTPUT`, the `failed` run,
        which records nothing.
    """
    started = db.now()
    began = time.monotonic()
    printed = _Printed()
    try:
        result = runner.run(
            notify_words(source.cmd),
            stdin=json.dumps(request.to_json()),
            timeout=source.timeout_minutes * 60,
            on_line=printed.count,
        )
    except _TooMuchError:
        return failed(log, started, f"it printed more than {MAX_OUTPUT // (1024 * 1024)} MiB")
    except procs.ProcError as e:
        return failed(log, started, f"it did not start: {e}")
    stderr = _stderr_excerpt(result.stderr)
    if result.timed_out:
        return failed(log, started, f"it did not finish in {source.timeout_minutes} minutes", stderr)
    if len(result.stdout) > MAX_OUTPUT:
        return failed(log, started, f"it printed more than {MAX_OUTPUT // (1024 * 1024)} MiB", stderr)
    return Printed(started, result.stdout, stderr, time.monotonic() - began, exited_ok=result.ok)


def _stderr_excerpt(stderr: str) -> str:
    """Keep the first failure and the final cause from a long stderr within the journal's bound.

    Returns:
        The excerpt with an ellipsis when cut.
    """
    text = stderr.strip()
    if len(text) <= MAX_STDERR:
        return text
    gap = "\n...\n"
    budget = MAX_STDERR - len(gap)
    head_size = budget // 2
    tail_start = len(text) - (budget - head_size)
    head, tail = text[:head_size], text[tail_start:]
    if not head[-1].isspace() and not text[head_size].isspace():
        head = head.rsplit(maxsplit=1)[0]
    if not tail[0].isspace() and not text[tail_start - 1].isspace():
        tail = tail.split(maxsplit=1)[-1]
    return head.rstrip() + gap + tail.lstrip()


def failed(
    log: logs.TickAdapter,
    started: str,
    why: str,
    stderr: str = "",
    refused: Mapping[str, int] | None = None,
) -> Observed:
    """Log a run that records nothing.

    Returns:
        The `failed` run, its `missed` saying why, with an excerpt of its stderr.
    """
    log.warning("connector failed", extra={"reason": why})
    missed = f"{why}: {stderr}" if stderr else why
    return Observed(
        ConnectorRunStatus.FAILED,
        started,
        db.now(),
        refused=dict(refused or {}),
        missed=missed,
        stderr=stderr,
    )


@dataclass(frozen=True)
class Read:
    """What one read of PRs read whole, and why it read less than it was asked to, if it did."""

    whole: frozenset[str]
    failure: str | None = None


def read(
    conn: sqlite3.Connection,
    config: Config,
    runner: procs.Runner,
    prs: Collection[str],
    log: logs.TickAdapter,
) -> Read:
    """Run the `vcs` source for `prs` alone, as §29's reads after a run and before a send do, and record what it read.

    Returns:
        The PRs read whole, and the failure when that is not every one.
    """
    wanted = sorted(set(prs))
    if not wanted:
        return Read(frozenset())
    name, source = config.connect.named_vcs()
    found = observe(conn, config, runner, source, Request(prs=wanted), log=log, name=name)
    whole = found.whole.prs & frozenset(wanted)
    if found.status is ConnectorRunStatus.FAILED:
        return Read(whole, f"the reader failed: {found.missed}")
    if whole == frozenset(wanted):
        return Read(whole)
    if found.rate_limit_until is not None:
        return Read(whole, found.missed)
    said = f": {found.stderr}" if found.stderr else ""
    return Read(whole, f"the reader did not read it whole{said}")


class _TooMuchError(Exception):
    """A connector printed more than `MAX_OUTPUT`: raised from `on_line`, which kills it."""


class _Printed:
    """Counts what a connector prints, as it prints it, and stops it past `MAX_OUTPUT`."""

    def __init__(self) -> None:
        self.size = 0

    def count(self, line: str) -> None:
        self.size += len(line)
        if self.size > MAX_OUTPUT:
            raise _TooMuchError


# What a line carries


def text_of(limit: int, pattern: re.Pattern[str] | None = None) -> AfterValidator:
    """Refuse a string longer than `limit`, not printable, or not matching `pattern`: a cut would change what it says.

    Returns:
        A validator that passes such a string through unchanged.
    """

    def check(value: str) -> str:
        if not value or len(value) > limit or not value.isprintable():
            raise ValueError(f"must be printable, 1 to {limit} characters")
        if pattern is not None and not pattern.fullmatch(value):
            raise ValueError(f"must match {pattern.pattern}")
        return value

    return AfterValidator(check)


def _time(value: str) -> str:
    try:
        moment = datetime.fromisoformat(value) if len(value) <= conversation.MAX_TIME else None
    except ValueError:
        moment = None
    if moment is None:
        raise ValueError("must be an ISO 8601 time")
    # A time with no offset is the source's UTC.
    return db.format_time(moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC))


def is_pr_url(value: str) -> bool:
    """Whether `value` is a PR's URL as a line names one: only such a PR is asked about, since no other can be read.

    Returns:
        True for a plain `https://HOST/OWNER/REPO/pull/N`.
    """
    return contract.plain_url(value, conversation.MAX_PR_URL) and conversation.PR_URL_RE.fullmatch(value) is not None


def conflicts(pr: records.ObservedPr) -> bool | None:
    """Whether an observed PR conflicts with its base, as its host says: what holds a unit at `conflicted`.

    Returns:
        True when it conflicts, False when the host says it does not, and None while the host has not said.
    """
    if pr.mergeable == "conflicting" or pr.mergeable_state is MergeState.DIRTY:
        return True
    if pr.mergeable == "mergeable" or pr.mergeable_state not in (None, MergeState.UNKNOWN):
        return False
    return None


def blockers_of(seen: records.ObservedTicket) -> list[str]:
    """The keys an observed ticket names as blocking it.

    Returns:
        The keys, in the tracker's order.
    """
    return [str(b) for b in json.loads(seen.blockers)]


def _pr_url(value: str) -> str:
    if not is_pr_url(value):
        raise ValueError("must be a PR's URL")
    return value


_LOGIN_RE: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.\[\]-]*")
_SHA_RE: Final = re.compile(r"[0-9a-f]{7,64}")
_HOST_REPO_RE: Final = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
#: Who a review is asked of: a login, or a team as `ORG/SLUG`.
_REQUESTED_RE: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.\[\]-]*(?:/[A-Za-z0-9_.-]+)?")
_REF_RE: Final = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./-]*")
_NODE_RE: Final = re.compile(r"[A-Za-z0-9_=-]+")
#: Plain ref components, as the branch prefix is: nothing git reads specially.
_BRANCH_RE: Final = re.compile(r"(?:[A-Za-z0-9][A-Za-z0-9_.-]*/)*[A-Za-z0-9][A-Za-z0-9_.-]*")

_Key = Annotated[str, text_of(conversation.MAX_KEY, conversation.KEY_RE)]
#: An ISO 8601 time, as the journal writes one; a time with no offset is the source's UTC.
Time = Annotated[str, AfterValidator(_time)]
_PrUrl = Annotated[str, AfterValidator(_pr_url)]
_Url = Annotated[str, contract.url(MAX_URL)]
_Login = Annotated[str, text_of(MAX_NAME, _LOGIN_RE)]
_Sha = Annotated[str, text_of(64, _SHA_RE)]
_Name = Annotated[str, text_of(MAX_NAME)]
_Title = Annotated[str, contract.one_line, contract.bounded(MAX_TITLE)]
_Body = Annotated[str, contract.bounded(conversation.MAX_COMMENT)]


class _Line(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True, defer_build=True)


class _Label(_Line):
    name: _Name
    added_at: Time | None = None


class _Ticket(_Line):
    kind: Literal["ticket"]
    key: _Key
    title: _Title
    # Cut where it is recorded, as a comment's is: an epic's planner reads its tracker epic's as printed (§43).
    body: str = ""
    state: TicketState
    labels: Annotated[list[_Label], Field(max_length=MAX_LIST)] = []
    updated_at: Time | None = None
    blockers: Annotated[list[_Key], Field(max_length=MAX_LIST)] = []
    #: When a closed ticket closed, where the tracker says: read only for a follow-up's fate (§18).
    closed_at: Time | None = None
    #: How a closed ticket closed, where the tracker says: read only for a follow-up's fate (§18).
    closed_as: ClosedAs | None = None

    @property
    def of(self) -> str:
        return self.key


class _Comment(_Line):
    kind: Literal["comment"]
    ticket: _Key
    id: Annotated[str, text_of(200, conversation.COMMENT_ID_RE)]
    author: Annotated[str, text_of(conversation.MAX_AUTHOR, re.compile(r"\S+"))]
    time: Time
    # Cut where it is recorded, and marked truncated there.
    body: str = ""

    @property
    def of(self) -> str:
        return self.ticket


class _Pr(_Line):
    kind: Literal["pr"]
    url: _PrUrl
    repository: Annotated[str, text_of(MAX_NAME, _HOST_REPO_RE)]
    number: Annotated[int, Field(ge=1)]
    head_sha: _Sha | None = None
    base_ref: Annotated[str, text_of(255, _REF_RE)] | None = None
    state: PrState | None = None
    draft: bool = False
    mergeable: Literal["mergeable", "conflicting", "unknown"] | None = None
    mergeable_state: MergeState | None = None
    author: _Login | None = None
    labels: Annotated[list[_Name], Field(max_length=MAX_LIST)] = []
    title: _Title | None = None
    created_at: Time | None = None
    ready_at: Time | None = None
    review_requested_at: Time | None = None
    merged_at: Time | None = None
    closed_at: Time | None = None

    @property
    def of(self) -> str:
        return self.url


class _Thread(_Line):
    id: Annotated[str, text_of(MAX_NAME, _NODE_RE)]
    path: Annotated[str, text_of(MAX_PATH)] | None = None
    line: Annotated[int, Field(ge=0)] | None = None
    side: Literal["left", "right"] | None = None
    outdated: bool = False
    resolved: bool = False


class _Review(_Line):
    kind: Literal["review"]
    item: ReviewItem
    pr: _PrUrl
    id: Annotated[int, Field(ge=1)]
    author: _Login | None = None
    bot: bool = False
    state: ReviewState | None = None
    time: Time | None = None
    body: _Body = ""
    url: _Url | None = None
    review: Annotated[int, Field(ge=1)] | None = None
    thread: _Thread | None = None

    @model_validator(mode="after")
    def _a_comment_has_its_thread(self) -> _Review:
        if self.item is ReviewItem.COMMENT and self.thread is None:
            raise ValueError("a review comment names its thread")
        if self.item is ReviewItem.PR_COMMENT and (self.thread is not None or self.review is not None):
            raise ValueError("a comment on the PR's conversation is on no thread and in no review")
        return self

    @property
    def of(self) -> str:
        return self.pr


class _Check(_Line):
    kind: Literal["check"]
    pr: _PrUrl
    head_sha: _Sha
    name: _Name
    status: CheckStatus
    conclusion: CheckConclusion | None = None
    run_id: Annotated[int, Field(ge=0)] | None = None
    url: _Url | None = None
    #: What its writer says of it, cut to one line as a title is: shown to the operator, never read by the loop.
    description: _Title | None = None

    @property
    def of(self) -> str:
        return self.pr


class _Branch(_Line):
    kind: Literal["branch"]
    repository: Annotated[str, text_of(MAX_NAME, REPO_NAME_RE)]
    name: Annotated[str, text_of(255, _BRANCH_RE)]
    head_sha: _Sha

    @property
    def of(self) -> str:
        return self.repository


class _LatestReview(_Line):
    author: _Login | None = None
    state: ReviewState | None = None
    commit: _Sha | None = None


class _Checks(_Line):
    passed: Annotated[int, Field(ge=0)] = 0
    failed: Annotated[int, Field(ge=0)] = 0
    pending: Annotated[int, Field(ge=0)] = 0


class _Watched(_Line):
    """A PR a review watch returned, as facts alone (DESIGN §21): no title, description, text, or diff is read."""

    kind: Literal["watched"]
    url: _PrUrl
    repository: Annotated[str, text_of(MAX_NAME, _HOST_REPO_RE)]
    number: Annotated[int, Field(ge=1)]
    author: _Login | None = None
    head_sha: _Sha | None = None
    state: PrState | None = None
    draft: bool = False
    created_at: Time | None = None
    ready_at: Time | None = None
    review_decision: ReviewDecision | None = None
    requested: Annotated[list[Annotated[str, text_of(MAX_NAME, _REQUESTED_RE)]], Field(max_length=MAX_LIST)] = []
    reviews: Annotated[list[_LatestReview], Field(max_length=MAX_LIST)] = []
    additions: Annotated[int, Field(ge=0)] = 0
    deletions: Annotated[int, Field(ge=0)] = 0
    files: Annotated[int, Field(ge=0)] = 0
    # Any text: its author names a file as they like, and one odd name must not refuse the line, which would leave
    # every read `partial` while the PR is open. `_plain_path` makes each safe to keep.
    paths: Annotated[list[str], Field(max_length=MAX_WATCHED_PATHS)] = []
    paths_complete: bool = True
    checks: _Checks = _Checks()

    @model_validator(mode="after")
    def _names_its_url(self) -> Self:
        # The queue shows the repository and number as the PR's, and links the URL: one line names one PR.
        if not self.url.removesuffix("/").endswith(f"/{self.repository}/pull/{self.number}"):
            raise ValueError("repository and number must be the url's")
        return self

    @property
    def of(self) -> str:
        return self.url


class _RateLimit(_Line):
    kind: Literal["rate_limit"]
    until: Time


class _End(_Line):
    kind: Literal["end"]
    tickets: list[str] = []
    prs: list[str] = []
    repositories: list[str] = []
    query: list[_Key] | None = None
    review_query: list[_PrUrl] | None = None
    watch: list[_PrUrl] | None = None
    watched: list[str] = []


type _Observation = _Ticket | _Comment | _Pr | _Review | _Check | _Branch | _Watched
_KINDS: Final[Mapping[str, type[_Observation]]] = {
    "ticket": _Ticket,
    "comment": _Comment,
    "pr": _Pr,
    "review": _Review,
    "check": _Check,
    "branch": _Branch,
    "watched": _Watched,
}
type _Subject = Literal["tickets", "prs", "repositories", "watched"]
#: What each kind is about, and the field that names it: a refused line's subject is not whole this run.
_SUBJECTS: Final[Mapping[str, tuple[_Subject, str]]] = {
    "ticket": ("tickets", "key"),
    "comment": ("tickets", "ticket"),
    "pr": ("prs", "url"),
    "review": ("prs", "pr"),
    "check": ("prs", "pr"),
    "branch": ("repositories", "repository"),
    "watched": ("watched", "url"),
}


@dataclass
class _Output:
    """A connector's output as validated: its lines, its last `end` line, and what was refused."""

    lines: list[_Observation] = field(default_factory=list[_Observation])
    end: _End | None = None
    rate_limit_until: str | None = None
    refused: Counter[str] = field(default_factory=Counter[str])
    #: The subjects a refused line was about, by what they are; a kind in `unread` had a line whose subject is unknown.
    tainted: dict[str, set[str]] = field(default_factory=dict[str, set[str]])
    unread: set[str] = field(default_factory=set[str])

    def whole(self, end: _End) -> Whole:
        """The subjects `end` names, less any a refused line was about.

        Returns:
            The subjects read whole.
        """

        def of(what: _Subject, named: Iterable[str]) -> frozenset[str]:
            if what in self.unread:
                return frozenset()
            return frozenset(named) - self.tainted.get(what, set())

        return Whole(
            of("tickets", end.tickets),
            of("prs", end.prs),
            of("repositories", end.repositories),
            of("watched", end.watched),
        )


def _read(stdout: str, kind: SourceKind, prefix: str) -> _Output:
    """Validate each line of a connector's output; a kind the source does not own, or no kind canopy reads, is skipped.

    Returns:
        The lines, the last `end` line, and what was refused.
    """
    found = _Output()
    # A newline alone ends a line: `splitlines` would also cut one at a U+2028 in a file name or a comment.
    for text in stdout.split("\n"):
        if len(text) > MAX_LINE:
            found.refused["unread"] += 1
            found.unread.update(("tickets", "prs", "repositories", "watched"))
            continue
        try:
            raw: object = json.loads(text)
        except json.JSONDecodeError:
            continue
        if isinstance(raw, dict):
            _take(found, cast("dict[str, object]", raw), kind, prefix)
    return found


def _take(found: _Output, raw: Mapping[str, object], kind: SourceKind, prefix: str) -> None:
    """Validate one JSON object of a connector's output into `found`, or count it refused and taint its subject."""
    line_kind = str(raw.get("kind"))
    if line_kind == "rate_limit" and kind in (SourceKind.TRACKER, SourceKind.VCS):
        try:
            until = _RateLimit.model_validate(raw).until
        except ValidationError:
            found.refused["rate_limit"] += 1
        else:
            found.rate_limit_until = max(until, found.rate_limit_until or until)
        return
    if line_kind == "end":
        try:
            found.end = _End.model_validate(raw)
        except ValidationError:
            found.refused["end"] += 1
        return
    model = _KINDS.get(line_kind)
    if model is None or line_kind not in OWNS[kind]:
        return
    try:
        line = model.model_validate(raw)
    except ValidationError:
        line = None
    if line is not None and not (isinstance(line, _Branch) and not line.name.startswith(prefix)):
        found.lines.append(line)
        return
    found.refused[line_kind] += 1
    what, key = _SUBJECTS[line_kind]
    subject = raw.get(key)
    if isinstance(subject, str):
        found.tainted.setdefault(what, set()).add(subject)
    else:
        found.unread.add(what)


def _record(
    conn: sqlite3.Connection,
    config: Config,
    kind: SourceKind,
    read: _Output,
    whole: Whole,
    *,
    operators: AbstractSet[str],
    watch: AbstractSet[str] | None = None,
) -> tuple[dict[str, int], int, dict[str, int]]:
    """Replace what the journal holds of each subject read whole with what the run read of it, in one transaction.

    `operators` are the source's: the tracker accounts whose comments on a private ticket are the operator's messages.
    `watch` is what the review watch returned, when the run read it to its end, or empty when the config names none: a
    watched PR not in it leaves the journal, so none stays open unread.
    A comment or review whose text `connect.ignore_comments` names is recorded marked ignored (`heeded`), and a
    tracker comment recorded ignored that it no longer names is taken up (`_release`).

    Returns:
        The lines recorded of each kind, how many of them are ignored, and the rows of each kind the read left
        different from what the journal held.
    """
    recorded: Counter[str] = Counter()
    ignored = 0
    now = db.now()
    with db.transaction(conn):
        before = _held(conn, whole, watch)
        heads: dict[str, records.ObservedPr] = {}
        states: dict[tuple[str, str], records.ObservedCheck] = {}
        if kind is SourceKind.TRACKER:
            for key in sorted(whole.tickets):
                records.delete(records.ObservedTicket).where("key = ?", key).run(conn)
            known = set(records.fetch_values(conn, str, sql.select("key").from_("tickets")))
        else:
            known = set[str]()
            # Each PR and check as it was, so a head or a check's state read again keeps when it was first seen
            # (`check_stuck`, §14).
            heads = {p.url: p for p in records.select(records.ObservedPr).where_in("url", sorted(whole.prs)).all(conn)}
            checks = records.select(records.ObservedCheck).where_in("pr_url", sorted(whole.prs)).all(conn)
            states = {(c.pr_url, c.name): c for c in checks}
            _clear_vcs(conn, whole, watch)
        for line in read.lines:
            if not _read_whole(line, whole):
                continue
            if _insert(conn, config, line, now, known, was=_Was(heads, states), operators=operators):
                recorded[line.kind] += 1
                ignored += isinstance(line, _Comment | _Review) and _ignores(config, line)
        if kind is SourceKind.TRACKER:
            _release(conn, config, now, operators=operators)
        changed = _changed(before, _held(conn, whole, watch))
    # A comment is recorded once, when first read, so each one recorded is news.
    if recorded["comment"]:
        changed["comment"] = recorded["comment"]
    return dict(recorded), ignored, changed


def _clear_vcs(conn: sqlite3.Connection, whole: Whole, watch: AbstractSet[str] | None) -> None:
    """Delete what the journal holds of each PR, repository, and watched PR a `vcs` run read whole.

    A watched PR the watch no longer returns, when `watch` holds what it returned, is deleted too.
    """
    for url in sorted(whole.prs):
        records.delete(records.ObservedReview).where("pr_url = ?", url).run(conn)
        records.delete(records.ObservedCheck).where("pr_url = ?", url).run(conn)
        records.delete(records.ObservedPr).where("url = ?", url).run(conn)
    for repo in sorted(whole.repositories):
        records.delete(records.ObservedBranch).where("repository = ?", repo).run(conn)
    for url in sorted(whole.watched):
        records.delete(records.WatchedPr).where("url = ?", url).run(conn)
    if watch is not None:
        records.delete(records.WatchedPr).where("NOT {}", sql.in_("url", sorted(watch))).run(conn)


def _read_whole(line: _Observation, whole: Whole) -> bool:
    """Whether `line`'s subject was read whole: a watched PR's apart, as its line is all that is read of it.

    Returns:
        True when it was.
    """
    if isinstance(line, _Watched):
        return line.of in whole.watched
    return line.of in whole.tickets | whole.prs | whole.repositories


#: A row of a subject read whole, by its line's kind and its table's key.
type _Held = dict[tuple[object, ...], records.Row]


def _held(conn: sqlite3.Connection, whole: Whole, watch: AbstractSet[str] | None) -> _Held:
    """What the journal holds of the subjects in `whole`, the rows a read of them replaces.

    With `watch`, what the review watch returned, that is every watched PR: one not in it is deleted.

    Returns:
        Each row by its line's kind and its key, its `observed_at` blanked: a read that found it as it was writes
        the same row but for that.
    """
    tickets, prs, repositories = sorted(whole.tickets), sorted(whole.prs), sorted(whole.repositories)
    found: _Held = {}
    if tickets:
        for t in records.select(records.ObservedTicket).where_in("key", tickets).all(conn):
            found["ticket", t.key] = replace(t, observed_at="")
    if prs:
        for p in records.select(records.ObservedPr).where_in("url", prs).all(conn):
            found["pr", p.url] = replace(p, observed_at="")
        for r in records.select(records.ObservedReview).where_in("pr_url", prs).all(conn):
            found["review", r.pr_url, r.item, r.id] = replace(r, observed_at="")
        for c in records.select(records.ObservedCheck).where_in("pr_url", prs).all(conn):
            found["check", c.pr_url, c.name] = replace(c, observed_at="")
    if repositories:
        for b in records.select(records.ObservedBranch).where_in("repository", repositories).all(conn):
            found["branch", b.repository, b.name] = replace(b, observed_at="")
    found |= {("watched", w.url): replace(w, observed_at="") for w in _held_watched(conn, whole, watch)}
    return found


def _held_watched(
    conn: sqlite3.Connection,
    whole: Whole,
    watch: AbstractSet[str] | None,
) -> Sequence[records.WatchedPr]:
    # None are read for a run that asked for no watch, and recorded none.
    rows = records.select(records.WatchedPr)
    if watch is None:
        return rows.where_in("url", sorted(whole.watched)).all(conn) if whole.watched else ()
    return rows.all(conn)


def _plain_path(path: str) -> str:
    """A watched PR's path as the journal keeps it: cut at `MAX_PATH`, each character that does not print replaced.

    Returns:
        The path, whose directories the operator's own paths still match.
    """
    return "".join(c if c.isprintable() else "\N{REPLACEMENT CHARACTER}" for c in path[:MAX_PATH])


def _changed(before: _Held, after: _Held) -> dict[str, int]:
    """Count the rows a read left different: new, changed in any column but `observed_at`, or removed.

    Returns:
        How many, by the kind of line, a kind with none left out.
    """
    changed: Counter[str] = Counter()
    for key, row in after.items():
        changed[str(key[0])] += before.get(key) != row
    for key in before.keys() - after.keys():
        changed[str(key[0])] += 1
    return {kind: n for kind, n in sorted(changed.items()) if n}


def heeded(rows: Iterable[records.ObservedReview]) -> list[records.ObservedReview]:
    """The review items among `rows` canopy takes notice of: what it derives from and hands an agent (DESIGN §30).

    An ignored comment is left out. An ignored review is kept for its state, an approval's among them, with no text,
    as a review that says nothing.

    Returns:
        The items, in the order given.
    """
    return [
        replace(r, body="") if r.ignored else r for r in rows if not (r.ignored and r.item is not ReviewItem.REVIEW)
    ]


@dataclass(frozen=True)
class _Was:
    """What the journal held of the PRs a read replaces: a head or a check's state read again keeps its first time."""

    #: Each PR, by URL.
    heads: Mapping[str, records.ObservedPr]
    #: Each check, by its PR's URL and its name.
    states: Mapping[tuple[str, str], records.ObservedCheck]


def _insert(
    conn: sqlite3.Connection,
    config: Config,
    line: _Observation,
    now: str,
    known: Collection[str],
    *,
    was: _Was,
    operators: AbstractSet[str],
) -> bool:
    """Record one line of a subject read whole: a PR's or check's with when it was first seen as it is, from `was`.

    Returns:
        Whether it was recorded: a comment already in the journal, or on a ticket the journal does not hold, is not.
    """
    match line:
        case _Ticket():
            labels = [{"name": label.name, "added_at": label.added_at} for label in line.labels]
            records.insert(
                records.ObservedTicket,
                key=line.key,
                title=line.title,
                body=contract.cut(line.body, conversation.MAX_COMMENT),
                state=line.state,
                labels=json.dumps(labels),
                updated_at=line.updated_at,
                blockers=json.dumps(line.blockers),
                observed_at=now,
            ).or_replace().run(conn)
            _follow_up_seen(conn, line, now, queue=frozenset(config.tracker.labels))
        case _Comment():
            if line.ticket not in known:
                return False
            return _record_comment(conn, config, line, now, operators=operators)
        case _Pr():
            pr = was.heads.get(line.url)
            since = pr.head_observed_at if pr is not None and pr.head_sha == line.head_sha else None
            terminal = _terminal_since(line, pr, now)
            retry_until = (
                pr.terminal_retry_until
                if pr is not None and terminal is not None and terminal == pr.terminal_observed_at
                else None
            )
            records.insert(
                records.ObservedPr,
                url=line.url,
                repository=line.repository,
                number=line.number,
                head_sha=line.head_sha,
                base_ref=line.base_ref,
                state=line.state,
                draft=line.draft,
                mergeable=line.mergeable,
                author=line.author,
                observed_at=now,
                labels=json.dumps(line.labels),
                mergeable_state=line.mergeable_state,
                title=line.title,
                created_at=line.created_at,
                ready_at=line.ready_at,
                review_requested_at=line.review_requested_at,
                merged_at=line.merged_at,
                closed_at=line.closed_at,
                head_observed_at=since or now,
                terminal_observed_at=terminal,
                terminal_retry_until=retry_until,
            ).or_replace().run(conn)
        case _Review():
            _insert_review(conn, line, now, ignored=_ignores(config, line))
        case _Check():
            number = _keep_check_run(conn, line, now) if line.run_id is not None else _keep_status_run(conn, line, now)
            seen = was.states.get((line.pr, line.name))
            state = (line.head_sha, line.status, line.conclusion, line.run_id)
            since = None
            if seen is not None and (seen.head_sha, seen.status, seen.conclusion, seen.run_id) == state:
                since = seen.state_observed_at
            records.insert(
                records.ObservedCheck,
                pr_url=line.pr,
                name=line.name,
                head_sha=line.head_sha,
                status=line.status,
                conclusion=line.conclusion,
                run_id=line.run_id,
                url=line.url,
                observed_at=now,
                number=number,
                description=line.description or None,
                state_observed_at=since or now,
            ).or_replace().run(conn)
        case _Branch():
            records.insert(
                records.ObservedBranch,
                repository=line.repository,
                name=line.name,
                head_sha=line.head_sha,
                observed_at=now,
            ).or_replace().run(conn)
        case _Watched():
            records.insert(
                records.WatchedPr,
                url=line.url,
                repository=line.repository,
                number=line.number,
                author=line.author,
                head_sha=line.head_sha,
                state=line.state,
                draft=line.draft,
                created_at=line.created_at,
                ready_at=line.ready_at,
                review_decision=line.review_decision,
                requested=json.dumps(line.requested),
                reviews=json.dumps([r.model_dump(mode="json") for r in line.reviews]),
                additions=line.additions,
                deletions=line.deletions,
                files=line.files,
                paths=json.dumps([_plain_path(path) for path in line.paths]),
                paths_complete=line.paths_complete and all(len(path) <= MAX_PATH for path in line.paths),
                checks_passed=line.checks.passed,
                checks_failed=line.checks.failed,
                checks_pending=line.checks.pending,
                observed_at=now,
            ).or_replace().run(conn)
    return True


def _follow_up_seen(conn: sqlite3.Connection, line: _Ticket, now: str, *, queue: AbstractSet[str]) -> None:
    """Record what a read of a follow-up saw of its fate (§18): when it first carried a queue label, and its close.

    `queue` is `tracker.labels`. The label's time is the earliest the reads gave, each the label's own where the
    tracker says, else the read's, `now`. A close is kept from the read that first saw it, at the tracker's time or
    `now`, and how where the tracker says; a read that sees the ticket open clears it. A ticket no run reported as a
    follow-up changes nothing.
    """
    found = records.select(records.FollowUp).where("key = ?", line.key).one(conn)
    if found is None:
        return
    labeled = [label.added_at or now for label in line.labels if label.name in queue]
    labeled_at = min([*labeled, *([found.labeled_at] if found.labeled_at is not None else [])], default=None)
    closed_at, closed_as = found.closed_at, found.closed_as
    if line.state is TicketState.OPEN:
        closed_at, closed_as = None, None
    elif closed_at is None:
        closed_at, closed_as = line.closed_at or now, line.closed_as
    if (labeled_at, closed_at, closed_as) != (found.labeled_at, found.closed_at, found.closed_as):
        fate = records.update(records.FollowUp).set(labeled_at=labeled_at, closed_at=closed_at, closed_as=closed_as)
        fate.where("key = ?", line.key).run(conn)


def _terminal_since(line: _Pr, previous: records.ObservedPr | None, now: str) -> str | None:
    """Return the first read of this terminal state at this head."""
    if line.state not in (PrState.MERGED, PrState.CLOSED):
        return None
    if previous is not None and (previous.state, previous.head_sha) == (line.state, line.head_sha):
        return previous.terminal_observed_at or now
    return now


def _record_comment(
    conn: sqlite3.Connection,
    config: Config,
    line: _Comment,
    now: str,
    *,
    operators: AbstractSet[str],
) -> bool:
    """Record a comment the tracker connector read in `observed_comments`, once per ticket and comment id.

    One new to the journal is recorded in its ticket's conversation too, in the same transaction and with the same text,
    source `worker` when it carries the workers' marks, else `tracker` (DESIGN §35). Its body is cut and marked, and an
    edit after is not followed, here or in the conversation. One by an account in `operators` on a private ticket, with
    none of the workers' marks, is the operator's message instead, its text whole (§22,
    `conversation.record_operator_comment`). One `connect.ignore_comments` names is recorded ignored, with no number
    and in no conversation, until a read finds it named no longer (`_release`).

    Returns:
        True if the comment was new to the journal.
    """
    text = line.body.strip() or "(no text)"
    body, truncated = text[: conversation.MAX_COMMENT], len(text) > conversation.MAX_COMMENT
    source = (
        "worker"
        if conversation.worker_marked(line.body, config.trust.comment_prefix, config.trust.comment_suffix)
        else "tracker"
    )
    ignored = _ignores(config, line)
    cursor = (
        records.insert(
            records.ObservedComment,
            ticket=line.ticket,
            id=line.id,
            author=line.author,
            commented_at=line.time,
            body=body,
            truncated=truncated,
            source=source,
            observed_at=now,
            ignored=ignored,
        )
        .or_ignore()
        .run(conn)
    )
    if cursor.rowcount != 1:
        return False
    if not ignored:
        comment = db.Comment(id=line.id, author=line.author, at=line.time, truncated=truncated)
        _take_up(
            conn,
            line.ticket,
            comment,
            now,
            source=source,
            body=body,
            whole=line.body.strip(),
            operators=operators,
        )
    return True


def _ignores(config: Config, line: _Comment | _Review) -> bool:
    """Whether `connect.ignore_comments` names `line`'s text.

    A tracker comment too long to record whole is never ignored: its row holds the cut text, which `_release` could
    not tell from one the patterns name no longer.

    Returns:
        True for a comment or review to record ignored.
    """
    if isinstance(line, _Comment) and len(line.body.strip()) > conversation.MAX_COMMENT:
        return False
    return config.connect.ignores(line.body)


def _release(conn: sqlite3.Connection, config: Config, now: str, *, operators: AbstractSet[str]) -> None:
    """Take up each tracker comment recorded ignored that `connect.ignore_comments` no longer names.

    The tracker source is asked only for comments newer than the newest it recorded, so one ignored is not printed
    again: it is taken up from its row, which holds its text whole (`_ignores`), numbered now, as a comment first
    observed now is.
    """
    held = records.select(records.ObservedComment).where("ignored = 1").order_by("commented_at, id").all(conn)
    for c in held:
        if config.connect.ignores(c.body):
            continue
        records.update(records.ObservedComment).set(ignored=False).where("ticket = ? AND id = ?", c.ticket, c.id).run(
            conn,
        )
        comment = db.Comment(id=c.id, author=c.author, at=c.commented_at, truncated=c.truncated)
        _take_up(conn, c.ticket, comment, now, source=c.source, body=c.body, whole=c.body, operators=operators)


def _take_up(
    conn: sqlite3.Connection,
    ticket: str,
    comment: db.Comment,
    now: str,
    *,
    source: str,
    body: str,
    whole: str,
    operators: AbstractSet[str],
) -> None:
    """Number a recorded tracker comment and record it in its ticket's conversation, or as the operator's message.

    Args:
        conn: The journal, inside the transaction that records the observation.
        ticket: The comment's ticket.
        comment: The comment, as recorded.
        now: When it is numbered.
        source: `worker` when it carries the workers' marks, else `tracker`.
        body: Its text as the conversation records a comment's, cut.
        whole: Its text as an operator's message holds it, not cut.
        operators: The tracker accounts whose comments on a private ticket are the operator's messages.
    """
    number = item_numbers.take(conn, NumberedItem.COMMENT, ticket, comment.id, at=now)
    records.update(records.ObservedComment).set(number=number).where("ticket = ? AND id = ?", ticket, comment.id).run(
        conn,
    )
    if source == "tracker" and comment.author in operators:
        mine = db.Comment(id=comment.id, author=comment.author, at=comment.at, truncated=False)
        if conversation.record_operator_comment(conn, ticket, mine, whole):
            return
    conversation.record_comment(conn, ticket, comment, source=source, body=body, channel=conversation.TRACKER)


def _insert_review(conn: sqlite3.Connection, line: _Review, now: str, *, ignored: bool) -> None:
    thread = line.thread if line.item is ReviewItem.COMMENT else None
    kind = item_numbers.of_review(line.item)
    # An ignored comment takes no number until a read finds it ignored no longer, so no cursor passes it unseen; an
    # ignored review is numbered for its state.
    numbered = not ignored or line.item is ReviewItem.REVIEW
    records.insert(
        records.ObservedReview,
        pr_url=line.pr,
        item=line.item,
        id=line.id,
        author=line.author,
        bot=line.bot,
        state=line.state if line.item is ReviewItem.REVIEW else None,
        created_at=line.time,
        body=line.body,
        url=line.url,
        review_id=line.review,
        thread_id=None if thread is None else thread.id,
        path=None if thread is None else thread.path,
        line=None if thread is None else thread.line,
        side=None if thread is None else thread.side,
        outdated=None if thread is None else thread.outdated,
        resolved=None if thread is None else thread.resolved,
        observed_at=now,
        # Kept across reads, which replace the row: what is newer than the `review` cursor (DESIGN §35).
        number=item_numbers.take(conn, kind, line.pr, line.id, at=now) if numbered else None,
        ignored=ignored,
    ).or_replace().run(conn)


def _keep_check_run(conn: sqlite3.Connection, line: _Check, now: str) -> int | None:
    """Keep a completed check run in `observed_check_runs`, once per run id, as it was first observed (DESIGN §35).

    A later read replaces the PR's `observed_checks` with the newest run of each context, so this is what tells a
    re-run at the same head from the run it repeats. A commit status's run is kept apart (`_keep_status_run`). The run
    takes its journal number when first observed completed, what a `ci` cursor passes: a run still going is no failure
    to hand a worker.

    Returns:
        The run's number; None for a run still going.
    """
    if line.status is not CheckStatus.COMPLETED or line.run_id is None or line.conclusion is None:
        return None
    number = item_numbers.take(conn, NumberedItem.CHECK_RUN, line.pr, line.run_id, at=now)
    records.insert(
        records.ObservedCheckRun,
        pr_url=line.pr,
        run_id=line.run_id,
        name=line.name,
        head_sha=line.head_sha,
        conclusion=line.conclusion,
        observed_at=now,
        number=number,
    ).or_ignore().run(conn)
    return number


def _keep_status_run(conn: sqlite3.Connection, line: _Check, now: str) -> int | None:
    """Keep the run of a commit status that `line` shows, in `observed_status_runs` (DESIGN §35).

    A status has no run id, so its runs are told apart by what canopy saw of its context at its head: seen running
    after it ended, it started a new run; seen ended with no run open, or with another conclusion than its last run's,
    it ended a new one. A rerun that went the same way with no read between seeing it running is not seen at all. A run
    takes its journal number, of kind `status_run` by its row's id, when first observed ended, as a check run does: so
    a `ci` cursor passes it, and it is no newer at the next read.

    Returns:
        The number of the run `line` shows; None while it runs, and for one that ended before runs were numbered.
    """
    last = (
        records.select(records.ObservedStatusRun)
        .where("pr_url = ? AND name = ? AND head_sha = ?", line.pr, line.name, line.head_sha)
        .order_by("id DESC")
        .limit(1)
        .one(conn)
    )
    if line.status is not CheckStatus.COMPLETED:
        if last is None or last.conclusion is not None:
            records.insert(
                records.ObservedStatusRun,
                pr_url=line.pr,
                name=line.name,
                head_sha=line.head_sha,
                conclusion=None,
                observed_at=now,
            ).run(conn)
        return None
    if line.conclusion is None:
        return None
    if last is not None and last.conclusion is line.conclusion:
        return last.number
    if last is None or last.conclusion is not None:
        [last] = records.insert(
            records.ObservedStatusRun,
            pr_url=line.pr,
            name=line.name,
            head_sha=line.head_sha,
            conclusion=line.conclusion,
            observed_at=now,
        ).returned(conn)
    number = item_numbers.take(conn, NumberedItem.STATUS_RUN, line.pr, last.id, at=now)
    records.update(records.ObservedStatusRun).set(conclusion=line.conclusion, observed_at=now, number=number).where(
        "id = ?",
        last.id,
    ).run(conn)
    return number


#: How many subjects a run's `missed` names before it counts the rest.
_NAMED: Final = 5


def _missed(
    request: Request,
    whole: Whole,
    *,
    query_read: bool,
    review_read: bool,
    watch: Sequence[str] | None = None,
) -> str | None:
    """Say what the run was asked and did not read whole, or None when it read everything.

    `watch` is what the review watch returned, when it was read to its end: each of its PRs is asked for.

    Returns:
        The subjects not read, a few by name and the rest counted, or None.
    """
    gaps: list[str] = []
    for what, asked, read_whole in (
        ("ticket", [t.key for t in request.tickets or ()], whole.tickets),
        ("PR", list(request.prs or ()), whole.prs),
        ("repository", [r.name for r in request.repositories or ()], whole.repositories),
        ("watched PR", list(watch or ()), whole.watched),
    ):
        missing = [subject for subject in asked if subject not in read_whole]
        if missing:
            more = f" and {len(missing) - _NAMED} more" if len(missing) > _NAMED else ""
            named = ", ".join(missing[:_NAMED]) + more
            gaps.append(f"{len(missing)} {what}{'s' if len(missing) != 1 else ''} ({named})")
    if request.query is not None and not query_read:
        gaps.append("the query")
    if request.review_query is not None and not review_read:
        gaps.append("the review query")
    if request.watch is not None and watch is None:
        gaps.append("the watch")
    return f"did not read {'; '.join(gaps)} whole" if gaps else None
