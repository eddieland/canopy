"""The reports, as the API sends them (DESIGN §11), by the backend's clock.

What each local calendar month cost and got done, how the last days' runs ended, as `canopy health` reads them, what
CI did on the PRs canopy observed, where their review feedback came from, how plans were approved, how each
connector's runs ended, and which skills, MCP servers, and tools the agents were offered and used.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import starmap
from typing import TYPE_CHECKING, Final, Literal, assert_never, cast

from canopy.core import (
    ci,
    connector_runs,
    db,
    health,
    plan_metrics,
    plan_report,
    review_report,
    runtime_sessions,
    skill_report,
    spend,
    tool_report,
)
from canopy.core.config import CANOPY_REVIEWER
from canopy.core.vocab import ConnectorRunStatus, SourceKind
from canopy.serve import monthly
from canopy.serve.schema.ci import (
    CiCheck,
    CiDay,
    CiFix,
    CiFixedCheck,
    CiKick,
    CiKickedPullRequest,
    CiPrevious,
    CiPullRequest,
    CiReport,
    CiSummary,
    CiSummaryDay,
)
from canopy.serve.schema.connector_report import (
    ConnectorKind,
    ConnectorsDay,
    ConnectorsPrevious,
    ConnectorsRefusal,
    ConnectorsReport,
    ConnectorsRun,
    ConnectorsSource,
    ConnectorsSourceRuns,
    ConnectorsSummary,
    ConnectorStatus,
)
from canopy.serve.schema.health import (
    HealthAsk,
    HealthBins,
    HealthCause,
    HealthCounts,
    HealthDay,
    HealthDuration,
    HealthFailure,
    HealthOutcome,
    HealthPrevious,
    HealthRefusal,
    HealthReport,
    HealthSummary,
)
from canopy.serve.schema.plan_report import (
    PlanLevel,
    PlanMetrics,
    PlanOutcome,
    PlansGroup,
    PlansLength,
    PlansReport,
    PlansRow,
    PlansSummary,
)
from canopy.serve.schema.reports import (
    MonthlyReport,
    ReportKind,
    ReportModel,
    ReportMonth,
    ReportOutside,
    ReportTicket,
    ReportTokens,
)
from canopy.serve.schema.review_report import (
    ReviewsActivity,
    ReviewsDay,
    ReviewsDismissals,
    ReviewsDrafts,
    ReviewsEffort,
    ReviewsPrevious,
    ReviewsPullRequest,
    ReviewsReport,
    ReviewsReviewer,
    ReviewsRound,
    ReviewsRunCount,
    ReviewsSummary,
    ReviewsTurnaround,
)
from canopy.serve.schema.skill_report import (
    SkillsAgent,
    SkillsPrevious,
    SkillsReport,
    SkillsSkill,
    SkillsSummary,
    SkillsUse,
)
from canopy.serve.schema.spend import SpendUnpriced
from canopy.serve.schema.tool_report import ToolsAgent, ToolsPrevious, ToolsReport, ToolsRow, ToolsSummary, ToolsUse

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from datetime import datetime, timedelta

    from canopy.core import records
    from canopy.core.context import Context
    from canopy.core.vocab import PlannerApproval
    from canopy.serve.backend import Backend


#: How `canopy health` names a task's run's subject: its task's id after it.
_TASK: Final = "task:"
#: The guard whose refusals the CI page shows: a `resume` for `ci` alone held until its checks had time to run again.
_COOLDOWN: Final = "cooldown"


def monthly_report(backend: Backend, ctx: Context, months: int) -> MonthlyReport:
    """The last `months` local calendar months, the current one so far included, by the backend's clock.

    A month that has ended is served as the backend kept it while nothing it was read from changed
    (`closed_months`); the rest are read, and those that have ended kept.

    Returns:
        Each month, oldest first.
    """
    now = backend.clock()
    asked = monthly.spans(now, months)
    ended = [s for s in asked if db.parse_time(s.until) <= now]
    kept = backend.closed_months
    at = backend.monotonic()
    with db.read_snapshot(ctx.conn):
        stamps = monthly.stamps(ctx.conn, ended)
        served = {s.month: m for s in ended if (m := kept.get(ctx, s, stamps[s.month], at)) is not None}
        found = monthly.months_of(ctx.conn, [s for s in asked if s.month not in served], state_dir=ctx.state_dir)
        read = runtime_sessions.last_read(ctx.conn)
        # Each month over the day pages' own reads, so a month and its days agree by construction.
        rows = {m.month: m for m in starmap(_month, zip(found, _figures(ctx, found), strict=True))}
    for span in ended:
        if span.month in rows:
            kept.keep(ctx, span, stamps[span.month], at, rows[span.month])
    rows.update(served)
    return MonthlyReport(
        months=[rows[s.month] for s in asked],
        sessions_read_at=db.parse_time(read.read_at) if read is not None else None,
    )


def health_report(backend: Backend, ctx: Context, days: int) -> HealthReport:
    """How the runs of the last `days` local days ended, by the backend's clock, as `canopy health` reads them.

    Returns:
        The report, with each day's ended and failed runs and how many runs reported no cost.
    """
    now = backend.clock()
    # One snapshot, so a run ending between two of the reads is in all of them or none.
    with db.read_snapshot(ctx.conn):
        found = health.report(ctx.conn, now, days)
        per_day = health.by_day(ctx.conn, now, days)
        durations = health.durations(ctx.conn, now, days, ctx.config)
        unpriced = spend.unpriced(ctx.conn, found.since, found.until)
        before = health.between(ctx.conn, *spend.window_before(found.since, days))
    return HealthReport(
        days=found.days,
        since=db.parse_time(found.since),
        until=db.parse_time(found.until),
        outcomes=[
            HealthOutcome(kind=o.kind, what=o.what, status=o.status, failed=o.failed, runs=o.runs, cost_usd=o.cost_usd)
            for o in found.outcomes
        ],
        failures=[_failure(f) for f in found.failures],
        refusals=[_refusal(r) for r in found.refusals],
        causes=[
            HealthCause(note=c.note, runs=c.runs, kinds=list(c.kinds), latest=_failure(c.latest)) for c in found.causes
        ],
        per_day=[
            HealthDay(day=d.day, start=db.parse_time(d.start), ended=_counts(d.ended), failed=_counts(d.failed))
            for d in per_day
        ],
        unpriced=[SpendUnpriced(kind=u.kind, runs=u.runs, unpriced=u.unpriced) for u in unpriced],
        durations=[_duration(d) for d in durations],
        previous=HealthPrevious(
            since=db.parse_time(before.since),
            until=db.parse_time(before.until),
            runs_ended=before.ended,
            failed=before.failed,
            failed_cost_usd=before.failed_cost_usd,
        ),
    )


def health_summary(backend: Backend, ctx: Context, days: int) -> HealthSummary:
    """How many runs of the last `days` local days ended and failed each day, as `health_report` counts them.

    Returns:
        The figures alone: none of the report's lists, and nothing of the window before read.
    """
    now = backend.clock()
    # As a journal time and back, so the window reads as the report's does.
    since, until = (db.parse_time(db.format_time(at)) for at in spend.window(now, days))
    return HealthSummary(
        days=days,
        since=since,
        until=until,
        per_day=[
            HealthDay(day=d.day, start=db.parse_time(d.start), ended=_counts(d.ended), failed=_counts(d.failed))
            for d in health.by_day(ctx.conn, now, days)
        ],
    )


def ci_report(backend: Backend, ctx: Context, days: int) -> CiReport:
    """What CI did over the last `days` local days, by the backend's clock, on the PRs canopy observed.

    Returns:
        The report, with `trust.max_flaky_kicks` and what the `cooldown` guard refused beside it.
    """
    window = spend.window(backend.clock(), days)
    # One snapshot, so a check run observed between the two reads is in both or neither.
    with db.read_snapshot(ctx.conn):
        spans = [window, spend.window_before(db.format_time(window[0]), days)]
        found, before = ci.windows(ctx.conn, spans, ctx.workspace.check_roles)
        refused = health.refusals(ctx.conn, found.since, found.until)
    cooldown = next((r for r in refused if r.guard == _COOLDOWN), None)
    return CiReport(
        days=found.days,
        since=db.parse_time(found.since),
        until=db.parse_time(found.until),
        heads=found.heads,
        green_first=found.green_first,
        checks=[
            CiCheck(
                name=c.name,
                runs=c.runs,
                red=c.red,
                green=c.green,
                followed=c.followed,
                passed=c.passed,
                reruns=c.reruns,
                reruns_green=c.reruns_green,
            )
            for c in found.checks
        ],
        series=list(found.series),
        per_day=[
            CiDay(
                day=d.day,
                start=db.parse_time(d.start),
                red=list(d.red),
                heads=d.heads,
                green_first=d.green_first,
            )
            for d in found.per_day
        ],
        fixes=[_fix(f) for f in found.fixes],
        kicks=[_kick(k) for k in found.kicks],
        kicked_pull_requests=[
            CiKickedPullRequest(
                url=p.url,
                ticket_key=p.ticket,
                phase=p.phase,
                kicks=p.kicks,
                most=p.most,
                still_red=p.still_red,
            )
            for p in found.kicked_prs
        ],
        pull_requests=[
            CiPullRequest(
                url=p.url,
                ticket_key=p.ticket,
                phase=p.phase,
                red_at=_time(p.red_at),
                green_at=_time(p.green_at),
                hours_to_green=_hours(p.to_green),
            )
            for p in found.pull_requests
        ],
        median_hours_to_green=_hours(found.median_to_green),
        max_flaky_kicks=ctx.config.trust.max_flaky_kicks,
        cooldown=None if cooldown is None else _refusal(cooldown),
        previous=CiPrevious(
            since=db.parse_time(before.since),
            until=db.parse_time(before.until),
            heads=before.heads,
            green_first=before.green_first,
            red=before.red,
            fixes=len(before.fixes),
            fixes_green=before.fixes_green,
        ),
    )


def ci_summary(backend: Backend, ctx: Context, days: int) -> CiSummary:
    """What CI did over the last `days` local days, in `ci_report`'s figures for a card.

    Returns:
        The heads, their share green first time, how many kicks, and each day's red runs; nothing of the window
        before read.
    """
    [found] = ci.windows(ctx.conn, [spend.window(backend.clock(), days)], ctx.workspace.check_roles)
    return CiSummary(
        days=found.days,
        since=db.parse_time(found.since),
        until=db.parse_time(found.until),
        heads=found.heads,
        green_first=found.green_first,
        kicks=len(found.kicks),
        per_day=[CiSummaryDay(day=d.day, start=db.parse_time(d.start), red=sum(d.red)) for d in found.per_day],
    )


def connectors_report(backend: Backend, ctx: Context, days: int) -> ConnectorsReport:
    """How each source's runs of the last `days` local days ended, by the backend's clock, and each source now.

    Returns:
        The report, with `connect.max_age_minutes` and `retention.journal_days` beside it.
    """
    now = backend.clock()
    # One snapshot, so a run recorded between the reads is in all of them or none.
    with db.read_snapshot(ctx.conn):
        sources = connector_runs.statuses(ctx.conn, ctx.config, now)
        found = connector_runs.report(ctx.conn, ctx.config, now, days)
        before = connector_runs.totals(ctx.conn, *spend.window_before(found.since, days))
    return ConnectorsReport(
        days=found.days,
        since=db.parse_time(found.since),
        until=db.parse_time(found.until),
        max_age_minutes=ctx.config.connect.max_age_minutes,
        journal_days=ctx.config.retention.journal_days,
        sources=[_connector_source(s) for s in sources],
        runs=[_source_runs(s) for s in found.sources],
        per_day=[ConnectorsDay(day=d.day, start=db.parse_time(d.start), short=list(d.short)) for d in found.per_day],
        newest=[_connector_run(r) for r in found.newest],
        refusals=[
            ConnectorsRefusal(
                source=r.source,
                line=r.line,
                lines=r.lines,
                runs=r.runs,
                last_at=db.parse_time(r.last_at),
            )
            for r in found.refusals
        ],
        previous=ConnectorsPrevious(
            since=db.parse_time(before.since),
            until=db.parse_time(before.until),
            runs=before.runs,
            short=before.short,
            refused=before.refused,
        ),
    )


def connectors_summary(backend: Backend, ctx: Context, days: int) -> ConnectorsSummary:
    """How each source's runs of the last `days` local days ended, in `connectors_report`'s figures for a card.

    Returns:
        Each source now, its runs, and each day's short ones; nothing of the window before read.
    """
    now = backend.clock()
    # One snapshot, as the report reads them.
    with db.read_snapshot(ctx.conn):
        sources = connector_runs.statuses(ctx.conn, ctx.config, now)
        found = connector_runs.report(ctx.conn, ctx.config, now, days)
    return ConnectorsSummary(
        days=found.days,
        since=db.parse_time(found.since),
        until=db.parse_time(found.until),
        sources=[_connector_source(s) for s in sources],
        runs=[_source_runs(s) for s in found.sources],
        per_day=[ConnectorsDay(day=d.day, start=db.parse_time(d.start), short=list(d.short)) for d in found.per_day],
    )


def reviews_report(backend: Backend, ctx: Context, days: int) -> ReviewsReport:
    """Where the last `days` local days' review feedback came from, by the backend's clock, and what answering cost.

    Returns:
        The report, each reviewer marked trusted or not by `trust.trusted_reviewers`.
    """
    window = spend.window(backend.clock(), days)
    # Read together, so a review observed between two reads is in the window or the one before, never both.
    found, before = review_report.windows(
        ctx.conn,
        [window, spend.window_before(db.format_time(window[0]), days)],
    )
    trusted = set(ctx.config.trust.trusted_reviewers)
    return ReviewsReport(
        days=found.days,
        since=db.parse_time(found.since),
        until=db.parse_time(found.until),
        reviews=found.reviews,
        first_reviews=len(found.waits),
        median_first_review_hours=_hours(found.median_wait),
        untimed=found.untimed,
        waiting=found.waiting,
        turnarounds=len(found.turnarounds),
        median_turnaround_hours=_hours(found.median_turnaround_whole),
        median_turnaround=_turnaround(found.median_turnaround),
        per_day=[_review_day(d) for d in found.per_day],
        activity=[
            ReviewsActivity(
                day=a.day,
                author=a.author,
                approved=a.approved,
                changes_requested=a.changes_requested,
                commented=a.commented,
                comments=a.comments,
            )
            for a in found.activity
        ],
        reviewers=[
            ReviewsReviewer(
                author=r.author,
                trusted=r.author in trusted,
                reviews=r.reviews,
                changes_requested=r.changes_requested,
                approved=r.approved,
                comments=r.comments,
                pull_requests=r.prs,
                median_wait_hours=_hours(r.median_wait),
            )
            for r in found.reviewers
        ],
        pull_requests=[_reviewed(p) for p in found.prs],
        rounds=[_round(r) for r in found.rounds],
        efforts=[
            ReviewsEffort(effort=e.effort, plans=e.plans, resumes=e.resumes, resume_cost_usd=e.resume_cost_usd)
            for e in found.efforts
        ],
        review_runs=[
            ReviewsRunCount(purpose=r.purpose, status=r.status, runs=r.runs, cost_usd=r.cost_usd)
            for r in found.review_runs
        ],
        dismissals=[ReviewsDismissals(reason=d.reason, findings=d.findings) for d in found.dismissals],
        drafts=[ReviewsDrafts(status=d.status, drafts=d.drafts) for d in found.drafts],
        canopy_trusted=CANOPY_REVIEWER in trusted,
        previous=ReviewsPrevious(
            since=db.parse_time(before.since),
            until=db.parse_time(before.until),
            reviews=before.reviews,
            pull_requests=len(before.prs),
            first_reviews=len(before.waits),
            median_first_review_hours=_hours(before.median_wait),
            rounds=len(before.rounds),
        ),
    )


def reviews_summary(backend: Backend, ctx: Context, days: int) -> ReviewsSummary:
    """The last `days` local days' reviews and how soon first reviews came, in `reviews_report`'s figures for a card.

    Returns:
        The figures, and each day's first reviews; nothing of the window before read.
    """
    [found] = review_report.windows(ctx.conn, [spend.window(backend.clock(), days)])
    return ReviewsSummary(
        days=found.days,
        since=db.parse_time(found.since),
        until=db.parse_time(found.until),
        reviews=found.reviews,
        pull_requests=len(found.prs),
        median_first_review_hours=_hours(found.median_wait),
        per_day=[_review_day(d) for d in found.per_day],
    )


def plans_report(backend: Backend, ctx: Context, days: int) -> PlansReport:
    """How the plans written over the last `days` local days were approved, by the backend's clock, and what followed.

    Returns:
        The report, with the level `policy.planner_may_approve` is at now.
    """
    repliers = ctx.config.trust.authorized_repliers
    found = plan_report.report(ctx.conn, ctx.state_dir, backend.clock(), days, repliers=repliers)
    return PlansReport(
        days=found.days,
        since=db.parse_time(found.since),
        until=db.parse_time(found.until),
        level=cast("PlanLevel", str(ctx.config.policy.planner_may_approve)),
        plans=[_plan(p) for p in found.plans],
        groups=[_plans_group(g) for g in found.groups],
        lengths=[
            PlansLength(
                low=n.low,
                high=n.high,
                plans=n.plans,
                median_hours_to_approve=_hours(n.median_to_approve),
                as_written=n.as_written,
            )
            for n in found.lengths
        ],
        page_lines=plan_report.PAGE_LINES,
        outcomes={o: found.count(o) for o in plan_report.Outcome},
    )


def plans_summary(backend: Backend, ctx: Context, days: int) -> PlansSummary:
    """How the plans written over the last `days` local days were approved, in `plans_report`'s figures for a card.

    Returns:
        How many plans, how many an `implement` followed and needed a resume, and the outcomes; none of the plans
        listed, and none of them measured, as nothing here shows a length.
    """
    found = plan_report.report(ctx.conn, ctx.state_dir, backend.clock(), days, measure=False)
    return PlansSummary(
        days=found.days,
        since=db.parse_time(found.since),
        until=db.parse_time(found.until),
        plans=len(found.plans),
        implemented=sum(g.implemented for g in found.groups),
        with_resume=sum(g.with_resume for g in found.groups),
        outcomes={o: found.count(o) for o in plan_report.Outcome},
    )


def skills_report(backend: Backend, ctx: Context, days: int) -> SkillsReport:
    """Which skills the agent runs of the last `days` local days were offered and loaded, by the backend's clock.

    Returns:
        The report, each count of tokens an estimate, with the window before's headline figures beside it.
    """
    now = backend.clock()
    # One snapshot, so a run recorded between the reads is in both windows' or neither's.
    with db.read_snapshot(ctx.conn):
        found = skill_report.report(ctx.conn, now, days)
        before = skill_report.between(ctx.conn, *spend.window_before(found.since, days))
    return SkillsReport(
        days=found.days,
        since=db.parse_time(found.since),
        until=db.parse_time(found.until),
        offered=found.offered,
        unused=found.unused,
        loads=found.loads,
        unnamed=found.unnamed,
        runs=found.runs,
        unanswered=found.unanswered,
        unasked=found.unasked,
        listed=found.listed,
        unsized=found.unsized,
        unread=found.unread,
        counted=found.counted,
        est_front_matter_tokens=found.sent_tokens,
        est_call_tokens=found.call_tokens,
        skills=[_skill(s) for s in found.skills],
        agents=[_skill_agent(a) for a in found.agents],
        previous=SkillsPrevious(
            since=db.parse_time(before.since),
            until=db.parse_time(before.until),
            offered=before.offered,
            unused=before.unused,
            est_call_tokens=before.call_tokens,
        ),
    )


def skills_summary(backend: Backend, ctx: Context, days: int) -> SkillsSummary:
    """Which skills the agent runs of the last `days` local days were offered and loaded, in `skills_report`'s figures.

    Returns:
        The figures a card shows, each count of tokens an estimate; nothing of the window before read.
    """
    found = skill_report.report(ctx.conn, backend.clock(), days)
    return SkillsSummary(
        days=found.days,
        since=db.parse_time(found.since),
        until=db.parse_time(found.until),
        offered=found.offered,
        unused=found.unused,
        uncountable=sum(1 for s in found.skills if not s.countable and s.offered > 0),
        loads=found.loads,
        listed=found.listed,
        counted=found.counted,
        est_call_tokens=found.call_tokens,
    )


def tools_report(backend: Backend, ctx: Context, days: int) -> ToolsReport:
    """Which MCP servers and tools the agent runs of the last `days` local days were offered and called.

    By the backend's clock.

    Returns:
        The report, each count of tokens an estimate, with the window before's headline figures beside it.
    """
    now = backend.clock()
    # One snapshot, so a run recorded between the reads is in both windows' or neither's.
    with db.read_snapshot(ctx.conn):
        found = tool_report.report(ctx.conn, now, days)
        before = tool_report.between(ctx.conn, *spend.window_before(found.since, days))
    return ToolsReport(
        days=found.days,
        since=db.parse_time(found.since),
        until=db.parse_time(found.until),
        servers=found.servers,
        tools=found.tools,
        unused=found.unused,
        calls=found.calls,
        errors=found.errors,
        runs=found.runs,
        unanswered=found.unanswered,
        unasked=found.unasked,
        rows=[_tool_row(r) for r in found.rows],
        agents=[_tool_agent(a) for a in found.agents],
        previous=ToolsPrevious(
            since=db.parse_time(before.since),
            until=db.parse_time(before.until),
            servers=before.servers,
            tools=before.tools,
            unused=before.unused,
            calls=before.calls,
            errors=before.errors,
        ),
    )


def tools_summary(backend: Backend, ctx: Context, days: int) -> ToolsSummary:
    """Which MCP servers and tools the agent runs of the last `days` local days were offered and called, for a card.

    Returns:
        `tools_report`'s headline figures alone; nothing of the window before read.
    """
    found = tool_report.report(ctx.conn, backend.clock(), days)
    return ToolsSummary(
        days=found.days,
        since=db.parse_time(found.since),
        until=db.parse_time(found.until),
        servers=found.servers,
        tools=found.tools,
        unused=found.unused,
        calls=found.calls,
        errors=found.errors,
    )


@dataclass(frozen=True)
class _Figures:
    """A month's headline figures as the Health, CI, and Reviews pages read them."""

    health: health.Health
    ci: ci.Ci
    reviews: review_report.Reviews


