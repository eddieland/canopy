"""The connectors' runs (DESIGN §30): recorded, raised as `connector_failed`, shown by `canopy status`.

A run is recorded in `connector_runs` whatever it read, a tick's or the loop's poll between ticks (DESIGN §6). A tick's
run that did not read everything it was asked raises the harness's `connector_failed` that tick, named in its detail;
the cause is gone at the first tick whose run reads everything. A poll raises nothing: the attention list is a tick's,
and the next tick runs the source again. An observation's age is read from its own row, so a subject a run did not
read whole keeps the age of the read that did.

Beside them, for the web UI's Connectors report, each source's runs over a window of local days, as `canopy health`
reads its window (DESIGN §11): how they ended, a tick's apart from a poll's, how long they took against the source's
timeout, how a read's time split between fetching and recording, the lines they recorded, canopy refused, and found
changed, each day's that read less than asked, and the newest of those.
"""

from __future__ import annotations

import json
import statistics
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Final, Literal, cast

from canopy.core import db, records, run_metrics, spend, sql
from canopy.core.vocab import ConnectorRunStatus, SourceKind

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Collection, Iterable, Mapping, Sequence

    from canopy.core.config import Config, Source
    from canopy.core.observe import Observed, Request

#: The attention reason a source's run that read less than it was asked raises (DESIGN §14, §30): the harness's.
FAILED_REASON: Final = "connector_failed"
#: GitHub's primary window is an hour. Leave room for clock skew without silencing a reader for days.
MAX_RATE_LIMIT_HOLD: Final = timedelta(hours=2)
#: The newest runs that read less than asked a report lists, across every source.
NEWEST: Final = 20
#: A run's length, in minutes; a clock that went back, or a time SQLite reads none from, reads 0.
_MINUTES: Final = sql.frag("max(coalesce((julianday(ended_at) - julianday(started_at)) * 1440, 0.0), 0.0)")


#: A table of what a connector observed.
type _Observed = Literal["observed_tickets", "observed_prs"]
#: The column naming each of its rows' subject.
type _Subject = Literal["key", "url"]
#: A run's lines by kind: those it recorded, those canopy refused, or the rows it left different.
type _Lines = Literal["recorded", "refused", "changed"]


def record(
    conn: sqlite3.Connection,
    tick_id: int | None,
    *,
    name: str,
    source: Source,
    request: Request,
    observed: Observed,
) -> int:
    """Record one run of source `name` that tick `tick_id` made, or the loop's poll when `tick_id` is None.

    It is counted in `canopy.connector.runs` once recorded, by its source's kind and how it ended (D132).

    Returns:
        The run's id.
    """
    kind = SourceKind(source.kind)
    with db.transaction(conn):
        cur = records.insert(
            records.ConnectorRun,
            tick_id=tick_id,
            source=name,
            kind=kind,
            started_at=observed.started_at,
            ended_at=observed.ended_at,
            status=observed.status,
            request=json.dumps(request.to_json()),
            recorded=json.dumps(dict(sorted(observed.recorded.items()))),
            refused=json.dumps(dict(sorted(observed.refused.items()))),
            missed=observed.missed,
            stderr=observed.stderr,
            rate_limit_until=observed.rate_limit_until,
            query_result=None if observed.query_result is None else json.dumps(list(observed.query_result)),
            review_query_result=(
                None if observed.review_query_result is None else json.dumps(list(observed.review_query_result))
            ),
            fetch_seconds=observed.fetch_seconds,
            record_seconds=observed.record_seconds,
            changed=None if observed.changed is None else json.dumps(dict(sorted(observed.changed.items()))),
        ).run(conn)
    run_metrics.counted("canopy.connector.runs", kind=kind, status=observed.status)
    return int(cur.lastrowid or 0)


@dataclass(frozen=True)
class Failure:
    """One `connector_failed` item: the source's name and kind, and the detail that says what it did not read."""

    source: str
    kind: SourceKind
    detail: str
    episode: int | None = None


