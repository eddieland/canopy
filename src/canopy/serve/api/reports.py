"""The reports (DESIGN §11, §42): what each local calendar month cost, in dollars and tokens, and what it got done.

And how worker runs answered each repository's checklist over the last days, how the last days' runs ended, as
`canopy health` reads them, what CI did on the PRs canopy observed, where their review feedback came from, how plans
were approved, how each connector's runs ended, which skills, MCP servers, and tools the agents were offered and
used, and a workers' model trial's arms against its control. Reads only.

Each report but the month's has a summary beside it, `/summary` under its path: the figures the Reports page's card
for it shows, read without the report's lists or the window before, so the page's cards read little.

The heaviest, by month, CI, and connectors, go through `Backend.heavy_read`: a request for one already computing with
the same window waits for its result, and only a few compute at once. A summary computes under a key of its own, so it
never waits for, or gives back, a whole report.
"""

from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING, Annotated, Final

from fastapi import APIRouter, HTTPException, Query
from pydantic import AfterValidator

from canopy.core import config, evidence
from canopy.core import spend as spending
from canopy.core.vocab import PlanEffort, ResumeReason, RunKind, RunStatus
from canopy.serve import (
    checklist_views,
    evidence_views,
    insight_views,
    insights,
    monthly,
    report_views,
    setup_change_views,
    setup_changes,
    trial_views,
)
from canopy.serve.api.deps import BackendDep
from canopy.serve.schema.checklist import ChecklistCounts, ChecklistSummary
from canopy.serve.schema.ci import CiReport, CiSummary
from canopy.serve.schema.connector_report import ConnectorsReport, ConnectorsSummary
from canopy.serve.schema.evidence import ReportRuns, RunEffort, RunReason
from canopy.serve.schema.health import HealthReport, HealthSummary
from canopy.serve.schema.insights import InsightsReport
from canopy.serve.schema.plan_report import PlansReport, PlansSummary
from canopy.serve.schema.reports import MonthlyReport
from canopy.serve.schema.review_report import ReviewsReport, ReviewsSummary
from canopy.serve.schema.setup_changes import ChangesReport, ComparisonReport
from canopy.serve.schema.skill_report import SkillsReport, SkillsSummary
from canopy.serve.schema.tool_report import ToolsReport, ToolsSummary
from canopy.serve.schema.trial_report import TrialsReport, TrialsSummary

if TYPE_CHECKING:
    from collections.abc import Callable, Collection

TAG: Final = "reports"
#: The days the run explorer reads between: no journal is older, and the day after the last is still a day.
_FIRST_DAY: Final = date(2000, 1, 1)
_LAST_DAY: Final = date(2999, 12, 31)
#: A comma-separated list of a vocabulary's values, each any number of times.
_KINDS: Final = "|".join(RunKind)
_STATUSES: Final = "|".join(RunStatus)


def _at_most(count: int) -> Callable[[str | None], str | None]:
    def checked(listed: str | None) -> str | None:
        if listed is not None and listed.count(",") >= count:
            msg = f"names more than {count}"
            raise ValueError(msg)
        return listed

    return checked


def _one_of(windows: Collection[int]) -> Callable[[int | None], int | None]:
    def checked(days: int | None) -> int | None:
        if days is not None and days not in windows:
            msg = f"is not one of {', '.join(map(str, windows))}"
            raise ValueError(msg)
        return days

    return checked


router = APIRouter(tags=[TAG])


@router.get("/reports/monthly", operation_id="getMonthlyReport", summary="Get the report by month")
def monthly_report(
    backend: BackendDep,
    months: Annotated[
        int,
        Query(
            ge=1,
            le=monthly.MAX_MONTHS,
            description=(
                f"How many local calendar months to read, the current one so far included: 1 to {monthly.MAX_MONTHS}."
            ),
        ),
    ] = monthly.DEFAULT_MONTHS,
) -> MonthlyReport:
    """What each month cost by kind and by model, its tokens, and the tickets it landed with what each took."""
    return backend.heavy_read(("monthly_report", months), lambda ctx: report_views.monthly_report(backend, ctx, months))


