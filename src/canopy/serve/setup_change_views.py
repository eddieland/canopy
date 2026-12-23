"""Changes, as the API sends them (DESIGN §11): the log of them, and the days on each side of one compared."""

from __future__ import annotations

from typing import TYPE_CHECKING

from canopy.serve import setup_changes
from canopy.serve.insight_views import figure_of, span_of
from canopy.serve.schema.setup_changes import ChangesReport, ComparisonReport, SettingChange, SetupChange

if TYPE_CHECKING:
    from collections.abc import Sequence
    from datetime import date

    from canopy.core.context import Context
    from canopy.serve.backend import Backend
    from canopy.serve.setup_changes import Change


def changes_report(backend: Backend, ctx: Context) -> ChangesReport:
    """What changed of the workspace's setup over the log's days, by the backend's clock.

    Returns:
        The report.
    """
    found = setup_changes.log(ctx.conn, backend.clock())
    return ChangesReport(window=span_of(found.window), total=len(found.changes), changes=_listed(found.changes))


def comparison_report(backend: Backend, ctx: Context, at: date | None, days: int) -> ComparisonReport:
    """The `days` days from `at` on against as many before it, or around the newest change with that many days since.

    Returns:
        The report.
    """
    found = setup_changes.comparison(ctx.conn, backend.clock(), at, days)
    return ComparisonReport(
        at=found.at,
        picked=at is not None,
        days=found.days,
        days_after=found.days_after,
        before=span_of(found.before),
        after=span_of(found.after),
        figures=[figure_of(f) for f in found.figures],
        total=len(found.changes),
        changes=_listed(found.changes),
    )


def _listed(found: Sequence[Change]) -> list[SetupChange]:
    return [_change(c) for c in found[: setup_changes.MAX_CHANGES]]


def _change(of: Change) -> SetupChange:
    return SetupChange(
        kind=of.kind.value,
        at=of.at,
        day=of.day,
        tick_id=of.tick_id,
        run_id=of.run_id,
        settings=[SettingChange(key=s.key, before=s.before, after=s.after) for s in of.settings],
        digests=list(of.digests),
        model=of.model,
        served=of.served,
        agents=["overseer" if a == "overseer" else a.value for a in of.agents],
    )
