"""Attempt limits and the CI cooldown (DESIGN §8, §18, TRUST_MODEL T3).

Both are derived from `runs` and `run_slots` (D030), per unit: a ticket's work in one repository. Every run dispatched
for a ticket is an attempt of its kind in each repository it leased a slot in, whatever it ended as, and the counts
never reset: a unit at its limit waits for a human, who raises the limit in config or grants that unit more runs of
the kind with `canopy grant` (DESIGN §22). A `fix-ci` run, a kind no longer dispatched, counts as a `resume`, and so do
its grants (M56). The CI cooldown holds a `resume` whose only reason is `ci`, from the end of the latest run that
covered the unit and worked on CI: a `resume` with `ci` among its reasons, or an old `fix-ci`. `dispatch.py` enforces
these; the overseer's state block shows them.

A plan is not a unit's work: it writes down how the ticket will be done across every repository it touches (DESIGN
§25). Nor is an old `split`, a kind follow-up tickets replaced (M46), nor an old `needs-plan`, the triage before a plan
the operator removed (M55). Their runs are counted per ticket, and never in a unit's counts. The operator grants a
ticket more plans (`grant_ticket`).

A feedback plan is a unit's: it reads the PR's head in the unit's slot (DESIGN §32). Its runs count per unit, as the
kinds above do, and are granted per unit, but apart from `KINDS`, so a unit's counts read as they did before feedback
plans (`feedback_plan_attempts`).

An outage of the agent's runtime is derived from `runs` too, with no state of its own: while the newest runs all ended
with an error from the runtime before their agent got to work, on more than one ticket, and the newest ended within the
hold or the run let through after it has not got to work yet, `dispatch.py` refuses every dispatch (`outage`), so one
rate limit or a provider down spends one attempt a hold, not every ticket's (DESIGN §15).
"""

from __future__ import annotations

import itertools
import sqlite3
from collections.abc import Mapping
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Final, assert_never

from canopy.core import contract, conversation, db, records, run_result, sql
from canopy.core.vocab import ResumeReason, RunKind, RunStatus

if TYPE_CHECKING:
    from collections.abc import Sequence

    from canopy.core.config import Config

#: A unit: a ticket key and a repository name; None for a slot recorded with no repository name.
type Unit = tuple[str, str | None]

#: The kinds that work in a unit, and every kind the `dispatch` tool takes. Typed as str, since the counts below key on
#: `runs.kind` as read; a `click.Choice` takes them as `str(kind)`, since click matches an enum by its name. `fix-ci` is
#: none of them: its old runs and grants count as `resume`'s (`counted_as`). Nor are `split` and `needs-plan`, retired
#: too: their old runs count per ticket, and nothing dispatches them.
KINDS: Final[tuple[str, ...]] = (RunKind.IMPLEMENT, RunKind.RESUME)
RETIRED: Final = RunKind.FIX_CI
SPLIT: Final = RunKind.SPLIT
PLAN: Final = RunKind.PLAN
NEEDS_PLAN: Final = RunKind.NEEDS_PLAN
FEEDBACK_PLAN: Final = RunKind.FEEDBACK_PLAN
#: The kinds whose runs are the ticket's, not a unit's: they work on no branch, and their attempts count per ticket.
TICKET_KINDS: Final[tuple[str, ...]] = (SPLIT, PLAN, NEEDS_PLAN)
#: The kinds counted per ticket that `canopy grant` takes.
TICKET_GRANT_KINDS: Final[tuple[str, ...]] = (PLAN,)
#: The kinds counted per unit that `canopy grant` takes: `KINDS`, and feedback plans, counted apart from them.
UNIT_GRANT_KINDS: Final[tuple[str, ...]] = (*KINDS, FEEDBACK_PLAN)
#: The kinds `attempts` leaves out: the ticket's, and feedback plans, which `feedback_plan_attempts` counts.
_APART: Final[tuple[str, ...]] = (*TICKET_KINDS, FEEDBACK_PLAN)
DISPATCH_KINDS: Final[tuple[str, ...]] = tuple(k for k in RunKind if k not in (RETIRED, SPLIT, NEEDS_PLAN))


