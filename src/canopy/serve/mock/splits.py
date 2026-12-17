"""The mock journal's split ticket (DESIGN §18, ROADMAP M74), for the pieces a ticket's page lists.

ABC-150, public, was too large for one PR, and an authorized reply on it asked for a split. Its implement, in May, did
the first piece and filed the other three as follow-ups, in order, each blocked by the one before, and, beside them,
ABC-154, work it found outside the ticket, which is no piece. ABC-151, the first piece filed, was labeled the next
morning, which starts it, though no run has worked it yet; ABC-152 and ABC-153 are not started.

Its one run reads as the history's do (mock/history.py): on Opus, which a ticket's first run used until June, as its
session named, and reporting no cost or tokens, so May's cost is the history's and its models the same two, Opus with
one run more. It ended a week before the last of the spring's Opus runs, ABC-052's, so the 50 runs that ended last,
which is all the runs page lists, are the same with it as without it.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Final

from canopy.core import db, records, workspace
from canopy.core.vocab import FollowUpReason, Phase, RunKind, RunStatus
from canopy.serve.mock import history

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Mapping
    from pathlib import Path

#: The ticket split, and its pieces filed as follow-ups, in the order filed.
PARENT: Final = "ABC-150"
PIECES: Final = ("ABC-151", "ABC-152", "ABC-153")
#: The work its implement found outside it.
FOUND: Final = "ABC-154"
#: When the parent's implement ran, and when its first piece was labeled.
_STARTED: Final = datetime(2026, 5, 19, 14, 0, tzinfo=UTC)
_ENDED: Final = _STARTED + timedelta(minutes=55)
_LABELED: Final = datetime(2026, 5, 20, 9, 0, tzinfo=UTC)
#: The last activity of each ticket here, its run's end, by which the tickets list orders it.
ACTIVE: Final[Mapping[str, datetime]] = {PARENT: _ENDED}


def seed(conn: sqlite3.Connection, root: Path) -> None:
    """Insert ABC-150 with its run, the follow-ups the run filed, in order, and the label that started ABC-151."""
    branch = "agent/ABC-150-rate-limit"
    at = db.format_time(_ENDED)
    records.insert(
        records.Ticket,
        key=PARENT,
        repo=str(root),
        first_seen_at=at,
        last_seen_at=at,
        changed_at=at,
        title="Rate-limit the public API",
        phase=Phase.PUSHED_NO_PR,
        branch=branch,
    ).run(conn)
    run_id = _run(conn, root, branch)
    for n, key in enumerate((*PIECES, FOUND)):
        records.insert(
            records.FollowUp,
            key=key,
            parent_key=PARENT,
            run_id=run_id,
            repo="web" if key == FOUND else "api",
            at=db.format_time(_ENDED + timedelta(seconds=n)),
            reason=FollowUpReason.FOUND if key == FOUND else FollowUpReason.PIECE,
        ).run(conn)
    records.update(records.FollowUp).set(labeled_at=db.format_time(_LABELED)).where("key = ?", PIECES[0]).run(conn)


def _run(conn: sqlite3.Connection, root: Path, branch: str) -> int:
    # A public implement that ended done, its session read for the model that served it, reporting no cost. Returns its
    # id.
    result = {
        "status": "done",
        "summary": "Added the token bucket middleware, the first piece; filed the rest in order.",
        "created": {**dict.fromkeys(PIECES, "api"), FOUND: "web"},
        "pieces": list(PIECES),
    }
    run = records.insert(
        records.Run,
        tick_id=1,
        ticket_key=PARENT,
        kind=RunKind.IMPLEMENT,
        branch=branch,
        started_at=db.format_time(_STARTED),
        ended_at=db.format_time(_ENDED),
        status=RunStatus.DONE,
        result_json=json.dumps(result),
        log_path="",
    )
    run_id = db.rowid(run.run(conn))
    log = root.absolute() / workspace.WORKSPACE_STATE_DIR / "runs" / f"{run_id}.log"
    records.update(records.Run).set(log_path=str(log), session_id=f"ses_mock{run_id}").where("id = ?", run_id).run(conn)
    records.insert(
        records.RunModelRead,
        run_table="runs",
        run_id=run_id,
        status="found",
        attempts=1,
        read_at=db.format_time(_ENDED + timedelta(minutes=1)),
        runtime_version=history.FIRST_RUNTIME,
    ).run(conn)
    records.insert(
        records.RunModel,
        run_table="runs",
        run_id=run_id,
        model=history.OPUS,
        replies=48,
        cost_usd=0.0,
    ).run(conn)
    return run_id
