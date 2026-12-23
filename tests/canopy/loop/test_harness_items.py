"""The attention items the harness raises from their causes (DESIGN §14, §37, ROADMAP M38).

Each of the twelve reasons over a journal written by hand, its observations fresh at `NOW`: raised while its cause
holds, and gone once the journal or a fresh observation shows the cause gone. One that rests on an observation is kept
while that observation is stale, or when the derivation could not run. Then through ticks: kept across a `skipped`
tick, an `overseer_failed` one, and an outage, and gone once a read shows its cause gone; and the overseer refused one
through its tool and its command alike.
"""

from __future__ import annotations

import json
from datetime import timedelta
from typing import TYPE_CHECKING, Final

import pytest

from canopy.core import db, plans, records
from canopy.core.vocab import Decider, NumberedItem, PassReason, PlanSplit, RunStatus, TickStatus
from canopy.loop import attention, harness_items, phases
from tests.canopy.helpers import (
    EPIC_PLAN,
    KEY,
    PLAN,
    UNOBSERVED_ITEM,
    WORKER_PR,
    context,
    decisions,
    epic_approved,
    epic_proposed,
    in_tick,
    messages,
    operator,
    overseer_calls,
    raises,
    running_run,
    waits,
)
from tests.canopy.observation_helpers import (
    FRESH,
    HEAD,
    NOW,
    OLD,
    PR,
    TRACKER,
    check,
    clock,
    held,
    number_of,
    observe_pr,
    observe_ticket,
    passed_over,
    review,
)

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Callable
    from pathlib import Path

    from tests.canopy.scenario_helpers import Scenario
    from tests.conftest import CanopyEnv

#: An item, as a test compares it: its ticket, reason, and repository.
type Found = tuple[str | None, str, str | None]


@pytest.fixture
def observed(canopy_env: CanopyEnv, conn: sqlite3.Connection) -> sqlite3.Connection:
    """KEY held and observed open with the queue label, its unit in `repo` with PR observed open at HEAD, all at FRESH.

    Returns the journal.
    """
    canopy_env.configure(canopy_env.user_file, TRACKER)
    held(canopy_env, conn, KEY)
    observe_ticket(conn)
    db.set_unit(conn, KEY, str(canopy_env.root), "repo", pr_url=PR)
    observe_pr(conn)
    conn.commit()
    return conn


def raised(env: CanopyEnv, *, derive: bool = True) -> list[Found]:
    """What the harness raises at NOW over `env`'s journal: from the derivation, or as if it raised, `derive` off."""
    ctx = context(env)
    found = harness_items.raised(ctx, phases.derive(ctx, NOW) if derive else None, NOW)
    return [(i.ticket_key, i.reason, i.repo) for i in found]


def reasons(env: CanopyEnv) -> set[str]:
    """The reasons of what the harness raises at NOW."""
    return {reason for _, reason, _ in raised(env)}


# Each reason's cause, written into the journal, and then what shows it gone.


