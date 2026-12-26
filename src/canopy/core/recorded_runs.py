"""The runs the overseer asks for, recorded at the ask and spawned by the tick as it runs or after (DESIGN §40).

A dispatch, a review, a revision of a review's draft, or a chore's run the overseer asks for, through a tool or its
command, passes its guards and is recorded here, never spawned from the overseer's process tree. Until the tick spawns
it, it counts as running in every guard's count: it is its ticket's one run, and holds a worker, or a chore run, as a
running one does (`holding`). It leases no slot. The tick spawns it as it is recorded, while the overseer's run goes on,
or once that run has ended, under its guards again; one it did not spawn is closed `unstarted` as the tick closes, or
as the next tick starts when this one died, and counts toward no limit then, since only a run that started does.

It names the run it starts as from just before that run's process is spawned (`starting`), and is closed `started` with
the run's decision and its cursors, in one transaction. So a tick that dies between the two leaves a run named by a
recorded one still open (`unsettled`), whose record the next tick finishes (`loop.spawns.settle`).
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Final

from canopy.core import db, overseer_runs, records, sql
from canopy.core.vocab import RecordedKind, RecordedStatus

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Iterable, Mapping

#: The kinds that hold a worker, within `capacity.max_workers`, while recorded: each leases a slot once it starts.
HOLDS_WORKER: Final = frozenset({RecordedKind.DISPATCH, RecordedKind.REVIEW, RecordedKind.REVISION})
#: The kinds that hold a review run, within `capacity.max_reviews` and the day's reviews, while recorded.
HOLDS_REVIEW: Final = frozenset({RecordedKind.REVIEW, RecordedKind.REVISION})
#: The guard a spawn is refused under when its pool has no slot to lease: the tick's start while the overseer runs
#: leaves the run recorded then, for its start once the overseer's run has ended.
NO_SLOT: Final = "no_slot"


def asking_tick(conn: sqlite3.Connection, tick_id: int) -> int | None:
    """Find the scope of an overseer ask's reservations.

    Returns:
        The tick if its overseer is running, or None during the final pass.
    """
    return tick_id if overseer_runs.running(conn, tick_id) is not None else None


def record(
    conn: sqlite3.Connection,
    *,
    tick_id: int,
    kind: RecordedKind,
    request: Mapping[str, object],
    ticket_key: str | None = None,
    pr_url: str | None = None,
    persona: str | None = None,
    chore: str | None = None,
) -> int:
    """Record a run the overseer asked for in tick `tick_id`, its guards passed, with what it holds until it starts.

    The caller holds the dispatch lock, across the guards and this insert, so two asks cannot both pass a limit.

    Returns:
        The recorded run's id.
    """
    insert = records.insert(
        records.RecordedRun,
        tick_id=tick_id,
        kind=kind,
        request=json.dumps(request, sort_keys=True),
        ticket_key=ticket_key,
        pr_url=pr_url,
        persona=persona,
        chore=chore,
        recorded_at=db.now(),
    )
    return db.rowid(insert.run(conn))


def holding(
    conn: sqlite3.Connection,
    *,
    but: int | None = None,
    asking_tick: int | None = None,
) -> list[records.RecordedRun]:
    """The recorded runs not yet spawned or closed, which count as running, but `but`, the one being spawned.

    One that names the run it starts as is counted as that run instead, so no guard counts both. While taking an ask
    in `asking_tick`, count its earlier refusals too. They would still be recorded if all spawns ran at the end.

    Returns:
        Them, oldest first.
    """
    held = sql.frag("status = ?", RecordedStatus.RECORDED)
    if asking_tick is not None:
        held = sql.frag("({} OR (tick_id = ? AND status = ?))", held, asking_tick, RecordedStatus.REFUSED)
    query = sql.select("*").from_("recorded_runs").where("run_id IS NULL AND {}", held)
    if but is not None:
        query = query.where("id != ?", but)
    return records.fetch_all(conn, records.RecordedRun, query.order_by("id"))


def workers(held: Iterable[records.RecordedRun]) -> list[records.RecordedRun]:
    """Those of `held` that hold a worker: a dispatch, a review, or a revision.

    Returns:
        Them, in `held`'s order.
    """
    return [r for r in held if r.kind in HOLDS_WORKER]


def of_tick(conn: sqlite3.Connection, tick_id: int) -> list[records.RecordedRun]:
    """The runs tick `tick_id` recorded and has not spawned or closed.

    Returns:
        Them, in the order they were asked for.
    """
    query = (
        sql.select("*")
        .from_("recorded_runs")
        .where("tick_id = ? AND status = ? AND run_id IS NULL", tick_id, RecordedStatus.RECORDED)
    )
    return records.fetch_all(conn, records.RecordedRun, query.order_by("id"))


def unsettled(conn: sqlite3.Connection) -> list[records.RecordedRun]:
    """The recorded runs that name the run they were starting as, and were not closed: their tick died starting them.

    Returns:
        Them, oldest first.
    """
    waiting = records.select(records.RecordedRun).where("status = ?", RecordedStatus.RECORDED)
    return waiting.where("run_id IS NOT NULL").order_by("id").all(conn)


def asked_in(conn: sqlite3.Connection, tick_id: int) -> list[records.RecordedRun]:
    """Every run tick `tick_id` recorded, whatever became of it: all its overseer asked for that a guard let through.

    Returns:
        Them, in the order they were asked for.
    """
    query = sql.select("*").from_("recorded_runs").where("tick_id = ?", tick_id)
    return records.fetch_all(conn, records.RecordedRun, query.order_by("id"))


def get(conn: sqlite3.Connection, recorded_id: int) -> records.RecordedRun | None:
    """Return the recorded run `recorded_id`, or None."""
    query = records.select(records.RecordedRun).where("id = ?", recorded_id)
    return query.one(conn)


def request_of(recorded: records.RecordedRun) -> dict[str, object]:
    """The request `recorded` was asked with, as the verb's request model reads it.

    Returns:
        Its fields, by name.
    """
    found: dict[str, object] = json.loads(recorded.request)
    return found


def close(conn: sqlite3.Connection, recorded_id: int, status: RecordedStatus, *, run_id: int | None = None) -> bool:
    """Close recorded run `recorded_id` as `status`, with the run it started as. Nothing changes for one closed.

    Returns:
        True if this call closed it.
    """
    update = (
        records.update(records.RecordedRun)
        .set(status=status, run_id=run_id, closed_at=db.now())
        .where("id = ? AND status = ?", recorded_id, RecordedStatus.RECORDED)
    )
    return update.run(conn).rowcount == 1


def starting(conn: sqlite3.Connection, spawning: int | None, run_id: int) -> None:
    """Record that recorded run `spawning`, if any, starts as run `run_id`, just before that run's process is spawned.

    Its spawn calls this under the dispatch lock it took for the guards, so no guard counts both it and its run: an ask
    can come while the tick starts what was asked before it (DESIGN §40).
    """
    if spawning is not None:
        names = records.update(records.RecordedRun).set(run_id=run_id)
        names.where("id = ? AND status = ?", spawning, RecordedStatus.RECORDED).run(conn)


def close_unstarted(conn: sqlite3.Connection, *, tick_id: int | None = None) -> int:
    """Close as `unstarted` every recorded run of tick `tick_id` not spawned, or with None, of every tick.

    A run its tick did not spawn is never spawned by a later one, which decides again from what it reads.
    A tick closing its own leaves one that names its run, which may be at work: the next tick finishes its record.

    Returns:
        How many it closed.
    """
    update = (
        records.update(records.RecordedRun)
        .set(status=RecordedStatus.UNSTARTED, run_id=None, closed_at=db.now())
        .where("status = ?", RecordedStatus.RECORDED)
    )
    if tick_id is not None:
        update = update.where("tick_id = ? AND run_id IS NULL", tick_id)
    return update.run(conn).rowcount
