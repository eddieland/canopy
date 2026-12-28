"""Which models served each agent run, as its session's own record says (DESIGN §13, Each agent's model).

The runtime prints no event naming the model a call went to, so a run's session is read once the run has ended: by the
process that ran it, as it closes the run (`read_ended`), and for a run that leaves it unread, by the loop while it
waits between ticks (`canopy.loop.models`). What a read found is recorded here: each model's replies and their cost
(`run_models`), with the window each model was last listed with (`canopy.core.model_limits`), the model of each reply
of a run more than one model served (`run_reply_models`), and how the read ended, with how many times the runtime
compacted the session (`run_model_reads`). `due` is what to read next: runs never read, the newest first, then
failed ones again.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from types import MappingProxyType
from typing import TYPE_CHECKING, Final, Literal

from canopy.core import db, model_limits, records, sql
from canopy.core.vocab import ModelsRead
from canopy.runtime import session_models

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Collection, Mapping, Sequence

    from canopy.core.context import Context
    from canopy.infra import logs
    from canopy.runtime.report import ModelUse

#: A table of agent runs, each with a session: a tick's overseer, a worker or plan run, a chore run, a review run, a
#: task's run, an epic's plan run.
type RunTable = Literal["ticks", "runs", "chore_runs", "review_runs", "task_runs", "epic_runs"]
_TABLES: Final[tuple[RunTable, ...]] = ("ticks", "runs", "chore_runs", "review_runs", "task_runs", "epic_runs")
#: No reply's model, for a read that found none, or that did not find the session.
_NO_REPLIES: Final[Mapping[str, str]] = MappingProxyType({})
#: How long a failed read waits before it is tried again, and how many reads a run gets in all.
RETRY_AFTER: Final = timedelta(days=1)
MAX_ATTEMPTS: Final = 3


#: The tables of a ticket's runs whose cost is its own: its worker and plan runs, and the review runs naming it.
_TICKET_TABLES: Final[tuple[Literal["runs", "review_runs"], ...]] = ("runs", "review_runs")


@dataclass(frozen=True)
class Due:
    """A run whose session is due to be read: never read, or failed and due again."""

    run_table: RunTable
    run_id: int
    session_id: str
    #: The reads it has had: 0 for one never read.
    attempts: int


@dataclass(frozen=True)
class ModelTotal:
    """What one model cost over a subject's runs, as their sessions say."""

    #: As `provider/model`.
    model: str
    #: How many of the runs it wrote a reply of: a run on two models counts under each.
    runs: int
    #: What the sessions priced its replies at, in US dollars.
    cost_usd: float


def due(conn: sqlite3.Connection, *, limit: int, now: datetime | None = None) -> list[Due]:
    """The runs whose sessions are due to be read, at most `limit` of them.

    A run is due once it has ended with a session id: never read, the newest first, so a run that just ended goes
    before history; then one whose last read failed `RETRY_AFTER` ago, with fewer than `MAX_ATTEMPTS` reads.

    Returns:
        The runs, in the order to read them.
    """
    retry_before = _retry_before(now)
    candidates = sql.union(*(_due_in(table, retry_before) for table in _TABLES), every=True)
    return _dues(conn, candidates, limit=limit)


def read_ended(ctx: Context, table: RunTable, run_id: int, log: logs.TickAdapter) -> None:
    """Read which models served run `run_id` of `table`, just closed, if its session is due to be read.

    The process that ran it calls this once it has closed the run's row. What it raises is logged, never the run's
    outcome: the run is closed, and a run left unread is read while the loop waits.
    """
    try:
        for run in _dues(ctx.conn, _due_in(table, _retry_before()).where("r.id = ?", run_id), limit=1):
            read(ctx, run, log)
    except Exception as e:
        log.exception(
            "reading which models served a run raised",
            extra={"run_table": table, "run_id": run_id, "error": str(e)},
        )


def _separated(conn: sqlite3.Connection, run: Due) -> bool:
    if run.run_table != "task_runs":
        return False
    # A middle run can be both the first child and the next parent.
    related = records.select(records.TaskCheckIn).where("parent_id = ? OR child_id = ?", run.run_id, run.run_id)
    rows = related.all(conn)
    return bool(rows) and (
        any(r.session_note == "continued" for r in rows) or bool(replies_of(conn, "task_runs", run.run_id))
    )


