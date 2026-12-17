"""The Trials report, as the API sends it (DESIGN §11, §13): a workers' model trial's arms against its control.

The figures are `canopy trial report worker`'s. Reads only.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from canopy.core import db, trials
from canopy.serve.schema.trial_report import (
    TrialConfigured,
    TrialLine,
    TrialNamed,
    TrialsReport,
    TrialsSummary,
    TrialTicket,
)

if TYPE_CHECKING:
    from canopy.core.context import Context


def trials_report(ctx: Context, until: str | None) -> TrialsReport:
    """The workers' trial ending `until`, or the one that drew most recently, each arm against its control.

    Returns:
        The report, with every trial that drew a ticket and the one configured now; no line for a trial that drew
        none.
    """
    listed = trials.listed(ctx.conn)
    named = until or (listed[0].until if listed else None)
    found = trials.report(ctx.conn, named) if named is not None else None
    return TrialsReport(
        until=named,
        trials=[
            TrialNamed(
                until=trial.until,
                tickets=trial.tickets,
                in_arms=trial.in_arms,
                arms=trial.arms,
                first_drawn_at=db.parse_time(trial.first_drawn_at),
                last_drawn_at=db.parse_time(trial.last_drawn_at),
            )
            for trial in listed
        ],
        configured=_configured(ctx),
        too_few_under=trials.TOO_FEW,
        lines=[
            TrialLine(
                size=line.bucket,
                arm=_arm(line.arm),
                tickets=line.tickets,
                runs=line.runs,
                resumes=line.resumes,
                failed=line.failed,
                cost_usd=line.cost_usd,
                uncosted_tickets=line.uncosted,
                too_few=line.too_few,
            )
            for line in (found.lines if found is not None else ())
        ],
        tickets=[
            TrialTicket(
                ticket_key=ticket.key,
                size=ticket.bucket,
                arm=_arm(ticket.arm),
                drawn_at=db.parse_time(ticket.drawn_at),
                runs=ticket.runs,
                resumes=ticket.resumes,
                failed=ticket.failed,
                cost_usd=ticket.cost_usd,
                uncosted=ticket.uncosted,
            )
            for ticket in (found.tickets if found is not None else ())
        ],
    )


def trials_summary(ctx: Context) -> TrialsSummary:
    """The trial that drew most recently, in `trials_report`'s figures for a card.

    Returns:
        Its last day and its tickets, counted from the draws alone, and the trial configured now.
    """
    listed = trials.listed(ctx.conn)
    newest = listed[0] if listed else None
    return TrialsSummary(
        until=newest.until if newest is not None else None,
        trials=len(listed),
        tickets=newest.tickets if newest is not None else 0,
        in_arms=newest.in_arms if newest is not None else 0,
        configured=_configured(ctx),
    )


def _configured(ctx: Context) -> TrialConfigured | None:
    """The workers' trial the config names now, as the API sends it.

    Returns:
        The trial, or None for none.
    """
    trial = ctx.config.runtime.trials.worker
    if trial is None:
        return None
    return TrialConfigured(until=trial.until, arms=list(trial.arms), share=trial.share, ended=trials.past(trial))


def _arm(arm: str) -> str | None:
    """An arm as the API names it.

    Returns:
        Its model, or None for the control.
    """
    return None if arm == trials.CONTROL else arm
