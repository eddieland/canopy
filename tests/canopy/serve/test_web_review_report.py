"""The web UI's Reviews report (DESIGN §11): who reviews canopy's PRs, how soon, and what answering their feedback cost.

Reads only.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Final
from unittest import mock

import pytest

from canopy.core import db, records, review_report, spend
from canopy.core.vocab import (
    CheckConclusion,
    DismissalReason,
    PlanEffort,
    PlanStatus,
    PoolKind,
    ResumeReason,
    ReviewDraftStatus,
    ReviewRunStatus,
    ReviewState,
    RunKind,
)
from canopy.infra import resources
from tests.canopy.helpers import check_ran, context, earlier, feedback_left, observed_pr, present, worker_ran
from tests.canopy.web_helpers import client, signed_in_client

if TYPE_CHECKING:
    import sqlite3

    from canopy.serve.backend import Backend
    from tests.conftest import CanopyEnv

TIMED: Final = "https://github.com/acme/web/pull/7"
UNTIMED: Final = "https://github.com/acme/web/pull/8"
OLD: Final = "https://github.com/acme/web/pull/9"
API: Final = "https://github.com/acme/api/pull/3"


def test_the_reviews_report_reads_the_mocks_week_and_month(backend: Backend) -> None:
    """The mock's week holds PR 88 alone, timed on GitHub's clock; its 30 days the landed PRs, some read before."""
    c = client(None, backend)
    week = c.get("/api/reports/reviews").json()
    assert (week["days"], week["since"], week["until"]) == (7, "2026-10-02T00:00:00Z", "2026-10-09T00:00:00Z")
    [pr] = week["pull_requests"]
    assert (pr["url"], pr["ticket_key"], pr["reviews"], pr["comments"], pr["rounds"]) == (
        "https://github.com/acme/web/pull/88",
        "ABC-099",
        2,
        3,
        2,
    )
    # Run 47's plan of alice's review, which run 45 went ahead on, answered by its push's checks at 11:51; run 46's
    # plan, later, has no feedback of its own before it.
    assert (week["turnarounds"], week["median_turnaround_hours"]) == (1, pytest.approx(0.65))
    # Asked for at 10:45, alice's first review at 11:12.
    assert (week["first_reviews"], week["median_first_review_hours"], week["untimed"]) == (1, 0.45, 0)
    assert week["per_day"][-1]["first_reviews"] == [1, 0, 0, 0]
    assert [r["author"] for r in week["reviewers"]] == ["alice", "carol", "bob"]
    # What each left, on the day they left it: what the reviewers' counts sum, by day.
    assert [
        (a["day"], a["author"], a["approved"], a["changes_requested"], a["commented"], a["comments"])
        for a in week["activity"]
    ] == [("2026-10-08", "alice", 0, 1, 0, 2), ("2026-10-08", "bob", 0, 0, 0, 1), ("2026-10-08", "carol", 0, 0, 1, 0)]
    assert week["canopy_trusted"] is True

    month = c.get("/api/reports/reviews", params={"days": 30}).json()
    assert (month["first_reviews"], month["untimed"]) == (5, 2)
    # Each on the day it was left: dana asked for changes on the 17th and approved on the 18th.
    assert [(a["day"], a["author"], a["approved"], a["changes_requested"], a["comments"]) for a in month["activity"]][
        :5
    ] == [
        ("2026-09-09", "erin", 1, 0, 0),
        ("2026-09-17", "alice", 0, 0, 1),
        ("2026-09-17", "dana", 0, 1, 1),
        ("2026-09-18", "dana", 1, 0, 0),
        ("2026-09-24", "alice", 1, 0, 0),
    ]
    assert [(e["effort"], e["plans"], e["resumes"]) for e in month["efforts"]] == [
        ("small", 3, 2),
        ("medium", 1, 0),
        (None, 5, 0),
    ]
    assert {r["approved_channel"] for r in month["rounds"]} == {None, "web", "cli", "planner"}
    assert c.get("/api/reports/reviews", params={"days": 0}).status_code == 422
    assert c.get("/api/reports/reviews", params={"days": spend.MAX_DAYS + 1}).status_code == 422


def test_the_reviews_report_reads_feedback_rounds_and_canopys_reviewer_from_the_journal(canopy_env: CanopyEnv) -> None:
    """A journal by hand: a PR with GitHub's times and one without, feedback, plans and their resumes, review runs."""
    canopy_env.write_private('[trust]\ntrusted_reviewers = ["dana", "canopy:review"]\n')
    ctx = context(canopy_env)
    db.migrate(ctx.conn, resources.migrations_dir())
    conn, now = ctx.conn, datetime.now(UTC)
    worker_ran(conn, RunKind.IMPLEMENT, earlier(now, 3), prs={"web": TIMED}, cost=1.0)
    worker_ran(conn, RunKind.IMPLEMENT, earlier(now, 3), key="PROJ-2", prs={"web": UNTIMED})
    worker_ran(conn, RunKind.IMPLEMENT, earlier(now, 40), key="PROJ-3", prs={"web": OLD})
    # Ready two and a half days ago, a review asked for two hours later, merged a day ago.
    observed_pr(
        conn,
        TIMED,
        ready_at=earlier(now, 2, 12),
        review_requested_at=earlier(now, 2, 10),
        merged_at=earlier(now, 1),
    )
    observed_pr(conn, UNTIMED)
    observed_pr(conn, OLD)
    feedback_left(conn, TIMED, "erin", earlier(now, 2, 11), ReviewState.COMMENTED)  # before a review was asked for
    feedback_left(conn, TIMED, "dana", earlier(now, 2, 7), ReviewState.CHANGES_REQUESTED)  # three hours after
    feedback_left(conn, TIMED, "erin", earlier(now, 2, 5))
    feedback_left(conn, TIMED, "dana", earlier(now, 1, 2), ReviewState.APPROVED)
    feedback_left(conn, TIMED, "op", earlier(now, 1, 3), ReviewState.COMMENTED)  # the PR's author: not feedback
    feedback_left(conn, TIMED, "ci-bot", earlier(now, 1, 3), ReviewState.CHANGES_REQUESTED, bot=True)
    feedback_left(conn, TIMED, "dana", earlier(now, 1, 3), ReviewState.PENDING)  # not yet submitted
    feedback_left(conn, UNTIMED, "carol", earlier(now, 1), ReviewState.APPROVED)
    feedback_left(conn, OLD, "carol", earlier(now, 39), ReviewState.APPROVED)
    # Each plan but the newest superseded by the next, as a ticket holds one current plan.
    first = plan(conn, earlier(now, 2, 4), cost=0.5, effort=PlanEffort.SMALL, channel="planner")
    for cost in (1.5, 0.5):
        resume = worker_ran(conn, RunKind.RESUME, earlier(now, 2, 3), prs={"web": TIMED}, cost=cost)
        records.update(records.Run).set(feedback_plan_id=first).where("id = ?", resume).run(conn)
    plan(conn, earlier(now, 1, 12), cost=None, effort=PlanEffort.MEDIUM, channel="web", current=True)
    plan(conn, earlier(now, 20), cost=0.4, effort=None, channel=None)
    reviewed = [
        reviewed_by(conn, earlier(now, 2), ReviewRunStatus.DONE, cost=0.2),
        reviewed_by(conn, earlier(now, 2), ReviewRunStatus.DONE, cost=0.3),
        reviewed_by(conn, earlier(now, 1), ReviewRunStatus.FAILED, cost=None, purpose="request"),
        reviewed_by(conn, earlier(now, 20), ReviewRunStatus.DONE, cost=0.9),
    ]
    for finding, (reason, at) in enumerate(
        [(DismissalReason.WRONG, earlier(now, 1)), (None, earlier(now, 1)), (DismissalReason.WRONG, earlier(now, 19))],
        start=1,
    ):
        records.insert(
            records.ReviewDismissal,
            review_run_id=reviewed[0],
            finding=finding,
            dismissed_at=at,
            channel="web",
            reason=reason,
        ).run(conn)
    for run_id, status in ((reviewed[0], ReviewDraftStatus.PUBLISHED), (reviewed[1], ReviewDraftStatus.WAITING)):
        records.insert(
            records.ReviewDraft,
            review_run_id=run_id,
            pr_url=TIMED,
            sha="abc",
            status=status,
            created_at=earlier(now, 2),
            publish_version=1 if status is ReviewDraftStatus.PUBLISHED else None,
            published_at=earlier(now, 1) if status is ReviewDraftStatus.PUBLISHED else None,
        ).run(conn)

    c, _ = signed_in_client(ctx)
    found = c.get("/api/reports/reviews").json()
    assert (found["reviews"], found["first_reviews"], found["median_first_review_hours"]) == (4, 1, 3.0)
    assert (found["untimed"], found["waiting"]) == (1, 0), "the PR without GitHub's times is counted apart"
    assert sum(d["first_reviews"][1] for d in found["per_day"]) == 1, "three hours: one to four"
    assert [
        (r["author"], r["trusted"], r["reviews"], r["changes_requested"], r["comments"], r["median_wait_hours"])
        for r in found["reviewers"]
    ] == [
        ("dana", True, 2, 1, 0, 3.0),
        ("erin", False, 1, 0, 1, None),
        ("carol", False, 1, 0, 0, None),
    ]
    # Each reviewer's feedback by the day it was made, the author's, the bot's, and the unsubmitted review left out.
    # Summed over the days, since which local day a time fell on follows the clock the test runs by.
    kinds = ("approved", "changes_requested", "commented", "comments")
    assert {
        author: tuple(sum(a[kind] for a in found["activity"] if a["author"] == author) for kind in kinds)
        for author in {a["author"] for a in found["activity"]}
    } == {"carol": (1, 0, 0, 0), "dana": (1, 1, 0, 0), "erin": (0, 0, 1, 1)}
    assert all(sum(a[kind] for kind in kinds) > 0 for a in found["activity"])
    assert [a["day"] for a in found["activity"]] == sorted(a["day"] for a in found["activity"])
    assert {a["day"] for a in found["activity"]} <= {d["day"] for d in found["per_day"]}
    timed, untimed = found["pull_requests"]
    assert (timed["url"], timed["first_review_hours"], timed["hours_to_merge"]) == (TIMED, 3.0, 36.0)
    assert (timed["reviews"], timed["changes_requested"], timed["comments"]) == (3, 1, 1)
    assert (timed["rounds"], timed["cost_usd"]) == (2, 2.5)
    assert (untimed["url"], untimed["waiting_since"], untimed["first_review_hours"]) == (UNTIMED, None, None)
    assert [
        (r["effort"], r["approved_channel"], r["resumes"], r["plan_cost_usd"], r["resume_cost_usd"])
        for r in found["rounds"]
    ] == [("medium", "web", 0, None, None), ("small", "planner", 2, 0.5, 2.0)]
    assert [(e["effort"], e["plans"], e["resumes"], e["resume_cost_usd"]) for e in found["efforts"]] == [
        ("small", 1, 2, 2.0),
        ("medium", 1, 0, None),
    ]
    assert [(r["purpose"], r["status"], r["runs"], r["cost_usd"]) for r in found["review_runs"]] == [
        ("own", "done", 2, pytest.approx(0.5)),
        ("request", "failed", 1, None),
    ]
    assert found["dismissals"] == [{"reason": None, "findings": 1}, {"reason": "wrong", "findings": 1}]
    assert found["drafts"] == [{"status": "published", "drafts": 1}, {"status": "waiting", "drafts": 1}]
    assert found["canopy_trusted"] is True


