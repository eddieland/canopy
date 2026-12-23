"""Review reconcile (DESIGN §6 step 3, §21): close review runs whose `_review` is gone, as worker runs are closed."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

from canopy.core import dead_runs, outbox, review_runs
from canopy.core.vocab import ReviewRunStatus
from canopy.infra import procs
from canopy.reviews import execute, start

if TYPE_CHECKING:
    from canopy.core.context import Context
    from canopy.infra import logs


def run(ctx: Context, log: logs.TickAdapter) -> list[int]:
    """Mark running review runs whose `_review` is gone `crashed`, and return their slots.

    The reviewer leads its own process group, so whatever is left of it is killed before its slot goes back. A review
    lets go of all it held before its row closes, so one whose close was cut short left its lifelock's file alone.

    Returns:
        The ids of the review runs this call closed. A run another process closed first is not among them.
    """
    lifelocks = (ctx.state_dir / start.REVIEWS_DIR).glob("*.lock")
    for left in dead_runs.unfinished(ctx.conn, "review_runs", lifelocks):
        procs.drop_lifelock(Path(left.log_path))
    closed: list[int] = []
    for row in dead_runs.find(ctx.conn, "review_runs"):
        # Read again, for what returns its slot and builds its event: the run as it stands now.
        run = review_runs.get_review_run(ctx.conn, row.id)
        if run is None:
            continue
        fields = {"review_run_id": run.id, "pr": run.pr_url, "pid": run.pid}
        dead_runs.kill_agent("review_runs", row, log, fields)
        execute.clean_up(ctx, run, log)
        note = json.dumps({"harness": "the review process is gone"})
        ended = outbox.review_ended(
            ctx.config,
            run,
            ReviewRunStatus.CRASHED,
            note,
            repo=ctx.workspace.run_repo(run.repo),
        )
        if dead_runs.crash(ctx.conn, "review_runs", row, note, event=ended):
            closed.append(run.id)
            log.warning("review process is gone; review run marked crashed", extra=fields)
    return closed
