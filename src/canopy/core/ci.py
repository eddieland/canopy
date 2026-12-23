"""What CI did on the PRs canopy observed (DESIGN §11), for the web UI's CI page.

Reads only. Over the same window as `canopy spend` and `canopy health` (whole local days, today's so far included),
by when a source first observed each check run completed: how many PR heads were green the first time their checks ran,
in the window and by day; each check's runs, red runs, how often its next run on a new head passed, and how often a
rerun on the same head after a red run passed, which is flakiness by the only definition that needs nobody's opinion;
each day's red runs by check; each PR's time to green; each `resume` for `ci`, a retired `fix-ci` among them, with
whether the next run of each check it found red, on the head after it started, passed; and each flaky kick, with whether
the check came back red.

A PR's spell of red runs from a red run observed on it to the first head, its red one or a later one, on which no
check's last red or green run was red and one was green, at the observation of the last of those runs; the next spell
starts at the first red run after that on that head or a later one. Its time to green is how long the spell lasted. It
is approximate: `observed_at` is when a source saw a run completed, not when it finished, and a head whose other checks
are still running reads green until a source sees one go red.

Red is `failure`, `error`, `timed_out`, or `startup_failure`; green is `success`; the rest (`cancelled`, `skipped`,
`neutral`, `stale`, `action_required`) count as neither. Only the runs a `vcs` source observed are kept, so only the
PRs canopy observed are here: each check run (`observed_check_runs`, from M36 on), and each run of a commit status
(`observed_status_runs`), which has no run id, as canopy told it apart from what it saw of the status at its head. A
status rerun that ended as its last run did, with no read seeing it running, is not told apart, so is not counted.

A check its PR's repository gives a role other than CI in the map (§30), a sign-off, a merge queue's status, a rollup
job, or one ignored, counts no run here, as it holds no PR in the loop; its PR's repository is that of the ticket's unit
whose PR it is, so a PR no unit has keeps every check.
"""

from __future__ import annotations

import bisect
import json
import statistics
from dataclasses import dataclass, field
from datetime import timedelta
from typing import TYPE_CHECKING, Final, Literal, cast

from canopy.core import contract, db, records, spend, sql, tracked_prs
from canopy.core.vocab import CheckConclusion, ResumeReason, RunKind

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Callable, Collection, Container, Iterable, Mapping, Sequence
    from collections.abc import Set as AbstractSet
    from datetime import datetime

    from canopy.core.vocab import Phase, RunStatus
    from canopy.core.workspace import CheckRules

#: The conclusions that count a check run red. `success` alone counts it green; every other counts as neither.
RED: Final = frozenset(
    {CheckConclusion.FAILURE, CheckConclusion.ERROR, CheckConclusion.TIMED_OUT, CheckConclusion.STARTUP_FAILURE},
)
#: How many check names the red-by-day chart names apart, the most often red first; the rest are one series.
TOP_CHECKS: Final = 4

#: How a check run ended, as the page counts it.
type Verdict = Literal["green", "red", "neither"]
#: A PR's spell of red: when it began, and when it ended, None while it lasts; journal times.
type Spell = tuple[str, str | None]
#: The roles a repository gives its checks, by the repository's name in the map: `Workspace.check_roles`.
type CheckRoles = Callable[[str | None], CheckRules]


#: How the page counts a check run, by its conclusion: `red` for one of `RED`, `green` for `success`, and `neither` for
#: the rest.
_VERDICTS: Final[Mapping[str, Verdict]] = {
    c.value: "red" if c in RED else "green" if c is CheckConclusion.SUCCESS else "neither" for c in CheckConclusion
}


@dataclass(frozen=True)
class _PrRead(records.View):
    """A PR's completed runs, check runs and commit status runs alike, each field a JSON array of the runs' values.

    The first observed is first in each, so a run's place in the arrays is what tells it from the PR's others.
    """

    pr_url: str
    #: Each run's check name.
    names: str
    #: Each run's head.
    heads: str
    #: Each run's conclusion.
    conclusions: str
    #: When a source first observed each run completed.
    observed: str
    #: Each run's key in `_EVERY_RUN`, which orders the runs a source observed at the same instant.
    keys: str


@dataclass(frozen=True)
class _Run(records.View):
    """A completed run of a CI context at a kick's head.

    A check run, or a commit status's run as canopy told it apart.
    """

    pr_url: str
    name: str
    head_sha: str
    conclusion: CheckConclusion
    #: When a source first observed it completed.
    observed_at: str


#: Every completed run the page counts, check runs and commit status runs alike. Its `key` orders the runs observed at
#: once: a check run's id, or a commit status run's id negated, which no check run's id is.
_EVERY_RUN: Final = sql.union(
    sql.select("pr_url, run_id AS key, name, head_sha, conclusion, observed_at").from_("observed_check_runs"),
    sql.select("pr_url, -id AS key, name, head_sha, conclusion, observed_at")
    .from_("observed_status_runs")
    .where("conclusion IS NOT NULL"),
    every=True,
)