def failures(conn: sqlite3.Connection, tick_id: int) -> list[Failure]:
    """The runs tick `tick_id` made that did not read everything they were asked, by source.

    Returns:
        A failure for each such run, its detail naming the source and what it missed, with an excerpt of its stderr.
    """
    rows = (
        records.select(records.ConnectorRun)
        .where("tick_id = ?", tick_id)
        .where("status != ?", ConnectorRunStatus.OK)
        .where(
            "(rate_limit_until IS NULL OR ((status = ? OR refused != ?) AND EXISTS ("
            "SELECT 1 FROM connector_holds h WHERE h.kind = connector_runs.kind "
            "AND h.source = connector_runs.source AND h.reported = 1 "
            "AND h.limited_until > connector_runs.started_at)))",
            ConnectorRunStatus.FAILED,
            "{}",
        )
        .order_by("source, id")
        .all(conn)
    )
    found: list[Failure] = []
    for run in rows:
        detail = f"{run.source} ({run.kind}) {run.status}: {run.missed}"
        if run.stderr and run.stderr not in (run.missed or ""):
            detail += f"; it said: {run.stderr}"
        found.append(Failure(run.source, run.kind, detail))
    return found


def held_until(conn: sqlite3.Connection, kind: SourceKind, source: str, now: str) -> str | None:
    """Return when this reader's hold lifts, if it still holds."""
    query = (
        sql.select("max(limited_until)")
        .from_("connector_holds")
        .where(
            "kind = ? AND source = ? AND limited_until > ?",
            kind,
            source,
            now,
        )
    )
    return records.fetch_value(conn, str, query)


def hold(
    conn: sqlite3.Connection,
    kind: SourceKind,
    source: str,
    *,
    until: str,
    stderr: str,
    started: str,
    other_failure: str | None = None,
) -> str:
    """Keep a reader's hold and its first refusal, capping an implausibly distant reset.

    Returns:
        The reset this read reported, after applying the cap.
    """
    latest = db.format_time(datetime.now(UTC) + MAX_RATE_LIMIT_HOLD)
    capped = until > latest
    until = min(until, latest)
    with db.transaction(conn):
        active = (
            records.select(records.ConnectorHold)
            .where("kind = ? AND source = ? AND limited_until > ?", kind, source, started)
            .order_by("limited_until DESC")
            .limit(1)
            .one(conn)
        )
        if active is None:
            records.insert(
                records.ConnectorHold,
                kind=kind,
                source=source,
                limited_until=until,
                stderr=stderr,
                reported=False,
                capped=capped,
                other_failure=other_failure,
            ).run(conn)
        else:
            changes = records.update(records.ConnectorHold).where("id = ?", active.id)
            if until > active.limited_until:
                changes.set(limited_until=until, capped=capped).run(conn)
            if other_failure is not None and active.other_failure is None:
                changes.set(other_failure=other_failure).run(conn)
    return until


def take_rate_limits(conn: sqlite3.Connection) -> list[Failure]:
    """Take each new rate limit once. Call in the transaction that records its attention item.

    Returns:
        The limits the operator has not been told about.
    """
    rows = records.update(records.ConnectorHold).set(reported=True).where("reported = 0").returned(conn)
    found: list[Failure] = []
    for row in sorted(rows, key=lambda row: row.id):
        detail = f"{row.source} ({row.kind}) rate limited until {row.limited_until}"
        if row.capped:
            hours = MAX_RATE_LIMIT_HOLD / timedelta(hours=1)
            detail += f" (reported reset capped at {hours:g} hours)"
        if row.other_failure is not None:
            detail += f". {row.other_failure}"
        if row.stderr:
            detail += f"; it said: {row.stderr}"
        found.append(Failure(row.source, row.kind, detail, episode=row.id))
    return found


