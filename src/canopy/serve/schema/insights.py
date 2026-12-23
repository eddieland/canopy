"""The API's types for What changed (DESIGN §11): the last days' figures against the days before, and what moved.

Built on `schema.Model`, as every API type is (schema/__init__.py).
"""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from pydantic import Field

from canopy.serve.schema import Model
from canopy.serve.schema.evidence import RunReason, WorkerRunKind, WorkerRunStatus

type InsightMetric = Annotated[
    Literal["failed", "resumed", "one_run", "cost_to_land", "time_to_land", "answer_wait", "new_failure"],
    Field(
        description="What a figure is of: the share of runs that `failed`, of those that ended; the share of the "
        "implement and resume runs that were `resumed` work; the share of landed tickets that took `one_run`; the "
        "median `cost_to_land` of a ticket, in US dollars, and its median `time_to_land` from its first worker run, "
        "in hours; the median `answer_wait` of a worker's question for the operator, in hours; and a `new_failure`, "
        "one the harness explained alike in several runs and in none of the days before.",
    ),
]
type InsightVerdict = Annotated[
    Literal["moved", "steady", "thin"],
    Field(
        description="What the comparison may say: `moved`, as surely as the tests ask and by enough to matter; "
        "`steady`, nothing they can tell from chance; `thin`, too few samples on one side or the other.",
    ),
]


class InsightRuns(Model):
    """The worker and plan runs behind a figure, as the run explorer's filters find them.

    By `ids`, or by the other filters over the figure's side's days. Of more runs than one link names, `ids` holds the
    latest, fewer than `total`.
    """

    total: int
    """How many runs there are."""
    ids: list[int] | None = None
    """The runs, by id; None for runs the other filters find."""
    kinds: list[WorkerRunKind] = []
    """Only these kinds; every kind when empty."""
    statuses: list[WorkerRunStatus] = []
    """Only these statuses; every status when empty."""
    reason: RunReason | None = None
    """Only the resumes that ran for it."""


class InsightSide(Model):
    """A figure in one of the two windows."""

    n: int
    """How many samples it is read from: runs, landed tickets, or answered questions."""
    value: float | None = None
    """The share, from 0 to 1, or the median, in the metric's unit; None where `n` is too few to read one from."""
    hits: int | None = None
    """How many of the samples a share, or a new failure, counts; None for a median."""
    counted: InsightRuns | None = None
    """The runs `hits` counts; None with none, and for a median."""
    of: InsightRuns | None = None
    """The runs the samples are, or, for tickets, that worked them; None with none."""


class Insight(Model):
    """One figure in both windows, and what may be said of the difference."""

    metric: InsightMetric
    """What it is of."""
    verdict: InsightVerdict
    """What may be said."""
    kind: WorkerRunKind | None = None
    """The kind of run a `failed` figure is of; None for every worker's."""
    reason: RunReason | None = None
    """The reason a `resumed` figure is of; None for any."""
    status: WorkerRunStatus | None = None
    """How the runs of a new failure ended."""
    note: str | None = None
    """What the harness said of the latest run of a new failure. Text, never HTML."""
    good: bool | None = None
    """Whether it moved the better way; None where it did not move, or neither way is better."""
    score: float
    """Where it ranks among those that moved, the surest first."""
    before: InsightSide
    """The days before."""
    after: InsightSide
    """The window."""


class InsightSpan(Model):
    """A window of whole local days, both ends included."""

    first: date
    """Its first day."""
    last: date
    """Its last day."""


class InsightsReport(Model):
    """What changed: the window's figures against the days before it, those that moved first, the surest first."""

    days: int
    """How many local days the window is, today's so far included."""
    picked: bool
    """Whether the caller picked it; False where it is the shortest with enough samples for most figures."""
    before: InsightSpan
    """The days before it, four times as many."""
    after: InsightSpan
    """The window."""
    figures: list[Insight]
    """Every figure compared, whatever its verdict."""