@dataclass(frozen=True)
class Check:
    """One check's runs observed in the window, by its name across every PR."""

    name: str
    runs: int
    red: int
    green: int
    #: Its red runs that a later run of it on a new head of the same PR followed.
    followed: int
    #: Of those, the ones whose next run on the new head was green.
    passed: int
    #: Its runs on a head of a PR where a run of it was red before: reruns with no change to the code.
    reruns: int
    #: Of those, the green ones: a check that passed on a head it had failed on.
    reruns_green: int


@dataclass(frozen=True)
class Day:
    """One local day of the window: its red check runs, by the chart's series, and the heads first checked on it."""

    #: The day, `YYYY-MM-DD`, as `spend.local_day` names it.
    day: str
    #: When it starts: its local midnight, a journal time.
    start: str
    #: Each series' red runs, in `Ci.series` order.
    red: Sequence[int]
    #: The PR heads whose first check run was observed on the day, counted as `Ci.heads` counts them.
    heads: int
    #: Of those, the heads whose first run of every check was not red.
    green_first: int


@dataclass(frozen=True)
class FixedCheck:
    """A check a fix found red on its PR's head, and how its first run on the head after it ended."""

    pr_url: str
    name: str
    #: How its first run on the next head ended; None while no source has observed one.
    next: Verdict | None


@dataclass(frozen=True)
class Fix:
    """A `resume` for `ci`, or a retired `fix-ci`, that started in the window, newest first."""

    run_id: int
    ticket: str
    kind: RunKind
    status: RunStatus
    started_at: str
    cost_usd: float | None
    #: The checks red on its PRs' heads when it started; none when no source had observed one.
    checks: Sequence[FixedCheck]
    #: The longest time to green of the spells of red its PRs were in when it started; None while one of them is still
    #: red, or when none was red.
    to_green: timedelta | None


@dataclass(frozen=True)
class PullRequest:
    """A PR with a check run observed in the window, and how long it stayed red."""

    url: str
    #: The ticket that owns it and its unit's phase, as `tracked_prs` reads them; None for a PR no run named.
    ticket: str | None
    phase: Phase | None
    #: When its latest spell of red (the module's docstring) began, a journal time; None when none was red.
    red_at: str | None
    #: When that spell ended, on its first green head; None while it lasts, or when none was red.
    green_at: str | None

    @property
    def to_green(self) -> timedelta | None:
        """How long its latest spell of red lasted; None while it lasts, or when none was red."""
        if self.red_at is None or self.green_at is None:
            return None
        return db.parse_time(self.green_at) - db.parse_time(self.red_at)


@dataclass(frozen=True)
class Kick:
    """A flaky kick made in the window, newest first: a branch rebased and pushed so its checks ran again."""

    run_id: int
    repo: str
    branch: str
    #: The PR its run named for the repository, else the one a source observed at its heads; None with neither.
    pr_url: str | None
    kicked_at: str
    #: Which of its head's kicks it was, from 1, as `trust.max_flaky_kicks` counts them.
    kick: int
    #: The checks red on the head it replaced, by name.
    red_before: Sequence[str]
    #: Of those, the ones whose first run on the head it pushed was red again.
    still_red: Sequence[str]
    #: Whether a source has observed a run of any of them on the head it pushed.
    checked: bool


@dataclass(frozen=True)
class KickedPr:
    """A PR the window's kicks reran the checks of, the most kicked first."""

    url: str
    #: The ticket that owns it (`tracked_prs`), else the ticket of a kick's run.
    ticket: str | None
    phase: Phase | None
    kicks: int
    #: The most of its kicks one head of work had, to hold against `trust.max_flaky_kicks`.
    most: int
    #: Its kicks whose check came back red.
    still_red: int


@dataclass(frozen=True)
class Ci:
    """What CI did in the window `[since, until)`, `spend.window`'s, on the PRs canopy observed."""

    since: str
    until: str
    days: int
    #: The PR heads whose first check run was observed in the window and had a red or a green first run of a check.
    heads: int
    #: Of those, the heads whose first run of every check was not red.
    green_first: int
    #: The worst first: the most red runs, then the highest share of red among red and green, then by name.
    checks: Sequence[Check]
    #: The check names the chart names apart, the most often red first, then None for the rest when any was red.
    series: Sequence[str | None]
    per_day: Sequence[Day]
    fixes: Sequence[Fix]
    kicks: Sequence[Kick]
    kicked_prs: Sequence[KickedPr]
    #: Still red first, the oldest red first; then the longest time to green first; then those never red, by URL.
    pull_requests: Sequence[PullRequest]

    @property
    def red(self) -> int:
        """The red check runs observed in the window, over every day."""
        return sum(sum(d.red) for d in self.per_day)

    @property
    def fixes_green(self) -> int:
        """The fixes whose every check red when they started was green on the head after them."""
        return sum(1 for f in self.fixes if f.checks and all(c.next == "green" for c in f.checks))

    @property
    def median_to_green(self) -> timedelta | None:
        """The median time to green of the PRs that went green; None with none."""
        spans = [span for pr in self.pull_requests if (span := pr.to_green) is not None]
        return timedelta(seconds=statistics.median(s.total_seconds() for s in spans)) if spans else None


