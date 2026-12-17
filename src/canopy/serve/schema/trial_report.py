"""The API's types for the Trials report (DESIGN §11, §13): a workers' model trial, its arms against its control.

Read from the draws and the worker runs of the tickets drawn, as `canopy trial report worker` reads them, with the
trial the private config names now beside it. Built on `schema.Model`, as every API type is (schema/__init__.py).
"""

from __future__ import annotations

from datetime import datetime

from canopy.serve.schema import Model


class TrialConfigured(Model):
    """The workers' trial `[runtime.trials.worker]` names now, which draws tickets until its last day."""

    until: str
    """Its last day, which names it, as `YYYY-MM-DD`."""
    arms: list[str]
    """The models tried, each as `provider/model`, then `@variant` when it names one."""
    share: float
    """The share of tickets drawn into an arm, 0 to 1, split evenly across the arms; the rest are the control."""
    ended: bool
    """Whether it is past its last day on the clock of the machine canopy runs on, so it draws no more."""


class TrialNamed(Model):
    """A workers' trial that drew a ticket, named by its last day."""

    until: str
    """Its last day, as `YYYY-MM-DD`, as `canopy trial report worker --until` takes it."""
    tickets: int
    """The tickets it drew."""
    in_arms: int
    """Of those, the tickets drawn into an arm; the rest are its control's."""
    arms: int
    """The arms a ticket was drawn into, the control aside."""
    first_drawn_at: datetime
    """When it drew its first ticket."""
    last_drawn_at: datetime
    """When it drew its newest."""


class TrialLine(Model):
    """One arm's tickets of one plan size, and what their workers' runs came to."""

    size: str
    """The plan size the tickets were drawn within: their planner's effort, `small`, `medium`, or `large`, or
    `unsized` where it gave none."""
    arm: str | None = None
    """The arm's model, as `provider/model`, then `@variant` when it names one; None for the control."""
    tickets: int
    """The tickets drawn into it."""
    runs: int
    """Their worker runs, implements and resumes."""
    resumes: int
    """Of those, the resumes."""
    failed: int
    """Of the runs, those that ended failed, crashed, timed out, unpushed, or unknown."""
    cost_usd: float
    """What the runs cost, in US dollars, those whose cost is not known left out."""
    uncosted_tickets: int
    """The tickets with a run whose cost is not known."""
    too_few: bool
    """Whether it holds too few tickets to read its rates."""


class TrialTicket(Model):
    """A ticket a trial drew, and what its workers' runs came to."""

    ticket_key: str
    """The ticket."""
    size: str
    """The plan size it was drawn within."""
    arm: str | None = None
    """The arm it was drawn into; None for the control."""
    drawn_at: datetime
    """When it was drawn, at its first implement."""
    runs: int
    """Its worker runs, implements and resumes."""
    resumes: int
    """Of those, the resumes."""
    failed: int
    """Of the runs, those that ended failed, crashed, timed out, unpushed, or unknown."""
    cost_usd: float
    """What the runs cost, in US dollars, those whose cost is not known left out."""
    uncosted: bool
    """Whether a run of its has no known cost."""


class TrialsReport(Model):
    """One workers' trial, each arm against the control within each plan size, and the trials there are to read."""

    until: str | None = None
    """The trial reported, by its last day: the one asked for, or the one that drew most recently; None when no ticket
    was ever drawn into a trial."""
    trials: list[TrialNamed]
    """Every trial that drew a ticket, the one that drew most recently first."""
    configured: TrialConfigured | None = None
    """The trial the private config names now; None for none. It may be none of `trials`, before its first draw."""
    too_few_under: int
    """Fewer tickets than this in a line, and its rates are too few to read."""
    lines: list[TrialLine]
    """The sizes small to large, `unsized` last; within each, the control, then its arms by name."""
    tickets: list[TrialTicket]
    """Each ticket the trial drew, the newest draw first."""


class TrialsSummary(Model):
    """The trial that drew most recently, in the figures a card shows: the trials report's, without a run read."""

    until: str | None = None
    """Its last day; None when no ticket was ever drawn into a trial."""
    trials: int
    """How many trials drew a ticket."""
    tickets: int
    """The tickets it drew."""
    in_arms: int
    """Of those, the tickets drawn into an arm."""
    configured: TrialConfigured | None = None
    """The trial the private config names now; None for none."""
