"""What the operator sees of a check-in, shared by the shell, Attention and the web UI (DESIGN §50)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from canopy.core import records
from canopy.core.items import Item
from canopy.core.vocab import CheckInStatus
from canopy.runs import check_ins

if TYPE_CHECKING:
    import sqlite3

_REASONS: Final = {
    "expired": "The 48-hour window has closed or leaves too little time.",
    "budget": "There is less than a minute of active time or no setup time left.",
    "cost_cap": "A run cost cap rules out check-ins.",
    "unsupported_runtime": "Check-ins require runtime 2 and the default private worker command.",
    "checkpoint_changed": "The saved checkout, branch or base could not be verified.",
    "origin_changed": "The repository's remote changed.",
    "report_changed": "The saved report changed or is missing.",
    "dirty": "The worker left uncommitted changes.",
    "process_left": "A process was still using the slot.",
    "release_failed": "The slot could not be returned.",
    "report_failed": "The report could not be saved.",
    "parent_changed": "The run that asked to return changed.",
    "instruction_changed": "The task has new instructions.",
    "wind_down": "The request came after the warning to finish.",
    "return_limit": "The task has used all its returns.",
    "invalid_request": "The request was incomplete or invalid.",
    "invalid_time": "The requested time was invalid or outside the allowed window.",
    "runtime_error": "The runtime reported an error.",
    "process_failed": "The worker did not exit cleanly.",
    "crashed": "The run could not start or ended unexpectedly.",
    "timeout": "The run ran out of time.",
    "unpushed": "The worker's changes did not reach the remote.",
    "unknown": "The worker left no valid result.",
    "capacity": "All available workers are busy.",
    "disk_low": "Disk space is low.",
    "no_slot": "No slot is free.",
    "repo_missing": "The repository is missing.",
    "model": "The model is unavailable.",
}


def problem(row: records.TaskCheckIn) -> str | None:
    """Return the reason for a hold or refusal, without printing any worker text."""
    if row.status is CheckInStatus.REFUSED:
        blocker = row.blocker or ""
        # The row names the leg that ran. Older journals stored an excess request as bare return_limit.
        another = blocker.startswith(check_ins.NEXT_WAIT) or blocker == "return_limit"
        number = row.number + 1 if another else row.number
        which = {1: "First", 2: "Second", 3: "Third"}[number]
        why = _REASONS.get(blocker.removeprefix(check_ins.NEXT_WAIT), "The run failed.")
        return f"{which} return refused. {why}"
    if row.status is CheckInStatus.PENDING and row.blocker:
        return _REASONS.get(row.blocker, "Waiting for the next tick.")
    return None


def launch(row: records.TaskCheckIn) -> str | None:
    """Return how the child was launched and why, if it got as far as choosing a session."""
    if row.child_id is None:
        return None
    if row.session_note == "continued":
        return "Continued the previous session. The checkout and conversation matched."
    if row.session_note and row.session_note.startswith("fresh ("):
        return f"Started a fresh session {row.session_note.removeprefix('fresh ')}."
    return None


def refusals(conn: sqlite3.Connection) -> list[Item]:
    """Return one item per refusal until a reply or stop. Only a fixed explanation reaches a sink."""
    rows = records.select(records.TaskCheckIn).where("status = ?", CheckInStatus.REFUSED).all(conn)
    found: list[Item] = []
    for row in rows:
        ref = f"task:{row.task_id}"
        detail = f"{problem(row)} Reply to continue with `canopy reply {ref} TEXT`."
        found.append(Item(ref, "check_in_refused", detail, row.changed_at))
    return found