def report(conn: sqlite3.Connection, now: datetime, days: int, roles: CheckRoles) -> Ci:
    """What CI did over the last `days` local days, today's so far included, on the PRs canopy observed.

    Args:
        conn: The journal.
        now: The clock.
        days: How many local days the window holds.
        roles: The roles each repository gives its checks, by the repository's name; a check given one other than CI
            counts no run.

    Returns:
        The report; a window with no check run in it has no heads, checks, or series, and each day at nothing.
    """
    return between(conn, *spend.window(now, days), roles)


def between(conn: sqlite3.Connection, start: datetime, end: datetime, roles: CheckRoles) -> Ci:
    """What CI did from one local midnight, `start`, to another, `end`, on the PRs canopy observed.

    Returns:
        The report, as `report` gives it for any such window: a calendar month's, or the one before a page's.
    """
    return windows(conn, [(start, end)], roles)[0]


def windows(conn: sqlite3.Connection, spans: Sequence[tuple[datetime, datetime]], roles: CheckRoles) -> list[Ci]:
    """What CI did in each of `spans`, each from one local midnight to another, read once for them all.

    Each is the report `between` gives for it; reading them together reads the journal once, not once a window.
    `roles` is as `report` takes it.

    Returns:
        Each window's report, in the order of `spans`.
    """
    bounds = [(db.format_time(start), db.format_time(end)) for start, end in spans]
    if not bounds:
        return []
    first, last = min(since for since, _ in bounds), max(until for _, until in bounds)
    with db.read_snapshot(conn):
        namings = tracked_prs.read_from(conn, first, last, _observed(conn, first, last))
        fixes = _fix_runs(conn, first, last)
        kicks = records.select(records.FlakyKick).where("kicked_at < ?", last).order_by("kicked_at, run_id").all(conn)
        kick_runs = _runs(conn, {k.run_id for k in kicks if k.kicked_at >= first})
        # A window reads only the PRs it lists of these: those its runs named, or with a check run observed in it.
        named = [namings.tracked("", until) for _, until in bounds]
        # The PRs a window's run named: the last run before its end that named one started in it.
        tracked = [
            {url: pr for url, pr in found.items() if pr.last_named >= since}
            for (since, _), found in zip(bounds, named, strict=True)
        ]
        fix_prs = [
            {r.id: _prs_of(r, found) for r in fixes if since <= r.started_at < until}
            for (since, until), found in zip(bounds, tracked, strict=True)
        ]
        prs = {url for found in fix_prs for urls in found.values() for url in urls}
        # The heads of the kicks the windows hold, whose runs `_kick` reads.
        heads = {h for k in kicks if k.kicked_at >= first for h in (k.from_head, k.to_head)}
        found = _check_runs(conn, first, last, prs=prs)
        at_heads = _head_runs(conn, heads)
        skip = not_ci(conn, roles, {r.pr_url for r in found} | {r.pr_url for r in at_heads})
        runs = _CheckRuns.of(found, at_heads, skip)
    return [
        _window(
            since,
            until,
            runs,
            fix_prs=fix_prs[i],
            fixes=fixes,
            kicks=[k for k in kicks if k.kicked_at < until],
            kick_runs=kick_runs,
            named=named[i],
            tracked=tracked[i],
        )
        for i, (since, until) in enumerate(bounds)
    ]


def not_ci(conn: sqlite3.Connection, roles: CheckRoles, prs: Iterable[str]) -> dict[str, Container[str]]:
    """Return the checks each of `prs`'s repository says fail other than as CI does, by PR (DESIGN §30).

    None of them counts here, is a feedback plan's item (`feedback_items.raised`), or is part of what a plan saw
    (`take`, `changes`): a check that waits on a person, gates the merge, fans the others in, only advises, or is
    ignored makes no plan stale when it moves. An advisory one whose failure the map counts as CI's is not among them.
    A PR's repository is that of the ticket's unit whose PR it is.

    Returns:
        Their names, by PR URL, as a container a name is tested against; none for a PR no unit has, or whose
        repository the map does not have.
    """
    # One parameter for the PRs, not one each: a long window may list more than SQLite takes.
    urls = json.dumps(list(prs))
    units = (
        records.view(_UnitPr).from_("ticket_units").where("pr_url IN (SELECT value FROM json_each(?))", urls).all(conn)
    )
    by_repo: dict[str | None, _Remembered] = {}
    for unit in units:
        if unit.repo not in by_repo:
            by_repo[unit.repo] = _Remembered(roles(unit.repo).not_ci)
    return {unit.pr_url: by_repo[unit.repo] for unit in units}


@dataclass(frozen=True)
class _UnitPr(records.View):
    """A unit's PR and repository, as `not_ci` reads them."""

    pr_url: str
    repo: str | None