def test_the_reviews_report_times_a_round_from_the_feedback_to_the_push_and_counts_approvals(
    canopy_env: CanopyEnv,
) -> None:
    """A review, a plan approved on the web, a resume, and a new head; then the PR approved after that one round."""
    ctx = context(canopy_env)
    db.migrate(ctx.conn, resources.migrations_dir())
    conn, now = ctx.conn, datetime.now(UTC)
    worker_ran(conn, RunKind.IMPLEMENT, earlier(now, 4), prs={"web": TIMED})
    observed_pr(conn, TIMED, ready_at=earlier(now, 4), merged_at=earlier(now, 1))
    check_ran(conn, TIMED, "aaa", "test", CheckConclusion.SUCCESS, earlier(now, 3, 20))
    # A comment before the plan an earlier round went ahead on, which this round does not answer.
    feedback_left(conn, TIMED, "dana", earlier(now, 3, 18))
    plan(conn, earlier(now, 3, 14), cost=None, effort=None, channel="cli")
    feedback_left(conn, TIMED, "dana", earlier(now, 3, 12), ReviewState.CHANGES_REQUESTED)
    feedback_left(conn, TIMED, "erin", earlier(now, 3, 10))
    # Written two hours after the review, approved on the web an hour later, and a resume an hour after that, whose
    # push a source saw three hours into it.
    plan_id = plan(conn, earlier(now, 3, 10), cost=None, effort=PlanEffort.SMALL, channel="web", current=True)
    records.update(records.FeedbackPlan).set(approved_at=earlier(now, 3, 9)).where(
        "id = ?",
        plan_id,
    ).run(conn)
    records.update(records.FeedbackPlanPr).set(head_sha="aaa").where("plan_id = ?", plan_id).run(conn)
    resume = worker_ran(conn, RunKind.RESUME, earlier(now, 3, 8), prs={"web": TIMED})
    records.update(records.Run).set(feedback_plan_id=plan_id, ended_at=earlier(now, 3, 6)).where(
        "id = ?",
        resume,
    ).run(conn)
    # A rerun on the head the plan read, which is not the push.
    check_ran(conn, TIMED, "aaa", "test", CheckConclusion.SUCCESS, earlier(now, 3, 7))
    check_ran(conn, TIMED, "bbb", "test", CheckConclusion.SUCCESS, earlier(now, 3, 5))
    # A plan written before the PR's approval and approved after it: not a round before the approval.
    late = plan(conn, earlier(now, 2, 2), cost=None, effort=None, channel="cli")
    records.update(records.FeedbackPlan).set(approved_at=earlier(now, 1)).where("id = ?", late).run(conn)
    feedback_left(conn, TIMED, "dana", earlier(now, 2), ReviewState.APPROVED)
    feedback_left(conn, TIMED, "erin", earlier(now, 1, 12), ReviewState.APPROVED)

    c, _ = signed_in_client(ctx)
    found = c.get("/api/reports/reviews").json()
    [answered] = [r for r in found["rounds"] if r["plan_id"] == plan_id]
    assert (answered["review_at"], answered["approved_at"], answered["approved_channel"]) == (
        _iso(earlier(now, 3, 12)),
        _iso(earlier(now, 3, 9)),
        "web",
    )
    assert (answered["resume_started_at"], answered["resume_ended_at"], answered["answered_at"]) == (
        _iso(earlier(now, 3, 8)),
        _iso(earlier(now, 3, 6)),
        _iso(earlier(now, 3, 5)),
    )
    assert answered["turnaround_hours"] == pytest.approx(7.0)
    parts = {
        "to_plan_hours": 2.0,
        "to_approval_hours": 1.0,
        "to_resume_hours": 1.0,
        "to_push_hours": 3.0,
    }
    assert answered["turnaround"] == pytest.approx(parts)
    assert (found["turnarounds"], found["median_turnaround_hours"]) == (1, pytest.approx(7.0))
    assert found["median_turnaround"] == pytest.approx(parts)
    [pr] = found["pull_requests"]
    assert (pr["approved"], pr["approved_at"], pr["rounds_to_approval"]) == (2, _iso(earlier(now, 2)), 2)
    assert {r["author"]: r["approved"] for r in found["reviewers"]} == {"dana": 1, "erin": 1}


