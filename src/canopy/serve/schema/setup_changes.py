"""The API's types for Changes (DESIGN §11): what changed of the workspace's setup, and the days on each side of one.

Built on `schema.Model`, as every API type is (schema/__init__.py).
"""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from pydantic import Field

from canopy.serve.schema import Model
from canopy.serve.schema.insights import Insight, InsightSpan

type SetupChangeKind = Annotated[
    Literal["settings", "models", "definitions"],
    Field(
        description="What changed: `settings` a tick ran under; `models`, the model a role or a chore asks for, or one "
        "a kind of run had not run on before; `definitions`, a snapshot of canopy's agent definitions and prompts that "
        "a kind of agent had not loaded before.",
    ),
]
type SetupAgent = Annotated[
    Literal["overseer", "implement", "fix-ci", "resume", "split", "plan", "needs-plan", "feedback-plan"],
    Field(description="Whose snapshot or model it is: the overseer's, or a kind of worker or plan run's."),
]


class SettingChange(Model):
    """A setting a tick ran under with another value than the tick before it."""

    key: str
    """Its key, as the config files spell it."""
    before: str | None = None
    """What it was, as text; `unset` for a key with no value, and None where the tick before recorded no such key."""
    after: str | None = None
    """What it became, as text; None where the tick recorded no such key."""


class SetupChange(Model):
    """One change of the workspace's setup, and the tick or run that first carried it."""

    kind: SetupChangeKind
    """What changed."""
    at: str
    """When the tick or run that first carried it started."""
    day: date
    """The local day that was: the one to compare the days around."""
    tick_id: int | None = None
    """The tick that first carried it; None where a run did."""
    run_id: int | None = None
    """The worker or plan run that first carried it; None where a tick did."""
    settings: list[SettingChange] = []
    """Which settings changed, by key; empty where a run or a tick's agent alone shows the change."""
    digests: list[str] = []
    """The definitions snapshots first loaded that day, by digest."""
    model: str | None = None
    """The model first asked for, or first served, that day."""
    served: bool = False
    """Whether `model` only served the runs, which had asked for another or for none."""
    agents: list[SetupAgent] = []
    """The kinds of agent that the snapshots or the model were new to."""


class ChangesReport(Model):
    """What changed of the workspace's setup, the newest first."""

    window: InsightSpan
    """The local days read, today's so far included."""
    total: int
    """How many changes there are."""
    changes: list[SetupChange]
    """The changes, the newest of them where there are more than the server lists."""


class ComparisonReport(Model):
    """The figures of the days before a day against those from it on: what differs, never why."""

    at: date
    """The day the later days start on, itself wholly after."""
    picked: bool
    """Whether the caller picked it; False where it is the newest change with enough days since."""
    days: int
    """How many local days each side is."""
    days_after: int
    """How many of the later side's days have come, today's so far included: fewer than `days` near today."""
    before: InsightSpan
    """The days before it."""
    after: InsightSpan
    """The days from it on."""
    figures: list[Insight]
    """Every figure compared, those that moved first, then those that did not, then those with too few samples."""
    total: int
    """How many changes there are in either window."""
    changes: list[SetupChange]
    """The changes in either window, the newest first, and the newest of them where there are more than are listed."""