def limits(config: Config) -> dict[str, int]:
    """Return the most runs of each kind one unit may have, and for the kinds counted per ticket, one ticket."""
    return {kind: _limit(config, RunKind(kind)) for kind in DISPATCH_KINDS}


def counted_as(kind: str) -> str:
    """Return the kind a run or grant of `kind` counts toward: an old `fix-ci`'s is `resume` (DESIGN §8)."""
    return str(RunKind.RESUME) if kind == RETIRED else kind


def _limit(config: Config, kind: RunKind) -> int:
    p = config.policy
    match kind:
        case RunKind.IMPLEMENT:
            return p.max_implement_attempts
        case RunKind.FIX_CI | RunKind.RESUME:
            return p.max_resume_attempts
        case RunKind.SPLIT | RunKind.NEEDS_PLAN:
            # Retired (M46, M55): nothing dispatches them.
            return 0
        case RunKind.PLAN:
            return p.max_plan_attempts
        case RunKind.FEEDBACK_PLAN:
            return p.max_feedback_plan_attempts
        case _:
            assert_never(kind)


def unit_limits(config: Config, granted: Mapping[str, int]) -> dict[str, int]:
    """Return the most runs of each kind one unit may have: the policy's limit plus the runs granted it of that kind."""
    base = limits(config)
    return {kind: base[kind] + granted.get(kind, 0) for kind in KINDS}


def unit(key: str, repo: str | None) -> Unit:
    """Return how the counts below name `key`'s unit in `repo`."""
    return (key, repo)


def attempts(conn: sqlite3.Connection, *, ticket: str | None = None) -> dict[Unit, dict[str, int]]:
    """Return every unit's run count per kind, or only `ticket`'s units'.

    Kinds with no runs are 0; units with no runs are missing. One ticket's are counted from its own runs, so a page
    about it reads what it has run, not the journal's history.
    """
    counts: dict[Unit, dict[str, int]] = {}
    query = (
        records.view(_KindRuns, "r.ticket_key, s.repo, r.kind, count(DISTINCT r.id) AS runs")
        .from_("runs r")
        .join("run_slots s ON s.run_id = r.id")
        .where_not_in("r.kind", _APART)
        .group_by("r.ticket_key, s.repo, r.kind")
    )
    if ticket is not None:
        query = query.where("r.ticket_key = ?", ticket)
    for row in query.all(conn):
        counts_of = counts.setdefault(unit(row.ticket_key, row.repo), dict.fromkeys(KINDS, 0))
        counts_of[counted_as(row.kind)] += row.runs
    return counts


@dataclass(frozen=True)
class _KindRuns(records.View):
    """How many runs of one kind a unit has, or was granted."""

    ticket_key: str
    repo: str | None
    #: The kind as its column holds it, which may be one since retired.
    kind: str
    runs: int


def feedback_plan_attempts(conn: sqlite3.Connection) -> dict[Unit, int]:
    """Return each unit's count of feedback plan runs, whatever they ended as (DESIGN §32). Units with none are missing.

    A feedback plan run leases its unit's slot, so it counts in each repository it read, as a `resume` would.
    """
    rows = (
        records.view(_UnitRuns, "r.ticket_key, s.repo, count(DISTINCT r.id) AS runs")
        .from_("runs r")
        .join("run_slots s ON s.run_id = r.id")
        .where("r.kind = ?", FEEDBACK_PLAN)
        .group_by("r.ticket_key, s.repo")
        .all(conn)
    )
    return {unit(row.ticket_key, row.repo): row.runs for row in rows}


@dataclass(frozen=True)
class _UnitRuns(records.View):
    """How many runs a unit has."""

    ticket_key: str
    repo: str | None
    runs: int