def read(ctx: Context, run: Due, log: logs.TickAdapter) -> ModelsRead:
    """Read `run`'s session from the runtime's own record, and record which models served it.

    Returns:
        How the read ended. A failed one is logged, and due again `RETRY_AFTER` later.
    """
    if _separated(ctx.conn, run):
        kept = reads_of(ctx.conn, run.run_table, [run.run_id]).get(run.run_id)
        if kept is not None:
            return kept.status
        # Interrupted return. There is no new boundary. Never borrow the parent session's charges.
        record(ctx.conn, run, ModelsRead.MISSING, launch=True)
        return ModelsRead.MISSING
    found = session_models.read(
        ctx.runner,
        version=ctx.config.runtime.version,
        cwd=ctx.repo_root,
        session_id=run.session_id,
    )
    status = ModelsRead(found.outcome)
    record(
        ctx.conn,
        run,
        status,
        found.models,
        error=found.error,
        replies=found.replies,
        runtime_version=found.runtime_version,
        compactions=found.compactions,
    )
    if status is ModelsRead.FAILED:
        log.warning(
            "could not read which models served a run",
            extra={"run_table": run.run_table, "run_id": run.run_id, "error": found.error},
        )
    return status


def record(
    conn: sqlite3.Connection,
    run: Due,
    status: ModelsRead,
    models: Sequence[ModelUse] = (),
    *,
    error: str | None = None,
    replies: Mapping[str, str] = _NO_REPLIES,
    runtime_version: str | None = None,
    compactions: int | None = None,
    launch: bool = False,
) -> None:
    """Record how reading `run`'s session ended, and the models it found, in place of any read before.

    `replies` is the model of each reply, by its message, of a session more than one model served, `runtime_version`
    the runtime's version its record names, and `compactions` how many times the runtime compacted it, None where its
    record does not say. Each model takes the window it was last listed with (`model_limits.of_models`).

    A run that recorded no cost of its own takes the models' total as its cost, so what it spent is counted wherever a
    run's cost is (`canopy.core.spend`).

    Only a read that found the session replaces the models a read before found, and their replies'. One that finds it
    missing keeps them, as found, since the runtime dropped what canopy read; one that fails keeps them till a read
    again finds it. The runtime's version and the compactions are kept as the models are.
    """
    with db.transaction(conn):
        if not launch and _separated(conn, run):
            return
        kept = status is not ModelsRead.FOUND and bool(of_run(conn, run.run_table, run.run_id))
        if status is not ModelsRead.FOUND:
            runtime_version, compactions = _kept_read(conn, run)
        if kept and status is ModelsRead.MISSING:
            status = ModelsRead.FOUND
        if not kept:
            for table in ("run_models", "run_reply_models"):
                records.delete(records.of_table(table)).where(
                    "run_table = ? AND run_id = ?",
                    run.run_table,
                    run.run_id,
                ).run(conn)
            limits = model_limits.of_models(conn, [m.model for m in models])
            columns = ("run_table", "run_id", "model", "replies", "cost_usd", "input_limit", "context_limit")
            records.insert_rows(records.RunModel, columns).many(
                conn,
                [
                    (run.run_table, run.run_id, m.model, m.replies, m.cost_usd, *_window(limits.get(m.model)))
                    for m in models
                ],
            )
            records.insert_rows(records.RunReplyModel, ("run_table", "run_id", "message", "model")).many(
                conn,
                [(run.run_table, run.run_id, message, model) for message, model in replies.items()],
            )
        if status is ModelsRead.FOUND and models:
            # A run whose events left its cost unread takes what its session's record priced its replies at: every
            # OpenCode 2 run's do, since its last call's cost is never printed. One its events priced keeps theirs.
            cost = sum(m.cost_usd for m in models)
            filled = (
                records.update(records.of_table(run.run_table))
                .set(cost_usd=cost)
                .where("id = ? AND cost_usd IS NULL", run.run_id)
            )
            filled.run(conn)
        records.insert(
            records.RunModelRead,
            run_table=run.run_table,
            run_id=run.run_id,
            status=status,
            error=error if status is ModelsRead.FAILED else None,
            attempts=run.attempts + 1,
            read_at=db.now(),
            runtime_version=runtime_version,
            compactions=compactions,
        ).or_replace().run(conn)


