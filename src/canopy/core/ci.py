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
from dataclasses import dataclass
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


@dataclass(frozen=True)
class _Run(records.View):
    """A completed run of a CI context on a PR: a check run, or a commit status's run as canopy told it apart."""

    pr_url: str
    #: What tells it from its PR's other runs: a check run's id, or a commit status run's id negated, which no check
    #: run's id is.
    key: int
    name: str
    head_sha: str
    conclusion: CheckConclusion
    #: When a source first observed it completed.
    observed_at: str


#: Every completed run the page counts, check runs and commit status runs alike.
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
        namings = tracked_prs.read(conn, last)
        fixes = _fix_runs(conn, first, last)
        kicks = records.select(records.FlakyKick).where("kicked_at < ?", last).order_by("kicked_at, run_id").all(conn)
        kick_runs = _runs(conn, {k.run_id for k in kicks if k.kicked_at >= first})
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
        found = _check_runs(
            conn,
            first,
            last,
            prs={url for found in fix_prs for urls in found.values() for url in urls},
            heads={h for k in kicks for h in (k.from_head, k.to_head)},
        )
        skip = not_ci(conn, roles, {r.pr_url for r in found})
        runs = _CheckRuns.of([r for r in found if r.name not in skip.get(r.pr_url, ())])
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
    units = records.view(_UnitPr).from_("ticket_units").where_in("pr_url", tuple(prs)).all(conn)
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
    runs = read.picked(
        since,
        until,
        prs={url for urls in fix_prs.values() for url in urls},
        heads={h for k in kicks for h in (k.from_head, k.to_head)},
    )
    window_fixes = [r for r in fixes if r.id in fix_prs]
    by_pr: dict[str, list[_Run]] = {}
    by_head: dict[str, list[_Run]] = {}
    for run in runs:
        by_pr.setdefault(run.pr_url, []).append(run)
        by_head.setdefault(run.head_sha, []).append(run)
    in_window = [r for r in runs if since <= r.observed_at < until]
    first_heads = _first_heads(by_pr, since, until)
    series = _series(in_window)
    window_kicks = [k for k in kicks if k.kicked_at >= since]
    found_kicks = [_kick(k, kicks, kick_runs, by_head) for k in reversed(window_kicks)]
    spells = {url: _red_spells(pr_runs) for url, pr_runs in by_pr.items()}
    return Ci(
        since=since,
        until=until,
        days=days,
        heads=len(first_heads),
        green_first=sum(green for _, green in first_heads),
        checks=_checks(in_window, by_pr),
        series=series,
        per_day=_per_day(in_window, series, starts, first_heads),
        fixes=[_fix(r, fix_prs[r.id], by_pr, spells) for r in window_fixes],
        kicks=found_kicks,
        kicked_prs=_kicked_prs(found_kicks, tracked, kick_runs),
        pull_requests=_pull_requests({r.pr_url for r in in_window}, spells, named),
    )


@dataclass(frozen=True)
class _CheckRuns:
    """The check runs `_check_runs` read for every window, the first observed first, indexed to pick each one's."""

    runs: Sequence[_Run]
    #: Each run's `observed_at`, in the same order, to find a window's by bisection.
    observed: Sequence[str]
    #: The positions in `runs` of each PR's runs, and of each head's.
    by_pr: Mapping[str, Sequence[int]]
    by_head: Mapping[str, Sequence[int]]

    @classmethod
    def of(cls, runs: Sequence[_Run]) -> _CheckRuns:
        """Index `runs`, the first observed first.

        Returns:
            The index.
        """
        by_pr: dict[str, list[int]] = {}
        by_head: dict[str, list[int]] = {}
        for i, run in enumerate(runs):
            by_pr.setdefault(run.pr_url, []).append(i)
            by_head.setdefault(run.head_sha, []).append(i)
        return cls(runs=runs, observed=[r.observed_at for r in runs], by_pr=by_pr, by_head=by_head)

    def picked(self, since: str, until: str, *, prs: AbstractSet[str], heads: AbstractSet[str]) -> list[_Run]:
        """The runs `_check_runs` would read for the window `[since, until)` alone, and `prs` and `heads`.

        Every run of a PR with one observed in the window or of `prs`, and every run at one of `heads`.

        Returns:
            Them, the first observed first.
        """
        seen = {
            r.pr_url
            for r in self.runs[bisect.bisect_left(self.observed, since) : bisect.bisect_left(self.observed, until)]
        }
        at = {i for url in seen | prs for i in self.by_pr.get(url, ())}
        at.update(i for head in heads for i in self.by_head.get(head, ()))
        return [self.runs[i] for i in sorted(at)]