def feedback_plan_limit(config: Config, granted: Mapping[str, int]) -> int:
    """Return the most feedback plan runs a unit may have: the policy's, plus the runs the operator granted it."""
    return config.policy.max_feedback_plan_attempts + granted.get(FEEDBACK_PLAN, 0)


def grants(conn: sqlite3.Connection) -> dict[Unit, dict[str, int]]:
    """Return the runs of each kind the operator granted each unit past its policy limit. Units without are missing."""
    granted: dict[Unit, dict[str, int]] = {}
    rows = (
        records.view(_KindRuns, "ticket_key, repo, kind, sum(runs) AS runs")
        .from_("attempt_grants")
        .group_by("ticket_key, repo, kind")
        .all(conn)
    )
    for row in rows:
        of_unit = granted.setdefault(unit(row.ticket_key, str(row.repo)), {})
        kind = counted_as(row.kind)
        of_unit[kind] = of_unit.get(kind, 0) + row.runs
    return granted


@dataclass(frozen=True)
class Granted:
    """What `grant` recorded: the unit's repository, and its runs and limit of the kind now."""

    repo: str
    runs: int
    limit: int


def grant(conn: sqlite3.Connection, config: Config, key: str, kind: str, *, repo: str | None, runs: int) -> Granted:
    """Grant `key`'s unit in `repo` `runs` more runs of `kind` than the policy allows (DESIGN §22). Operator only.

    `repo` may be omitted when the ticket has had runs in one repository only. Every run still counts (D030): a grant
    raises the unit's limit, and the next dispatch of that kind sees it.

    Returns:
        The unit's repository, named or found, and its runs of `kind` and its limit for them with the grant counted.

    Raises:
        Refused: `inside_run` inside one of canopy's own ticks or runs, `bad_kind` for a kind with no unit limit, or
            for `fix-ci`, whose runs count as `resume`'s,
            `unknown` for a ticket canopy has no record of,
            `unknown_repo` for a repository the ticket has had no runs in, or none named when it has had them in
            several.
    """
    conversation.check_operator()
    if kind == RETIRED:
        raise conversation.Refused(
            "bad_kind",
            "a resume now fixes CI, and fix-ci runs count as resume runs: grant resume instead",
        )
    if kind not in UNIT_GRANT_KINDS:
        raise conversation.Refused("bad_kind", f"{kind} is not one of {', '.join(UNIT_GRANT_KINDS)}")
    if db.get_ticket(conn, key) is None:
        raise conversation.Refused("unknown", f"canopy has no record of {key}, so it has no attempts to grant past")
    # Every repository the ticket has had runs in, including those `canopy forget` dropped the units of.
    worked = sorted(str(r) for k, r in attempts(conn, ticket=key) if k == key and r is not None)
    if repo is None:
        if len(worked) != 1:
            where = f"it has had runs in {', '.join(worked)}" if worked else "it has had no runs"
            raise conversation.Refused("unknown_repo", f"name the repository with repo (--repo): {where}")
        repo = worked[0]
    elif repo not in worked:
        raise conversation.Refused("unknown_repo", f"{key} has had no runs in {repo}")
    # The limit is read in the grant's own write transaction, so it counts this grant and none committed after it.
    with db.transaction(conn):
        records.insert(
            records.AttemptGrant,
            ticket_key=key,
            repo=repo,
            kind=kind,
            runs=runs,
            granted_at=db.now(),
        ).run(conn)
        granted = grants(conn).get(unit(key, repo), {})
        if kind == FEEDBACK_PLAN:
            done = feedback_plan_attempts(conn).get(unit(key, repo), 0)
            return Granted(repo=repo, runs=done, limit=feedback_plan_limit(config, granted))
        limit = unit_limits(config, granted)[kind]
        return Granted(repo=repo, runs=unit_attempts(conn, key, repo)[kind], limit=limit)


@dataclass(frozen=True)
class TicketGranted:
    """What `grant_ticket` recorded: the ticket's runs and limit of the kind now."""

    runs: int
    limit: int