class _Remembered:
    """A repository's checks whose failure is not CI's, each name tested against its map once for the one read.

    A report tests a check's name on every run of it, and matching a name against the map's patterns is what costs.
    The answers are kept only as long as the read that made them, so no map that changes is read stale.
    """

    def __init__(self, names: Container[str]) -> None:
        self._names = names
        #: Whether each name tested so far is in `names`.
        self._known: dict[str, bool] = {}

    def __contains__(self, name: object) -> bool:
        if not isinstance(name, str):
            return False
        known = self._known.get(name)
        if known is None:
            known = self._known[name] = name in self._names
        return known


def _window(
    since: str,
    until: str,
    read: _CheckRuns,
    *,
    fix_prs: Mapping[int, Sequence[str]],
    fixes: Iterable[records.Run],
    kicks: Sequence[records.FlakyKick],
    kick_runs: Mapping[int, records.Run],
    named: Mapping[str, tracked_prs.TrackedPr],
    tracked: Mapping[str, tracked_prs.TrackedPr],
) -> Ci:
    """One window's report, from the check runs read for every window: those `_check_runs` would read for it alone.

    Returns:
        The report `between` gives for the window.
    """
    start, end = db.parse_time(since), db.parse_time(until)
    days = spend.days_between(start, end)
    starts = spend.day_starts(start, days)
    in_window = [(pr, at) for pr in read.prs.values() if (at := pr.between(since, until))]
    first_heads = [
        (day, green)
        for _, day, green in read.first_heads[
            bisect.bisect_left(read.first_checked, since) : bisect.bisect_left(read.first_checked, until)
        ]
    ]
    window_fixes = [r for r in fixes if r.id in fix_prs]
    reds = [(pr, i) for pr, at in in_window for i in at if pr.verdicts[i] == "red"]
    series = _series(reds)
    window_kicks = [k for k in kicks if k.kicked_at >= since]
    found_kicks = [_kick(k, kicks, kick_runs, read.by_head) for k in reversed(window_kicks)]
    return Ci(
        since=since,
        until=until,
        days=days,
        heads=len(first_heads),
        green_first=sum(green for _, green in first_heads),
        checks=_checks(in_window),
        series=series,
        per_day=_per_day(reds, series, starts, first_heads),
        fixes=[_fix(r, fix_prs[r.id], read.prs) for r in window_fixes],
        kicks=found_kicks,
        kicked_prs=_kicked_prs(found_kicks, tracked, kick_runs),
        pull_requests=_pull_requests([pr for pr, _ in in_window], named),
    )


@dataclass(frozen=True)
class _CheckRuns:
    """The check runs read for every window, and what each PR's runs say of them.

    What a PR's runs before and after one of them say of it is the same in every window that counts it, so it is worked
    out once a read, PR by PR, not once a window: a window takes each PR's runs, and the heads first checked in it, by
    bisection.
    """

    #: Each PR's runs the report counts, by PR.
    prs: Mapping[str, _PrRuns]
    #: The runs the report counts at each kick's heads, by head, the first observed first, which `_kick` reads.
    by_head: Mapping[str, Sequence[_Run]]
    #: Each PR head that had a red or green first run of a check, as when it was first checked, the local day of that,
    #: and whether no check's first run on it was red; the first checked first.
    first_heads: Sequence[tuple[str, str, bool]]
    #: When each of those heads was first checked, in the same order, to find a window's by bisection.
    first_checked: Sequence[str]

    @classmethod
    def of(
        cls,
        found: Iterable[_PrRead],
        at_heads: Iterable[_Run],
        skip: Mapping[str, Container[str]],
    ) -> _CheckRuns:
        """Work out what each PR's runs in `found` say of them, and index the runs `at_heads`.

        A run of a check `skip` names for its PR is left out of both.

        Returns:
            The index.
        """
        prs = {pr.pr_url: _PrRuns.of(pr, skip.get(pr.pr_url, ())) for pr in found}
        by_head: dict[str, list[_Run]] = {}
        for run in at_heads:
            if run.name not in skip.get(run.pr_url, ()):
                by_head.setdefault(run.head_sha, []).append(run)
        first_heads = sorted(head for pr in prs.values() for head in pr.first_heads)
        return cls(
            prs=prs,
            by_head=by_head,
            first_heads=first_heads,
            first_checked=[seen for seen, _, _ in first_heads],
        )


