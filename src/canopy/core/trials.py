"""Model trials: a share of tickets drawn at random onto candidate models, beside a control (DESIGN §13).

The operator configures one in private config, `[runtime.trials.worker]` (TRUST_MODEL T7): the arms, each a model as
`runtime.models` spells one, the share of tickets drawn into them, and the last day a ticket is drawn. A ticket is
drawn at its first `implement`, once its plan is approved, and never after an implement has run on it, so no trial
ticket mixes models; the draw is recorded in `trial_draws`, and the ticket's worker runs keep its arm for its life,
`until` passing or not. A ticket the draw leaves to the control runs on what it would have without the trial,
`runtime.worker_model_rules` or `runtime.models`. A ticket's override comes first: one set before its first implement
keeps it out of the draw.

The draw is made within the plan's size, its planner's `effort` or `unsized`, so a few large plans cannot all land in
one arm and make it look costly: among the arms, the control counted as one, that have fewer of that size's tickets
than their share of them, one is picked at random, weighted by its share. Which bucket a plan falls in only balances
the arms; it chooses no model, so a planner's own effort counts here even on a plan it approved itself.

`report` compares each arm with the control within each size, as `canopy trial report` prints it and the web UI's
Trials page shows it, with each drawn ticket behind its lines; `listed` names every trial that drew one.
"""

from __future__ import annotations

import datetime as dt
import random
from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from canopy.core import db, plans, records, stats
from canopy.core.vocab import RunKind, RunStatus

if TYPE_CHECKING:
    import sqlite3

    from canopy.core.config import Config, WorkerTrial

#: The agent a worker's trial is of, as `trial_draws.agent` records it.
WORKER: Final = "worker"
#: The bucket of a plan whose planner gave no effort.
UNSIZED: Final = "unsized"
#: The arm the control is reported as.
CONTROL: Final = "control"
#: Fewer tickets than this in an arm and size, and its rates are marked too few to read.
TOO_FEW: Final = stats.TOO_FEW
#: How a worker run ended that the report counts as a failed run: it pushed nothing a reviewer could read.
FAILED_RUNS: Final[frozenset[RunStatus]] = frozenset(
    {RunStatus.FAILED, RunStatus.CRASHED, RunStatus.TIMEOUT, RunStatus.UNPUSHED, RunStatus.UNKNOWN},
)


@dataclass(frozen=True)
class Drawn:
    """A ticket's draw into a trial: the arm's model, or None for the control."""

    arm: str | None
    #: The date the trial ends, which names it.
    until: str


def drawn(conn: sqlite3.Connection, key: str) -> Drawn | None:
    """Return ticket `key`'s draw into a workers' trial, or None when it was never drawn.

    Returns:
        Its arm and trial.
    """
    row = records.select(records.TrialDraw).where("ticket_key = ? AND agent = ?", key, WORKER).one(conn)
    return Drawn(row.arm, row.until) if row is not None else None


def for_run(conn: sqlite3.Connection, config: Config, key: str, kind: str) -> Drawn | None:
    """Return the draw a worker run of `kind` on ticket `key` follows, drawing the ticket now if this is its turn.

    A ticket drawn before keeps its draw. One not drawn is drawn at its first implement, while a workers' trial is
    configured and today, on this machine's clock, is no later than its `until`, if it has an approved plan and no
    implement has run on it. The caller checks a ticket's override first, which keeps the ticket out of the draw.

    Returns:
        Its draw, the arm None for the control; None when it is in no trial.
    """
    if kind not in (RunKind.IMPLEMENT, RunKind.RESUME):
        return None
    found = drawn(conn, key)
    if found is not None or kind != RunKind.IMPLEMENT:
        return found
    trial = config.runtime.trials.worker
    if trial is None or past(trial):
        return None
    approved = plans.approved_of(conn, key)
    if approved is None:
        return None
    if records.select(records.Run).where("ticket_key = ? AND kind = ?", key, RunKind.IMPLEMENT).exists(conn):
        return None
    bucket = approved.effort.value if approved.effort is not None else UNSIZED
    arm = _draw(trial, _counts(conn, trial.until, bucket))
    records.insert(
        records.TrialDraw,
        ticket_key=key,
        agent=WORKER,
        until=trial.until,
        bucket=bucket,
        arm=arm,
        plan_id=approved.id,
        drawn_at=db.now(),
    ).run(conn)
    return Drawn(arm, trial.until)