def query_result(conn: sqlite3.Connection) -> list[str]:
    """The keys the tracker query returned on the newest run that read it to the end.

    Returns:
        The keys; none when no run has.
    """
    newest = (
        sql.select("query_result")
        .from_("connector_runs")
        .where("query_result IS NOT NULL")
        .order_by("id DESC")
        .limit(1)
    )
    found = records.fetch_value(conn, str, newest)
    return [str(k) for k in json.loads(found)] if found is not None else []


def read_whole(conn: sqlite3.Connection, tick_id: int) -> bool | None:
    """Whether tick `tick_id` read every source whole: what the loop's polls after it go on from (DESIGN §39).

    A poll the tick took as its read (DESIGN §6) counts as its run, and it read everything.

    Returns:
        True when each of its runs read everything it was asked, False when one did not, and None when it ran no
        source: none is configured, or its reconcile failed.
    """
    query = sql.select("status").from_("connector_runs").where("tick_id = ? OR reused_by = ?", tick_id, tick_id)
    statuses = records.fetch_values(conn, ConnectorRunStatus, query)
    if not statuses:
        return None
    return all(status is ConnectorRunStatus.OK for status in statuses)


def ran_none(conn: sqlite3.Connection, tick_id: int) -> bool:
    """Whether tick `tick_id` took every source's read from a poll and ran none itself (DESIGN §6).

    Returns:
        True when it took at least one poll's read and made no run of its own.
    """
    runs = records.select(records.ConnectorRun)
    return runs.where("reused_by = ?", tick_id).exists(conn) and not runs.where("tick_id = ?", tick_id).exists(conn)


def read_began(conn: sqlite3.Connection, tick_id: int) -> str | None:
    """When tick `tick_id` began reading the sources itself, which the loop's next poll is due from (DESIGN §6).

    Returns:
        When the last of its own runs started, as they start side by side; None when it made none.
    """
    query = sql.select("max(started_at)").from_("connector_runs").where("tick_id = ?", tick_id)
    return records.fetch_value(conn, str, query)


@dataclass(frozen=True)
class SourceStatus:
    """A source as `canopy status` names it: its latest run, and the oldest observation of what that run asked about."""

    name: str
    kind: SourceKind
    latest: records.ConnectorRun | None
    #: When the oldest observation of a subject the latest run asked about was made; None when there is none.
    oldest: str | None
    #: How many subjects the latest run asked about have never been observed.
    never: int
    stale: bool
    #: For an `artifacts` source, the feed's cursor: the change it has read through. None for the others.
    through: int | None = None


def statuses(conn: sqlite3.Connection, config: Config, now: datetime) -> list[SourceStatus]:
    """Each source that reads, in the order a tick runs them, with its latest run and the age of its observations.

    An observation is stale once it is older than `connect.max_age_minutes`, and so is a subject never observed. An
    `artifacts` source's one subject is its feed, observed when a run last read it to its end with nothing refused.

    Returns:
        One status per source.
    """
    found: list[SourceStatus] = []
    cutoff = now - timedelta(minutes=config.connect.max_age_minutes)
    for name, source in config.connect.named().items():
        latest = records.select(records.ConnectorRun).where("source = ?", name).order_by("id DESC").limit(1).one(conn)
        kind = SourceKind(source.kind)
        through = None
        if kind is SourceKind.ARTIFACTS:
            feed = records.select(records.ObservedFeed).where("source = ?", name).one(conn)
            through = 0 if feed is None else feed.through
            times: list[str] = [] if feed is None or feed.read_at is None else [feed.read_at]
            never = 0 if times else 1
        else:
            times, never = _ages(conn, None if latest is None else latest.request)
        oldest = min(times) if times else None
        stale = never > 0 or (oldest is not None and db.parse_time(oldest) < cutoff)
        found.append(SourceStatus(name, kind, latest, oldest, never, stale, through))
    return found