@router.get("/reports/checklist", operation_id="getChecklistCounts", summary="Get the checklist's counts")
def checklist_counts(
    backend: BackendDep,
    days: Annotated[
        int,
        Query(
            ge=1,
            le=spending.MAX_DAYS,
            description=f"How many local days to read, today's so far included: 1 to {spending.MAX_DAYS}.",
        ),
    ] = spending.DEFAULT_DAYS,
    repo: Annotated[
        str | None,
        Query(
            max_length=64,
            pattern=f"^{config.REPO_NAME_RE.pattern}$",
            description="A repository's name: count only its list.",
        ),
    ] = None,
) -> ChecklistCounts:
    """How the worker runs that started in the window answered each item of their repositories' lists.

    As `canopy checklist` counts them: per repository and item, the runs reminded, then each answer, with the newest
    runs behind its `held` and `fixed` answers, each held one's reason the worker's text on a line. Then the same
    counts per item and local ISO week of the window.
    """
    with backend.open() as ctx:
        return checklist_views.checklist_counts(backend, ctx, days, repo=repo)


@router.get(
    "/reports/checklist/summary",
    operation_id="getChecklistSummary",
    summary="Get the checklist's figures for a card",
)
def checklist_summary(
    backend: BackendDep,
    days: Annotated[
        int,
        Query(
            ge=1,
            le=spending.MAX_DAYS,
            description=f"How many local days to read, today's so far included: 1 to {spending.MAX_DAYS}.",
        ),
    ] = spending.DEFAULT_DAYS,
) -> ChecklistSummary:
    """How many items the window's runs answered, in how many repositories, and how often they held one, and no more."""
    with backend.open() as ctx:
        return checklist_views.checklist_summary(backend, ctx, days)


@router.get("/reports/health", operation_id="getHealthReport", summary="Get how the last days' runs ended")
def health_report(
    backend: BackendDep,
    days: Annotated[
        int,
        Query(
            ge=1,
            le=spending.MAX_DAYS,
            description=f"How many local days to read, today's so far included: 1 to {spending.MAX_DAYS}.",
        ),
    ] = spending.DEFAULT_DAYS,
) -> HealthReport:
    """Each kind's runs by how they ended, the newest failures, what the guards refused, and each day's failures."""
    with backend.open() as ctx:
        return report_views.health_report(backend, ctx, days)


@router.get(
    "/reports/health/summary",
    operation_id="getHealthSummary",
    summary="Get the health report's figures for a card",
)
def health_summary(
    backend: BackendDep,
    days: Annotated[
        int,
        Query(
            ge=1,
            le=spending.MAX_DAYS,
            description=f"How many local days to read, today's so far included: 1 to {spending.MAX_DAYS}.",
        ),
    ] = spending.DEFAULT_DAYS,
) -> HealthSummary:
    """How many runs ended and failed each day, as the health report counts them, and nothing more."""
    with backend.open() as ctx:
        return report_views.health_summary(backend, ctx, days)


@router.get("/reports/ci", operation_id="getCiReport", summary="Get what CI did over the last days")
def ci_report(
    backend: BackendDep,
    days: Annotated[
        int,
        Query(
            ge=1,
            le=spending.MAX_DAYS,
            description=f"How many local days to read, today's so far included: 1 to {spending.MAX_DAYS}.",
        ),
    ] = spending.DEFAULT_DAYS,
) -> CiReport:
    """Each check's red runs and how often a new head fixed it, each day's, the fixes and kicks, and the cooldown."""
    return backend.heavy_read(("ci_report", days), lambda ctx: report_views.ci_report(backend, ctx, days))