# The runtime's version and the compactions a read before this one kept for `run`, or None for each.
def _kept_read(conn: sqlite3.Connection, run: Due) -> tuple[str | None, int | None]:
    before = (
        records.select(records.RunModelRead).where("run_table = ? AND run_id = ?", run.run_table, run.run_id).one(conn)
    )
    return (before.runtime_version, before.compactions) if before is not None else (None, None)


# A model's input and context limits, as `run_models` records them, or None for each where it has no window.
def _window(limits: records.ModelLimit | None) -> tuple[int | None, int | None]:
    return (limits.input_limit, limits.context_limit) if limits is not None else (None, None)


def of_run(conn: sqlite3.Connection, table: RunTable, run_id: int) -> list[records.RunModel]:
    """The models a run's session named, the most costly first.

    Returns:
        A row per model; empty for a run not read yet, whose session is missing, or that made no model call.
    """
    return of_runs(conn, table, [run_id])[run_id]


def of_runs(conn: sqlite3.Connection, table: RunTable, run_ids: Collection[int]) -> dict[int, list[records.RunModel]]:
    """The models each of a table's runs' sessions named, as `of_run` gives them, in one read.

    Returns:
        Each run's models by its id, every one of `run_ids` included.
    """
    found: dict[int, list[records.RunModel]] = {i: [] for i in run_ids}
    if not run_ids:
        return found
    query = (
        records.select(records.RunModel)
        .where("run_table = ?", table)
        .where_in("run_id", run_ids)
        .order_by("run_id, cost_usd DESC, model")
    )
    for row in query.all(conn):
        found[row.run_id].append(row)
    return found


def served_by(conn: sqlite3.Connection, table: RunTable, run_ids: Collection[int]) -> dict[int, list[str]]:
    """The models each of a table's runs' sessions named, by id, as `of_runs` orders them, in one read.

    Returns:
        Each run's models, as `provider/model`, every one of `run_ids` included.
    """
    return {run_id: [m.model for m in models] for run_id, models in of_runs(conn, table, run_ids).items()}


def served_of(models: Sequence[records.RunModel]) -> str:
    """The models a run's session says served it (DESIGN §13), as `  served provider/model`.

    A run more than one model served names each with its cost, the most costly first, as the run's page shows its share:
    `  served a/x $0.40, b/y $0.10`.

    Returns:
        The models with two leading spaces, to append to a line, or "" for a run whose session names none yet.
    """
    if not models:
        return ""
    if len(models) == 1:
        return f"  served {models[0].model}"
    return "  served " + ", ".join(f"{m.model} ${m.cost_usd:.2f}" for m in models)


def replies_of(conn: sqlite3.Connection, table: RunTable, run_id: int) -> dict[str, str]:
    """The model that wrote each reply of a run more than one model served, by the reply's message.

    Returns:
        Each reply's model; empty for a run one model served, and for one not read yet or read before canopy kept them.
    """
    query = records.select(records.RunReplyModel).where("run_table = ? AND run_id = ?", table, run_id)
    return {row.message: row.model for row in query.all(conn)}


def reads_of(conn: sqlite3.Connection, table: RunTable, run_ids: Collection[int]) -> dict[int, records.RunModelRead]:
    """How canopy's last read of each of a table's runs' sessions ended, in one read.

    Returns:
        Each read run's last read by its id; a run never read is not among them.
    """
    if not run_ids:
        return {}
    query = records.select(records.RunModelRead).where("run_table = ?", table).where_in("run_id", run_ids)
    return {row.run_id: row for row in query.all(conn)}


def of_ticket(conn: sqlite3.Connection, key: str) -> list[ModelTotal]:
    """What each model cost over a ticket's runs and the review runs naming it, as `db.ticket_cost` counts them.

    Returns:
        A total per model their sessions named, the most costly first; what the rest of the ticket's cost is, no
        session named a model for.
    """
    named = sql.union(*(_ticket_models(table, key) for table in _TICKET_TABLES), every=True)
    totals = (
        records.view(_Total, "model, count(*) AS runs, SUM(cost_usd) AS cost_usd")
        .from_("({}) AS m", named)
        .group_by("model")
        .order_by("SUM(cost_usd) DESC, model")
        .all(conn)
    )
    return [ModelTotal(model=t.model, runs=t.runs, cost_usd=t.cost_usd) for t in totals]