def grant_ticket(conn: sqlite3.Connection, config: Config, key: str, kind: str, *, runs: int) -> TicketGranted:
    """Grant `key` `runs` more runs of `kind`, a kind counted per ticket, than the policy allows (DESIGN §25).

    Operator only, as `grant` is. Every run still counts (D030): a grant raises the ticket's limit.

    Returns:
        The ticket's runs of `kind`, and its limit for them with the grant counted.

    Raises:
        Refused: `inside_run` inside one of canopy's own ticks or runs, `bad_kind` for a kind the operator cannot
            grant per ticket, `unknown` for a ticket canopy has no record of.
    """
    conversation.check_operator()
    if kind not in TICKET_GRANT_KINDS:
        raise conversation.Refused("bad_kind", f"{kind} is not one of {', '.join(TICKET_GRANT_KINDS)}")
    if db.get_ticket(conn, key) is None:
        raise conversation.Refused("unknown", f"canopy has no record of {key}, so it has no attempts to grant past")
    # Read in the grant's own transaction, as `grant` reads its limit.
    with db.transaction(conn):
        records.insert(records.TicketGrant, ticket_key=key, kind=kind, runs=runs, granted_at=db.now()).run(conn)
        return TicketGranted(runs=ticket_attempts(conn, kind).get(key, 0), limit=ticket_limit(conn, config, key, kind))


def ticket_limit(conn: sqlite3.Connection, config: Config, key: str, kind: str) -> int:
    """Return the most runs of `kind`, a kind counted per ticket, that `key` may have: the policy's plus its grants."""
    return limits(config)[kind] + ticket_grants(conn, kind).get(key, 0)


def ticket_grants(conn: sqlite3.Connection, kind: str) -> dict[str, int]:
    """Return the runs of `kind` the operator granted each ticket past its policy limit. Tickets without are missing."""
    granted = records.view(_TicketRuns, "ticket_key, sum(runs) AS runs").from_("ticket_grants")
    return {r.ticket_key: r.runs for r in granted.where("kind = ?", kind).group_by("ticket_key").all(conn)}


@dataclass(frozen=True)
class _TicketRuns(records.View):
    """How many runs of one kind a ticket has, or was granted."""

    ticket_key: str
    runs: int


def ticket_attempts(conn: sqlite3.Connection, kind: str) -> dict[str, int]:
    """Return each ticket's count of `kind` runs, a kind counted per ticket, whatever they ended as.

    Tickets with no such run are missing.
    """
    ran = records.view(_TicketRuns, "ticket_key, count(*) AS runs").from_("runs")
    return {r.ticket_key: r.runs for r in ran.where("kind = ?", kind).group_by("ticket_key").all(conn)}


def unit_attempts(conn: sqlite3.Connection, key: str, repo: str | None) -> dict[str, int]:
    """Return one unit's run count per kind."""
    return attempts(conn, ticket=key).get(unit(key, repo), dict.fromkeys(KINDS, 0))


def attempt_of(conn: sqlite3.Connection, run_id: int) -> int | None:
    """Return run `run_id`'s attempt number, as its dispatch numbered it.

    A run of a kind counted per ticket is its place among the ticket's runs of that kind; any other, its place among
    the runs of the kind it counts as in the unit it covers that has the most. Only one run works a ticket at a time,
    so the runs before it are those its dispatch counted.

    Returns:
        The number, or None for a run the journal does not hold.
    """
    run = records.select(records.Run).where("id = ?", run_id).one(conn)
    if run is None:
        return None
    if run.kind in TICKET_KINDS:
        earlier = records.select(records.Run).where(
            "ticket_key = ? AND kind = ? AND id <= ?",
            run.ticket_key,
            run.kind,
            run_id,
        )
        return earlier.count(conn)
    per_unit = (
        sql.select("count(DISTINCT r.id)")
        .from_("runs r")
        .join("run_slots s ON s.run_id = r.id")
        .join("run_slots mine ON mine.run_id = ? AND mine.repo IS s.repo", run_id)
        .where("r.ticket_key = ? AND r.id <= ?", run.ticket_key, run_id)
        .where_in("r.kind", [kind for kind in RunKind if counted_as(kind) == counted_as(run.kind)])
        .group_by("s.repo")
    )
    return max(records.fetch_values(conn, int, per_unit), default=1)