# How the page counts a check run: `red` for one of `RED`, `green` for `success`, and `neither` for the rest.
def _verdict(conclusion: CheckConclusion) -> Verdict:
    if conclusion in RED:
        return "red"
    return "green" if conclusion is CheckConclusion.SUCCESS else "neither"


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


# The check runs the report reads, oldest first: every run of each PR with a run observed in the window or a fix's,
# for the runs before and after the window's that judge them, and every run at a kick's heads.
def _check_runs(
    conn: sqlite3.Connection,
    since: str,
    until: str,
    *,
    prs: Iterable[str],
    heads: Iterable[str],
) -> list[_Run]:
    query = (
        sql.select("pr_url, key, name, head_sha, conclusion, observed_at")
        .with_("every_run AS ({})", _EVERY_RUN)
        .from_("every_run")
        .where(
            "(pr_url IN (SELECT pr_url FROM every_run WHERE observed_at >= ? AND observed_at < ?) "
            "OR pr_url IN (SELECT value FROM json_each(?)) OR head_sha IN (SELECT value FROM json_each(?)))",
            since,
            until,
            json.dumps(sorted(set(prs))),
            json.dumps(sorted(set(heads))),
        )
        .order_by("observed_at, key")
    )
    return records.fetch_all(conn, _Run, query)


# Each PR head first checked in the window that had a red or green first run of a check, as the local day it was first
# checked and whether it had no red one: each check's first run on the head is what the head's push got, before any
# rerun.
def _first_heads(
    by_pr: Mapping[str, Sequence[_Run]],
    since: str,
    until: str,
) -> list[tuple[str, bool]]:
    found: list[tuple[str, bool]] = []
    for runs in by_pr.values():
        first_seen: dict[str, str] = {}
        first_runs: dict[str, dict[str, Verdict]] = {}
        for run in runs:
            first_seen.setdefault(run.head_sha, run.observed_at)
            first_runs.setdefault(run.head_sha, {}).setdefault(run.name, _verdict(run.conclusion))
        for head, seen in first_seen.items():
            verdicts = set(first_runs[head].values())
            if not since <= seen < until or verdicts == {"neither"}:
                continue
            found.append((spend.local_day(seen), "red" not in verdicts))
    return found


# Each check's runs in the window, the worst first, with how often a red one's next run on a new head passed, and how
# often a rerun on a head it had been red on did.
def _checks(
    in_window: Iterable[_Run],
    by_pr: Mapping[str, Sequence[_Run]],
) -> list[Check]:
    by_name: dict[str, list[_Run]] = {}
    for run in in_window:
        by_name.setdefault(run.name, []).append(run)
    reruns = _reruns(by_pr)
    found: list[Check] = []
    for name, runs in by_name.items():
        verdicts = [_verdict(r.conclusion) for r in runs]
        after = [_next_on_new_head(by_pr[r.pr_url], r) for r in runs if _verdict(r.conclusion) == "red"]
        followed = [r for r in after if r is not None]
        rerun = [r for r in runs if (r.pr_url, r.key) in reruns]
        found.append(
            Check(
                name=name,
                runs=len(runs),
                red=verdicts.count("red"),
                green=verdicts.count("green"),
                followed=len(followed),
                passed=sum(1 for r in followed if _verdict(r.conclusion) == "green"),
                reruns=len(rerun),
                reruns_green=sum(1 for r in rerun if _verdict(r.conclusion) == "green"),
            ),
        )
    return sorted(found, key=lambda c: (-c.red, -_share(c), c.name))


# The runs, by PR and id, observed after a red run of their check on their PR's same head.
def _reruns(by_pr: Mapping[str, Sequence[_Run]]) -> set[tuple[str, int]]:
    found: set[tuple[str, int]] = set()
    for url, runs in by_pr.items():
        red: set[tuple[str, str]] = set()
        for run in runs:
            if (run.head_sha, run.name) in red:
                found.add((url, run.key))
            elif _verdict(run.conclusion) == "red":
                red.add((run.head_sha, run.name))
    return found


def _share(check: Check) -> float:
    judged = check.red + check.green
    return check.red / judged if judged else 0.0


