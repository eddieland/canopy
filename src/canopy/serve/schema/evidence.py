"""The API's types for the run explorer (DESIGN §11): the runs behind a report's figure, counted and listed.

Built on `schema.Model`, as every API type is (schema/__init__.py).
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field

from canopy.serve.schema import Model, ModelsServed, RunState

type WorkerRunKind = Annotated[
    Literal["implement", "fix-ci", "resume", "split", "plan", "needs-plan", "feedback-plan"],
    Field(
        description="What a worker or plan run does (DESIGN §8); `fix-ci`, `split`, and `needs-plan` are retired, and "
        "name only old runs.",
    ),
]
type WorkerRunStatus = Annotated[
    Literal["running", "done", "blocked", "failed", "unknown", "unpushed", "crashed", "timeout", "stopped"],
    Field(description="How a worker or plan run ended, as the journal records it, or `running`."),
]
type RunReason = Annotated[
    Literal["ci", "review", "reply", "conflict", "no_pr", "retarget"],
    Field(description="Why a resume ran, as its dispatch named it (DESIGN §8)."),
]
type RunEffort = Annotated[
    Literal["small", "medium", "large"],
    Field(description="How much work a plan is for the worker that follows it, as its planner judged."),
]


class ReportRunsStatus(Model):
    """How many of the matching runs ended in one status, or are running, and what they cost."""

    status: WorkerRunStatus
    """The status."""
    state: RunState
    """The status, grouped as the UI colors it."""
    failed: bool
    """Whether the health report counts the status as failed."""
    runs: int
    """How many of the matching runs are in it."""
    cost_usd: float | None = None
    """What they cost, in US dollars; None when none reported a cost."""


class ReportRunsKind(Model):
    """How many of the matching runs were of one kind, and what they cost."""

    kind: WorkerRunKind
    """The kind."""
    runs: int
    """How many of the matching runs were of it."""
    failed: int
    """How many of those ended in a status the health report counts as failed."""
    cost_usd: float | None = None
    """What they cost, in US dollars; None when none reported a cost."""


class ReportRun(Model):
    """One run that matched."""

    id: int
    """The run's id."""
    ticket_key: str
    """The ticket it worked."""
    ticket_title: str | None = None
    """The ticket's title; None until the overseer names it."""
    kind: WorkerRunKind
    """What it did."""
    reasons: list[str]
    """Why a resume ran, by name; empty for any other run."""
    status: WorkerRunStatus
    """How it ended, or `running`."""
    state: RunState
    """Its status, grouped as the UI colors it."""
    repos: list[str]
    """The repositories it leased a worktree in, by name; empty when the journal records none."""
    model: str | None = None
    """The model canopy asked for, as `provider/model[@variant]`; None for the runtime's default."""
    models: ModelsServed
    """The models that served it, as its session says."""
    started_at: datetime
    """When it started."""
    minutes: float | None = None
    """How long it ran, in minutes, from its start to its end; None while it runs."""
    cost_usd: float | None = None
    """What the agent runtime reported it cost, in US dollars; None when it reported nothing."""


class ReportRuns(Model):
    """The worker and plan runs that pass every filter given: the whole match counted, and one page of it."""

    first: str | None
    """The first local day read, `YYYY-MM-DD`; None when nothing bounds it."""
    last: str | None
    """The last local day read, `YYYY-MM-DD`, included; None when nothing bounds it."""
    total: int
    """How many runs match, on every page."""
    priced: int
    """How many of those reported a cost."""
    cost_usd: float | None
    """What those cost, in US dollars; None when none reported a cost."""
    by_status: list[ReportRunsStatus]
    """The whole match by status, in the statuses' own order; a status no run has is left out."""
    by_kind: list[ReportRunsKind]
    """The whole match by kind, in the kinds' own order; a kind no run has is left out."""
    limit: int
    """The most runs `runs` holds."""
    offset: int
    """How many newer runs were passed over before the first of `runs`."""
    runs: list[ReportRun]
    """One page of the match, the newest run first."""