def ended(config: Config) -> str | None:
    """Return the detail of a `trial_ended` attention item, while a workers' trial past its `until` is configured.

    Returns:
        What the operator can do; None while no trial is configured, or it still draws.
    """
    trial = config.runtime.trials.worker
    if trial is None or not past(trial):
        return None
    return (
        f"the workers' model trial drew its last ticket on {trial.until}; `canopy trial report worker` compares its "
        "arms with the control, and removing [runtime.trials.worker] from the private config clears this"
    )


def past(trial: WorkerTrial) -> bool:
    """Whether `trial` is past its `until` on this machine's clock, so it draws no more.

    Returns:
        True from the day after its last.
    """
    return _today() > dt.date.fromisoformat(trial.until)


@dataclass(frozen=True)
class Ticket:
    """A ticket a trial drew, and what its workers' runs came to."""

    key: str
    bucket: str
    #: The arm's model, or `CONTROL`.
    arm: str
    drawn_at: str
    runs: int
    resumes: int
    #: Runs that ended failed, crashed, timed out, unpushed, or unknown.
    failed: int
    #: What its runs cost, those whose cost is not known left out.
    cost_usd: float
    #: Whether a run of its has no known cost.
    uncosted: bool


@dataclass(frozen=True)
class Line:
    """One arm's tickets of one plan size, and what their workers' runs came to."""

    bucket: str
    #: The arm's model, or `CONTROL`.
    arm: str
    tickets: int
    runs: int
    resumes: int
    #: Runs that ended failed, crashed, timed out, unpushed, or unknown.
    failed: int
    cost_usd: float
    #: Tickets with a run whose cost is not known, whose cost is left out of `cost_usd`.
    uncosted: int

    @property
    def too_few(self) -> bool:
        """Whether too few tickets to read its rates."""
        return self.tickets < TOO_FEW

    def per_ticket(self, total: float) -> float | None:
        """Return `total` per ticket, or None with no ticket.

        Returns:
            The rate.
        """
        return total / self.tickets if self.tickets else None


@dataclass(frozen=True)
class Report:
    """A workers' trial, compared arm by arm with the control within each plan size."""

    until: str
    #: Each size's control, then its arms, in the order the sizes and arms are listed.
    lines: Sequence[Line]
    #: Each ticket it drew, the newest draw first.
    tickets: Sequence[Ticket] = ()


@dataclass(frozen=True)
class Trial:
    """A workers' trial that drew a ticket, named by its last day."""

    until: str
    tickets: int
    #: Of those, the tickets drawn into an arm; the rest are its control's.
    in_arms: int
    #: The arms a ticket was drawn into, the control aside.
    arms: int
    first_drawn_at: str
    last_drawn_at: str


def listed(conn: sqlite3.Connection) -> list[Trial]:
    """Name every workers' trial a ticket was drawn into, without reading a run.

    Returns:
        Each trial, the one that drew most recently first, as `latest` picks it.
    """
    by_until: dict[str, list[records.TrialDraw]] = {}
    for draw in records.select(records.TrialDraw).where("agent = ?", WORKER).order_by("drawn_at").all(conn):
        by_until.setdefault(draw.until, []).append(draw)
    found = [
        Trial(
            until=until,
            tickets=len(draws),
            in_arms=sum(draw.arm is not None for draw in draws),
            arms=len({draw.arm for draw in draws if draw.arm is not None}),
            first_drawn_at=draws[0].drawn_at,
            last_drawn_at=draws[-1].drawn_at,
        )
        for until, draws in by_until.items()
    ]
    return sorted(found, key=lambda trial: trial.last_drawn_at, reverse=True)


def latest(conn: sqlite3.Connection) -> str | None:
    """Return the `until` of the newest workers' trial any ticket was drawn into, or None.

    Returns:
        The date that names it.
    """
    row = records.select(records.TrialDraw).where("agent = ?", WORKER).order_by("drawn_at DESC").limit(1).one(conn)
    return row.until if row is not None else None


def report(conn: sqlite3.Connection, until: str) -> Report:
    """Compare the arms of the workers' trial ending `until` with its control, within each plan size.

    Returns:
        A line for each arm and size that drew a ticket, and each ticket drawn.
    """
    draws = (
        records.select(records.TrialDraw)
        .where("agent = ? AND until = ?", WORKER, until)
        .order_by("drawn_at DESC, ticket_key")
        .all(conn)
    )
    runs = _worker_runs(conn, {d.ticket_key for d in draws})
    tickets = [_ticket(draw, runs.get(draw.ticket_key, ())) for draw in draws]
    by_line: dict[tuple[str, str], list[Ticket]] = {}
    for ticket in tickets:
        by_line.setdefault((ticket.bucket, ticket.arm), []).append(ticket)
    lines = [_line(bucket, arm, found) for (bucket, arm), found in by_line.items()]
    return Report(until, sorted(lines, key=_order), tickets)


