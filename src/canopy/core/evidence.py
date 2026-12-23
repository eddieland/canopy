"""The runs behind a figure: every worker and plan run that matches a report's filters (DESIGN §11).

Reads only. A report counts runs, and a reader who doubts a count, or wants to know what made it, opens the very runs
counted: by id, by ticket, or by the filters the report itself counted by. The totals here are of the whole match, so
they equal the figure they are the evidence of, and one page of the runs is read beside them, newest first, from the
same snapshot of the journal.

Only the `runs` table's: worker runs and plan runs. A tick's overseer, a chore's, a review's, and a task's runs are
others.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING, Final

from canopy.core import db, records, spend, sql
from canopy.core.vocab import PlanEffort, ResumeReason, RunKind, RunStatus

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Collection, Sequence
    from datetime import date, datetime

#: The local days read when nothing bounds the match: no run or ticket is named, and no first day is given.
DEFAULT_DAYS: Final = 30
#: The runs a page lists at most, and unless asked for fewer.
MAX_LISTED: Final = 500
LISTED: Final = 200
#: The most runs and tickets a filter names, each a value bound to the statement and a part of a link.
MAX_IDS: Final = 500
MAX_TICKETS: Final = 100


@dataclass(frozen=True, kw_only=True)
class Filters:
    """Which runs to find: those that pass every filter given, each one of its values. None given is no filter."""

    #: The runs themselves, by id.
    ids: Collection[int] = ()
    #: The tickets they worked, by key.
    tickets: Collection[str] = ()
    #: The first and the last local day they started on, both included.
    first: date | None = None
    last: date | None = None
    kinds: Collection[RunKind] = ()
    statuses: Collection[RunStatus] = ()
    #: A repository they leased a worktree in: a run in two is in each.
    repo: str | None = None
    #: A model that served them, as their sessions say, or, while a session names none, the one they asked for: the
    #: runs page's own rule.
    model: str | None = None
    #: Why a resume ran. A retired `fix-ci` run counts as a resume for `ci`, which replaced it (DESIGN §8).
    reason: ResumeReason | None = None
    #: How much work the planner judged the plan they followed, or wrote.
    effort: PlanEffort | None = None

    def within(self, today: date) -> tuple[date | None, date | None]:
        """The first and last local day read, on `today`, with the default where nothing else bounds the match.

        Returns:
            The days given; with no first day, run, or ticket named, `DEFAULT_DAYS` of them ending with the last given,
            or with today. None for an end left open.
        """
        if self.first is not None or self.ids or self.tickets:
            return self.first, self.last
        last = self.last or today
        return last - timedelta(days=DEFAULT_DAYS - 1), last


@dataclass(frozen=True)
class Counted(records.View):
    """The matching runs of one kind that ended in one status, or are running, and what they cost."""

    kind: RunKind
    status: RunStatus
    runs: int
    #: How many reported a cost.
    priced: int
    #: What those cost, in US dollars; None when none reported one.
    cost_usd: float | None

    @property
    def failed(self) -> bool:
        """Whether the status is one `canopy health` counts as failed: the run did not do what it was started for."""
        return self.status in spend.FAILED["workers"]


@dataclass(frozen=True)
class FoundRun(records.View):
    """One run that matched, as the page lists it."""

    id: int
    ticket_key: str
    #: Its ticket's title; None for a ticket the journal has no row for or no title of.
    ticket_title: str | None
    kind: RunKind
    status: RunStatus
    started_at: str
    ended_at: str | None
    #: How long it ran, in minutes, as `canopy health` measures one; None while it runs.
    minutes: float | None
    cost_usd: float | None
    #: The model it asked for, None for the runtime's default.
    model: str | None
    session_id: str | None
    #: The repositories it leased a worktree in, and its reasons, each comma-separated; None for none.
    repos: str | None
    reasons: str | None


@dataclass(frozen=True)
class Found:
    """Every run that matched, counted, and one page of them."""

    #: The first and last local day read, None for an end left open.
    first: date | None
    last: date | None
    #: The whole match, by kind and status, the kinds and statuses in their vocabularies' order.
    counted: Sequence[Counted]
    #: The page's runs, newest first.
    runs: Sequence[FoundRun]


def find(conn: sqlite3.Connection, filters: Filters, now: datetime, *, limit: int = LISTED, offset: int = 0) -> Found:
    """Count every run `filters` matches, and read `limit` of them from the `offset`th, newest first.

    Returns:
        The counts and the page, both of one snapshot of the journal.
    """
    first, last = filters.within(now.astimezone().date())
    where = _where(filters, first, last)
    with db.read_snapshot(conn):
        counted = _counted(where).all(conn)
        runs = _page(where, limit, offset).all(conn)
    kinds, statuses = list(RunKind), list(RunStatus)
    return Found(
        first=first,
        last=last,
        counted=sorted(counted, key=lambda c: (kinds.index(c.kind), statuses.index(c.status))),
        runs=runs,
    )


def _counted(where: Sequence[sql.Fragment]) -> records.Query[Counted]:
    query = records.view(
        Counted,
        "r.kind, r.status, count(*) AS runs, count(r.cost_usd) AS priced, sum(r.cost_usd) AS cost_usd",
    ).from_("runs r")
    for condition in where:
        query = query.where("{}", condition)
    return query.group_by("r.kind, r.status")


def _page(where: Sequence[sql.Fragment], limit: int, offset: int) -> records.Query[FoundRun]:
    query = (
        records.view(
            FoundRun,
            "r.id, r.ticket_key, t.title AS ticket_title, r.kind, r.status, r.started_at, r.ended_at, "
            "max(0, (julianday(r.ended_at) - julianday(r.started_at)) * 1440) AS minutes, r.cost_usd, r.model, "
            "r.session_id, "
            "(SELECT group_concat(s.repo, ',') FROM run_slots s WHERE s.run_id = r.id) AS repos, "
            "(SELECT group_concat(w.reason, ',') FROM run_reasons w WHERE w.run_id = r.id) AS reasons",
        )
        .from_("runs r")
        .left_join("tickets t ON t.key = r.ticket_key")
    )
    for condition in where:
        query = query.where("{}", condition)
    return query.order_by("r.started_at DESC, r.id DESC").limit(limit, offset)


# Each filter given, as a condition on a run, `r`.
def _where(filters: Filters, first: date | None, last: date | None) -> list[sql.Fragment]:
    where: list[sql.Fragment] = []
    if filters.ids:
        where.append(sql.in_("r.id", filters.ids))
    if filters.tickets:
        where.append(sql.in_("r.ticket_key", filters.tickets))
    if first is not None:
        where.append(sql.frag("r.started_at >= ?", db.format_time(spend.midnight(first))))
    if last is not None:
        where.append(sql.frag("r.started_at < ?", db.format_time(spend.midnight(last + timedelta(days=1)))))
    if filters.kinds:
        where.append(sql.in_("r.kind", filters.kinds))
    if filters.statuses:
        where.append(sql.in_("r.status", filters.statuses))
    return [*where, *_beside(filters)]


# The filters read from beside a run: each an EXISTS, never a join, so a run is counted once however many repositories
# or models match, and the window, or the runs or tickets named, still leads the read.
def _beside(filters: Filters) -> list[sql.Fragment]:
    where: list[sql.Fragment] = []
    if filters.repo is not None:
        where.append(
            sql.frag("EXISTS (SELECT 1 FROM run_slots s WHERE s.run_id = r.id AND s.repo = ?)", filters.repo),
        )
    if filters.model is not None:
        served = sql.frag("SELECT 1 FROM run_models m WHERE m.run_table = 'runs' AND m.run_id = r.id")
        where.append(
            sql.frag(
                "(EXISTS ({} AND m.model = ?) OR (r.model = ? AND NOT EXISTS ({})))",
                served,
                filters.model,
                filters.model,
                served,
            ),
        )
    if filters.reason is not None:
        named = sql.frag(
            "EXISTS (SELECT 1 FROM run_reasons w WHERE w.run_id = r.id AND w.reason = ?)",
            filters.reason,
        )
        old = sql.frag("r.kind = ?", RunKind.FIX_CI)
        where.append(sql.frag("({} OR {})", named, old) if filters.reason is ResumeReason.CI else named)
    if filters.effort is not None:
        where.append(
            sql.frag(
                "(EXISTS (SELECT 1 FROM plans p WHERE p.id = r.plan_id AND p.effort = ?) "
                "OR EXISTS (SELECT 1 FROM plans p WHERE p.run_id = r.id AND p.effort = ?))",
                filters.effort,
                filters.effort,
            ),
        )
    return where