def green(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """The PR's checks pass, and no person has approved it."""
    check(conn, "build", "completed", "success")


def pending(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """A check of the PR runs again: its CI is pending, so no row of review holds."""
    check(conn, "lint", "in_progress", None, run_id=12)


def approved(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """The PR's checks pass, and a person approved it."""
    green(env, conn)
    review(conn, 1, "carol", "approved", FRESH)


def merged(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """A read sees the PR merged."""
    conn.execute("UPDATE observed_prs SET state = 'merged'")


def untrusted(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """A reviewer `trust.trusted_reviewers` does not list comments on the PR."""
    review(conn, 1, "mallory", None, FRESH, "Rename it.", item="comment")


def answered(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """The operator answers about the feedback, after it, in canopy."""
    conn.commit()
    assert operator("reply", KEY, "Leave the name as it is.") == 0


def unreviewed_at_its_limit(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """The loop reviews its own PRs, each once; this one's was of an older head, and its head passes its checks."""
    env.configure(env.user_file, {"review": {"agent_prs": True}, "policy": {"max_reviews_per_pr": 1}})
    green(env, conn)
    reviewed(conn, sha="0ld1234")


def review_granted(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """The operator grants the PR another review."""
    conn.commit()
    assert operator("grant", PR, "review") == 0


def red_at_its_limit(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """A check of the PR failed, and its unit has had the one `resume` it may."""
    env.configure(env.user_file, {"policy": {"max_resume_attempts": 1}})
    check(conn, "build", "completed", "failure")
    tick_id = db.start_tick(conn, dry_run=False)
    slot = db.RunSlot("repo", env.root / "slot", "lease-1", "holder", "main")
    run_id = db.insert_run(
        conn,
        tick_id=tick_id,
        key=KEY,
        kind="resume",
        branch=f"agent/{KEY}-work",
        slots=[slot],
        runs_dir=env.state_dir / "runs",
    )
    db.finish_run(conn, "runs", run_id, RunStatus.DONE, None)


def resume_granted(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """The operator grants the unit another `resume`."""
    conn.commit()
    assert operator("grant", KEY, "resume", "--repo", "repo") == 0


def review_failed(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """The loop's review of the PR crashed."""
    reviewed(conn, status="crashed")


def reviewed_again(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """A newer review of the PR starts."""
    reviewed(conn, status="running")


def reviewed(conn: sqlite3.Connection, *, sha: str = HEAD, status: str = "done", findings: int = 0) -> None:
    """A review run of the PR at `sha`, which started at FRESH and is `status`, with `findings` if it ended done."""
    found = [{"severity": "major", "title": f"Finding {n}"} for n in range(1, findings + 1)]
    result = {"status": "done", "verdict": "findings" if found else "clean", "impact": "normal", "findings": found}
    conn.execute(
        "INSERT INTO review_runs (tick_id, pr_url, sha, ticket_key, repo, started_at, ended_at, status, result_json, "
        "log_path) VALUES (?, ?, ?, ?, 'repo', ?, ?, ?, ?, 'x')",
        (
            db.start_tick(conn, dry_run=False),
            PR,
            sha,
            KEY,
            FRESH,
            None if status == "running" else FRESH,
            status,
            json.dumps(result) if status == "done" else None,
        ),
    )


def plan_waits(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """A planner proposed a plan for the ticket, which waits on the operator."""
    ctx = context(env)
    run_id = running_run(ctx, KEY, private=False)
    db.finish_run(ctx.conn, "runs", run_id, RunStatus.DONE, None)
    plans.record(ctx.conn, KEY, run_id, plans.write(ctx.state_dir, KEY, run_id, PLAN))
    ctx.conn.commit()


def plan_approved(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """The operator approves the plan."""
    conn.commit()
    assert operator("plan", KEY, "--approve") == 0


def plan_changed(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """The operator approved the plan, and its file changed after."""
    plan_waits(env, conn)
    plan_approved(env, conn)
    plan = plans.history(conn, KEY)[-1]
    plans.path_for(env.state_dir, KEY, plan.run_id).write_text(f"{PLAN}\nAnd a second thing.\n")


def ticket_edited(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """The operator approved the plan, and the tracker reads the ticket's description otherwise after."""
    plan_waits(env, conn)
    plan_approved(env, conn)
    records.update(records.ObservedTicket).set(body="Retry twice, not three times.").where("key = ?", KEY).run(conn)


def epic_changed(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """The operator approved the plan before the ticket's first implement; a change of its epic's plan reached it."""
    plan_waits(env, conn)
    plan_approved(env, conn)
    # The plan's run, a stand-in, named a branch: the ticket has none before its implement.
    records.update(records.Ticket).set(branch=None).where("key = ?", KEY).run(conn)
    epic = records.insert(
        records.Epic,
        text="Move sessions to the new store.",
        project=None,
        tracker_epic=None,
        channel="cli",
        submitted_at=FRESH,
    )
    epic_id = db.rowid(epic.run(conn))
    member = records.insert(
        records.EpicMember,
        epic_id=epic_id,
        ticket_key=KEY,
        added_at=FRESH,
        added_channel="cli",
        changed_ids="C1 R2",
    )
    member.run(conn)


def drifted(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """KEY is a member of epic:1, whose plan is approved, and its plan, which departs from the epic's C1, waits."""
    conn.commit()
    epic_plan_id = epic_approved(env)
    assert operator("epic", "add", "epic:1", KEY, "--entry", "B1") == 0
    member_plan_waits(env, epic_plan_id)


def member_plan_waits(env: CanopyEnv, epic_plan_id: int, *, drift: tuple[str, ...] = ("C1",)) -> None:
    """A planner proposed KEY's plan against epic plan `epic_plan_id`, departing from `drift`, recorded at FRESH."""
    ctx = context(env)
    run_id = running_run(ctx, KEY, private=False)
    db.finish_run(ctx.conn, "runs", run_id, RunStatus.DONE, None)
    written = plans.write(ctx.state_dir, KEY, run_id, PLAN)
    with clock(FRESH):
        plans.record(ctx.conn, KEY, run_id, written, epic_plan_id=epic_plan_id, epic_drift=drift)
    ctx.conn.commit()


def queue_stuck(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """The PR's build passed two hours ago, and its merge queue's status still waits, as CI."""
    green(env, conn)
    (
        records.update(records.ObservedCheckRun)
        .set(observed_at=db.format_time(NOW - timedelta(hours=2)))
        .everything()
        .run(conn)
    )
    check(conn, "merge-queue", "queued", None, run_id=12)


def queue_given_a_role(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """The repository's map says the merge queue's status gates the merge."""
    env.configure(env.shared_file, {"repos": {"repo": {"checks": {"merge-queue": "merge"}}}})


def names_no_pr(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """The ticket's unit names a URL that is not a PR's as its PR, which no source reads."""
    db.set_unit(conn, KEY, str(env.root), "repo", pr_url=WORKER_PR)


def forgotten(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """The operator forgets the ticket's work, which drops its units."""
    conn.commit()
    assert operator("forget", KEY) == 0


#: Each reason: what raises it, the item, and what shows its cause gone.
CAUSES: Final[dict[str, tuple[Callable[[CanopyEnv, sqlite3.Connection], None], Found, Callable[..., None]]]] = {
    "needs_reviewer": (green, (KEY, "needs_reviewer", "repo"), pending),
    "ready_to_merge": (approved, (KEY, "ready_to_merge", "repo"), merged),
    "untrusted_review": (untrusted, (KEY, "untrusted_review", "repo"), answered),
    "review_limit": (unreviewed_at_its_limit, (KEY, "review_limit", "repo"), review_granted),
    "attempt_limit": (red_at_its_limit, (KEY, "attempt_limit", "repo"), resume_granted),
    "review_failed": (review_failed, (KEY, "review_failed", "repo"), reviewed_again),
    "plan_review": (plan_waits, (KEY, "plan_review", None), plan_approved),
    "plan_changed": (plan_changed, (KEY, "plan_changed", None), plan_approved),
    "ticket_changed": (ticket_edited, (KEY, "ticket_changed", None), plan_approved),
    "epic_changed": (epic_changed, (KEY, "epic_changed", None), plan_approved),
    "epic_drift": (drifted, (KEY, "epic_drift", None), plan_approved),
    "check_stuck": (queue_stuck, (KEY, "check_stuck", "repo"), queue_given_a_role),
    "unobserved_pr": (names_no_pr, (KEY, "unobserved_pr", "repo"), forgotten),
}


def test_the_causes_cover_every_reason_the_harness_raises() -> None:
    assert set(CAUSES) == harness_items.REASONS


@pytest.mark.parametrize("reason", sorted(CAUSES))
def test_an_item_is_raised_while_its_cause_holds_and_goes_when_it_is_gone(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
    reason: str,
) -> None:
    cause, item, gone = CAUSES[reason]
    cause(canopy_env, observed)
    observed.commit()
    assert item in raised(canopy_env)
    gone(canopy_env, observed)
    observed.commit()
    assert reason not in reasons(canopy_env)


def test_its_details_are_its_own_words(canopy_env: CanopyEnv, observed: sqlite3.Connection) -> None:
    red_at_its_limit(canopy_env, observed)
    untrusted(canopy_env, observed)
    observed.commit()
    ctx = context(canopy_env)
    found = {i.reason: i.detail for i in harness_items.raised(ctx, phases.derive(ctx, NOW), NOW)}
    assert found == {
        "untrusted_review": (
            f"{PR} has feedback from a reviewer `trust.trusted_reviewers` does not list: say what to do about it "
            f"with `canopy reply {KEY}`"
        ),
        "attempt_limit": (
            f"{KEY} in repo has had 1 resume runs and the limit is 1; `canopy grant {KEY} resume --repo repo` allows "
            "another"
        ),
    }
    assert "Rename it." not in json.dumps(found)


def test_ready_to_merge_counts_the_feedback_left_with_no_worker(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    """The operator looks before merging: what the overseer passed over, and why, until it is answered or resolved."""
    approved(canopy_env, observed)
    for ident in (2, 3, 4):
        review(observed, ident, "carol", None, FRESH, "A nit.", item="comment", thread=f"T{ident}")
    passed_over(observed, 2)
    passed_over(observed, 3, PassReason.WOULD_RESET_APPROVAL)
    passed_over(observed, 4)
    # A worker answered the third on its thread since; the cursor has passed it all.
    reply = review(observed, 5, "operator", None, FRESH, "CANOPY: Done.", item="comment", thread="T4")
    db.set_unit(observed, KEY, str(canopy_env.root), "repo", cursors={"review": str(reply)})
    observed.commit()
    ctx = context(canopy_env)
    found = {i.reason: i.detail for i in harness_items.raised(ctx, phases.derive(ctx, NOW), NOW)}
    assert found == {
        "ready_to_merge": (
            f"{PR} is approved by a person and waits to be merged; 2 feedback items left with no worker (optional, "
            f"would_reset_approval): canopy show {KEY}"
        ),
    }


def test_a_held_member_names_the_ids_that_reached_it_and_one_with_a_branch_is_only_told(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    """The item reads the dispatch guard's own test: once the ticket has a branch, nothing holds, and none is raised."""
    epic_changed(canopy_env, observed)
    observed.commit()
    ctx = context(canopy_env)
    [plan] = plans.history(observed, KEY)
    found = {i.reason: i.detail for i in harness_items.raised(ctx, phases.derive(ctx, NOW), NOW)}
    assert found["epic_changed"] == (
        f"epic:1's plan changed C1, R2 since you approved plan {plan.id} of {KEY}, so its implement waits: approve the "
        f"plan again if it still fits (canopy plan {KEY} --approve), or ask for a new one (canopy plan {KEY})"
    )
    records.update(records.Ticket).set(branch=f"agent/{KEY}-work").where("key = ?", KEY).run(observed)
    observed.commit()
    assert "epic_changed" not in reasons(canopy_env)


def test_needs_reviewer_and_ready_to_merge_name_the_gates_still_open(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    """CI passed: each sign-off and merge gate pending, and each gate failed, is named apart from it."""
    roles = {"owners": "human", "deploy/approval": "human", "merge-queue": "merge", "all-green": "rollup"}
    canopy_env.configure(canopy_env.shared_file, {"repos": {"repo": {"checks": roles}}})
    green(canopy_env, observed)
    check(observed, "owners", "in_progress", None, run_id=12)
    check(observed, "merge-queue", "queued", None, run_id=13)
    check(observed, "deploy/approval", "completed", "failure", run_id=14)
    check(observed, "all-green", "completed", "failure", run_id=15)
    observed.commit()
    ctx = context(canopy_env)
    found = {i.reason: i.detail for i in harness_items.raised(ctx, phases.derive(ctx, NOW), NOW)}
    assert found == {
        "needs_reviewer": (
            f"{PR} passes CI; human sign-off pending: `owners`; merge gate pending: `merge-queue`; gate failed: "
            "`deploy/approval` (human, failure), not CI, so no worker is sent to fix it; no person has approved it"
        ),
    }
    # Approved and signed off, it waits on the merge queue, whose status fails on a PR not yet in it.
    review(observed, 1, "carol", "approved", FRESH)
    check(observed, "owners", "completed", "success", run_id=16)
    check(observed, "deploy/approval", "completed", "success", run_id=17)
    check(observed, "merge-queue", "completed", "failure", run_id=18)
    observed.commit()
    found = {i.reason: i.detail for i in harness_items.raised(ctx, phases.derive(ctx, NOW), NOW)}
    assert found == {
        "ready_to_merge": (
            f"{PR} is approved by a person and waits to be merged; gate failed: `merge-queue` (merge, failure), not "
            "CI, so no worker is sent to fix it"
        ),
    }


def test_ready_to_merge_names_the_ci_that_failed_and_who_has_it(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    """Red CI behind the `ci` cursor is no `ci_red`, so an approved PR's item says it failed, not that it did not."""
    canopy_env.configure(canopy_env.shared_file, {"repos": {"repo": {"checks": {"gate": "merge"}}}})
    approved(canopy_env, observed)
    check(observed, "pr-merge", "completed", "failure", run_id=12)
    check(observed, "gate", "completed", "failure", run_id=13)
    flaky = number_of(observed, NumberedItem.CHECK_RUN, 12)
    db.set_unit(observed, KEY, str(canopy_env.root), "repo", cursors={"ci": str(flaky)})
    observed.commit()
    assert detail_of(canopy_env, "ready_to_merge") == (
        f"{PR} is approved by a person but CI failed: `pr-merge` (a worker was sent to it); gate failed: `gate` "
        "(merge, failure)"
    )
    # The worker judged it flaky, and the overseer holds it for the operator's rerun.
    with in_tick(observed, ends_ok=True):
        assert not overseer_calls(raises(KEY, "flaky_rerun", "d", repo="repo", item=flaky)).error
    assert detail_of(canopy_env, "ready_to_merge") == (
        f"{PR} is approved by a person but CI failed: `pr-merge` (held as flaky, waiting on your rerun); gate failed: "
        "`gate` (merge, failure)"
    )
    # Rerun and green, only the gate is left, and it is not CI.
    check(observed, "pr-merge", "completed", "success", run_id=14)
    observed.commit()
    assert detail_of(canopy_env, "ready_to_merge") == (
        f"{PR} is approved by a person and waits to be merged; gate failed: `gate` (merge, failure), not CI, so no "
        "worker is sent to fix it"
    )


def detail_of(env: CanopyEnv, reason: str) -> str:
    """The detail of the one item of `reason` the harness raises at NOW."""
    ctx = context(env)
    [found] = [i.detail for i in harness_items.raised(ctx, phases.derive(ctx, NOW), NOW) if i.reason == reason]
    return found


def test_needs_reviewer_claims_no_ci_where_only_gates_report(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    """A PR whose only check at its head is a gate passes no CI: the item says it has none, not that it passed."""
    canopy_env.configure(canopy_env.shared_file, {"repos": {"repo": {"checks": {"owners": "human"}}}})
    check(observed, "owners", "in_progress", None, run_id=12)
    observed.commit()
    ctx = context(canopy_env)
    found = {i.reason: i.detail for i in harness_items.raised(ctx, phases.derive(ctx, NOW), NOW)}
    assert found == {
        "needs_reviewer": f"{PR} has no CI checks; human sign-off pending: `owners`; no person has approved it",
    }


def test_a_unit_whose_pr_no_source_reads_names_its_url(canopy_env: CanopyEnv, observed: sqlite3.Connection) -> None:
    names_no_pr(canopy_env, observed)
    observed.commit()
    ctx = context(canopy_env)
    found = {i.reason: i.detail for i in harness_items.raised(ctx, phases.derive(ctx, NOW), NOW)}
    assert found == {"unobserved_pr": UNOBSERVED_ITEM}
    assert WORKER_PR in UNOBSERVED_ITEM


def test_an_unobserved_prs_item_names_its_url_without_a_credential(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    # Notification sinks send the item on, so a token a worker left in the URL stays in the journal.
    db.set_unit(observed, KEY, str(canopy_env.root), "repo", pr_url="https://me:token@example.test/pr/1?key=secret#x")
    observed.commit()
    ctx = context(canopy_env)
    [item] = harness_items.raised(ctx, phases.derive(ctx, NOW), NOW)
    assert f"names {WORKER_PR} as its PR" in item.detail
    assert "token" not in item.detail
    assert "secret" not in item.detail


def test_a_unit_whose_pr_is_observed_raises_no_unobserved_pr(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    # Observed open with nothing on it, and stale: neither is what no source reads.
    assert raised(canopy_env) == [(KEY, "needs_reviewer", "repo")]
    observed.execute("UPDATE observed_prs SET observed_at = ?", (OLD,))
    observed.commit()
    assert "unobserved_pr" not in reasons(canopy_env)


def test_an_unobserved_pr_is_kept_while_no_derivation_runs_until_its_work_is_forgotten(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    names_no_pr(canopy_env, observed)
    observed.commit()
    item = (KEY, "unobserved_pr", "repo")
    assert raise_in_an_ok_tick(canopy_env, observed) == [item]
    assert raised(canopy_env, derive=False) == [item]
    forgotten(canopy_env, observed)
    assert raised(canopy_env, derive=False) == []


def test_untrusted_feedback_raises_nothing_while_feedback_plans_plan_it(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    untrusted(canopy_env, observed)
    observed.commit()
    canopy_env.configure(canopy_env.user_file, {"policy": {"feedback_plan": "approve"}})
    assert "untrusted_review" not in reasons(canopy_env)


def test_canopys_own_review_untrusted_waits_on_the_operator(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    # Its findings are feedback: with `canopy:review` not trusted, they wait on the operator as anyone's do (§21).
    canopy_env.configure(canopy_env.user_file, {"review": {"agent_prs": True}})
    green(canopy_env, observed)
    reviewed(observed, findings=1)
    observed.commit()
    assert raised(canopy_env) == [(KEY, "untrusted_review", "repo")]
    answered(canopy_env, observed)
    assert raised(canopy_env) == [(KEY, "needs_reviewer", "repo")]


def test_a_running_worker_wants_no_run_so_raises_no_attempt_limit(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    red_at_its_limit(canopy_env, observed)
    observed.commit()
    running_run(context(canopy_env), KEY, private=False)
    assert "attempt_limit" not in reasons(canopy_env)


@pytest.mark.parametrize(
    ("steps", "split", "said"),
    [
        (2, None, ""),
        (2, PlanSplit.NONE, ""),
        (3, None, " (large, 3 steps)"),
        (3, PlanSplit.NONE, " (large, 3 steps)"),
        (4, PlanSplit.RECOMMENDED, " (large, 4 steps; its planner recommends a split)"),
        (1, PlanSplit.RECOMMENDED, " (its planner recommends a split)"),
    ],
)
def test_plan_review_marks_a_plan_past_the_bar_large_and_names_the_split_its_planner_recommends(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
    *,
    steps: int,
    split: PlanSplit | None,
    said: str,
) -> None:
    """The steps are the harness's count, whatever the planner said: a warning, which refuses nothing (DESIGN §25)."""
    ctx = context(canopy_env)
    run_id = running_run(ctx, KEY, private=False)
    db.finish_run(ctx.conn, "runs", run_id, RunStatus.DONE, None)
    text = PLAN + "".join(f"\n### Step {n}: Part {n}\n\nDo part {n}.\n" for n in range(1, steps + 1))
    plan = plans.record(ctx.conn, KEY, run_id, plans.write(ctx.state_dir, KEY, run_id, text), split=split)
    ctx.conn.commit()
    [found] = [i for i in harness_items.raised(ctx, None, NOW) if i.reason == harness_items.PLAN_REVIEW]
    assert found.detail == (
        f"plan {plan.id}{said} waits: canopy show {KEY}, then canopy plan {KEY} --approve or canopy reply {KEY}"
    )


def test_epic_drift_names_the_member_the_epic_and_the_ids(canopy_env: CanopyEnv, observed: sqlite3.Connection) -> None:
    """Never the plan's text: the ids, held to the epic's plan when the plan was recorded, and how to settle it."""
    drifted(canopy_env, observed)
    ctx = context(canopy_env)
    [found] = [i for i in harness_items.raised(ctx, None, NOW) if i.reason == harness_items.EPIC_DRIFT]
    plan = plans.history(ctx.conn, KEY)[-1]
    assert found.detail == (
        f"plan {plan.id} of {KEY} departs from epic:1's C1: approve it as written (canopy plan {KEY} --approve), or "
        f"ask for a new plan of either (canopy reply {KEY}, canopy reply epic:1)"
    )


def test_epic_drift_goes_when_the_operator_asks_for_a_new_plan_of_the_member(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    drifted(canopy_env, observed)
    assert operator("reply", KEY, "Keep to C1.") == 0
    assert "epic_drift" not in reasons(canopy_env)


def test_epic_drift_goes_when_the_operator_asks_for_a_new_plan_of_the_epic(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    drifted(canopy_env, observed)
    assert operator("reply", "epic:1", "Let PROJ-1 read the store its own way.") == 0
    assert "epic_drift" not in reasons(canopy_env)


def test_epic_drift_goes_when_the_operator_approves_the_epics_plan_again(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    """A member planned while the epic was planned again: its item holds until the new plan is approved."""
    observed.commit()
    epic_plan_id = epic_approved(canopy_env)
    assert operator("epic", "add", "epic:1", KEY, "--entry", "B1") == 0
    with clock(OLD):
        assert operator("reply", "epic:1", "Let PROJ-1 read the store its own way.") == 0
    member_plan_waits(canopy_env, epic_plan_id)
    assert "epic_drift" in reasons(canopy_env)
    epic_proposed(canopy_env, EPIC_PLAN.replace("read interface.", "read interface, as PROJ-1 reads it."))
    assert operator("plan", "epic:1", "--approve") == 0
    assert "epic_drift" not in reasons(canopy_env)


def test_epic_drift_goes_when_the_ticket_leaves_the_epic(canopy_env: CanopyEnv, observed: sqlite3.Connection) -> None:
    drifted(canopy_env, observed)
    assert operator("epic", "remove", "epic:1", KEY) == 0
    assert "epic_drift" not in reasons(canopy_env)


def test_a_member_plan_that_keeps_to_its_epic_raises_no_drift(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    observed.commit()
    epic_plan_id = epic_approved(canopy_env)
    assert operator("epic", "add", "epic:1", KEY, "--entry", "B1") == 0
    member_plan_waits(canopy_env, epic_plan_id, drift=())
    assert "plan_review" in reasons(canopy_env)
    assert "epic_drift" not in reasons(canopy_env)


def test_a_ticket_seen_closed_or_unlabeled_holds_no_item(canopy_env: CanopyEnv, observed: sqlite3.Connection) -> None:
    green(canopy_env, observed)
    plan_waits(canopy_env, observed)
    observed.commit()
    assert reasons(canopy_env) == {"needs_reviewer", "plan_review"}
    observed.execute("UPDATE observed_tickets SET labels = '[]'")
    observed.commit()
    assert raised(canopy_env) == []


#: The reasons whose cause rests on an observation, and what raises each.
OBSERVED: Final = sorted(harness_items.OBSERVED)


def raise_in_an_ok_tick(env: CanopyEnv, conn: sqlite3.Connection) -> list[Found]:
    """Record what the harness raises at NOW in a tick that ends `ok`, as a tick does, and return it."""
    ctx = context(env)
    found = harness_items.raised(ctx, phases.derive(ctx, NOW), NOW)
    with in_tick(conn, ends_ok=True) as tick_id:
        for i in found:
            db.record_decision(
                conn,
                tick_id,
                i.ticket_key,
                f"{attention.ACTION_PREFIX}{i.reason}",
                i.detail,
                repo=i.repo,
                pr=i.pr,
                decider=Decider.HARNESS,
            )
    conn.commit()
    return [(i.ticket_key, i.reason, i.repo) for i in found]


@pytest.mark.parametrize("reason", OBSERVED)
def test_an_item_resting_on_an_observation_is_kept_while_it_is_stale(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
    reason: str,
) -> None:
    cause, item, gone = CAUSES[reason]
    cause(canopy_env, observed)
    observed.commit()
    assert item in raise_in_an_ok_tick(canopy_env, observed)
    # A read failed for longer than `connect.max_age_minutes`: the PR's observation is stale, and so is the ticket's.
    observed.execute("UPDATE observed_prs SET observed_at = ?", (OLD,))
    observed.execute("UPDATE observed_tickets SET observed_at = ?", (OLD,))
    observed.commit()
    assert item in raised(canopy_env)
    # Read fresh again, the cause is gone, and so is the item.
    observed.execute("UPDATE observed_prs SET observed_at = ?", (FRESH,))
    observed.execute("UPDATE observed_tickets SET observed_at = ?", (FRESH,))
    gone(canopy_env, observed)
    observed.commit()
    assert reason not in reasons(canopy_env)


def test_a_stale_limit_goes_once_the_operator_lifts_it(canopy_env: CanopyEnv, observed: sqlite3.Connection) -> None:
    # The journal shows the cause gone, whatever the observation: a grant, read stale or not, ends the item.
    red_at_its_limit(canopy_env, observed)
    observed.commit()
    raise_in_an_ok_tick(canopy_env, observed)
    observed.execute("UPDATE observed_prs SET observed_at = ?", (OLD,))
    resume_granted(canopy_env, observed)
    assert raised(canopy_env) == []


def test_a_derivation_that_raised_keeps_every_item_resting_on_an_observation(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    green(canopy_env, observed)
    plan_waits(canopy_env, observed)
    observed.commit()
    raise_in_an_ok_tick(canopy_env, observed)
    # The plan still waits, read from the journal; the PR's item is kept as the latest `ok` tick listed it.
    assert raised(canopy_env, derive=False) == [(KEY, "plan_review", None), (KEY, "needs_reviewer", "repo")]


@pytest.mark.parametrize("status", [TickStatus.SKIPPED, TickStatus.OVERSEER_FAILED])
def test_a_tick_that_did_not_close_ok_leaves_the_harnesss_items(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
    status: TickStatus,
) -> None:
    green(canopy_env, observed)
    plan_waits(canopy_env, observed)
    observed.commit()
    found = raise_in_an_ok_tick(canopy_env, observed)
    assert sorted(found) == [(KEY, "needs_reviewer", "repo"), (KEY, "plan_review", None)]
    tick_id = db.start_tick(observed, dry_run=False)
    db.finish_tick(observed, tick_id, status, "test")
    observed.commit()
    assert sorted(attention.keys(attention.current(observed))) == sorted(found)


def test_a_tick_keeps_its_item_through_a_skipped_tick_a_failed_one_and_an_outage(
    scenario: Scenario,
    github_state: Path,
    notified: Path,
) -> None:
    # A private ticket, whose PR passes its checks and waits on a reviewer, and another for the overseer to decide.
    scenario.operator("start", KEY)
    scenario.seen("PROJ-2")
    db.set_unit(scenario.conn, KEY, str(scenario.env.root), "repo", pr_url=PR)
    scenario.conn.commit()
    passing = {"name": "build", "status": "completed", "conclusion": "success", "run_id": 11}
    github_state.write_text(json.dumps({"prs": {PR: {"checks": [passing]}}}))
    ticked = scenario.tick(*waits("PROJ-2"))
    [raised_by] = [d.decider for d in ticked.decisions if d.action == "attention:needs_reviewer"]
    assert raised_by is Decider.HARNESS
    assert scenario.attention() == [(KEY, "needs_reviewer")]
    assert scenario.state()["attention"] == []
    scenario.tick(code=1)  # a duty left undone
    scenario.tick(result="gave up", code=1)
    # GitHub is down for longer than an observation stays fresh: the tick closes `ok`, and drops nothing (#219).
    github_state.write_text(json.dumps({"down": True}))
    scenario.time_passes(minutes=31)
    outage = scenario.tick(*waits("PROJ-2"))
    assert outage.tick.status == TickStatus.OK
    assert scenario.attention() == [(None, "connector_failed"), (KEY, "needs_reviewer")]
    assert messages(notified)[-1].startswith("canopy attention: 1 new, 0 resolved\n+ - connector_failed")
    # Read again, a check runs: the PR no longer waits on a reviewer, and the item goes.
    running = {**passing, "status": "in_progress", "conclusion": None}
    github_state.write_text(json.dumps({"prs": {PR: {"checks": [running]}}}))
    scenario.tick(*waits("PROJ-2"))
    assert scenario.attention() == []
    assert messages(notified)[-1].startswith("canopy attention: 0 new, 2 resolved")


#: A build that passed, at the PR's head.
PASSING: Final = {"name": "build", "status": "completed", "conclusion": "success", "run_id": 11}


def github_checks(state: Path, *checks: dict[str, object]) -> None:
    """Make the fake GitHub hold PR open with `checks` at its head."""
    state.write_text(json.dumps({"prs": {PR: {"checks": [PASSING, *checks]}}}))


def test_a_merge_queues_check_holds_no_pr_from_its_reviewer(scenario: Scenario, github_state: Path) -> None:
    # A private ticket's PR passes its build, and its merge queue's status waits: it is never green on an open PR.
    scenario.operator("start", KEY)
    db.set_unit(scenario.conn, KEY, str(scenario.env.root), "repo", pr_url=PR)
    scenario.conn.commit()
    github_checks(github_state, {"name": "merge-queue", "status": "queued", "run_id": 12})
    scenario.tick(*waits(KEY))
    # As CI, it holds the PR at `ci_running` for good, and no one is asked to review it.
    assert scenario.attention() == []
    scenario.configures("workspace", repos={"repo": {"checks": {"merge-queue": "merge"}}})
    scenario.tick(*waits(KEY))
    assert scenario.attention() == [(KEY, "needs_reviewer")]
    # Its state is shown to the operator apart from CI.
    assert detail(scenario, "needs_reviewer") == (
        f"{PR} passes CI; merge gate pending: `merge-queue`; no person has approved it"
    )
    # Failing, as a queue's status does on a PR not yet in it, it is no more CI: the PR still passes its checks.
    github_checks(github_state, {"name": "merge-queue", "status": "completed", "conclusion": "failure", "run_id": 12})
    ticked = scenario.tick(*waits(KEY))
    assert [d.action for d in ticked.decisions if d.decider is Decider.HARNESS] == [
        "attention:needs_reviewer",
        "wait",
        "queried",
    ]
    assert scenario.attention() == [(KEY, "needs_reviewer")]
    assert detail(scenario, "needs_reviewer") == (
        f"{PR} passes CI; gate failed: `merge-queue` (merge, failure), not CI, so no worker is sent to fix it; no "
        "person has approved it"
    )
    assert ticked.runs == []


def test_an_ownership_check_that_waits_on_a_person_is_never_ci_red(scenario: Scenario, github_state: Path) -> None:
    scenario.operator("start", KEY)
    db.set_unit(scenario.conn, KEY, str(scenario.env.root), "repo", pr_url=PR)
    scenario.configures("workspace", repos={"repo": {"checks": {"owners": "human"}}})
    scenario.conn.commit()
    github_checks(github_state, {"name": "owners", "status": "in_progress", "run_id": 12})
    scenario.tick(*waits(KEY))
    assert scenario.attention() == [(KEY, "needs_reviewer")]
    # CI passed, and the sign-off is pending: the item says so, and the PR is not held at `ci_running`.
    assert detail(scenario, "needs_reviewer") == (
        f"{PR} passes CI; human sign-off pending: `owners`; no person has approved it"
    )
    # It fails until the right people approve: not `ci_red`, so nothing resumes a worker for ci.
    github_checks(github_state, {"name": "owners", "status": "completed", "conclusion": "failure", "run_id": 12})
    ticked = scenario.tick(*waits(KEY))
    assert [d.action for d in ticked.decisions if d.decider is Decider.HARNESS] == [
        "attention:needs_reviewer",
        "wait",
        "queried",
    ]
    assert ticked.runs == []
    [unit] = [d for d in phases.recorded(scenario.conn, ticked.tick.id) if d.repo == "repo"]
    assert unit.phases == (phases.Phase.GREEN_UNREVIEWED,)


def test_an_advisory_check_holds_nothing_pending_and_its_failure_is_the_operators(
    scenario: Scenario,
    github_state: Path,
) -> None:
    # An optional manual test's status recommends it, pending until someone runs it.
    scenario.operator("start", KEY)
    db.set_unit(scenario.conn, KEY, str(scenario.env.root), "repo", pr_url=PR)
    scenario.configures("workspace", repos={"repo": {"checks": {"manual/e2e": "advisory"}}})
    scenario.conn.commit()
    github_checks(github_state, {"name": "manual/e2e", "status": "pending", "run_id": 12})
    scenario.tick(*waits(KEY))
    # Pending, it asks nothing of anyone: the PR passes its checks, and the item names no gate.
    assert scenario.attention() == [(KEY, "needs_reviewer")]
    assert detail(scenario, "needs_reviewer") == f"{PR} passes its checks and no person has approved it"
    # Run and failed, it is shown to the operator apart from CI: not `ci_red`, so no worker is sent.
    github_checks(github_state, {"name": "manual/e2e", "status": "completed", "conclusion": "failure", "run_id": 12})
    ticked = scenario.tick(*waits(KEY))
    assert detail(scenario, "needs_reviewer") == (
        f"{PR} passes CI; advisory check failed: `manual/e2e` (failure), not CI, so no worker is sent to fix it; no "
        "person has approved it"
    )
    assert ticked.runs == []
    [unit] = [d for d in phases.recorded(scenario.conn, ticked.tick.id) if d.repo == "repo"]
    assert unit.phases == (phases.Phase.GREEN_UNREVIEWED,)


#: A merge queue's status, waiting as it does on every open PR.
QUEUED: Final[dict[str, object]] = {"name": "merge-queue", "status": "queued", "run_id": 12}


def queued_on_a_pr(scenario: Scenario, github_state: Path, *checks: dict[str, object]) -> None:
    """Start KEY privately, its unit's PR passing its build with `checks` beside it, and tick once."""
    scenario.operator("start", KEY)
    db.set_unit(scenario.conn, KEY, str(scenario.env.root), "repo", pr_url=PR)
    scenario.conn.commit()
    github_checks(github_state, *checks)
    scenario.tick(*waits(KEY))


def detail(scenario: Scenario, reason: str) -> str:
    """The detail of the one item for `reason` on the list."""
    [found] = [i.detail for i in attention.current(scenario.conn) if i.reason == reason]
    return found


def stuck(scenario: Scenario) -> str:
    """The detail of the one `check_stuck` item on the list."""
    return detail(scenario, attention.CHECK_STUCK)


def test_a_check_pending_long_after_the_others_finished_names_the_key_to_set(
    scenario: Scenario,
    github_state: Path,
) -> None:
    queued_on_a_pr(scenario, github_state, QUEUED)
    # Within the hour after the build passed, the queue's status may be a slow build: nothing is raised.
    scenario.time_passes(minutes=59)
    scenario.tick(*waits(KEY))
    assert scenario.attention() == []
    scenario.time_passes(minutes=2)
    scenario.tick(*waits(KEY))
    assert scenario.attention() == [(KEY, "check_stuck")]
    detail = stuck(scenario)
    assert detail.startswith(f"`merge-queue` is still pending on {PR} at abc1234, with nothing there changing for over")
    assert detail.endswith(
        '`[repos.repo.checks]`: `"merge-queue" = "merge"` for a merge queue, `"human"` for a sign-off, `"rollup"` for '
        'a job that only waits on the others, `"advisory"` for an optional one that waits to be run, or `"ignore"`',
    )
    # Given its role, it holds the PR no longer, and its reviewer is asked for instead.
    scenario.configures("workspace", repos={"repo": {"checks": {"merge-queue": "merge"}}})
    scenario.tick(*waits(KEY))
    assert scenario.attention() == [(KEY, "needs_reviewer")]


def test_a_stuck_check_that_completes_or_a_new_head_ends_its_item(scenario: Scenario, github_state: Path) -> None:
    queued_on_a_pr(scenario, github_state, QUEUED)
    scenario.time_passes(minutes=61)
    scenario.tick(*waits(KEY))
    assert scenario.attention() == [(KEY, "check_stuck")]
    # A push moves the head: its build has not run long enough there to tell.
    pushed = {"pr": {"head_sha": "def5678"}, "checks": [{**PASSING, "run_id": 21}, {**QUEUED, "run_id": 22}]}
    github_state.write_text(json.dumps({"prs": {PR: pushed}}))
    scenario.tick(*waits(KEY))
    assert scenario.attention() == []
    scenario.time_passes(minutes=61)
    scenario.tick(*waits(KEY))
    assert scenario.attention() == [(KEY, "check_stuck")]
    assert "at def5678," in stuck(scenario)
    # It was slow after all: done, the PR is green.
    done = {**QUEUED, "run_id": 22, "status": "completed", "conclusion": "success"}
    github_state.write_text(json.dumps({"prs": {PR: {**pushed, "checks": [{**PASSING, "run_id": 21}, done]}}}))
    scenario.tick(*waits(KEY))
    assert scenario.attention() == [(KEY, "needs_reviewer")]


@pytest.mark.parametrize(
    ("beside", "held"),
    [
        # Another check still runs, and nothing has changed at the head since: the build may never finish.
        ({"name": "e2e", "status": "in_progress", "run_id": 13}, "`e2e`, `merge-queue` still pending"),
        # Another failed: the PR is red, but held at `ci_running`, which comes first, so no worker is sent.
        (
            {"name": "lint", "status": "completed", "conclusion": "failure", "run_id": 13},
            "`merge-queue` still pending; `lint` failed",
        ),
    ],
    ids=["another-pending", "another-failed"],
)
def test_a_build_held_pending_with_nothing_changing_asks_for_it_to_run_again(
    scenario: Scenario,
    github_state: Path,
    beside: dict[str, object],
    held: str,
) -> None:
    """As a build aborted, its status lost, or never started leaves it (#2746)."""
    queued_on_a_pr(scenario, github_state, QUEUED, beside)
    scenario.time_passes(minutes=59)
    scenario.tick(*waits(KEY))
    assert attention.CHECK_STUCK not in {reason for _, reason in scenario.attention()}
    scenario.time_passes(minutes=2)
    scenario.tick(*waits(KEY))
    assert stuck(scenario) == (
        f"{PR} at abc1234 is held at ci_running, with nothing there changing for over 60 minutes: {held}; if its build "
        "was aborted, or its status lost, run it again or push again"
    )


def test_a_check_that_changes_state_restarts_the_wait(scenario: Scenario, github_state: Path) -> None:
    """A slow build whose jobs still start and end is not stuck: each change times the wait afresh (#2746)."""
    running: dict[str, object] = {"name": "e2e", "status": "queued", "run_id": 13}
    queued_on_a_pr(scenario, github_state, QUEUED, running)
    scenario.time_passes(minutes=50)
    github_checks(github_state, QUEUED, {**running, "status": "in_progress"})
    scenario.tick(*waits(KEY))
    scenario.time_passes(minutes=50)
    scenario.tick(*waits(KEY))
    assert attention.CHECK_STUCK not in {reason for _, reason in scenario.attention()}
    scenario.time_passes(minutes=11)
    scenario.tick(*waits(KEY))
    assert "`e2e`, `merge-queue` still pending" in stuck(scenario)


def test_a_required_check_that_never_reports_at_a_head_with_nothing_else_is_timed_from_the_push(
    scenario: Scenario,
    github_state: Path,
) -> None:
    """No check at the head, only a gate or none: the wait runs from when the head was first seen (#2746)."""
    scenario.configures("workspace", repos={"repo": {"checks": {"ci/main": {"required": True}}}})
    scenario.operator("start", KEY)
    db.set_unit(scenario.conn, KEY, str(scenario.env.root), "repo", pr_url=PR)
    scenario.conn.commit()
    github_state.write_text(json.dumps({"prs": {PR: {"checks": []}}}))
    scenario.tick(*waits(KEY))
    scenario.time_passes(minutes=59)
    scenario.tick(*waits(KEY))
    assert scenario.attention() == []
    scenario.time_passes(minutes=2)
    scenario.tick(*waits(KEY))
    assert scenario.attention() == [(KEY, "check_stuck")]
    assert stuck(scenario).startswith(f"`ci/main` has not reported on {PR} at abc1234, with nothing there changing")


def test_a_required_check_that_never_reports_holds_the_pr_and_names_the_key_to_fix(
    scenario: Scenario,
    github_state: Path,
) -> None:
    """A CI check the map requires, its name mistyped or its workflow gone, never lets the PR pass its checks."""
    scenario.configures("workspace", repos={"repo": {"checks": {"ci/main": {"required": True}}}})
    queued_on_a_pr(scenario, github_state)
    # Only the build reported: the PR does not pass its checks, so no one is asked to review it.
    assert scenario.attention() == []
    scenario.time_passes(minutes=61)
    scenario.tick(*waits(KEY))
    assert scenario.attention() == [(KEY, "check_stuck")]
    assert stuck(scenario) == (
        f"`ci/main` has not reported on {PR} at abc1234, with nothing there changing for over 60 minutes, and "
        '`[repos.repo.checks]` requires it, holding it at ci_running; if `"ci/main"` is not the check\'s name there, '
        "or it no longer runs, correct it or drop its `required`"
    )
    # Once it reports and passes, the PR waits on its reviewer.
    github_checks(github_state, {"name": "ci/main", "status": "completed", "conclusion": "success", "run_id": 12})
    scenario.tick(*waits(KEY))
    assert scenario.attention() == [(KEY, "needs_reviewer")]


def test_required_checks_that_never_report_are_named_together(scenario: Scenario, github_state: Path) -> None:
    """Two required checks not reported are not two slow builds: one item names both, and each key to check."""
    required = {"ci/main": {"required": True}, "ci/e2e": {"required": True}}
    scenario.configures("workspace", repos={"repo": {"checks": required}})
    queued_on_a_pr(scenario, github_state)
    scenario.time_passes(minutes=61)
    scenario.tick(*waits(KEY))
    assert scenario.attention() == [(KEY, "check_stuck")]
    assert stuck(scenario) == (
        f"`ci/e2e`, `ci/main` have not reported on {PR} at abc1234, with nothing there changing for over 60 minutes, "
        'and `[repos.repo.checks]` requires them, holding it at ci_running; where one of `"ci/e2e"`, `"ci/main"` '
        "is not the check's name there, or it no longer runs, correct it or drop its `required`"
    )
    # One of them reporting, still running, leaves a build that may be slow: nothing is raised.
    github_checks(github_state, {"name": "ci/main", "status": "in_progress", "run_id": 12})
    scenario.tick(*waits(KEY))
    assert scenario.attention() == []


def test_a_required_check_beside_commit_statuses_alone_is_timed_from_their_runs(
    scenario: Scenario,
    github_state: Path,
) -> None:
    """A commit status has no run id, so its ended run at the head times the wait, as a check run's would."""
    scenario.configures("workspace", repos={"repo": {"checks": {"ci/main": {"required": True}}}})
    scenario.operator("start", KEY)
    db.set_unit(scenario.conn, KEY, str(scenario.env.root), "repo", pr_url=PR)
    scenario.conn.commit()
    status = {"name": "ci/legacy", "status": "completed", "conclusion": "success"}
    github_state.write_text(json.dumps({"prs": {PR: {"checks": [status]}}}))
    scenario.tick(*waits(KEY))
    scenario.time_passes(minutes=59)
    scenario.tick(*waits(KEY))
    assert scenario.attention() == []
    scenario.time_passes(minutes=2)
    scenario.tick(*waits(KEY))
    assert scenario.attention() == [(KEY, "check_stuck")]
    assert stuck(scenario).startswith(f"`ci/main` has not reported on {PR} at abc1234, with nothing there changing")


@pytest.mark.parametrize("reason", sorted(harness_items.REASONS))
def test_the_overseer_is_refused_an_item_the_harness_raises(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    reason: str,
) -> None:
    held(canopy_env, conn, KEY)
    conn.commit()
    with in_tick(conn) as tick_id:
        said = overseer_calls(raises(KEY, reason, "d"))
        assert said.error
        assert "refused (raised)" in said.text
        [(action, why)] = decisions(conn, tick_id)
    assert action == "refused:raised"
    assert why == f"the harness raises {reason} itself while its cause holds, and ends it when the cause is gone"
    assert attention.current(conn) == []


def test_the_overseer_still_records_an_item_of_judgment(canopy_env: CanopyEnv, conn: sqlite3.Connection) -> None:
    held(canopy_env, conn, KEY)
    conn.commit()
    with in_tick(conn) as tick_id:
        assert not overseer_calls(raises(KEY, "needs_author", "asks about intent")).error
    assert decisions(conn, tick_id) == [("attention:needs_author", "asks about intent")]