def test_a_round_without_a_push_or_feedback_is_not_timed(canopy_env: CanopyEnv) -> None:
    """A plan whose resume pushed nothing a source saw, and a PR not yet approved, leave their fields at None."""
    ctx = context(canopy_env)
    db.migrate(ctx.conn, resources.migrations_dir())
    conn, now = ctx.conn, datetime.now(UTC)
    worker_ran(conn, RunKind.IMPLEMENT, earlier(now, 2), prs={"web": TIMED})
    observed_pr(conn, TIMED, ready_at=earlier(now, 2))
    feedback_left(conn, TIMED, "dana", earlier(now, 1, 12), ReviewState.CHANGES_REQUESTED)
    plan_id = plan(conn, earlier(now, 1, 10), cost=None, effort=None, channel="planner", current=True)
    resume = worker_ran(conn, RunKind.RESUME, earlier(now, 1, 9), prs={"web": TIMED})
    records.update(records.Run).set(feedback_plan_id=plan_id).where("id = ?", resume).run(conn)

    c, _ = signed_in_client(ctx)
    found = c.get("/api/reports/reviews").json()
    [only] = found["rounds"]
    assert only["review_at"] == _iso(earlier(now, 1, 12))
    assert (only["answered_at"], only["turnaround_hours"], only["turnaround"]) == (None, None, None)
    assert (found["turnarounds"], found["median_turnaround_hours"], found["median_turnaround"]) == (0, None, None)
    [pr] = found["pull_requests"]
    assert (pr["approved"], pr["approved_at"], pr["rounds_to_approval"]) == (0, None, None)