@router.get("/reports/ci/summary", operation_id="getCiSummary", summary="Get the CI report's figures for a card")
def ci_summary(
    backend: BackendDep,
    days: Annotated[
        int,
        Query(
            ge=1,
            le=spending.MAX_DAYS,
            description=f"How many local days to read, today's so far included: 1 to {spending.MAX_DAYS}.",
        ),
    ] = spending.DEFAULT_DAYS,
) -> CiSummary:
    """The CI report's heads, their share green first time, its kicks counted, and each day's red runs alone."""
    return backend.heavy_read(("ci_summary", days), lambda ctx: report_views.ci_summary(backend, ctx, days))


@router.get("/reports/reviews", operation_id="getReviewsReport", summary="Get who reviewed over the last days")
def reviews_report(
    backend: BackendDep,
    days: Annotated[
        int,
        Query(
            ge=1,
            le=spending.MAX_DAYS,
            description=f"How many local days to read, today's so far included: 1 to {spending.MAX_DAYS}.",
        ),
    ] = spending.DEFAULT_DAYS,
) -> ReviewsReport:
    """Who reviewed the PRs canopy tracked, how soon first reviews came, the feedback rounds, and canopy's reviewer."""
    with backend.open() as ctx:
        return report_views.reviews_report(backend, ctx, days)


@router.get(
    "/reports/reviews/summary",
    operation_id="getReviewsSummary",
    summary="Get the reviews report's figures for a card",
)
def reviews_summary(
    backend: BackendDep,
    days: Annotated[
        int,
        Query(
            ge=1,
            le=spending.MAX_DAYS,
            description=f"How many local days to read, today's so far included: 1 to {spending.MAX_DAYS}.",
        ),
    ] = spending.DEFAULT_DAYS,
) -> ReviewsSummary:
    """The reviews report's reviews, PRs counted, median first review, and each day's first reviews alone."""
    with backend.open() as ctx:
        return report_views.reviews_summary(backend, ctx, days)


@router.get("/reports/plans", operation_id="getPlansReport", summary="Get how the last days' plans were approved")
def plans_report(
    backend: BackendDep,
    days: Annotated[
        int,
        Query(
            ge=1,
            le=spending.MAX_DAYS,
            description=f"How many local days to read, today's so far included: 1 to {spending.MAX_DAYS}.",
        ),
    ] = spending.DEFAULT_DAYS,
) -> PlansReport:
    """Each plan written in the window, how it was approved and how long that took, and the resumes its ticket needed.

    Split by the level of `policy.planner_may_approve` each plan's run was offered, and by who approved it.
    """
    with backend.open() as ctx:
        return report_views.plans_report(backend, ctx, days)


@router.get(
    "/reports/plans/summary",
    operation_id="getPlansSummary",
    summary="Get the plans report's figures for a card",
)
def plans_summary(
    backend: BackendDep,
    days: Annotated[
        int,
        Query(
            ge=1,
            le=spending.MAX_DAYS,
            description=f"How many local days to read, today's so far included: 1 to {spending.MAX_DAYS}.",
        ),
    ] = spending.DEFAULT_DAYS,
) -> PlansSummary:
    """The plans report's plans counted, its groups, and how the plans went, and nothing more."""
    with backend.open() as ctx:
        return report_views.plans_summary(backend, ctx, days)


@router.get(
    "/reports/connectors",
    operation_id="getConnectorsReport",
    summary="Get how the sources' runs ended over the last days",
)
def connectors_report(
    backend: BackendDep,
    days: Annotated[
        int,
        Query(
            ge=1,
            le=spending.MAX_DAYS,
            description=f"How many local days to read, today's so far included: 1 to {spending.MAX_DAYS}.",
        ),
    ] = spending.DEFAULT_DAYS,
) -> ConnectorsReport:
    """Each source now, its runs by how they ended and how long they took, each day's short ones, and refused lines.

    A tick's runs and the loop's polls between ticks both count; only a tick's raises `connector_failed`.
    """
    return backend.heavy_read(
        ("connectors_report", days),
        lambda ctx: report_views.connectors_report(backend, ctx, days),
    )