@dataclass(frozen=True)
class Lines:
    """One kind of line a source's runs in a window recorded, or canopy refused: how many, in how many runs."""

    source: str
    #: The kind of line, as the connectors' contract names it: `ticket`, `pr`, `comment`.
    line: str
    #: How many lines of it.
    lines: int
    #: In how many runs.
    runs: int
    #: When the latest of those runs started.
    last_at: str


@dataclass(frozen=True)
class SourceRuns:
    """One source's runs that started in a window: how they ended, how long they took, and the lines they read."""

    source: str
    #: The kind of its newest run in the window.
    kind: SourceKind
    #: Its runs.
    runs: int
    #: Of those, the ones a tick made; the rest are the loop's polls between ticks.
    ticks: int
    #: The ones that read everything they were asked.
    ok: int
    #: The ones that ended with their `end` line but read less than asked.
    partial: int
    #: The ones that recorded nothing.
    failed: int
    #: Their median length, in minutes.
    median_minutes: float
    #: The length nine in ten of them came in at or under, by nearest rank, in minutes.
    p90_minutes: float
    #: The longest of them, in minutes.
    longest_minutes: float
    #: The source's `timeout_minutes` as configured now; None for a source no longer configured.
    limit_minutes: int | None
    #: The lines its runs recorded, by kind of line.
    recorded: Mapping[str, int]
    #: The lines canopy refused of its runs, by kind of line.
    refused: Mapping[str, int]
    #: Its runs that measured their read: those that recorded a `tracker` or `vcs` read.
    measured: int = 0
    #: The mean seconds its connector took to print what it read, over the runs that measured it; None for none.
    fetch_seconds: float | None = None
    #: The mean seconds canopy took to check and record what it printed, over those runs; None for none.
    record_seconds: float | None = None
    #: The rows its runs left different from what the journal held, new and removed ones among them, by kind of line.
    changed: Mapping[str, int] = field(default_factory=dict[str, int])

    @property
    def polls(self) -> int:
        """Its runs the loop's polls between ticks made."""
        return self.runs - self.ticks

    @property
    def short(self) -> int:
        """Its runs that read less than they were asked: `partial` and `failed` together."""
        return self.partial + self.failed


@dataclass(frozen=True)
class Day:
    """One local day of a window: each source's runs that started in it and read less than they were asked."""

    #: The day, `YYYY-MM-DD`, as `spend.local_day` names it.
    day: str
    #: When it starts: its local midnight, a journal time.
    start: str
    #: Each source's runs that ended `partial` or `failed`, in `Connectors.sources` order.
    short: Sequence[int]


@dataclass(frozen=True)
class Connectors:
    """The sources' runs that started in a window, `[since, until)`: by source, by day, and the newest short of it."""

    since: str
    until: str
    days: int
    #: A row per source that ran in the window, in the order a tick runs them, then any no longer configured, by name.
    sources: Sequence[SourceRuns] = ()
    #: Every day of the window, oldest first.
    per_day: Sequence[Day] = ()
    #: The newest runs that read less than asked, at most `NEWEST`, the newest first.
    newest: Sequence[records.ConnectorRun] = ()
    #: The kinds of line canopy refused, by source in `sources` order, then the most lines first.
    refusals: Sequence[Lines] = ()

    @property
    def runs(self) -> int:
        """The window's runs, of every source."""
        return sum(s.runs for s in self.sources)

    @property
    def short(self) -> int:
        """Of those, the ones that read less than they were asked."""
        return sum(s.short for s in self.sources)

    @property
    def refused(self) -> int:
        """The lines canopy refused of them."""
        return sum(r.lines for r in self.refusals)


def report(conn: sqlite3.Connection, config: Config, now: datetime, days: int) -> Connectors:
    """The sources' runs of the last `days` local days, today's so far included, by start.

    Returns:
        The report; a window with no run in it has every day, and empty lists.
    """
    return between(conn, config, *spend.window(now, days))