def test_a_resume_for_feedback_without_a_plan_is_a_round(canopy_env: CanopyEnv) -> None:
    """With feedback plans off, a resume for a review is the round: timed from the review to its push, without a plan.

    A resume for red checks alone is no round, and one that follows a plan is counted with the plan, not again.
    """
    ctx = context(canopy_env)
    db.migrate(ctx.conn, resources.migrations_dir())
    conn, now = ctx.conn, datetime.now(UTC)
    worker_ran(conn, RunKind.IMPLEMENT, earlier(now, 4), prs={"web": TIMED})
    observed_pr(conn, TIMED, ready_at=earlier(now, 4))
    check_ran(conn, TIMED, "aaa", "test", CheckConclusion.SUCCESS, earlier(now, 3, 20))
    feedback_left(conn, TIMED, "dana", earlier(now, 3, 12), ReviewState.CHANGES_REQUESTED)
    resume = worker_ran(
        conn,
        RunKind.RESUME,
        earlier(now, 3, 10),
        prs={"web": TIMED},
        reasons=[ResumeReason.REVIEW],
        cost=1.5,
    )
    check_ran(conn, TIMED, "bbb", "test", CheckConclusion.FAILURE, earlier(now, 3, 8))
    worker_ran(conn, RunKind.RESUME, earlier(now, 3, 6), prs={"web": TIMED}, reasons=[ResumeReason.CI])
    feedback_left(conn, TIMED, "dana", earlier(now, 2), ReviewState.APPROVED)
    plan_id = plan(conn, earlier(now, 1, 10), cost=None, effort=None, channel="web", current=True)
    followed = worker_ran(conn, RunKind.RESUME, earlier(now, 1, 8), reasons=[ResumeReason.REVIEW])
    records.update(records.Run).set(feedback_plan_id=plan_id).where("id = ?", followed).run(conn)

    c, _ = signed_in_client(ctx)
    found = c.get("/api/reports/reviews").json()
    assert [(r["plan_id"], r["run_id"]) for r in found["rounds"]] == [(plan_id, mock.ANY), (None, resume)]
    unplanned = found["rounds"][1]
    assert (unplanned["status"], unplanned["approved_channel"], unplanned["pull_requests"]) == (None, None, [TIMED])
    assert (unplanned["resumes"], unplanned["resume_cost_usd"], unplanned["review_at"]) == (
        1,
        1.5,
        _iso(earlier(now, 3, 12)),
    )
    assert unplanned["answered_at"] == _iso(earlier(now, 3, 8))
    assert unplanned["turnaround_hours"] == pytest.approx(4.0)
    parts = {"to_plan_hours": None, "to_approval_hours": None, "to_resume_hours": 2.0, "to_push_hours": 2.0}
    assert unplanned["turnaround"] == pytest.approx(parts)
    assert (found["turnarounds"], found["median_turnaround"]) == (1, pytest.approx(parts))
    # The plan's own round is in Estimates; the resume without one is not.
    assert [(e["effort"], e["plans"]) for e in found["efforts"]] == [(None, 1)]
    [pr] = found["pull_requests"]
    assert (pr["rounds"], pr["cost_usd"], pr["rounds_to_approval"]) == (2, 1.5, 1)
    assert found["previous"]["rounds"] == 0