# Each month's figures, the CI and Reviews pages' read once for every month, as each reads the journal from its start.
def _figures(ctx: Context, found: Sequence[monthly.Month]) -> list[_Figures]:
    spans = [(db.parse_time(m.since), db.parse_time(m.until)) for m in found]
    return [
        _Figures(health=health.between(ctx.conn, *span), ci=c, reviews=r)
        for span, c, r in zip(
            spans,
            ci.windows(ctx.conn, spans, ctx.workspace.check_roles),
            review_report.windows(ctx.conn, spans),
            strict=True,
        )
    ]


def _month(found: monthly.Month, figures: _Figures) -> ReportMonth:
    return ReportMonth(
        month=found.month,
        since=db.parse_time(found.since),
        until=db.parse_time(found.until),
        runs=found.runs,
        cost_usd=found.cost_usd,
        tokens=_tokens(found.tokens),
        kinds=[
            ReportKind(kind=k.kind, runs=k.runs, cost_usd=k.cost_usd, tokens=_tokens(k.tokens)) for k in found.kinds
        ],
        outside=ReportOutside(
            sessions=found.outside.sessions,
            cost_usd=found.outside.cost_usd,
            tokens=_tokens(found.outside.tokens),
        ),
        models=[
            ReportModel(model=m.model, runs=m.runs, replies=m.replies, cost_usd=m.cost_usd, unread=m.unread)
            for m in found.models
        ],
        landed=[_ticket(t) for t in found.landed],
        closed=found.closed,
        pull_requests=found.pull_requests,
        per_landed_usd=found.per_landed,
        median_iterations=monthly.median(t.iterations for t in found.landed),
        median_pr_comments=monthly.median(t.pr_comments for t in found.landed),
        median_hours_to_land=monthly.median(_hours(t.to_land) for t in found.landed),
        median_review_wait_hours=monthly.median(_hours(t.review_wait) for t in found.landed),
        runs_ended=figures.health.ended,
        failed=figures.health.failed,
        failed_cost_usd=figures.health.failed_cost_usd,
        heads=figures.ci.heads,
        green_first=figures.ci.green_first,
        first_reviews=len(figures.reviews.waits),
        median_first_review_hours=_hours(figures.reviews.median_wait),
    )