def ci_cooldowns(conn: sqlite3.Connection, config: Config, now: datetime) -> dict[Unit, datetime]:
    """Return, by unit, when a `resume` for CI alone may next run, for units still inside the cooldown.

    A run worked on CI if it was a `resume` with `ci` among its reasons, or an old `fix-ci`.

    Returns:
        Each unit whose last run that worked on CI ended less than the cooldown before `now`, with when it ends.
    """
    window = timedelta(minutes=config.policy.ci_cooldown_minutes)
    until: dict[Unit, datetime] = {}
    for_ci = sql.select("1").from_("run_reasons w").where("w.run_id = r.id AND w.reason = ?", ResumeReason.CI)
    worked_on_ci = (
        records.view(_LastEnded, "r.ticket_key, s.repo, max(r.ended_at) AS ended_at")
        .from_("runs r")
        .join("run_slots s ON s.run_id = r.id")
        .where("r.ended_at IS NOT NULL")
        .where("r.kind = ? OR (r.kind = ? AND EXISTS ({}))", RETIRED, RunKind.RESUME, for_ci)
        .group_by("r.ticket_key, s.repo")
    )
    for row in worked_on_ci.all(conn):
        ends = db.parse_time(row.ended_at) + window
        name = unit(row.ticket_key, row.repo)
        if ends > now and (name not in until or ends > until[name]):
            until[name] = ends
    return until


@dataclass(frozen=True)
class _LastEnded(records.View):
    """When the last of a unit's runs that worked on CI ended."""

    ticket_key: str
    repo: str | None
    ended_at: str


def blocked(
    name: str,
    kind: str,
    *,
    counts: Mapping[str, int],
    limit: int,
    cooldown_until: datetime | None,
    reasons: AbstractSet[str] = frozenset(),
) -> tuple[str, str] | None:
    """Return the guard and reason that stop a `kind` run for unit `name` now, or None if neither does.

    `name` is how the reason names the unit: the ticket key, followed by its repository. The CI cooldown holds only a
    `resume` whose one reason is `ci`: one sent for anything else would run anyway, and fixes the build on the same
    checkout (DESIGN §8).
    """
    if counts.get(kind, 0) >= limit:
        return "attempt_limit", f"{name} has had {counts.get(kind, 0)} {kind} runs and the limit is {limit}"
    if kind == RunKind.RESUME and set(reasons) == {ResumeReason.CI} and cooldown_until is not None:
        return "cooldown", f"a resume for CI alone in {name} may run again after {db.format_time(cooldown_until)}"
    return None


#: The guard that refuses a dispatch while an outage holds, and the attention item about the workspace the harness
#: raises from its start until a run gets to work (DESIGN §14, §15).
RUNTIME_FAILING: Final = "runtime_failing"


#: The most of the newest runs an outage is read from, past any `policy.outage_runs` (its ceiling is 20): a longer row
#: of failures says no more.
_OUTAGE_READ: Final = 50


