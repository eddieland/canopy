"""The workers' model trial the mock journal drew tickets into (DESIGN §13), for `python -m canopy.serve --mock`.

One trial, ending the month of T0, drew three tickets at their first implement, each within its approved plan's size:
ABC-103 into its arm, so its implement, run 38, asked for the arm's model, the runtime's default at a variant of its
own, and the merged ABC-085 and ABC-091 into the control, whose implements ran on the runtime's default as they would
have without the trial. Once ABC-091 had merged, the operator set its workers' model, which takes it off the control
though the report still counts it. The config names no trial: a ticket keeps its draw for its life, and the page shows
it whether or not the trial is still configured.
"""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING, Final

from canopy.core import db, plans, records, trials
from canopy.core.vocab import OverrideKind
from canopy.serve.mock import history

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Callable

#: The trial's last day, which names it.
UNTIL: Final = "2026-10-31"
#: The model of its one arm: the model the mock's sessions say served run 38, at a variant the control's default lacks.
ARM: Final = "anthropic/claude-sonnet-4-5@high"
#: The model the operator set for ABC-091's workers after its draw.
OVERRIDE: Final = "anthropic/claude-opus-4-1"


def seed(conn: sqlite3.Connection, at: Callable[[int], str]) -> None:
    """Draw ABC-103 into the trial's arm and ABC-085 and ABC-091 into its control, and override ABC-091's workers."""
    merged = {t.key: t for t in history.TICKETS}["ABC-091"]
    draws = (
        # ticket, size, arm, when its implement started
        ("ABC-103", "small", ARM, at(-150)),
        ("ABC-085", "medium", None, at(-20_280)),
        ("ABC-091", "large", None, db.format_time(merged.started)),
    )
    for key, bucket, arm, drawn_at in draws:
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
            drawn_at=drawn_at,
        ).run(conn)
    records.insert(
        records.TicketOverride,
        ticket_key="ABC-091",
        agent="worker",
        kind=OverrideKind.MODEL,
        value=OVERRIDE,
        channel="web",
        set_at=db.format_time(merged.done_at + timedelta(days=1)),
    ).run(conn)
    records.update(records.Run).set(model=ARM).where("id = 38").run(conn)
