"""What changed, as the API sends it (DESIGN §11): the last days' figures against the days before."""

from __future__ import annotations

from typing import TYPE_CHECKING

from canopy.core.evidence import MAX_IDS
from canopy.serve import insights
from canopy.serve.schema.insights import Insight, InsightRuns, InsightSide, InsightSpan, InsightsReport

if TYPE_CHECKING:
    from canopy.core.context import Context
    from canopy.serve.backend import Backend
    from canopy.serve.insights import Behind, Figure, Side, Span


def insights_report(backend: Backend, ctx: Context, days: int | None) -> InsightsReport:
    """The last `days` local days, by the backend's clock, against the days before, or the shortest window that says.

    Returns:
        The report.
    """
    found = insights.changes(ctx.conn, backend.clock(), days)
    return InsightsReport(
        days=found.days,
        picked=days is not None,
        before=span_of(found.before),
        after=span_of(found.after),
        figures=[figure_of(f) for f in found.figures],
    )


def span_of(of: Span) -> InsightSpan:
    """A window, as the API sends it.

    Returns:
        Its first and last day.
    """
    return InsightSpan(first=of.first, last=of.last)


def figure_of(of: Figure) -> Insight:
    """A figure in both windows, as the API sends it.

    Returns:
        The figure, each of its sides naming at most `MAX_IDS` runs.
    """
    return Insight(
        metric=of.metric.value,
        verdict=of.verdict.value,
        kind=None if of.kind is None else of.kind.value,
        reason=None if of.reason is None else of.reason.value,
        status=None if of.status is None else of.status.value,
        note=of.note,
        good=of.good,
        score=of.score,
        before=_side(of.before),
        after=_side(of.after),
    )


def _side(of: Side) -> InsightSide:
    return InsightSide(n=of.n, value=of.value, hits=of.hits, counted=_runs(of.counted), of=_runs(of.of))


def _runs(behind: Behind | None) -> InsightRuns | None:
    if behind is None:
        return None
    return InsightRuns(
        total=behind.total,
        ids=None if behind.ids is None else list(behind.ids[-MAX_IDS:]),
        kinds=[k.value for k in behind.kinds],
        statuses=[s.value for s in behind.statuses],
        reason=None if behind.reason is None else behind.reason.value,
    )
