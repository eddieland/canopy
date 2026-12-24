"""What every kind of run's reconcile shares (DESIGN §6 step 3): runs whose own process is gone, found and ended.

A run closed by a process that died before it let go of all the run held is found too, by its lifelock's file, the
last thing a close removes.

A run's own process is `_run`, `_chore`, `_review`, or `_task`, and it is alive while it holds its lifelock (DESIGN
§6). The agent it starts leads its own process group, so it can outlive that process; it is killed before the run is
closed and whatever it held goes back. Each kind's reconcile then closes the run its own way: a worker run with its
messages and slots, a review or a task's run with its slot, a chore with nothing more.
"""

from __future__ import annotations

import os
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal, overload

from canopy.core import db, records
from canopy.core.vocab import AnyRunStatus, ChoreRunStatus, ReviewRunStatus, RunStatus
from canopy.infra import lock, procs

if TYPE_CHECKING:
    import sqlite3

    from canopy.core.db import AnyRun, Event, RunTable, ShownRun
    from canopy.infra import logs

#: Each run table's `crashed`: what a run whose process is gone is closed as.
CRASHED: Final[Mapping[RunTable, AnyRunStatus]] = {
    "runs": RunStatus.CRASHED,
    "chore_runs": ChoreRunStatus.CRASHED,
    "review_runs": ReviewRunStatus.CRASHED,
    "task_runs": RunStatus.CRASHED,
    "epic_runs": RunStatus.CRASHED,
}


@dataclass(frozen=True)
class Unfinished(records.View):
    """A closed run whose close was cut short: its id, and its log's path, which what it left lies beside."""

    id: int
    log_path: str


@overload
def find(conn: sqlite3.Connection, table: Literal["runs"]) -> list[ShownRun]: ...
@overload
def find(conn: sqlite3.Connection, table: Literal["chore_runs"]) -> list[records.ChoreRun]: ...
@overload
def find(conn: sqlite3.Connection, table: Literal["review_runs"]) -> list[records.ReviewRun]: ...
@overload
def find(conn: sqlite3.Connection, table: Literal["task_runs"]) -> list[records.TaskRun]: ...
@overload
def find(conn: sqlite3.Connection, table: Literal["epic_runs"]) -> list[records.EpicRun]: ...
@overload
def find(conn: sqlite3.Connection, table: RunTable) -> list[AnyRun]: ...
def find(conn: sqlite3.Connection, table: RunTable) -> Sequence[AnyRun]:
    """Return `table`'s running runs whose own process is gone, oldest first.

    Returns:
        The rows, as `db.running_runs` reads them.
    """
    return [r for r in db.running_runs(conn, table) if not procs.running(Path(r.log_path), r.pid)]


def unfinished(conn: sqlite3.Connection, table: RunTable, lifelocks: Iterable[Path]) -> list[Unfinished]:
    """Return `table`'s closed runs whose lifelock's file, one of `lifelocks`, is still there though nothing holds it.

    Whatever closes a run removes that file last, so the process that closed this one died first, and what else the run
    held may be left too; or it is a `stop --now` still closing it, which holds no lock. A run whose own process still
    holds the lock is not among them, nor is a running run.

    Returns:
        The runs, oldest first.
    """
    left = [str(path.with_suffix(".log")) for path in lifelocks if not lock.held(path)]
    if not left:
        return []
    closed = records.view(Unfinished).from_(table).where("status != ?", RunStatus.RUNNING)
    return closed.where_in("log_path", left).order_by("id").all(conn)


def kill_agent(table: RunTable, row: AnyRun, log: logs.TickAdapter, fields: Mapping[str, object]) -> None:
    """Kill whatever is left of the agent run `row` in `table` started, logged with `fields` if there was any."""
    pid: int | None = getattr(row, db.AGENT_PID[table])
    if pid is not None and procs.kill_group(pid):
        log.warning("killed the agent a gone process left behind", extra={**fields, "agent_pid": pid})


def kill_started_since(
    conn: sqlite3.Connection,
    table: RunTable,
    run: AnyRun,
    log: logs.TickAdapter,
    fields: Mapping[str, object],
) -> None:
    """Kill what works running run `run` in `table` now and did not when `run` was read, logged with `fields`.

    A stop may read a run between its row and its spawn, and find no process to kill. A dispatch holds the dispatch
    lock over both, so a caller that holds it, and closes the run before it lets go, leaves no process at work: one
    that has claimed the run is killed here, and one that has not is refused.
    """
    # Its own process first, so it starts no agent after this.
    for column in ("pid", db.AGENT_PID[table]):
        now = next((r for r in db.running_runs(conn, table) if r.id == run.id), None)
        pid: int | None = getattr(now, column, None)
        # Never this process's own, as a run in-process by tests has.
        if pid is None or pid == getattr(run, column) or pid in {os.getpid(), os.getpgid(0)}:
            continue
        if procs.kill_group(pid):
            log.warning("killed a process started as its run was being closed", extra={**fields, column: pid})


def crash(conn: sqlite3.Connection, table: RunTable, row: AnyRun, note: str, *, event: Event | None) -> bool:
    """Close run `row` in `table` `crashed` with `note`, its result, and `event`; then remove its lifelock's file.

    Returns:
        True if this call closed the run. False if another process closed it first, which removes the file itself.
    """
    if not db.finish_run(conn, table, row.id, CRASHED[table], note, event=event):
        return False
    procs.drop_lifelock(Path(row.log_path))
    return True