def test_a_resume_without_a_plan_reads_only_the_prs_it_could_have_answered(canopy_env: CanopyEnv) -> None:
    """Its ticket's PRs named before it, in a repository it leased; untimed without a head seen before it.

    A resume on a ticket with no PR observed is no round.
    """
    ctx = context(canopy_env)
    db.migrate(ctx.conn, resources.migrations_dir())
    conn, now = ctx.conn, datetime.now(UTC)
    worker_ran(conn, RunKind.IMPLEMENT, earlier(now, 4), prs={"web": TIMED, "api": API})
    for url, repo in ((TIMED, "web"), (API, "api")):
        observed_pr(conn, url, ready_at=earlier(now, 4))
        records.insert(records.TicketUnit, ticket_key="PROJ-1", repo=repo, pr_url=url).run(conn)
    feedback_left(conn, TIMED, "dana", earlier(now, 3, 12), ReviewState.CHANGES_REQUESTED)
    resume = worker_ran(conn, RunKind.RESUME, earlier(now, 3, 10), reasons=[ResumeReason.REVIEW])
    records.insert(
        records.RunSlot,
        run_id=resume,
        repo="web",
        slot_path="/pool/web/1",
        lease_id="l1",
        lease_holder="canopy",
        pool=PoolKind.CANOPY,
    ).run(conn)
    # The first check run a source saw on the PR: no head before the resume to tell a push from.
    check_ran(conn, TIMED, "bbb", "test", CheckConclusion.SUCCESS, earlier(now, 3, 8))
    worker_ran(conn, RunKind.IMPLEMENT, earlier(now, 2), prs={"web": UNTIMED})
    observed_pr(conn, UNTIMED, ready_at=earlier(now, 2))
    worker_ran(conn, RunKind.RESUME, earlier(now, 1), key="PROJ-9", reasons=[ResumeReason.REVIEW])

    c, _ = signed_in_client(ctx)
    [only] = c.get("/api/reports/reviews").json()["rounds"]
    assert (only["run_id"], only["pull_requests"], only["review_at"]) == (resume, [TIMED], _iso(earlier(now, 3, 12)))
    assert (only["answered_at"], only["turnaround_hours"]) == (None, None)