def _tokens(found: monthly.Tokens) -> ReportTokens:
    return ReportTokens(
        input=found.input,
        output=found.output,
        reasoning=found.reasoning,
        cache_read=found.cache_read,
        cache_write=found.cache_write,
        cache_hit=found.cache_hit,
    )


def _ticket(found: monthly.Landed) -> ReportTicket:
    return ReportTicket(
        key=found.key,
        title=found.title,
        landed_at=db.parse_time(found.landed_at),
        started_at=None if found.started_at is None else db.parse_time(found.started_at),
        iterations=found.iterations,
        pr_comments=found.pr_comments,
        reviews=found.reviews,
        changes_requested=found.changes_requested,
        cost_usd=found.cost_usd,
        hours_to_land=_hours(found.to_land),
        review_wait_hours=_hours(found.review_wait),
        merged_at=None if found.merged_at is None else db.parse_time(found.merged_at),
        awaiting_review_at=None if found.awaiting_review_at is None else db.parse_time(found.awaiting_review_at),
        pull_requests=list(found.pull_requests),
    )


def _hours(span: timedelta | None) -> float | None:
    return None if span is None else span.total_seconds() / 3600


# What a failure was about, by its kind, from the one subject `canopy health` gives it: a worker's or a plan's ticket,
# a review's PR, a task's `task:ID`, and a chore's name, which is its sort.
def _failure(found: health.Failure) -> HealthFailure:
    subject = found.subject
    task = subject.removeprefix(_TASK) if found.kind == "tasks" and subject is not None else None
    return HealthFailure(
        kind=found.kind,
        id=found.id,
        what=found.what,
        status=found.status,
        started_at=db.parse_time(found.started_at),
        ticket=subject if found.kind in {"workers", "plans"} else None,
        pr_url=subject if found.kind == "reviews" else None,
        chore=found.what if found.kind == "chores" else None,
        task_id=int(task) if task is not None and task.isdigit() else None,
        note=found.note,
        cost_usd=found.cost_usd,
    )