@dataclass(frozen=True)
class _Total(records.View):
    """What one model cost over a ticket's runs, as `of_ticket` sums it."""

    model: str
    runs: int
    cost_usd: float


def unread_of_ticket(conn: sqlite3.Connection, key: str) -> float | None:
    """What a ticket's runs and the review runs naming it reported costing, of those whose sessions are `unread`.

    Part of what `of_ticket` leaves of the ticket's cost: the rest is the runs read that named no model.

    Returns:
        Their cost, in US dollars; None when none reported one.
    """
    parts = sql.union(*(_ticket_unread(table, key) for table in _TICKET_TABLES), every=True)
    return records.fetch_value(conn, float, sql.select("SUM(cost_usd)").from_("({}) AS u", parts))


def unread(table: RunTable) -> sql.Fragment:
    """Whether canopy has yet to read the session of `table`'s run `r`, 1 or 0, as the web UI says `unread` (§13).

    1 while the run runs, until a read of its ended session, and after a read that failed; 0 once a read found its
    session, or found it gone, and for a run that ended with no session to read. Only a run `run_models` names no
    model of is told apart so: one it names was read.

    Returns:
        The condition, for a `{}` in a query whose run table is `r`.
    """
    return sql.frag(
        "coalesce((SELECT m.status = ? FROM run_model_reads m WHERE m.run_table = ? AND m.run_id = r.id), "
        "r.ended_at IS NULL OR coalesce(r.session_id, '') <> '')",
        ModelsRead.FAILED,
        table,
    )


def _retry_before(now: datetime | None = None) -> str:
    return db.format_time((now or datetime.now(UTC)) - RETRY_AFTER)


# The runs `candidates` selects, as `_due_in` selects them, in the order to read them.
def _dues(conn: sqlite3.Connection, candidates: sql.Composable, *, limit: int) -> list[Due]:
    dues = (
        records.view(_DueRun)
        .from_("({}) AS due", candidates)
        .order_by("attempts, started_at DESC, run_table, run_id")
        .limit(limit)
        .all(conn)
    )
    return [
        Due(run_table=_table(d.run_table), run_id=d.run_id, session_id=d.session_id, attempts=d.attempts) for d in dues
    ]


@dataclass(frozen=True)
class _DueRun(records.View):
    """A run whose session is due a read, as `_due_in` selects it."""

    run_table: str
    run_id: int
    session_id: str
    attempts: int


# One table's runs that are due: ended with a session, and never read or failed long enough ago to read again.
def _due_in(table: RunTable, retry_before: str) -> sql.Select:
    return (
        sql.select(
            "? AS run_table, r.id AS run_id, r.session_id, r.started_at, coalesce(m.attempts, 0) AS attempts",
            table,
        )
        .from_("{} r", sql.name(table))
        .left_join("run_model_reads m ON m.run_table = ? AND m.run_id = r.id", table)
        .where("r.session_id IS NOT NULL AND r.ended_at IS NOT NULL")
        .where(
            "m.run_id IS NULL OR (m.status = ? AND m.attempts < ? AND m.read_at < ?)",
            ModelsRead.FAILED,
            MAX_ATTEMPTS,
            retry_before,
        )
    )


# One table's runs of a ticket, a row per model its session named, with that model's cost.
def _ticket_models(table: Literal["runs", "review_runs"], key: str) -> sql.Select:
    return (
        sql.select("m.model, m.cost_usd")
        .from_("{} r CROSS JOIN run_models m ON m.run_table = ? AND m.run_id = r.id", sql.name(table), table)
        .where("r.ticket_key = ?", key)
    )


# One table's runs of a ticket that no session named a model for and whose sessions are unread, with their cost.
def _ticket_unread(table: Literal["runs", "review_runs"], key: str) -> sql.Select:
    return (
        sql.select("r.cost_usd")
        .from_("{} r", sql.name(table))
        .where("r.ticket_key = ?", key)
        .where("NOT EXISTS (SELECT 1 FROM run_models m WHERE m.run_table = ? AND m.run_id = r.id)", table)
        .where("{}", unread(table))
    )


def _table(name: str) -> RunTable:
    match name:
        case "ticks" | "runs" | "chore_runs" | "review_runs" | "task_runs" | "epic_runs":
            return name
        case _:
            msg = f"not a run table: {name}"
            raise ValueError(msg)