@router.get(
    "/reports/connectors/summary",
    operation_id="getConnectorsSummary",
    summary="Get the connectors report's figures for a card",
)
def connectors_summary(
    backend: BackendDep,
    days: Annotated[
        int,
        Query(
            ge=1,
            le=spending.MAX_DAYS,
            description=f"How many local days to read, today's so far included: 1 to {spending.MAX_DAYS}.",
        ),
    ] = spending.DEFAULT_DAYS,
) -> ConnectorsSummary:
    """Each source now, its runs over the window, and each day's short runs, as the connectors report has them."""
    return backend.heavy_read(
        ("connectors_summary", days),
        lambda ctx: report_views.connectors_summary(backend, ctx, days),
    )


@router.get(
    "/reports/skills",
    operation_id="getSkillsReport",
    summary="Get which skills the last days' agent runs were offered and loaded",
)
def skills_report(
    backend: BackendDep,
    days: Annotated[
        int,
        Query(
            ge=1,
            le=spending.MAX_DAYS,
            description=f"How many local days to read, today's so far included: 1 to {spending.MAX_DAYS}.",
        ),
    ] = spending.DEFAULT_DAYS,
) -> SkillsReport:
    """Each skill a run was offered or loaded, by agent, and what its front matter added to the runs' model calls.

    Read from the journal alone: it starts no runtime. Every count of tokens is an estimate, characters over 4, and a
    cost is counted only over the runs whose offer recorded the descriptions' lengths and whose session is read.
    """
    with backend.open() as ctx:
        return report_views.skills_report(backend, ctx, days)


@router.get(
    "/reports/skills/summary",
    operation_id="getSkillsSummary",
    summary="Get the skills report's figures for a card",
)
def skills_summary(
    backend: BackendDep,
    days: Annotated[
        int,
        Query(
            ge=1,
            le=spending.MAX_DAYS,
            description=f"How many local days to read, today's so far included: 1 to {spending.MAX_DAYS}.",
        ),
    ] = spending.DEFAULT_DAYS,
) -> SkillsSummary:
    """The skills report's headline counts, and what front matter added to a call, and nothing more."""
    with backend.open() as ctx:
        return report_views.skills_summary(backend, ctx, days)


@router.get(
    "/reports/tools",
    operation_id="getToolsReport",
    summary="Get which MCP servers and tools the last days' agent runs were offered and called",
)
def tools_report(
    backend: BackendDep,
    days: Annotated[
        int,
        Query(
            ge=1,
            le=spending.MAX_DAYS,
            description=f"How many local days to read, today's so far included: 1 to {spending.MAX_DAYS}.",
        ),
    ] = spending.DEFAULT_DAYS,
) -> ToolsReport:
    """Each MCP server and tool a run was offered or called, by agent, with its calls and what they returned.

    Read from the journal alone: it starts no runtime. A server's tools are in no offer by name, so one is listed once
    a run calls it. Every count of tokens is an estimate, characters over 4; none is a definition's cost, which is not
    recorded.
    """
    with backend.open() as ctx:
        return report_views.tools_report(backend, ctx, days)


@router.get(
    "/reports/tools/summary",
    operation_id="getToolsSummary",
    summary="Get the tools report's figures for a card",
)
def tools_summary(
    backend: BackendDep,
    days: Annotated[
        int,
        Query(
            ge=1,
            le=spending.MAX_DAYS,
            description=f"How many local days to read, today's so far included: 1 to {spending.MAX_DAYS}.",
        ),
    ] = spending.DEFAULT_DAYS,
) -> ToolsSummary:
    """The tools report's servers and tools offered, those never called, and its calls and failures alone."""
    with backend.open() as ctx:
        return report_views.tools_summary(backend, ctx, days)