def _refusal(found: health.Refusal) -> HealthRefusal:
    return HealthRefusal(
        guard=found.guard,
        subjects=found.subjects,
        decisions=found.decisions,
        ticks=found.ticks,
        last_tick=found.last_tick,
        asks=[
            HealthAsk(
                ticket=a.ticket,
                chore=a.chore,
                pr=a.pr,
                kind=a.kind,
                decisions=a.decisions,
                ticks=a.ticks,
                last_tick=a.last_tick,
            )
            for a in found.asks
        ],
    )


def _duration(found: health.Duration) -> HealthDuration:
    bins = found.bins
    return HealthDuration(
        kind=found.kind,
        what=found.what,
        runs=found.runs,
        median_minutes=found.median_minutes,
        p90_minutes=found.p90_minutes,
        longest_minutes=found.longest_minutes,
        timeouts=found.timeouts,
        limit_minutes=found.limit_minutes,
        bins=None
        if bins is None
        else HealthBins(
            under_quarter=bins.under_quarter,
            under_half=bins.under_half,
            under_three_quarters=bins.under_three_quarters,
            under_limit=bins.under_limit,
            over_limit=bins.over_limit,
        ),
    )


def _counts(found: Mapping[spend.Kind, int]) -> HealthCounts:
    return HealthCounts(
        overseer=found.get("overseer", 0),
        workers=found.get("workers", 0),
        plans=found.get("plans", 0),
        chores=found.get("chores", 0),
        reviews=found.get("reviews", 0),
        tasks=found.get("tasks", 0),
    )