@dataclass(frozen=True)
class _PrRuns:
    """One PR's runs the report counts, the first observed first, and what they say of each other.

    A run is its place in each sequence, which holds one of its fields.
    """

    url: str
    names: Sequence[str]
    heads: Sequence[str]
    verdicts: Sequence[Verdict]
    #: When a source first observed each run completed.
    observed: Sequence[str]
    #: The places of the runs observed after a red run of their check on the same head: reruns with no change to the
    #: code.
    reruns: AbstractSet[int]
    #: How the next run of a red run's check on a new head ended, by the red run's place; none for a red run no such
    #: run followed.
    next_on_new_head: Mapping[int, Verdict]
    #: Each of its heads that had a red or green first run of a check, as `_CheckRuns.first_heads` holds them.
    first_heads: Sequence[tuple[str, str, bool]]
    spells: Sequence[Spell]

    @classmethod
    def of(cls, found: _PrRead, skip: Container[str]) -> _PrRuns:
        """Work out what one PR's runs, as `_check_runs` read them, say of each other, leaving out a check of `skip`.

        Returns:
            The PR's runs.
        """
        # The arrays are of TEXT columns that are never NULL, which SQLite gives back as JSON strings.
        columns = [
            cast("list[str]", json.loads(c)) for c in (found.names, found.heads, found.conclusions, found.observed)
        ]
        columns = _in_order(columns, cast("list[int]", json.loads(found.keys)))
        # A PR's runs are of a few dozen checks, so each name is matched against `skip` once, not once a run.
        skipped = {n for n in set(columns[0]) if n in skip}
        if skipped:
            kept = [i for i, n in enumerate(columns[0]) if n not in skipped]
            columns = [[column[i] for i in kept] for column in columns]
        names, heads, conclusions, observed = columns
        return _walk(found.pr_url, names, heads, [_VERDICTS[c] for c in conclusions], observed)

    def between(self, since: str, until: str) -> range:
        """The places of its runs observed in `[since, until)`.

        Returns:
            Them, as a range.
        """
        return range(bisect.bisect_left(self.observed, since), bisect.bisect_left(self.observed, until))


# How the page counts a check run, as `_VERDICTS` holds it.
def _verdict(conclusion: CheckConclusion) -> Verdict:
    return _VERDICTS[conclusion]


# The PRs with a check run observed in `[since, until)`.
def _observed(conn: sqlite3.Connection, since: str, until: str) -> list[str]:
    query = (
        sql.select("pr_url")
        .unique()
        .with_("every_run AS ({})", _EVERY_RUN)
        .from_("every_run")
        .where("observed_at >= ? AND observed_at < ?", since, until)
    )
    return records.fetch_values(conn, str, query)


# Each `resume` for `ci` that started in the window, and each retired `fix-ci`, which counts as one (DESIGN §8), the
# newest first.
def _fix_runs(conn: sqlite3.Connection, since: str, until: str) -> list[records.Run]:
    query = (
        records.select(records.Run)
        .where("runs.started_at >= ? AND runs.started_at < ?", since, until)
        .where(
            "(runs.kind = ? OR (runs.kind = ? AND runs.id IN (SELECT run_id FROM run_reasons WHERE reason = ?)))",
            RunKind.FIX_CI,
            RunKind.RESUME,
            ResumeReason.CI,
        )
        .order_by("runs.started_at DESC, runs.id DESC")
    )
    return query.all(conn)


def _runs(conn: sqlite3.Connection, ids: Iterable[int]) -> dict[int, records.Run]:
    found = records.select(records.Run).where("runs.id IN (SELECT value FROM json_each(?))", json.dumps(sorted(ids)))
    return {r.id: r for r in found.all(conn)}


# The PRs a fix worked on: those its result named, else those its ticket's runs named, as the tracked PRs list them. A
# run that failed before it named a PR names none, so its ticket's are the ones it was dispatched for.
def _prs_of(run: records.Run, tracked: Mapping[str, tracked_prs.TrackedPr]) -> list[str]:
    named = contract.stored_prs(contract.stored_object(run.result_json))
    return list(dict.fromkeys(named)) or [url for url, pr in tracked.items() if pr.ticket == run.ticket_key]


# Each PR the report reads, with every run of it, the first observed first: each PR with a run observed in the window or
# a fix's, for the runs before and after the window's that judge them.
def _check_runs(conn: sqlite3.Connection, since: str, until: str, *, prs: Iterable[str]) -> list[_PrRead]:
    ordered = (
        sql.select("pr_url, name, head_sha, conclusion, observed_at, key")
        .from_("every_run")
        .where(
            "(pr_url IN (SELECT pr_url FROM every_run WHERE observed_at >= ? AND observed_at < ?) "
            "OR pr_url IN (SELECT value FROM json_each(?)))",
            since,
            until,
            json.dumps(sorted(set(prs))),
        )
        .order_by("pr_url, observed_at, key")
    )
    # Grouped here, a row a PR, since building a record a run costs more than the read. SQLite keeps the order of a
    # FROM subquery's ORDER BY for an aggregate other than count, min, or max, but does not promise to, so the arrays
    # carry each run's key and `_PrRuns.of` sorts any PR's that come back out of order (`_in_order`).
    query = (
        records.view(
            _PrRead,
            "pr_url, json_group_array(name) AS names, json_group_array(head_sha) AS heads, "
            "json_group_array(conclusion) AS conclusions, json_group_array(observed_at) AS observed, "
            "json_group_array(key) AS keys",
        )
        .with_("every_run AS ({})", _EVERY_RUN)
        .from_("({})", ordered)
        .group_by("pr_url")
    )
    return query.all(conn)