def test_the_reviews_report_carries_the_window_before_its_own(canopy_env: CanopyEnv) -> None:
    """A review and a plan in the week, and in the week before two reviews, one of them a first review, and a plan."""
    ctx = context(canopy_env)
    db.migrate(ctx.conn, resources.migrations_dir())
    conn, now = ctx.conn, datetime.now(UTC)
    start, _ = spend.window(now, spend.DEFAULT_DAYS)

    def at(days: float, hours: float = 0) -> str:
        return db.format_time(start + timedelta(days=days, hours=hours))

    worker_ran(conn, RunKind.IMPLEMENT, at(-4), prs={"web": TIMED})
    observed_pr(conn, TIMED, ready_at=at(-4), review_requested_at=at(-4, 1))
    feedback_left(conn, TIMED, "dana", at(-4, 3), ReviewState.CHANGES_REQUESTED)
    feedback_left(conn, TIMED, "erin", at(-3), ReviewState.COMMENTED)
    plan(conn, at(-3, 2), cost=None, effort=None, channel="web")
    feedback_left(conn, TIMED, "dana", at(1), ReviewState.APPROVED)
    plan(conn, at(1, 1), cost=None, effort=None, channel="cli", current=True)

    c, _ = signed_in_client(ctx)
    found = c.get("/api/reports/reviews").json()
    assert (found["reviews"], found["first_reviews"], len(found["rounds"])) == (1, 0, 1)
    previous = found["previous"]
    assert previous["until"] == found["since"]
    assert {k: previous[k] for k in ("reviews", "pull_requests", "first_reviews", "rounds")} == {
        "reviews": 2,
        "pull_requests": 1,
        "first_reviews": 1,
        "rounds": 1,
    }
    assert previous["median_first_review_hours"] == pytest.approx(2.0)