def _connector_source(found: connector_runs.SourceStatus) -> ConnectorsSource:
    latest = found.latest
    return ConnectorsSource(
        name=found.name,
        kind=_kind(found.kind),
        run_id=None if latest is None else latest.id,
        tick_id=None if latest is None else latest.tick_id,
        status=None if latest is None else _status(latest.status),
        ended_at=None if latest is None else db.parse_time(latest.ended_at),
        missed=None if latest is None else latest.missed,
        oldest_at=_time(found.oldest),
        never=found.never,
        stale=found.stale,
        through=found.through,
    )


def _source_runs(found: connector_runs.SourceRuns) -> ConnectorsSourceRuns:
    return ConnectorsSourceRuns(
        source=found.source,
        kind=_kind(found.kind),
        runs=found.runs,
        ticks=found.ticks,
        polls=found.polls,
        ok=found.ok,
        partial=found.partial,
        failed=found.failed,
        median_minutes=found.median_minutes,
        p90_minutes=found.p90_minutes,
        longest_minutes=found.longest_minutes,
        limit_minutes=found.limit_minutes,
        recorded=dict(found.recorded),
        refused=dict(found.refused),
        measured=found.measured,
        fetch_seconds=found.fetch_seconds,
        record_seconds=found.record_seconds,
        changed=dict(found.changed),
    )