# One PR's columns as `_check_runs` read them, each run's field to a list, put in the order of each run's observed time
# and then its key, the order the walk needs; already in it, as SQLite gives them, they are returned as they are.
def _in_order(columns: list[list[str]], keys: Sequence[int]) -> list[list[str]]:
    observed = columns[3]
    if all((observed[i], keys[i]) <= (observed[i + 1], keys[i + 1]) for i in range(len(keys) - 1)):
        return columns
    order = sorted(range(len(keys)), key=lambda i: (observed[i], keys[i]))
    return [[column[i] for i in order] for column in columns]


# Every run at one of `heads`, of any PR, the first observed first.
def _head_runs(conn: sqlite3.Connection, heads: Collection[str]) -> list[_Run]:
    if not heads:
        return []
    query = (
        records.view(_Run)
        .with_("every_run AS ({})", _EVERY_RUN)
        .from_("every_run")
        .where("head_sha IN (SELECT value FROM json_each(?))", json.dumps(sorted(heads)))
        .order_by("observed_at, key")
    )
    return query.all(conn)


# One PR's runs, its URL and each run's field to a sequence, the first observed first, walked for what they say of each
# other:
# - a run is a rerun when a run of its check on its head was red before it;
# - a red run's next run on a new head, by `_next_on_new_head`;
# - a head, first checked when its first run was observed, counts when a check's first run on it, what its push got
#   before any rerun, was red or green, and went green first when none was red;
# - its spells of red, by `_red_spells`, from its red runs and when each head went green, by `_green_at`.
def _walk(
    url: str,
    names: Sequence[str],
    heads: Sequence[str],
    verdicts: Sequence[Verdict],
    observed: Sequence[str],
) -> _PrRuns:
    reruns: set[int] = set()
    # By check on a head, whether a run of it there was red yet; a check on a head not in it has had no run there.
    red_yet: dict[tuple[str, str], bool] = {}
    at_head: dict[str, _Head] = {}
    reds: list[tuple[str, str]] = []
    for i, (name, head, verdict) in enumerate(zip(names, heads, verdicts, strict=True)):
        on = at_head.get(head)
        if on is None:
            on = at_head[head] = _Head(observed[i])
        was_red = red_yet.get((head, name))
        if was_red is None:
            red_yet[head, name] = verdict == "red"
            on.red_first = on.red_first or verdict == "red"
            on.judged_first = on.judged_first or verdict != "neither"
        elif was_red:
            reruns.add(i)
        elif verdict == "red":
            red_yet[head, name] = True
        if verdict == "neither":
            continue
        on.deciding[name] = i
        if verdict == "red":
            reds.append((observed[i], head))
    order = {head: n for n, head in enumerate(at_head)}
    green = [_green_at(observed, verdicts, on.deciding.values()) for on in at_head.values()]
    return _PrRuns(
        url=url,
        names=names,
        heads=heads,
        verdicts=verdicts,
        observed=observed,
        reruns=reruns,
        next_on_new_head=_next_on_new_head(names, heads, verdicts),
        first_heads=[
            (on.first_seen, spend.local_day(on.first_seen), not on.red_first)
            for on in at_head.values()
            if on.judged_first
        ],
        spells=_red_spells([(seen, order[head]) for seen, head in reds], green),
    )


# How each red run of one PR's runs, each run's field to a sequence, the first observed first, was followed on a new
# head: the verdict of the first run of its check after it on another head than its own, by the red run's place.
def _next_on_new_head(names: Sequence[str], heads: Sequence[str], verdicts: Sequence[Verdict]) -> dict[int, Verdict]:
    found: dict[int, Verdict] = {}
    # By check, the head of its red runs that no run on another head has followed yet, and their places.
    waiting: dict[str, tuple[str, list[int]]] = {}
    for i, (name, head, verdict) in enumerate(zip(names, heads, verdicts, strict=True)):
        waits = waiting.get(name)
        if waits is not None and waits[0] != head:
            for red in waits[1]:
                found[red] = verdict
            del waiting[name]
            waits = None
        if verdict != "red":
            continue
        if waits is None:
            waiting[name] = (head, [i])
        else:
            waits[1].append(i)
    return found


@dataclass
class _Head:
    """One head of a PR, as `_walk` finds it run by run."""

    #: When a source first observed a run on it.
    first_seen: str
    #: Whether a check's first run on it was red.
    red_first: bool = False
    #: Whether a check's first run on it was red or green.
    judged_first: bool = False
    #: By check, the place of its last red or green run on it.
    deciding: dict[str, int] = field(default_factory=dict[str, int])


# When a head went green, from the places of each check's last red or green run on it: none red and one green, at the
# latest of those runs' observations; None when they are not green.
def _green_at(observed: Sequence[str], verdicts: Sequence[Verdict], deciding: Collection[int]) -> str | None:
    if not deciding or any(verdicts[i] == "red" for i in deciding):
        return None
    return max(observed[i] for i in deciding)