# The first run of `run`'s check on its PR, observed after it, on a head other than its own.
def _next_on_new_head(
    runs: Iterable[_Run],
    run: _Run,
) -> _Run | None:
    later = (
        r
        for r in runs
        if r.name == run.name and r.head_sha != run.head_sha and (r.observed_at, r.key) > (run.observed_at, run.key)
    )
    return next(later, None)


# The chart's series: the `TOP_CHECKS` names most often red in the window, then None for the rest, if any was red.
def _series(in_window: Iterable[_Run]) -> list[str | None]:
    red: dict[str, int] = {}
    for run in in_window:
        if _verdict(run.conclusion) == "red":
            red[run.name] = red.get(run.name, 0) + 1
    ranked = sorted(red, key=lambda name: (-red[name], name))
    named: list[str | None] = list(ranked[:TOP_CHECKS])
    return [*named, None] if len(ranked) > TOP_CHECKS else named


def _per_day(
    in_window: Iterable[_Run],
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
    for run in in_window:
        if _verdict(run.conclusion) != "red":
            continue
        day = red.get(spend.local_day(run.observed_at))
        if day is None:
            continue
        index = series.index(run.name) if run.name in series else other
        if index is not None:
            day[index] += 1
    return [
        Day(day=day, start=at, red=red[day], heads=heads[day], green_first=green_first[day])
        for day, at in starts.items()
    ]


# A PR's spells of red, oldest first, as the module's docstring says: when each began, and when it ended, None for one
# that lasts, which is the last.
def _red_spells(runs: Sequence[_Run]) -> list[Spell]:
    by_head: dict[str, list[_Run]] = {}
    for run in runs:
        by_head.setdefault(run.head_sha, []).append(run)
    order = {head: i for i, head in enumerate(by_head)}
    green = {head: _green_at(head_runs) for head, head_runs in by_head.items()}
    found: list[Spell] = []
    after, floor = "", 0
    while True:
        red = next(
            (
                r
                for r in runs
                if _verdict(r.conclusion) == "red" and r.observed_at > after and order[r.head_sha] >= floor
            ),
            None,
        )
        if red is None:
            return found
        ended = next(
            (
                (head, at)
                for head in list(by_head)[order[red.head_sha] :]
                if (at := green[head]) is not None and at >= red.observed_at
            ),
            None,
        )
        if ended is None:
            return [*found, (red.observed_at, None)]
        head, after = ended
        found.append((red.observed_at, after))
        floor = order[head]


# When a head's runs, oldest first, went green: no check's last red or green run red and one green, at the latest of
# those runs' observations; None when they are not green.
def _green_at(runs: Iterable[_Run]) -> str | None:
    deciding: dict[str, _Run] = {}
    for run in runs:
        if _verdict(run.conclusion) != "neither":
            deciding[run.name] = run
    if not deciding or any(_verdict(r.conclusion) == "red" for r in deciding.values()):
        return None
    return max(r.observed_at for r in deciding.values())


def _pull_requests(
    urls: Iterable[str],
    spells: Mapping[str, Sequence[Spell]],
    named: Mapping[str, tracked_prs.TrackedPr],
) -> list[PullRequest]:
    found: list[PullRequest] = []
    for url in urls:
        pr = named.get(url)
        red_at, green_at = spells[url][-1] if spells[url] else (None, None)
        found.append(
            PullRequest(
                url=url,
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
def _fix(
    run: records.Run,
    prs: Collection[str],
    by_pr: Mapping[str, Sequence[_Run]],
    spells: Mapping[str, Sequence[Spell]],
) -> Fix:
    checks: list[FixedCheck] = []
    for url in prs:
        runs = by_pr.get(url, ())
        before = [r for r in runs if r.observed_at <= run.started_at]
        if not before:
            continue
        head = before[-1].head_sha
        latest = {r.name: r for r in before if r.head_sha == head}
        next_head = next((r.head_sha for r in runs if r.observed_at > run.started_at and r.head_sha != head), None)
        for name, last in latest.items():
            if _verdict(last.conclusion) != "red":
                continue
            after = next((r for r in runs if r.head_sha == next_head and r.name == name), None)
            checks.append(
                FixedCheck(pr_url=url, name=name, next=None if after is None else _verdict(after.conclusion)),
            )
    return Fix(
        run_id=run.id,
        ticket=run.ticket_key,
        kind=run.kind,
        status=run.status,
        started_at=run.started_at,
        cost_usd=run.cost_usd,
        checks=checks,
        to_green=_longest_to_green(run.started_at, (spells.get(url, ()) for url in prs)),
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