def _connector_run(found: records.ConnectorRun) -> ConnectorsRun:
    started = db.parse_time(found.started_at)
    return ConnectorsRun(
        id=found.id,
        source=found.source,
        kind=_kind(found.kind),
        tick_id=found.tick_id,
        started_at=started,
        minutes=max((db.parse_time(found.ended_at) - started).total_seconds() / 60, 0.0),
        status=_status(found.status),
        missed=found.missed or "",
        stderr=found.stderr,
    )


# A source's kind as the API names it.
def _kind(kind: SourceKind) -> ConnectorKind:
    match kind:
        case SourceKind.TRACKER:
            return "tracker"
        case SourceKind.VCS:
            return "vcs"
        case SourceKind.ARTIFACTS:
            return "artifacts"
        case SourceKind.SLACK:
            return "slack"
        case _:
            assert_never(kind)


# How a source's run ended, as the API names it.
def _status(status: ConnectorRunStatus) -> ConnectorStatus:
    match status:
        case ConnectorRunStatus.OK:
            return "ok"
        case ConnectorRunStatus.PARTIAL:
            return "partial"
        case ConnectorRunStatus.FAILED:
            return "failed"
        case _:
            assert_never(status)


# About how many tokens a count of characters is, an estimate; None where there is no count.
def _est_tokens(chars: int | None) -> int | None:
    return None if chars is None else chars // spend.CHARS_PER_TOKEN