# A PR's spells of red, oldest first, as the module's docstring says: when each began, and when it ended, None for one
# that lasts, which is the last. From its red runs, the first observed first, each as when it was observed and its
# head's place among the PR's heads, the first checked first, and when each of those heads went green, if it did.
def _red_spells(reds: Sequence[tuple[str, int]], green: Sequence[str | None]) -> list[Spell]:
    found: list[Spell] = []
    # A spell starts at the first red run after the last one ended, on its head or a later one; both only grow, so the
    # red runs one spell's search passed over are never the next one's.
    after, floor, at = "", 0, 0
    while True:
        while at < len(reds) and not (reds[at][0] > after and reds[at][1] >= floor):
            at += 1
        if at == len(reds):
            return found
        red_at, head = reds[at]
        ended = next(
            (
                (place, seen)
                for place in range(head, len(green))
                if (seen := green[place]) is not None and seen >= red_at
            ),
            None,
        )
        if ended is None:
            return [*found, (red_at, None)]
        floor, after = ended
        found.append((red_at, after))


# Each check's runs in the window, each PR's at the places beside it, the worst first, with how often a red one's next
# run on a new head passed, and how often a rerun on a head it had been red on did.
def _checks(in_window: Iterable[tuple[_PrRuns, range]]) -> list[Check]:
    tallies: dict[str, _Tally] = {}
    for pr, at in in_window:
        for i in at:
            name = pr.names[i]
            tally = tallies.get(name)
            if tally is None:
                tally = tallies[name] = _Tally()
            verdict = pr.verdicts[i]
            tally.runs += 1
            if verdict == "red":
                tally.red += 1
                after = pr.next_on_new_head.get(i)
                if after is not None:
                    tally.followed += 1
                    tally.passed += after == "green"
            elif verdict == "green":
                tally.green += 1
            if i in pr.reruns:
                tally.reruns += 1
                tally.reruns_green += verdict == "green"
    found = [
        Check(
            name=name,
            runs=t.runs,
            red=t.red,
            green=t.green,
            followed=t.followed,
            passed=t.passed,
            reruns=t.reruns,
            reruns_green=t.reruns_green,
        )
        for name, t in tallies.items()
    ]
    return sorted(found, key=lambda c: (-c.red, -_share(c), c.name))


@dataclass
class _Tally:
    """One check's counts in a window, as `Check` holds them, added to run by run."""

    runs: int = 0
    red: int = 0
    green: int = 0
    followed: int = 0
    passed: int = 0
    reruns: int = 0
    reruns_green: int = 0


def _share(check: Check) -> float:
    judged = check.red + check.green
    return check.red / judged if judged else 0.0


# The chart's series: the `TOP_CHECKS` names most often red in the window, then None for the rest, if any was red. From
# the window's red runs, each a PR's and its place.
def _series(reds: Iterable[tuple[_PrRuns, int]]) -> list[str | None]:
    red: dict[str, int] = {}
    for pr, i in reds:
        name = pr.names[i]
        red[name] = red.get(name, 0) + 1
    ranked = sorted(red, key=lambda name: (-red[name], name))
    named: list[str | None] = list(ranked[:TOP_CHECKS])
    return [*named, None] if len(ranked) > TOP_CHECKS else named


# Each day of the window, from its red runs, each a PR's and its place, and the heads first checked in it.
def _per_day(
    reds: Iterable[tuple[_PrRuns, int]],
    series: Sequence[str | None],
    starts: Mapping[str, str],
    first_heads: Iterable[tuple[str, bool]],
) -> list[Day]:
    other = series.index(None) if None in series else None
    red = {day: [0] * len(series) for day in starts}
    heads = dict.fromkeys(starts, 0)
    green_first = dict.fromkeys(starts, 0)
    for day, green in first_heads:
        if day in heads:
            heads[day] += 1
            green_first[day] += green
    for pr, i in reds:
        day = red.get(spend.local_day(pr.observed[i]))
        if day is None:
            continue
        name = pr.names[i]
        index = series.index(name) if name in series else other
        if index is not None:
            day[index] += 1
    return [
        Day(day=day, start=at, red=red[day], heads=heads[day], green_first=green_first[day])
        for day, at in starts.items()
    ]


def _pull_requests(prs: Iterable[_PrRuns], named: Mapping[str, tracked_prs.TrackedPr]) -> list[PullRequest]:
    found: list[PullRequest] = []
    for run in prs:
        pr = named.get(run.url)
        red_at, green_at = run.spells[-1] if run.spells else (None, None)
        found.append(
            PullRequest(
                url=run.url,
                ticket=None if pr is None else pr.ticket,
                phase=None if pr is None else pr.phase,
                red_at=red_at,
                green_at=green_at,
            ),
        )
    return sorted(found, key=_red_order)


# Still red first, the oldest red first; then the longest time to green first; then those never red, by URL.
def _red_order(pr: PullRequest) -> tuple[int, str, float, str]:
    if pr.red_at is None:
        return 2, "", 0.0, pr.url
    span = pr.to_green
    if span is None:
        return 0, pr.red_at, 0.0, pr.url
    return 1, "", -span.total_seconds(), pr.url


