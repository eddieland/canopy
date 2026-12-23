"""The run explorer as the API sends it (DESIGN §11): the runs behind a report's figure, from `canopy.core.evidence`."""

from __future__ import annotations

from typing import TYPE_CHECKING

from canopy.core import db, evidence
from canopy.core.vocab import RunKind, RunStatus
from canopy.serve.schema.evidence import ReportRun, ReportRuns, ReportRunsKind, ReportRunsStatus
from canopy.serve.views import run_state, runs_served

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from canopy.core.context import Context
    from canopy.core.evidence import Counted, Filters
    from canopy.serve.backend import Backend


def runs(backend: Backend, ctx: Context, filters: Filters, *, limit: int, offset: int) -> ReportRuns:
    """The runs `filters` match, counted whole, and `limit` of them from the `offset`th, each with what served it.

    Returns:
        The report.
    """
    with db.read_snapshot(ctx.conn):
        found = evidence.find(ctx.conn, filters, backend.clock(), limit=limit, offset=offset)
        served = runs_served(ctx.conn, found.runs)
    counted = found.counted
    return ReportRuns(
        first=None if found.first is None else found.first.isoformat(),
        last=None if found.last is None else found.last.isoformat(),
        total=_runs(counted),
        priced=sum(c.priced for c in counted),
        cost_usd=_cost(counted),
        by_status=[
            ReportRunsStatus(
                status=status.value,
                state=run_state(status),
                failed=of[0].failed,
                runs=_runs(of),
                cost_usd=_cost(of),
            )
            for status in RunStatus
            if (of := [c for c in counted if c.status is status])
        ],
        by_kind=[
            ReportRunsKind(
                kind=kind.value,
                runs=_runs(of),
                failed=_runs(c for c in of if c.failed),
                cost_usd=_cost(of),
            )
            for kind in RunKind
            if (of := [c for c in counted if c.kind is kind])
        ],
        limit=limit,
        offset=offset,
        runs=[
            ReportRun(
                id=r.id,
                ticket_key=r.ticket_key,
                ticket_title=r.ticket_title,
                kind=r.kind.value,
                reasons=_names(r.reasons),
                status=r.status.value,
                state=run_state(r.status),
                repos=_names(r.repos),
                model=r.model,
                models=models,
                started_at=db.parse_time(r.started_at),
                minutes=r.minutes,
                cost_usd=r.cost_usd,
            )
            for r, models in zip(found.runs, served, strict=True)
        ],
    )


def _runs(counted: Iterable[Counted]) -> int:
    return sum(c.runs for c in counted)


# None when none of them reported a cost, which is not a cost of nothing.
def _cost(counted: Sequence[Counted]) -> float | None:
    costs = [c.cost_usd for c in counted if c.cost_usd is not None]
    return sum(costs) if costs else None


def _names(joined: str | None) -> list[str]:
    return [] if joined is None else sorted(joined.split(","))