def _skill(found: skill_report.Skill) -> SkillsSkill:
    return SkillsSkill(
        name=found.name,
        countable=found.countable,
        unused=found.unused,
        offered=found.offered,
        loaded=found.loaded,
        unoffered=found.unoffered,
        loads=found.loads,
        failed=found.failed,
        est_body_tokens=found.result_chars // spend.CHARS_PER_TOKEN,
        front_matter_chars=found.front_matter_chars,
        est_call_tokens=_est_tokens(found.front_matter_chars),
        counted=found.counted,
        calls=found.calls,
        est_front_matter_tokens=found.sent_chars // spend.CHARS_PER_TOKEN if found.counted else None,
        uses=[
            SkillsUse(
                agent=u.agent,
                offered=u.offered,
                loaded=u.loaded,
                unoffered=u.unoffered,
                loads=u.loads,
                failed=u.failed,
                est_body_tokens=u.result_tokens,
                front_matter_chars=u.front_matter_chars,
                est_call_tokens=_est_tokens(u.front_matter_chars),
                counted=u.counted,
                calls=u.calls,
                est_front_matter_tokens=u.sent_tokens,
            )
            for u in found.uses
        ],
    )


def _skill_agent(found: skill_report.Agent) -> SkillsAgent:
    # With no run answered for, nothing says what it was offered: not known, where an agent offered none is 0.
    answered = found.said > 0
    return SkillsAgent(
        agent=found.agent,
        runs=found.runs,
        unanswered=found.unanswered,
        unasked=found.unasked,
        listed=found.listed,
        unsized=found.unsized,
        unread=found.unread,
        counted=found.counted,
        calls=found.calls,
        skills=found.skills if answered else None,
        unused=found.unused if answered else None,
        loads=found.loads,
        unnamed=found.unnamed,
        est_call_tokens=found.call_tokens,
        est_front_matter_tokens=found.sent_tokens,
    )


def _tool_row(found: tool_report.Row) -> ToolsRow:
    return ToolsRow(
        kind=found.kind,
        name=found.name,
        server=found.server,
        listed=found.listed,
        unused=found.unused,
        offered=found.offered,
        partial=found.partial,
        called=found.called,
        unoffered=found.runs - found.called,
        calls=found.calls,
        errors=found.errors,
        est_result_tokens=found.result_chars // spend.CHARS_PER_TOKEN,
        uses=[
            ToolsUse(
                agent=u.agent,
                offered=u.offered,
                partial=u.partial,
                called=u.called,
                unoffered=u.unoffered,
                calls=u.calls,
                errors=u.errors,
                est_result_tokens=u.result_chars // spend.CHARS_PER_TOKEN,
            )
            for u in found.uses
        ],
    )


def _tool_agent(found: tool_report.Agent) -> ToolsAgent:
    # With no run answered for, nothing says what it was offered: not known, where an agent offered none is 0.
    answered = found.said > 0
    return ToolsAgent(
        agent=found.agent,
        runs=found.runs,
        unanswered=found.unanswered,
        unasked=found.unasked,
        servers=found.servers if answered else None,
        tools=found.tools if answered else None,
        unused=found.unused if answered else None,
        calls=found.calls,
        errors=found.errors,
        est_result_tokens=found.result_chars // spend.CHARS_PER_TOKEN,
    )


def _fix(found: ci.Fix) -> CiFix:
    return CiFix(
        run_id=found.run_id,
        ticket_key=found.ticket,
        kind=found.kind,
        status=found.status,
        started_at=db.parse_time(found.started_at),
        cost_usd=found.cost_usd,
        checks=[CiFixedCheck(pr_url=c.pr_url, name=c.name, next=c.next) for c in found.checks],
        hours_to_green=_hours(found.to_green),
    )