# A fix's checks: on each of its PRs, the checks red on the head its PR had when it started, and how each one's first
# run on the next head, the first one a source observed after it started, ended.
def _fix(run: records.Run, prs: Collection[str], read: Mapping[str, _PrRuns]) -> Fix:
    checks: list[FixedCheck] = []
    for url in prs:
        pr = read.get(url)
        # The runs observed by the time it started.
        before = 0 if pr is None else bisect.bisect_right(pr.observed, run.started_at)
        if pr is None or not before:
            continue
        head = pr.heads[before - 1]
        latest = {pr.names[i]: i for i in range(before) if pr.heads[i] == head}
        next_head = next((h for h in pr.heads[before:] if h != head), None)
        for name, last in latest.items():
            if pr.verdicts[last] != "red":
                continue
            after = next((i for i, h in enumerate(pr.heads) if h == next_head and pr.names[i] == name), None)
            checks.append(FixedCheck(pr_url=url, name=name, next=None if after is None else pr.verdicts[after]))
    return Fix(
        run_id=run.id,
        ticket=run.ticket_key,
        kind=run.kind,
        status=run.status,
        started_at=run.started_at,
        cost_usd=run.cost_usd,
        checks=checks,
        to_green=_longest_to_green(run.started_at, (pr.spells for url in prs if (pr := read.get(url)) is not None)),
    )


# The longest of the spells of red, one PR's to each sequence, that were on at `started`: began at or before it and
# had not ended; None while one of them lasts, or when none was on.
def _longest_to_green(started: str, spells: Iterable[Sequence[Spell]]) -> timedelta | None:
    found: list[timedelta] = []
    for pr_spells in spells:
        on = next((s for s in pr_spells if s[0] <= started and (s[1] is None or s[1] > started)), None)
        if on is None:
            continue
        red_at, green_at = on
        if green_at is None:
            return None
        found.append(db.parse_time(green_at) - db.parse_time(red_at))
    return max(found, default=None)


# A kick, with the checks red on the head it replaced and how each one's first run on the head it pushed ended, from
# the check runs on each head, the first observed first.
def _kick(
    kick: records.FlakyKick,
    kicks: Iterable[records.FlakyKick],
    kick_runs: Mapping[int, records.Run],
    by_head: Mapping[str, Sequence[_Run]],
) -> Kick:
    latest = {r.name: r for r in by_head.get(kick.from_head, ())}
    first_after: dict[str, _Run] = {}
    if kick.to_head != kick.from_head:
        for r in by_head.get(kick.to_head, ()):
            first_after.setdefault(r.name, r)
    red_before = sorted(name for name, r in latest.items() if _verdict(r.conclusion) == "red")
    run = kick_runs.get(kick.run_id)
    observed = next((r.pr_url for r in (*latest.values(), *first_after.values())), None)
    return Kick(
        run_id=kick.run_id,
        repo=kick.repo,
        branch=kick.branch,
        pr_url=(None if run is None else _named_pr(run, kick.repo)) or observed,
        kicked_at=kick.kicked_at,
        kick=_place(kick, kicks),
        red_before=red_before,
        still_red=[n for n in red_before if n in first_after and _verdict(first_after[n].conclusion) == "red"],
        checked=any(n in first_after for n in red_before),
    )


# The PR a run's result named for `repo`: its `prs` entry, or its one `pr`.
def _named_pr(run: records.Run, repo: str) -> str | None:
    result = contract.stored_object(run.result_json)
    prs = result.get("prs")
    named = cast("dict[str, object]", prs).get(repo) if isinstance(prs, dict) else result.get("pr")
    return next(iter(contract.stored_prs({"pr": named})), None)


# Which of its head's kicks `kick` was, from 1: the length of the chain of kicks on its branch that ends with it, as
# `runs.flaky_kicks.spent` walks it.
def _place(kick: records.FlakyKick, kicks: Iterable[records.FlakyKick]) -> int:
    made = {k.to_head: k.from_head for k in kicks if (k.repo, k.branch) == (kick.repo, kick.branch)}
    head, count = kick.to_head, 0
    # Bounded by the rows: a commit pushed again after a kick replaced it never loops the walk.
    while head in made and count < len(made):
        head = made[head]
        count += 1
    return count


def _kicked_prs(
    kicks: Iterable[Kick],
    tracked: Mapping[str, tracked_prs.TrackedPr],
    kick_runs: Mapping[int, records.Run],
) -> list[KickedPr]:
    by_pr: dict[str, list[Kick]] = {}
    for kick in kicks:
        if kick.pr_url is not None:
            by_pr.setdefault(kick.pr_url, []).append(kick)
    found: list[KickedPr] = []
    for url, made in by_pr.items():
        pr = tracked.get(url)
        run = kick_runs.get(made[0].run_id)
        found.append(
            KickedPr(
                url=url,
                ticket=pr.ticket if pr is not None else None if run is None else run.ticket_key,
                phase=None if pr is None else pr.phase,
                kicks=len(made),
                most=max(k.kick for k in made),
                still_red=sum(1 for k in made if k.still_red),
            ),
        )
    return sorted(found, key=lambda p: (-p.kicks, p.url))