def _counts(conn: sqlite3.Connection, until: str, bucket: str) -> dict[str | None, int]:
    """Count the tickets the workers' trial ending `until` drew within `bucket`, by arm, None for the control.

    Returns:
        Each arm's count.
    """
    draws = (
        records.select(records.TrialDraw)
        .where("agent = ? AND until = ? AND bucket = ?", WORKER, until, bucket)
        .all(conn)
    )
    counts: dict[str | None, int] = {}
    for draw in draws:
        counts[draw.arm] = counts.get(draw.arm, 0) + 1
    return counts


def _draw(trial: WorkerTrial, counts: Mapping[str | None, int]) -> str | None:
    """Pick an arm for the next ticket of a size whose tickets so far are `counts`, None for the control.

    Returns:
        The arm, picked at random, weighted by its share, among those with fewer tickets than their share.
    """
    shares: dict[str | None, float] = {arm: trial.share / len(trial.arms) for arm in trial.arms}
    shares[None] = 1 - trial.share
    drawn_so_far = sum(counts.values())
    # An arm at or past its share of the tickets with this one waits; the shares sum to one, so one is always short.
    short = {
        arm: share for arm, share in shares.items() if share > 0 and counts.get(arm, 0) < share * (drawn_so_far + 1)
    }
    return _pick(list(short), list(short.values()))


def _today() -> dt.date:
    """Today on this machine's clock, in its own time zone, as the operator reads `until`.

    Returns:
        The date.
    """
    return dt.datetime.now().astimezone().date()


def _pick(arms: Sequence[str | None], weights: Sequence[float]) -> str | None:
    """Pick one of `arms` at random, weighted by `weights`; a test fixes the pick through this.

    Returns:
        The arm.
    """
    return random.choices(arms, weights=weights)[0]  # noqa: S311  (an even draw, not a secret)


@dataclass(frozen=True)
class _WorkerRun(records.View):
    """A worker run of a drawn ticket, as the report totals it."""

    ticket_key: str
    kind: RunKind
    status: RunStatus
    cost_usd: float | None


def _worker_runs(conn: sqlite3.Connection, keys: AbstractSet[str]) -> dict[str, list[_WorkerRun]]:
    """Read the worker runs of tickets `keys`: their implements and resumes.

    Returns:
        Each ticket's runs.
    """
    found: dict[str, list[_WorkerRun]] = {key: [] for key in keys}
    rows = records.view(_WorkerRun).from_("runs").where("kind IN (?, ?)", RunKind.IMPLEMENT, RunKind.RESUME).all(conn)
    for run in rows:
        if run.ticket_key in found:
            found[run.ticket_key].append(run)
    return found


def _ticket(draw: records.TrialDraw, runs: Sequence[_WorkerRun]) -> Ticket:
    """Total the worker runs of one drawn ticket.

    Returns:
        The ticket.
    """
    return Ticket(
        key=draw.ticket_key,
        bucket=draw.bucket,
        arm=draw.arm or CONTROL,
        drawn_at=draw.drawn_at,
        runs=len(runs),
        resumes=sum(run.kind == RunKind.RESUME for run in runs),
        failed=sum(run.status in FAILED_RUNS for run in runs),
        cost_usd=sum(run.cost_usd or 0.0 for run in runs),
        uncosted=any(run.cost_usd is None for run in runs),
    )


def _line(bucket: str, arm: str, tickets: Sequence[Ticket]) -> Line:
    """Total one arm's tickets of one size.

    Returns:
        The line.
    """
    return Line(
        bucket=bucket,
        arm=arm,
        tickets=len(tickets),
        runs=sum(ticket.runs for ticket in tickets),
        resumes=sum(ticket.resumes for ticket in tickets),
        failed=sum(ticket.failed for ticket in tickets),
        cost_usd=sum(ticket.cost_usd for ticket in tickets),
        uncosted=sum(ticket.uncosted for ticket in tickets),
    )


def _order(line: Line) -> tuple[int, str, int, str]:
    """Sort sizes small to large, unsized last, and the control first within each.

    Returns:
        The key.
    """
    sizes = ("small", "medium", "large", UNSIZED)
    size = sizes.index(line.bucket) if line.bucket in sizes else len(sizes)
    return (size, line.bucket, line.arm != CONTROL, line.arm)