def _kick(found: ci.Kick) -> CiKick:
    return CiKick(
        run_id=found.run_id,
        repo=found.repo,
        branch=found.branch,
        pr_url=found.pr_url,
        kicked_at=db.parse_time(found.kicked_at),
        kick=found.kick,
        red_before=list(found.red_before),
        still_red=list(found.still_red),
        checked=found.checked,
    )


def _review_day(found: review_report.Day) -> ReviewsDay:
    return ReviewsDay(
        day=found.day,
        start=db.parse_time(found.start),
        first_reviews=list(found.first_reviews),
        median_wait_hours=_hours(found.median_wait),
    )


def _reviewed(found: review_report.ReviewedPr) -> ReviewsPullRequest:
    return ReviewsPullRequest(
        url=found.url,
        ticket_key=found.ticket,
        phase=found.phase,
        waiting_since=_time(found.waiting_since),
        first_review_at=_time(found.first_review_at),
        first_review_hours=_hours(found.first_review),
        reviews=found.reviews,
        changes_requested=found.changes_requested,
        comments=found.comments,
        rounds=found.rounds,
        cost_usd=found.cost_usd,
        ready_at=_time(found.ready_at),
        merged_at=_time(found.merged_at),
        hours_to_merge=_hours(found.to_merge),
        approved=found.approved,
        approved_at=_time(found.approved_at),
        rounds_to_approval=found.rounds_to_approval,
    )


def _round(found: review_report.Round) -> ReviewsRound:
    turnaround = found.turnaround
    return ReviewsRound(
        plan_id=found.plan_id,
        ticket_key=found.ticket,
        run_id=found.run_id,
        created_at=db.parse_time(found.created_at),
        status=found.status,
        approved_channel=found.approved_channel,
        effort=found.effort,
        pull_requests=list(found.prs),
        plan_cost_usd=found.plan_cost_usd,
        resumes=found.resumes,
        resume_cost_usd=found.resume_cost_usd,
        review_at=_time(found.review_at),
        approved_at=_time(found.approved_at),
        resume_started_at=_time(found.resume_started_at),
        resume_ended_at=_time(found.resume_ended_at),
        answered_at=_time(found.answered_at),
        turnaround_hours=None if turnaround is None else _hours(turnaround.whole),
        turnaround=_turnaround(turnaround),
    )


def _turnaround(found: review_report.Turnaround | None) -> ReviewsTurnaround | None:
    if found is None:
        return None
    return ReviewsTurnaround(
        to_plan_hours=_hours(found.to_plan),
        to_approval_hours=_hours(found.to_approval),
        to_resume_hours=found.to_resume.total_seconds() / 3600,
        to_push_hours=found.to_push.total_seconds() / 3600,
    )


def _plans_group(found: plan_report.Group) -> PlansGroup:
    return PlansGroup(
        level=_level(found.level),
        replan=found.replan,
        outcome=_approved(found.outcome),
        plans=found.plans,
        median_hours_to_approve=_hours(found.median_to_approve),
        median_lines=found.median_lines,
        median_words=found.median_words,
        implemented=found.implemented,
        with_resume=found.with_resume,
        resumes=found.resumes,
        done=found.done,
    )


def _plan(found: plan_report.PlanRow) -> PlansRow:
    return PlansRow(
        plan_id=found.plan_id,
        ticket_key=found.ticket,
        run_id=found.run_id,
        created_at=db.parse_time(found.created_at),
        size=found.size,
        metrics=_metrics(found.metrics),
        effort=found.effort,
        level=_level(found.level),
        outcome=_outcome(found.outcome),
        approved_at=_time(found.approved_at),
        hours_to_approve=_hours(found.to_approve),
        edited=found.edited,
        comments=found.comments,
        earlier=found.earlier,
        implemented=found.implemented,
        resumes=found.resumes,
        reasons={str(reason): n for reason, n in found.reasons.items()},
        done=found.done,
        cost_usd=found.cost_usd,
    )


def _metrics(found: plan_metrics.Metrics | None) -> PlanMetrics | None:
    if found is None:
        return None
    return PlanMetrics(
        words=found.words,
        lines=found.lines,
        code_blocks=found.code_blocks,
        tables=found.tables,
        diagrams=found.diagrams,
    )


# The vocabularies' values are the schema's literals, which `test_web_plan_report` holds them to.
def _level(level: PlannerApproval | None) -> PlanLevel | None:
    return cast("PlanLevel | None", None if level is None else str(level))


def _outcome(outcome: plan_report.Outcome) -> PlanOutcome:
    return cast("PlanOutcome", str(outcome))


# A group's outcome, one of `plan_report.APPROVED` by how the report builds its groups.
def _approved(outcome: plan_report.Outcome) -> Literal["planner", "as_written", "revised"]:
    return cast("Literal['planner', 'as_written', 'revised']", str(outcome))


def _time(stamp: str | None) -> datetime | None:
    return None if stamp is None else db.parse_time(stamp)
