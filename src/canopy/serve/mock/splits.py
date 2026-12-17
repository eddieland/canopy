"""The mock journal's split ticket (DESIGN §18, ROADMAP M74), for the pieces a ticket's page lists.

ABC-150, public, was too large for one PR, and an authorized reply on it asked for a split. Its implement, early in
August, did the first piece and filed the other three as follow-ups, in order, each blocked by the one before, and,
beside them, ABC-154, work it found outside the ticket, which is no piece. ABC-151, the first piece filed, was labeled
the next morning and its implement ran; ABC-152 and ABC-153 are not started. Both runs report no cost, and are older
than the 30 days the spend page and the reports open on, so those read what they did without them.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Final

from canopy.core import db, records, workspace
from canopy.core.vocab import FollowUpReason, Phase, RunKind, RunStatus

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Mapping
    from pathlib import Path

#: The ticket split, and its pieces filed as follow-ups, in the order filed.
PARENT: Final = "ABC-150"
PIECES: Final = ("ABC-151", "ABC-152", "ABC-153")
#: The work its implement found outside it.
FOUND: Final = "ABC-154"
#: When the parent's implement ran, and when its first piece was labeled and its implement ran.
_STARTED: Final = datetime(2026, 8, 3, 14, 0, tzinfo=UTC)
_ENDED: Final = _STARTED + timedelta(minutes=55)
_LABELED: Final = datetime(2026, 8, 4, 9, 0, tzinfo=UTC)
_WORKED: Final = _LABELED + timedelta(minutes=5)
_WORKED_ENDED: Final = _WORKED + timedelta(minutes=40)
#: The last activity of each ticket here, its run's end, by which the tickets list orders it.
ACTIVE: Final[Mapping[str, datetime]] = {PARENT: _ENDED, PIECES[0]: _WORKED_ENDED}


def seed(conn: sqlite3.Connection, root: Path) -> None:
    """Insert ABC-150 and ABC-151 with their runs, and the follow-ups ABC-150's implement filed, in order."""
    parent = _ticket(conn, root, PARENT, "Rate-limit the public API", "agent/ABC-150-rate-limit")
    run_id = _run(
        conn,
        root,
        PARENT,
        parent,
        _STARTED,
        result={
            "status": "done",
            "summary": "Added the token bucket middleware, the first piece; filed the rest in order.",
            "created": {**dict.fromkeys(PIECES, "api"), FOUND: "web"},
            "pieces": list(PIECES),
        },
    )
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
    piece = _ticket(conn, root, PIECES[0], "Per-key limits for the public API", "agent/ABC-151-per-key")
    _run(
        conn,
        root,
        PIECES[0],
        piece,
        _WORKED,
        result={"status": "done", "summary": "Gave each API key a limit of its own, read from its plan."},
    )


def _ticket(conn: sqlite3.Connection, root: Path, key: str, title: str, branch: str) -> str:
    # A ticket last changed as its run ended, its branch pushed and no PR opened yet. Returns its branch.
    at = db.format_time(ACTIVE[key])
    records.insert(
        records.Ticket,
        key=key,
        repo=str(root),
        first_seen_at=at,
        last_seen_at=at,
        changed_at=at,
        title=title,
        phase=Phase.PUSHED_NO_PR,
        branch=branch,
    ).run(conn)
    return branch


def _run(
    conn: sqlite3.Connection,
    root: Path,
    key: str,
    branch: str,
    started: datetime,
    *,
    result: dict[str, object],
) -> int:
    # A public implement that ended done, reporting no cost. Returns its id.
    run = records.insert(
        records.Run,
        tick_id=1,
        ticket_key=key,
        kind=RunKind.IMPLEMENT,
        branch=branch,
        started_at=db.format_time(started),
        ended_at=db.format_time(ACTIVE[key]),
        status=RunStatus.DONE,
        result_json=json.dumps(result),
        log_path="",
    )
    run_id = db.rowid(run.run(conn))
    log = root.absolute() / workspace.WORKSPACE_STATE_DIR / "runs" / f"{run_id}.log"
    records.update(records.Run).set(log_path=str(log)).where("id = ?", run_id).run(conn)
    return run_id