def plan(
    conn: sqlite3.Connection,
    at: str,
    *,
    cost: float | None,
    effort: PlanEffort | None,
    channel: str | None,
    current: bool = False,
) -> int:
    """A feedback plan for PROJ-1 that read `TIMED`, written at `at` by a run that cost `cost`; its id.

    Approved through `channel` where one is given, and superseded unless `current`.
    """
    run_id = worker_ran(conn, RunKind.FEEDBACK_PLAN, at, cost=cost)
    plan_id = present(
        records.insert(
            records.FeedbackPlan,
            ticket_key="PROJ-1",
            run_id=run_id,
            created_at=at,
            status=PlanStatus.SUPERSEDED if not current else PlanStatus.APPROVED,
            sha256="0" * 64,
            size=1,
            approved_sha256=None if channel is None else "0" * 64,
            approved_at=None if channel is None else at,
            approved_channel=channel,
            approved_reason="a one-line fix" if channel == "planner" else None,
            effort=effort,
        )
        .run(conn)
        .lastrowid,
    )
    records.update(records.Run).set(feedback_plan_id=plan_id).where("id = ?", run_id).run(conn)
    records.insert(records.FeedbackPlanPr, plan_id=plan_id, pr_url=TIMED).run(conn)
    return plan_id


def reviewed_by(
    conn: sqlite3.Connection,
    at: str,
    status: ReviewRunStatus,
    *,
    cost: float | None,
    purpose: str = "own",
) -> int:
    """A review run of `TIMED` that started at `at` and ended in `status`; its id."""
    tick = present(records.insert(records.Tick, started_at=at, dry_run=0).run(conn).lastrowid)
    return present(
        records.insert(
            records.ReviewRun,
            tick_id=tick,
            pr_url=TIMED,
            sha="abc",
            started_at=at,
            status=status,
            log_path="l",
            purpose=purpose,
            cost_usd=cost,
        )
        .run(conn)
        .lastrowid,
    )


def _iso(stamp: str) -> str:
    return db.parse_time(stamp).isoformat().replace("+00:00", "Z")


def test_windows_read_together_are_each_as_read_alone(backend: Backend) -> None:
    """Each window of several read at once, as the monthly report reads its months, is the report of it alone."""
    now = backend.clock()
    # Each of the mock's last two weeks' days, its months since April, and the window a page compares with.
    spans = [spend.window(now - timedelta(days=n), 1) for n in range(14)]
    spans += [(datetime(2026, m, 1, tzinfo=UTC), datetime(2026, m + 1, 1, tzinfo=UTC)) for m in range(4, 10)]
    spans += [spend.window(now, 30), spend.window_before(db.format_time(spend.window(now, 30)[0]), 30)]
    with backend.open() as ctx:
        found = review_report.windows(ctx.conn, spans)
        assert found == [review_report.between(ctx.conn, *span) for span in spans]
        assert review_report.windows(ctx.conn, []) == []
    # The mock's reviews are in them: a window's PRs are not cut to nothing.
    assert sum(len(r.prs) for r in found) > len(spans)
