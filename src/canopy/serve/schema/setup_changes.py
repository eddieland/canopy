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
        description="What changed: `settings` a tick ran under; `models`, the model a role or a chore asks for; "
        "`definitions`, the snapshot of canopy's agent definitions and prompts that the overseer loaded.",
    ),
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
    """One change of the workspace's setup, and the tick that first ran under it."""

    kind: SetupChangeKind
    """What changed."""
    at: str
    """When that tick started."""
    day: date
    """The local day that was: the one to compare the days around."""
    tick_id: int
    """The tick."""
    settings: list[SettingChange] = []
    """Which settings changed, by key; empty where it is the overseer's own model or snapshot."""
    before: str | None = None
    """The model the overseer had asked for, or the digest of the snapshot it had loaded; None for settings."""
    after: str | None = None
    """The model it asked for from that tick on, or the digest it loaded; None for settings."""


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