def between(conn: sqlite3.Connection, config: Config, start: datetime, end: datetime) -> Connectors:
    """The sources' runs that started from one local midnight, `start`, to another, `end`.

    Each source is held to its `timeout_minutes` as `config` sets it now. Its runs are counted, and their lengths
    ranked, by SQLite: the window's runs are not read one by one.

    Returns:
        The report, as `report` gives it for any such window.
    """
    since = db.format_time(start)
    until = db.format_time(end)
    window = ("started_at >= ? AND started_at < ?", since, until)
    with db.read_snapshot(conn):
        tallies = {t.source: t for t in _tallies(conn, since, until)}
        lengths = _lengths(conn, since, until)
        shorts = (
            records.view(_Short, "source, {} AS day, count(*) AS short", spend.DAY)
            .from_("connector_runs")
            .where(*window)
            .where("status != ?", ConnectorRunStatus.OK)
            .group_by("source, day")
            .all(conn)
        )
        recorded = _lines(conn, "recorded", since, until)
        refused = _lines(conn, "refused", since, until)
        changed = _lines(conn, "changed", since, until)
        newest = (
            records.select(records.ConnectorRun)
            .where(*window)
            .where("status != ?", ConnectorRunStatus.OK)
            .order_by("started_at DESC, id DESC")
            .limit(NEWEST)
            .all(conn)
        )
    configured = config.connect.named()
    names = _ordered(tallies.keys(), configured)
    return Connectors(
        since=since,
        until=until,
        days=spend.days_between(start, end),
        sources=[
            _source_runs(
                tallies[name],
                lengths[name],
                configured.get(name),
                recorded=recorded,
                refused=refused,
                changed=changed,
            )
            for name in names
        ],
        per_day=_per_day(shorts, names, start, end),
        newest=newest,
        refusals=[r for name in names for r in sorted(refused.get(name, ()), key=lambda r: (-r.lines, r.line))],
    )


@dataclass(frozen=True)
class Totals:
    """The sources' runs that started in a window, `[since, until)`, counted whole: what a report compares against."""

    since: str
    until: str
    #: The window's runs, of every source.
    runs: int
    #: Of those, the ones that read less than they were asked.
    short: int
    #: The lines canopy refused of them.
    refused: int


def totals(conn: sqlite3.Connection, start: datetime, end: datetime) -> Totals:
    """The runs, short runs, and refused lines of the window from `start` to `end`, as `between` would total them.

    Returns:
        The totals: the window before a page's, read without the rest of its report.
    """
    since = db.format_time(start)
    until = db.format_time(end)
    runs = records.select(records.ConnectorRun).where("started_at >= ? AND started_at < ?", since, until)
    with db.read_snapshot(conn):
        found = runs.count(conn)
        short = runs.where("status != ?", ConnectorRunStatus.OK).count(conn)
        refused = _lines(conn, "refused", since, until)
    return Totals(since, until, found, short, sum(r.lines for lines in refused.values() for r in lines))


def _ages(conn: sqlite3.Connection, request: str | None) -> tuple[list[str], int]:
    """When each ticket and PR a recorded request named was last observed, and how many never were.

    A repository's branches are left out: a repository with none has no row to date.

    Returns:
        The times found, and the count of subjects with none.
    """
    none: list[object] = []
    asked = cast("dict[str, list[object]]", json.loads(request)) if request is not None else {"tickets": none}
    tickets = [str(cast("dict[str, object]", t)["key"]) for t in asked.get("tickets", none) if isinstance(t, dict)]
    prs = [p for p in asked.get("prs", none) if isinstance(p, str)]
    times: list[str] = []
    never = 0
    observed: tuple[tuple[_Observed, _Subject, list[str]], ...] = (
        ("observed_tickets", "key", tickets),
        ("observed_prs", "url", prs),
    )
    for table, column, subjects in observed:
        seen = _observed_at(conn, table, column, subjects)
        times.extend(seen.values())
        never += sum(subject not in seen for subject in subjects)
    return times, never


