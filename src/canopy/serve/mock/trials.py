"""The workers' model trial the mock journal drew tickets into (DESIGN §13), for `python -m canopy.serve --mock`.

One trial, ending the month of T0, drew two tickets at their first implement, each within its approved plan's size:
ABC-103 into its arm, so its implement, run 38, asked for the arm's model, and the merged ABC-085 into the control,
whose implement ran on the runtime's default as it would have without the trial. The config names no trial: a ticket
keeps its draw for its life, and the page shows it whether or not the trial is still configured.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from canopy.core import plans, records, trials

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Callable

#: The trial's last day, which names it.
UNTIL: Final = "2026-10-31"
#: The model of its one arm: the one the mock's sessions say served run 38.
ARM: Final = "anthropic/claude-sonnet-4-5"


def seed(conn: sqlite3.Connection, at: Callable[[int], str]) -> None:
    """Draw ABC-103 into the trial's arm and ABC-085 into its control, and have ABC-103's implement ask for the arm."""
    draws = (
        # ticket, size, arm, minutes from T0 its implement started
        ("ABC-103", "small", ARM, -150),
        ("ABC-085", "medium", None, -20_280),
    )
    for key, bucket, arm, minutes in draws:
        approved = plans.approved_of(conn, key)
        assert approved is not None, f"{key} is drawn by its approved plan"  # noqa: S101  (a fixture's own check)
        records.insert(
            records.TrialDraw,
            ticket_key=key,
            agent=trials.WORKER,
            until=UNTIL,
            bucket=bucket,
            arm=arm,
            plan_id=approved.id,
            drawn_at=at(minutes),
        ).run(conn)
    records.update(records.Run).set(model=ARM).where("id = 38").run(conn)