@router.get(
    "/reports/trials",
    operation_id="getTrialsReport",
    summary="Get a workers' model trial, each arm against its control",
)
def trials_report(
    backend: BackendDep,
    until: Annotated[
        str | None,
        Query(
            pattern=r"^\d{4}-\d{2}-\d{2}$",
            description="The trial to report, by its last day; the one that drew most recently when not given.",
        ),
    ] = None,
) -> TrialsReport:
    """A trial's tickets by plan size and arm, with their worker runs, resumes, failed runs, and cost, and each ticket.

    As `canopy trial report worker` reads it: each arm is read against the control of its size, and a line with too
    few tickets says so. With it, every trial that drew a ticket, and the one the private config names now. A day no
    trial ended on reports no line.
    """
    with backend.open() as ctx:
        return trial_views.trials_report(ctx, until)


@router.get(
    "/reports/trials/summary",
    operation_id="getTrialsSummary",
    summary="Get the trials report's figures for a card",
)
def trials_summary(backend: BackendDep) -> TrialsSummary:
    """The trial that drew most recently, its tickets counted, and the trial configured now, and no run read."""
    with backend.open() as ctx:
        return trial_views.trials_summary(ctx)


@router.get("/reports/runs", operation_id="getReportRuns", summary="Get the runs behind a figure")
def report_runs(
    backend: BackendDep,
    *,
    ids: Annotated[
        str | None,
        Query(
            pattern=r"^\d{1,18}(,\d{1,18})*$",
            description=f"Only these runs: worker or plan run ids, comma-separated, {evidence.MAX_IDS} at most.",
        ),
        AfterValidator(_at_most(evidence.MAX_IDS)),
    ] = None,
    tickets: Annotated[
        str | None,
        Query(
            pattern=r"^[^,]+(,[^,]+)*$",
            description=f"Only runs of these tickets: keys, comma-separated, {evidence.MAX_TICKETS} at most.",
        ),
        AfterValidator(_at_most(evidence.MAX_TICKETS)),
    ] = None,
    first: Annotated[
        date | None,
        Query(
            alias="from",
            ge=_FIRST_DAY,
            le=_LAST_DAY,
            description="Only runs that started on this local day or after it. With no `ids`, `tickets`, or `from`, "
            f"the {evidence.DEFAULT_DAYS} days ending with `to`, or with today.",
        ),
    ] = None,
    last: Annotated[
        date | None,
        Query(
            alias="to",
            ge=_FIRST_DAY,
            le=_LAST_DAY,
            description="Only runs that started on this local day or before it. One before `from` matches no run.",
        ),
    ] = None,
    kind: Annotated[
        str | None,
        Query(
            pattern=rf"^({_KINDS})(,({_KINDS}))*$",
            max_length=200,
            description="Only runs of these kinds, comma-separated.",
        ),
    ] = None,
    status: Annotated[
        str | None,
        Query(
            pattern=rf"^({_STATUSES})(,({_STATUSES}))*$",
            max_length=200,
            description="Only runs in these statuses, comma-separated: how each ended, or `running`.",
        ),
    ] = None,
    repo: Annotated[
        str | None,
        Query(min_length=1, max_length=200, description="Only runs that leased a worktree in this repository."),
    ] = None,
    model: Annotated[
        str | None,
        Query(
            min_length=1,
            max_length=300,
            description="Only runs this model served, as their sessions say, as `provider/model`; while a session "
            "names none, runs that asked for exactly it.",
        ),
    ] = None,
    reason: Annotated[
        RunReason | None,
        Query(description="Only resumes that ran for this reason; for `ci`, the retired `fix-ci` runs too."),
    ] = None,
    effort: Annotated[
        RunEffort | None,
        Query(description="Only runs that followed, or wrote, a plan its planner judged to be this much work."),
    ] = None,
    limit: Annotated[
        int,
        Query(ge=1, le=evidence.MAX_LISTED, description="How many runs to list at most, newest first."),
    ] = evidence.LISTED,
    offset: Annotated[
        int,
        Query(ge=0, le=10_000_000, description="How many of the newest matching runs to pass over first."),
    ] = 0,
) -> ReportRuns:
    """Every worker and plan run that passes every filter given, counted by status and by kind, and one page of them.

    What a report's figure opens: the same filters the figure counted by, so `total` equals it. A tick's, a chore's, a
    review's, and a task's runs are not among them.
    """
    filters = evidence.Filters(
        ids=tuple(int(i) for i in _each(ids)),
        tickets=_each(tickets),
        first=first,
        last=last,
        kinds=tuple(RunKind(k) for k in _each(kind)),
        statuses=tuple(RunStatus(s) for s in _each(status)),
        repo=repo,
        model=model,
        reason=None if reason is None else ResumeReason(reason),
        effort=None if effort is None else PlanEffort(effort),
    )
    return backend.heavy_read(
        ("report_runs", filters, limit, offset),
        lambda ctx: evidence_views.runs(backend, ctx, filters, limit=limit, offset=offset),
    )