def _observed_at(
    conn: sqlite3.Connection,
    table: _Observed,
    column: _Subject,
    subjects: Collection[str],
) -> dict[str, str]:
    if not subjects:
        return {}
    seen = (
        records.view(_Seen, "{} AS subject, observed_at", sql.name(column))
        .from_(table)
        .where("{} IN (SELECT value FROM json_each(?))", sql.name(column), json.dumps(sorted(subjects)))
    )
    return {s.subject: s.observed_at for s in seen.all(conn)}


@dataclass(frozen=True)
class _Seen(records.View):
    """When canopy last observed a ticket or a PR, by its key or URL."""

    subject: str
    observed_at: str


# Each source's runs of the window: how many, how they ended, and the kind of the newest.
def _tallies(conn: sqlite3.Connection, since: str, until: str) -> list[_Tally]:
    # With `max(id)` the one aggregate of min or max, SQLite reads the bare `kind` from the row that holds it.
    tallied = (
        records.view(
            _Tally,
            "source, kind, max(id) AS newest, count(*) AS runs, sum(tick_id IS NOT NULL) AS ticks, "
            "sum(status = ?) AS ok, sum(status = ?) AS partial, sum(status = ?) AS failed, "
            "count(fetch_seconds) AS measured, avg(fetch_seconds) AS fetch_seconds, "
            "avg(record_seconds) AS record_seconds",
            ConnectorRunStatus.OK,
            ConnectorRunStatus.PARTIAL,
            ConnectorRunStatus.FAILED,
        )
        .from_("connector_runs")
        .where("started_at >= ? AND started_at < ?", since, until)
        .group_by("source")
    )
    return tallied.all(conn)


@dataclass(frozen=True)
class _Tally(records.View):
    """One source's runs of a window, counted."""

    #: The source's name.
    source: str
    #: The kind of its newest run.
    kind: SourceKind
    #: Its newest run's id, which `kind` is read from.
    newest: int
    #: Its runs.
    runs: int
    #: Of those, the ones a tick made.
    ticks: int
    #: The ones that read everything they were asked.
    ok: int
    #: The ones that ended with their `end` line but read less than asked.
    partial: int
    #: The ones that recorded nothing.
    failed: int
    #: The ones that measured their read.
    measured: int
    #: The mean seconds their connector took, over those; None for none.
    fetch_seconds: float | None
    #: The mean seconds canopy took to record what they printed, over those; None for none.
    record_seconds: float | None


# Each source's runs' lengths in the window that its median, p90, and longest are read from: by rank, shortest first.
def _lengths(conn: sqlite3.Connection, since: str, until: str) -> dict[str, dict[int, float]]:
    ranked = (
        sql.select(
            "source, {} AS minutes, count(*) OVER (PARTITION BY source) AS n, "
            "row_number() OVER (PARTITION BY source ORDER BY {}) AS rank",
            _MINUTES,
            _MINUTES,
        )
        .from_("connector_runs")
        .where("started_at >= ? AND started_at < ?", since, until)
    )
    # The middle one or two, the 90th percentile's nearest rank, `ceil(0.9 * n)` in integers, and the longest.
    wanted = (
        records.view(_Ranked, "source, minutes, rank")
        .from_("({})", ranked)
        .where("rank IN ((n + 1) / 2, n / 2 + 1, (9 * n + 9) / 10, n)")
    )
    found: dict[str, dict[int, float]] = {}
    for row in wanted.all(conn):
        found.setdefault(row.source, {})[row.rank] = row.minutes
    return found


@dataclass(frozen=True)
class _Ranked(records.View):
    """One run's length in a window, by its rank among its source's, shortest first, from 1."""

    #: The source's name.
    source: str
    #: The run's length, in minutes.
    minutes: float
    #: Its rank among the source's runs of the window, shortest first, from 1.
    rank: int