@dataclass(frozen=True)
class Outage:
    """The runs whose failures say the agent's runtime is failing, and when the next dispatch is let through."""

    #: The newest runs to end, back to the last that did not fail so: at least `policy.outage_runs`, the newest first.
    runs: Sequence[records.Run]
    #: When the hold ends: the newest run's end and `policy.outage_hold_minutes` after it.
    until: datetime
    #: The run let through after the hold to try the runtime, while it is still running; None before it starts.
    probe: int | None = None
    #: Whether every dispatch is refused now; False once `until` passed, until the run that tries the runtime starts.
    holds: bool = True

    @property
    def tickets(self) -> list[str]:
        """The tickets of its runs, each once, in the order they first ended among them."""
        return list(dict.fromkeys(r.ticket_key for r in reversed(self.runs)))

    @property
    def detail(self) -> str:
        """What the refusal and the attention item say: how many runs failed, on which tickets, and until when.

        Only canopy's words: what the runtime reported is in each run's note, which `canopy show` gives.

        Returns:
            One line.
        """
        if self.probe is not None:
            held = f"no other run is dispatched while run {self.probe} tries it"
        elif self.holds:
            until = db.format_time(self.until)
            held = f"no run is dispatched until {until}, and the run after that is let through to try it"
        else:
            held = "the next run dispatched is let through alone to try it"
        return (
            f"the last {len(self.runs)} runs ended with an error from the runtime before their agent made a tool call "
            f"or spent anything, on {', '.join(self.tickets)}, so the agent's runtime may be failing; {held} (run "
            f"{self.runs[0].id} is the newest to fail)"
        )


def outage(conn: sqlite3.Connection, config: Config, now: datetime) -> Outage | None:
    """What holds every dispatch at `now` because the agent's runtime looks to be failing (DESIGN §15).

    The hold stands for `policy.outage_hold_minutes` after the newest of the `failing` runs ended. Once it lapses one
    dispatch goes through as a probe, and the hold stands again until that run gets to work or ends: should it fail the
    same way, the hold starts again from its end.

    Returns:
        The outage, or None when a run may be dispatched.
    """
    found = failing(conn, config, now)
    return found if found is not None and found.holds else None


def failing(conn: sqlite3.Connection, config: Config, now: datetime) -> Outage | None:
    """Whether the agent's runtime looks to be failing at `now`, read from the newest runs to end (DESIGN §15).

    It does when at least `policy.outage_runs` runs in a row, back from the newest to end, each ended `unknown` with an
    error the runtime reported in its note, no tool call, and no cost, on at least two tickets. A run still at work that
    made a tool call or spent something shows that the runtime answers: what failed before it started counts no more.
    A run that crashed or timed out, or whose runtime reported nothing, may be a restart or the ticket's own trouble,
    so it is no outage's. The runs are counted back past `policy.outage_runs`, so tries on one ticket again and again
    do not make an outage that ticket's own trouble. `policy.outage_runs` 0 turns it off.

    Returns:
        The outage, whether it `holds` dispatches now or its hold has lapsed and no run has tried the runtime yet; None
        when there is none.
    """
    count = config.policy.outage_runs
    if not count:
        return None
    newest = (
        records.select(records.Run)
        .where("ended_at IS NOT NULL")
        .order_by("ended_at DESC, id DESC")
        .limit(_OUTAGE_READ)
        .all(conn)
    )
    running = records.select(records.Run).where("status = ?", RunStatus.RUNNING).order_by("started_at, id").all(conn)
    worked = max((r.started_at for r in running if r.tool_calls or r.cost_usd), default="")
    failed = list(itertools.takewhile(lambda r: _failed_to_start(r) and (r.ended_at or "") > worked, newest))
    if len(failed) < count or len({r.ticket_key for r in failed}) < 2:  # noqa: PLR2004 - two tickets, not one's own
        return None
    ended = failed[0].ended_at
    if ended is None:  # never: the query reads only ended runs
        return None
    until = db.parse_time(ended) + timedelta(minutes=config.policy.outage_hold_minutes)
    if until > now:
        return Outage(failed, until)
    # Any run started since the newest ended is the probe; the outage holds until it gets to work.
    probe = next((r.id for r in running if r.started_at >= ended), None)
    return Outage(failed, until, probe, holds=probe is not None)


def _failed_to_start(run: records.Run) -> bool:
    """Whether `run` ended as an outage's runs do: no result, an error from the runtime, no tool call, nothing spent.

    Returns:
        True when it did.
    """
    if run.status != RunStatus.UNKNOWN or run.tool_calls or run.cost_usd:
        return False
    note = contract.stored_object(run.result_json).get("harness")
    return isinstance(note, str) and run_result.runtime_failed(note)