@router.get("/reports/insights", operation_id="getReportInsights", summary="Get what changed")
def report_insights(
    backend: BackendDep,
    days: Annotated[
        int | None,
        Query(
            json_schema_extra={"enum": list(insights.WINDOWS)},
            description="How many local days to compare, today's so far included, with four times as many before them: "
            "7, 14, or 30. When not given, the shortest in which most figures have enough samples to say anything of.",
        ),
        AfterValidator(_one_of(insights.WINDOWS)),
    ] = None,
) -> InsightsReport:
    """The last days' failures, resumes, landed tickets, and waits against the days before, each tested for a change.

    A figure counts what another report counts, over whole local days, and `moved` only when its difference passes a
    test every figure shares, so a quiet window says nothing moved. Each side names the runs it was read from.
    """
    return backend.heavy_read(("insights", days), lambda ctx: insight_views.insights_report(backend, ctx, days))


@router.get("/reports/changes", operation_id="getReportChanges", summary="Get the log of changes")
def report_changes(backend: BackendDep) -> ChangesReport:
    """What changed of the workspace's setup over the last year: settings, models, and definitions, the newest first.

    Each names the tick or run that first carried it. A setting is one of those `canopy config show` lists, or a
    model: the journal records no text, command, or path of the config, so no change to one is here.
    """
    return backend.heavy_read(("changes",), lambda ctx: setup_change_views.changes_report(backend, ctx))


@router.get(
    "/reports/compare",
    operation_id="getReportComparison",
    summary="Compare the days before and after a day",
)
def report_comparison(
    backend: BackendDep,
    at: Annotated[
        date | None,
        Query(
            ge=_FIRST_DAY,
            le=_LAST_DAY,
            description="The local day the later days start on, itself wholly after, today at the latest. When not "
            "given, the newest day something changed with `days` days since, or the first of the last `days` days.",
        ),
    ] = None,
    days: Annotated[
        int,
        Query(
            json_schema_extra={"enum": list(setup_changes.WINDOWS)},
            description="How many local days to read on each side: 7, 14, or 30.",
        ),
        AfterValidator(_one_of(setup_changes.WINDOWS)),
    ] = setup_changes.DEFAULT_DAYS,
) -> ComparisonReport:
    """The figures of What changed for the days from a day on, against as many before it, each tested for a change.

    It says what differs, never why: the other changes in either window are listed with it. Each side names the runs
    it was read from.

    Raises:
        HTTPException: 422 when `at` is after today, which has no days to compare.
    """
    if at is not None and at > backend.clock().astimezone().date():
        raise HTTPException(status_code=422, detail="at must be today or before")
    return backend.heavy_read(
        ("compare", at, days),
        lambda ctx: setup_change_views.comparison_report(backend, ctx, at, days),
    )


# The values a comma-separated parameter names, each once, in order: tuples, so the filters they make are hashable.
def _each(listed: str | None) -> tuple[str, ...]:
    return () if listed is None else tuple(dict.fromkeys(listed.split(",")))