@dataclass(frozen=True)
class _Short(records.View):
    """A source's runs that started on one local day of a window and read less than they were asked."""

    #: The source's name.
    source: str
    #: The local day, as `spend.local_day` names it; None for a start SQLite reads no date from.
    day: str | None
    #: How many of its runs that started that day read less than they were asked.
    short: int


# The sources that ran, in the order a tick runs those configured, then those no longer configured, by name.
def _ordered(ran: Collection[str], configured: Mapping[str, Source]) -> list[str]:
    return [name for name in configured if name in ran] + sorted(name for name in ran if name not in configured)


# One source's row, from its runs of the window counted, their lengths by rank, and every source's lines by kind.
def _source_runs(
    tally: _Tally,
    lengths: Mapping[int, float],
    source: Source | None,
    *,
    recorded: Mapping[str, Sequence[Lines]],
    refused: Mapping[str, Sequence[Lines]],
    changed: Mapping[str, Sequence[Lines]],
) -> SourceRuns:
    n = tally.runs
    return SourceRuns(
        source=tally.source,
        kind=tally.kind,
        runs=n,
        ticks=tally.ticks,
        ok=tally.ok,
        partial=tally.partial,
        failed=tally.failed,
        median_minutes=statistics.median(lengths[rank] for rank in range((n + 1) // 2, n // 2 + 2)),
        p90_minutes=lengths[(9 * n + 9) // 10],
        longest_minutes=lengths[n],
        limit_minutes=None if source is None else source.timeout_minutes,
        recorded={r.line: r.lines for r in recorded.get(tally.source, ())},
        refused={r.line: r.lines for r in refused.get(tally.source, ())},
        measured=tally.measured,
        fetch_seconds=tally.fetch_seconds,
        record_seconds=tally.record_seconds,
        changed={r.line: r.lines for r in changed.get(tally.source, ())},
    )


# Every day of the window, oldest first, with each source's runs that started in it and read less than asked.
def _per_day(shorts: Iterable[_Short], names: Sequence[str], start: datetime, end: datetime) -> list[Day]:
    starts = spend.day_starts(start, spend.days_between(start, end))
    short = {day: [0] * len(names) for day in starts}
    for row in shorts:
        # A day the clock puts outside the window's names is in none of them, as `spend` leaves it.
        if row.day in short:
            short[row.day][names.index(row.source)] += row.short
    return [Day(day=day, start=at, short=short[day]) for day, at in starts.items()]


# The lines the window's runs recorded, canopy refused, or found changed, by source, each kind with its lines, the runs
# that had any, and when the latest of those started.
def _lines(conn: sqlite3.Connection, column: _Lines, since: str, until: str) -> dict[str, list[Lines]]:
    summed = (
        records.view(
            _Summed,
            "r.source, j.key AS line, sum(j.value) AS lines, count(DISTINCT r.id) AS runs, max(r.started_at) AS last",
        )
        .from_("connector_runs AS r, json_each(r.{}) AS j", sql.name(column))
        .where("r.started_at >= ? AND r.started_at < ?", since, until)
        # Most runs refuse no line, and a run that measured nothing has no `changed`: those are passed over before
        # their JSON is read.
        .where("r.{} != ?", sql.name(column), "{}")
        .where("j.value > 0")
        .group_by("r.source, j.key")
    )
    found: dict[str, list[Lines]] = {}
    for row in summed.all(conn):
        found.setdefault(row.source, []).append(Lines(row.source, row.line, int(row.lines), row.runs, row.last))
    return found


@dataclass(frozen=True)
class _Summed(records.View):
    """One kind of line a source's runs recorded, or canopy refused, in a window."""

    source: str
    line: str
    #: How many, a float where a run wrote one as such.
    lines: float
    runs: int
    last: str
