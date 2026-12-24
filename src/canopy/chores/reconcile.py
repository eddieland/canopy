"""Chore reconcile (DESIGN §6 step 3, §19): close chore runs whose `_chore` is gone, as worker runs are closed."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

from canopy.chores import start
from canopy.core import dead_runs, explorations, outbox
from canopy.core.vocab import ChoreRunStatus
from canopy.infra import procs

if TYPE_CHECKING:
    from canopy.core.context import Context
    from canopy.infra import logs


def run(ctx: Context, log: logs.TickAdapter) -> list[int]:
    """Mark running chore runs whose `_chore` is gone `crashed`. Returns their ids.

    The agent leads its own process group, so whatever is left of it is killed first. A chore holds nothing more, so one
    whose close was cut short left its lifelock's file alone. An exploration's round (DESIGN §47) is a chore run too,
    and sends no sink an event here, as it sends none however else it ends.

    Returns:
        The ids of the chore runs this call closed. A run another process closed first is not among them.
    """
    lifelocks = (ctx.state_dir / start.RUNS_DIR).glob("*/*.lock")
    for left in dead_runs.unfinished(ctx.conn, "chore_runs", lifelocks):
        procs.drop_lifelock(Path(left.log_path))
    closed: list[int] = []
    for row in dead_runs.find(ctx.conn, "chore_runs"):
        fields = {"chore_run_id": row.id, "chore": row.chore, "pid": row.pid}
        dead_runs.kill_agent("chore_runs", row, log, fields)
        note = json.dumps({"harness": "the chore process is gone"})
        chores = not row.chore.startswith(explorations.PREFIX)
        ended = outbox.chore_ended(ctx.config, row.chore, row.id, ChoreRunStatus.CRASHED, note) if chores else None
        if dead_runs.crash(ctx.conn, "chore_runs", row, note, event=ended):
            closed.append(row.id)
            log.warning("chore process is gone; chore run marked crashed", extra=fields)
    return closed
