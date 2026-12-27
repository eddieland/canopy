"""A PR's head canopy has reviewed: the harness's wait, or the overseer's with a block that says so (#2448, #2681)."""

import json
import random
import sqlite3
from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final
from unittest import mock

import pytest

from canopy.core import conversation, db, records, review_runs
from canopy.core.vocab import Decider, OverrideKind, Phase, ReviewRunStatus
from canopy.loop import review_tools, tick, tools
from canopy.reviews import start as review_start
from canopy.runs import reconcile
from tests.canopy.conftest import Ws
from tests.canopy.helpers import context, in_tick, observed_pr, present, review_comment, ticket_sets, waits
from tests.canopy.review_helpers import CLEAN, FINDINGS, PR, REPORT, THEIRS, head, reviewer_reports
from tests.canopy.scenario_helpers import Scenario, reviews
from tests.conftest import CanopyEnv, GitPool, Journals, git

KEY: Final = "PROJ-1"
#: The PR of KEY's other unit, in a workspace of two repositories.
WEB: Final = "https://github.com/acme/web/pull/9"
PASSED: Final = {"name": "build", "status": "completed", "conclusion": "success"}
#: Two weeks and a day: past the window of the reviews the block lists (`view.RECENT`).
LONG_AGO: Final = 15 * 24
#: A review whose one finding is less severe than `review.min_severity`, so canopy holds it for the operator.
HELD: Final = {**REPORT, "findings": REPORT["findings"][1:]}


def green(sha: str, *items: dict[str, object]) -> dict[str, Any]:
    """A PR as the fake GitHub holds it: its head `sha` passes its checks, no person approved it, and it has `items`."""
    return {"pr": {"head_sha": sha}, "checks": [PASSED], "reviews": list(items)}


def github_holds(state: Path, prs: Mapping[str, object], **others: object) -> None:
    state.write_text(json.dumps({"prs": dict(prs), **others}))


def harness_waits(scenario: Scenario) -> None:
    """Run a tick, which must leave no ticket to an overseer, the harness recording KEY's `wait`."""
    ticked = scenario.tick()
    assert present(ticked.tick.summary).startswith("no overseer")
    [wait] = [d for d in ticked.decisions if d.action == "wait"]
    assert (wait.ticket_key, wait.decider) == (KEY, Decider.HARNESS)
    assert wait.rationale.startswith("green_unreviewed: ")


def reviewed(scenario: Scenario) -> list[dict[str, Any]]:
    """The PRs the state block says canopy reviewed."""
    prs: list[dict[str, Any]] = scenario.state()["reviews"].get("prs", [])
    return prs


@pytest.mark.usefixtures("reviewing")
def test_a_reviewed_head_with_an_optional_item_left_is_the_harnesss_wait(
    scenario: Scenario,
    git_pool: GitPool,
    github_state: Path,
) -> None:
    """The ticket of #2448: once the overseer passes its one item, no overseer is given it (#2813)."""
    sha = head(git_pool)
    scenario.configures(trust={"trusted_reviewers": ["octocat"]})
    github_holds(github_state, {PR: green(sha, review_comment(502, "octocat", "A nit."))})
    scenario.review(reviews(sha, ticket=KEY), reviewer=reviewer_reports(CLEAN))
    scenario.tick(*waits(KEY))
    [unit] = scenario.state()["observations"]["tickets"][0]["units"]
    number = str(unit["reviews"][0]["number"])
    scenario.tick(ticket_sets(KEY, repo="repo", cursors={"review": number}, passed={number: "optional"}), *waits(KEY))
    harness_waits(scenario)
    scenario.time_passes(hours=LONG_AGO)
    harness_waits(scenario)


@pytest.mark.usefixtures("reviewing")
def test_a_reviewed_head_whose_findings_are_held_is_the_harnesss_wait(
    scenario: Scenario,
    git_pool: GitPool,
    github_state: Path,
) -> None:
    sha = head(git_pool)
    scenario.configures("private", review={"min_severity": "major"})
    github_holds(github_state, {PR: green(sha)})
    scenario.review(reviews(sha, ticket=KEY), reviewer=reviewer_reports(HELD))
    harness_waits(scenario)


@pytest.mark.usefixtures("reviewing")
def test_a_head_whose_findings_wait_for_the_operator_is_said_reviewed_however_long_ago(
    scenario: Scenario,
    git_pool: GitPool,
    github_state: Path,
) -> None:
    """Findings no one said to address are `untrusted_review`, so the ticket is the overseer's until the operator is."""
    sha = head(git_pool)
    github_holds(github_state, {PR: green(sha)})
    run = scenario.review(reviews(sha, ticket=KEY), reviewer=reviewer_reports(FINDINGS)).id
    for _ in range(2):
        scenario.tick(*waits(KEY))
        [pr] = reviewed(scenario)
        assert (pr["repo"], pr["latest"]["run_id"]) == ("repo", run)
        assert scenario.ticket_state()["units"][0]["head_review"] == "reviewed"
        assert pr["latest"]["findings"] == ["retry never stops"]
        assert [action for action, _ in scenario.refuses(reviews(sha, ticket=KEY))] == ["refused:reviewed"]
        # A review of two weeks ago left the block, while its head still waited on the operator.
        scenario.time_passes(hours=LONG_AGO)


@pytest.mark.usefixtures("reviewing")
@pytest.mark.parametrize("report", [CLEAN, HELD], ids=["clean", "held"])
def test_a_reviewed_head_beside_a_unit_that_needs_judgment_is_said_reviewed_however_long_ago(
    ws: Ws,
    ws_scenario: Scenario,
    github_state: Path,
    report: dict[str, Any],
) -> None:
    """One unit's row of judgment leaves the ticket whole to the overseer, its other unit's reviewed head with it."""
    sha = git("rev-parse", "main", cwd=ws.origins["api"])
    ws_scenario.configures("private", review={"min_severity": "major"})
    for repo, url in (("api", PR), ("web", WEB)):
        db.set_unit(ws_scenario.conn, KEY, str(ws.root), repo, pr_url=url)
    github_holds(github_state, {PR: green(sha), WEB: {"pr": {"mergeable": "conflicting"}}})
    run = ws_scenario.review(reviews(sha, ticket=KEY, repo="api"), reviewer=reviewer_reports(report)).id
    for _ in range(2):
        ws_scenario.tick(*waits(KEY), dry_run=True)
        assert "harness" not in ws_scenario.state()
        [pr] = reviewed(ws_scenario)
        assert (pr["repo"], pr["latest"]["run_id"]) == ("api", run)
        assert ws_scenario.ticket_state()["units"][0]["head_review"] == "reviewed"
        assert [a for a, _ in ws_scenario.refuses(reviews(sha, ticket=KEY, repo="api"))] == ["refused:reviewed"]
        ws_scenario.time_passes(hours=LONG_AGO)


@pytest.mark.usefixtures("reviewing")
def test_a_pr_the_review_query_finds_is_said_reviewed_however_long_ago(
    scenario: Scenario,
    git_pool: GitPool,
    github_state: Path,
) -> None:
    sha = head(git_pool)
    scenario.configures("private", review={"query": "is:open is:pr"})
    scenario.configures("workspace", repos={"repo": {"url": "https://github.com/acme/api.git"}})
    github_holds(github_state, {PR: green("b" * 40), THEIRS: green(sha)}, review=[THEIRS])
    run = scenario.review(reviews(sha, THEIRS), reviewer=reviewer_reports(CLEAN)).id
    scenario.time_passes(hours=LONG_AGO)
    # The first tick reads the query, and the next the PR it found.
    scenario.tick(*waits(KEY), dry_run=True)
    scenario.tick(*waits(KEY), dry_run=True)
    [pr] = reviewed(scenario)
    assert (pr["url"], pr["latest"]["run_id"]) == (THEIRS, run)
    [observed] = scenario.state()["observations"]["review_prs"]
    assert observed["head_review"] == "reviewed"
    # Found no more, it is no one's to review.
    github_holds(github_state, {PR: green("b" * 40), THEIRS: green(sha)})
    scenario.tick(*waits(KEY), dry_run=True)
    assert reviewed(scenario) == []


@pytest.mark.usefixtures("reviewing")
def test_a_review_before_attachment_is_checked_for_each_ticket_that_names_the_pr(
    scenario: Scenario,
    github_state: Path,
) -> None:
    """A query review belongs to the PR; persona eligibility belongs to the particular ticket's ask."""
    sha, other = "a" * 40, "PROJ-2"
    scenario.configures(personas={"reviewers": ["skeptic", "explainer"]})
    record_review(scenario.conn, scenario.env.state_dir, THEIRS, sha, persona="skeptic")
    for key in (KEY, other):
        db.set_unit(scenario.conn, key, str(scenario.env.root), "repo", pr_url=THEIRS)
    scenario.operator("persona", other, "minimalist", "--agent", "reviewer")
    pr = green(sha)
    pr["pr"]["mergeable"] = "conflicting"  # The overseer still sees the ticket whose review is done.
    github_holds(github_state, {THEIRS: pr})
    scenario.tick(*waits(KEY, other), dry_run=True)
    assert unit_of(scenario, KEY)["head_review"] == "owed"
    assert unit_of(scenario, other)["head_review"] == "reviewed"
    assert Phase.REVIEW_PENDING in derived(scenario, KEY)
    assert Phase.REVIEW_PENDING not in derived(scenario, other)
    assert [d.action for d in scenario.refuses(reviews(sha, THEIRS, ticket=other)).decisions] == ["refused:reviewed"]
    asked = scenario.tick(reviews(sha, THEIRS, ticket=KEY), *waits(KEY, other), dry_run=True)
    assert [d.action for d in asked.decisions if d.pr == THEIRS] == ["dispatch:review"]


@pytest.mark.usefixtures("reviewing")
def test_an_override_and_a_clean_later_persona_do_not_hide_the_finding_phase(
    scenario: Scenario,
    github_state: Path,
) -> None:
    """A clean result in one persona leaves another persona's blocking finding for the normal decision."""
    sha = "a" * 40
    scenario.configures(
        personas={"reviewers": ["skeptic", "explainer"]},
        trust={"trusted_reviewers": ["canopy:review"]},
    )
    record_review(scenario.conn, scenario.env.state_dir, PR, sha, ticket=KEY, persona="skeptic", result=FINDINGS)
    latest = record_review(scenario.conn, scenario.env.state_dir, PR, sha, ticket=KEY, persona="explainer")
    scenario.operator("persona", KEY, "minimalist", "--agent", "reviewer")
    github_holds(github_state, {PR: green(sha)})
    scenario.tick(*waits(KEY), dry_run=True)
    assert unit_of(scenario)["head_review"] == "reviewed"
    assert Phase.REVIEW_FINDINGS in derived(scenario)
    [pr] = reviewed(scenario)
    assert (pr["latest"]["run_id"], pr["latest"]["verdict"]) == (latest, "clean")
    assert [d.action for d in scenario.refuses(reviews(sha, ticket=KEY)).decisions] == ["refused:reviewed"]


@pytest.mark.usefixtures("reviewing")
def test_an_attached_query_review_and_new_operator_input_are_two_separate_decisions(
    scenario: Scenario,
    github_state: Path,
) -> None:
    """Trusted feedback and a reply are shown on the ticket even when the query review had no ticket."""
    sha = "a" * 40
    scenario.configures(trust={"trusted_reviewers": ["octocat"]})
    record_review(scenario.conn, scenario.env.state_dir, THEIRS, sha)
    db.set_unit(scenario.conn, KEY, str(scenario.env.root), "repo", pr_url=THEIRS)
    assert [d.action for d in scenario.refuses(reviews(sha, THEIRS, ticket=KEY)).decisions] == ["refused:reviewed"]
    github_holds(github_state, {THEIRS: green(sha, review_comment(502, "octocat", "Fix the retry."))})
    scenario.tick(*waits(KEY), dry_run=True)
    assert unit_of(scenario)["head_review"] == "reviewed"
    assert Phase.CHANGES_REQUESTED in derived(scenario)
    scenario.operator("reply", KEY, "Please address the retry.")
    scenario.tick(*waits(KEY), dry_run=True)
    assert scenario.ticket_state()["operator"]["new_operator_messages"][0]["body"] == "Please address the retry."
    assert unit_of(scenario)["head_review"] == "reviewed"


@pytest.mark.usefixtures("reviewing")
def test_an_outsiders_new_edited_resolved_and_deleted_note_cannot_change_head_eligibility(
    scenario: Scenario,
    github_state: Path,
) -> None:
    sha = "a" * 40
    record_review(scenario.conn, scenario.env.state_dir, PR, sha, ticket=KEY)
    assert [d.action for d in scenario.refuses(reviews(sha, ticket=KEY)).decisions] == ["refused:reviewed"]
    comment = review_comment(502, "outsider", "First version.")
    edited = {**comment, "body": "Second version."}
    resolved = {
        **edited,
        "thread": {"id": "PRRT_502", "path": "src/app.py", "line": 3, "side": "right", "resolved": True},
    }
    for feedback in ((comment,), (edited,), (resolved,), ()):
        pr = green(sha, *feedback)
        pr["pr"]["mergeable"] = "conflicting"  # Leave the ticket for the overseer once the note is gone.
        github_holds(github_state, {PR: pr})
        scenario.tick(*waits(KEY), dry_run=True)
        assert unit_of(scenario)["head_review"] == "reviewed"
        assert Phase.CONFLICTED in derived(scenario)
        found = records.select(records.ObservedReview).where("pr_url = ? AND id = ?", PR, 502).one(scenario.conn)
        if feedback:
            assert present(found).body == feedback[0]["body"]
            assert bool(present(found).resolved) == (feedback == (resolved,))
        else:
            assert found is None


@pytest.mark.usefixtures("reviewing")
@pytest.mark.parametrize("condition", ["closed", "stale_check", "passed_failure"])
def test_a_review_never_erases_the_units_phase_when_no_new_review_or_ci_work_is_due(
    scenario: Scenario,
    github_state: Path,
    condition: str,
) -> None:
    sha = "a" * 40
    record_review(scenario.conn, scenario.env.state_dir, PR, sha, ticket=KEY)
    pr = green(sha)
    if condition == "closed":
        pr["pr"]["state"] = "closed"
    else:
        pr["checks"] = [{**PASSED, "conclusion": "stale" if condition == "stale_check" else "failure"}]
    github_holds(github_state, {PR: pr})
    if condition == "passed_failure":
        scenario.tick(*waits(KEY), dry_run=True)
        [failed] = scenario.state()["observations"]["tickets"][0]["units"][0]["checks"]["failed"]
        db.set_unit(scenario.conn, KEY, str(scenario.env.root), "repo", cursors={"ci": str(failed["number"])})
    db.set_unit(scenario.conn, KEY, str(scenario.env.root), "repo", phase=Phase.GREEN_UNREVIEWED)
    actions = scenario.tick(*waits(KEY), dry_run=True).decisions
    assert any(d.ticket_key == KEY and d.action == "wait" for d in actions)
    assert unit_of(scenario)["phase"] == Phase.GREEN_UNREVIEWED
    assert Phase.REVIEW_PENDING not in derived(scenario)


@pytest.mark.usefixtures("reviewing")
def test_a_failed_review_at_the_limit_keeps_the_human_approval_row(
    scenario: Scenario,
    github_state: Path,
) -> None:
    sha = "a" * 40
    scenario.configures(policy={"max_reviews_per_pr": 1})
    record_review(scenario.conn, scenario.env.state_dir, PR, sha, ticket=KEY, status=ReviewRunStatus.FAILED)
    github_holds(github_state, {PR: green(sha)})
    told = scenario.tick(*waits(KEY), dry_run=True)
    assert unit_of(scenario)["head_review"] == "review_limit"
    assert {Phase.GREEN_UNREVIEWED, Phase.REVIEW_PENDING} <= set(derived(scenario))
    assert any(d.action == "attention:review_limit" for d in told.decisions)
    assert any(d.action == "attention:needs_reviewer" for d in told.decisions)
    assert scenario.refuses(reviews(sha, ticket=KEY)).decisions[0].action == "refused:review_limit"


@pytest.mark.usefixtures("reviewing")
def test_a_refusal_and_a_reply_at_the_same_millisecond_do_not_affect_each_other(
    scenario: Scenario,
    github_state: Path,
) -> None:
    sha = "a" * 40
    record_review(scenario.conn, scenario.env.state_dir, PR, sha, ticket=KEY)
    [refused] = scenario.refuses(reviews(sha, ticket=KEY)).decisions
    with mock.patch.object(db, "now", return_value=refused.created_at):
        conversation.reply(scenario.conn, conversation.Ref("ticket", KEY), "Use a bounded retry.", channel="cli")
    [reply] = conversation.operator_messages_after(scenario.conn, KEY, 0)
    assert refused.created_at == reply.at
    pr = green(sha)
    pr["pr"]["mergeable"] = "conflicting"
    github_holds(github_state, {PR: pr})
    scenario.tick(*waits(KEY), dry_run=True)
    assert unit_of(scenario)["head_review"] == "reviewed"
    assert scenario.ticket_state()["operator"]["new_operator_messages"][0]["body"] == reply.body


@pytest.mark.usefixtures("reviewing")
def test_only_the_first_live_ask_starts_settling_for_a_head(scenario: Scenario, github_state: Path) -> None:
    sha = "a" * 40
    scenario.configures(review={"settle_minutes": 5})
    github_holds(github_state, {PR: green(sha)})
    scenario.tick(*waits(KEY), dry_run=True)
    assert unit_of(scenario)["head_review"] == "settling"
    assert "settles_at" not in unit_of(scenario)
    assert review_runs.review_head_seen_at(scenario.conn, PR, sha) is None

    [refused] = scenario.refuses(reviews(sha, ticket=KEY)).decisions
    assert refused.action == "refused:settling"
    scenario.tick(*waits(KEY), dry_run=True)
    assert unit_of(scenario)["head_review"] == "settling"
    assert "settles_at" in unit_of(scenario)

    scenario.time_passes(minutes=6)
    asked = scenario.tick(reviews(sha, ticket=KEY), *waits(KEY), dry_run=True)
    assert unit_of(scenario)["head_review"] == "owed"
    assert [d.action for d in asked.decisions if d.pr == PR] == ["dispatch:review"]


@pytest.mark.usefixtures("reviewing")
def test_the_review_offer_cannot_change_what_wait_the_harness_carries(scenario: Scenario, github_state: Path) -> None:
    """A change to the displayed review offer alone leaves main's carried-wait decision in force."""
    sha = "a" * 40
    record_review(scenario.conn, scenario.env.state_dir, PR, sha, ticket=KEY)
    pr = green(sha)
    pr["pr"]["mergeable"] = "conflicting"
    github_holds(github_state, {PR: pr})
    scenario.seen(KEY)
    scenario.tick(*waits(KEY))
    first = scenario.tick(*waits(KEY))
    assert unit_of(scenario)["head_review"] == "reviewed"
    with mock.patch.object(review_start, "offer", autospec=True, return_value="reserved") as offered:
        next_tick = scenario.tick(woken_by="poll")
    assert offered.called
    [wait] = [d for d in next_tick.decisions if d.ticket_key == KEY and d.action == "wait"]
    assert wait.decider == Decider.HARNESS
    assert wait.rationale.endswith(f"overseer's wait in tick {first.tick.id}")


def test_the_rendered_offer_and_the_first_review_tool_decision_agree_across_random_journals(
    reviewing: CanopyEnv,
    journals: Journals,
    tmp_path: Path,
) -> None:
    """Match the actual tool's first decision and ensure rendering writes nothing to any of the journals."""
    base = context(reviewing)
    now = datetime.now(UTC)
    sha, old_sha = "a" * 40, "b" * 40
    randomizer = random.Random(2681)  # noqa: S311 (reproducible journal fixtures)
    outcomes: set[str] = set()
    for sample in range(96):
        conn = journals.open(tmp_path / f"random-{sample}.sqlite3")
        config = base.config.model_copy(
            update={
                "policy": base.config.policy.model_copy(update={"max_reviews_per_pr": randomizer.randint(1, 4)}),
                "review": base.config.review.model_copy(update={"settle_minutes": randomizer.choice([0, 0, 5])}),
                "capacity": base.config.capacity.model_copy(
                    update={"max_reviews_per_day": randomizer.choice([1, 2, 10])},
                ),
                "personas": base.config.personas.model_copy(
                    update={"reviewers": randomizer.choice([(), ("skeptic", "explainer")])},
                ),
            },
        )
        ctx = replace(base, conn=conn, config=config)
        db.set_unit(conn, KEY, str(reviewing.root), "repo", pr_url=PR, phase=Phase.GREEN_UNREVIEWED)
        observed_pr(conn, PR)
        records.update(records.ObservedPr).set(head_sha=sha, mergeable="conflicting").where("url = ?", PR).run(conn)
        if randomizer.choice([False, False, True]):
            records.insert(
                records.TicketOverride,
                ticket_key=KEY,
                agent="reviewer",
                kind=OverrideKind.PERSONA,
                value="minimalist",
                channel="cli",
                set_at=db.now(),
            ).run(conn)
        for _ in range(randomizer.randrange(5)):
            status = randomizer.choice([ReviewRunStatus.DONE, ReviewRunStatus.FAILED, ReviewRunStatus.RUNNING])
            run = record_review(
                conn,
                ctx.state_dir,
                PR,
                randomizer.choice([sha, old_sha]),
                ticket=randomizer.choice([None, KEY]),
                persona=randomizer.choice([None, "skeptic", "explainer"]),
                status=status,
            )
            if randomizer.choice([False, True]):
                old = db.format_time(now - timedelta(days=2))
                records.update(records.ReviewRun).set(started_at=old).where("id = ?", run).run(conn)
        if randomizer.choice([False, True]):
            records.insert(records.ReviewGrant, pr_url=PR, runs=1, granted_at=db.now()).run(conn)
        if randomizer.choice([False, True]):
            seen = now - timedelta(minutes=randomizer.choice([1, 10]))
            review_runs.see_review_head(conn, PR, randomizer.choice([sha, old_sha]), db.format_time(seen))

        with in_tick(conn, dry_run=True, ends_ok=True) as tick_id:
            if sample % 10 == 0:
                db.record_decision(conn, tick_id, KEY, review_start.DISPATCH_ACTION, "earlier dry ask", pr=PR)
            earlier = len(db.decisions_for_tick(conn, tick_id))
            before = conn.total_changes
            rendered = tick.state_block(
                ctx,
                tick_id=tick_id,
                dry_run=True,
                now=now,
                reconciled=reconcile.Reconciled(reconcile.Capacity(config.capacity.max_workers, 0)),
            )
            assert conn.total_changes == before
            block = json.loads(rendered.split("```json\n", 1)[1].split("\n```", 1)[0])
            [unit] = block["tickets"][0]["units"]
            offer = unit["head_review"]
            assert unit["phase"] == Phase.GREEN_UNREVIEWED
            outcomes.add(offer)

            request = review_tools.ReviewRun(pr=PR, sha=sha, ticket=KEY, repo="repo")
            if offer == "owed":
                assert review_tools.review_run(ctx, request).result.reviews
                asked = "dispatch:review"
            else:
                with pytest.raises(tools.Refused, match=rf"refused \({offer}\)"):
                    review_tools.review_run(ctx, request)
                asked = f"refused:{offer}"
            assert db.decisions_for_tick(conn, tick_id)[earlier].action == asked
    assert {"owed", "reviewed", "review_limit", "daily_limit", "settling", "running"} <= outcomes


def record_review(
    conn: sqlite3.Connection,
    state_dir: Path,
    pr: str,
    sha: str,
    *,
    ticket: str | None = None,
    persona: str | None = None,
    status: ReviewRunStatus = ReviewRunStatus.DONE,
    result: Mapping[str, object] = CLEAN,
) -> int:
    """Seed a review at the given head as a query or a ticket would have recorded it."""
    with in_tick(conn, ends_ok=True) as tick_id:
        run = review_runs.insert_review_run(
            conn,
            tick_id=tick_id,
            pr_url=pr,
            sha=sha,
            ticket=ticket,
            repo="repo",
            purpose=review_start.QUERY if ticket is None else review_start.OWN,
            logs_dir=state_dir,
            persona=persona,
            persona_digest=f"fixture-{persona}" if persona is not None else None,
        )
    if status != ReviewRunStatus.RUNNING:
        db.finish_run(
            conn,
            "review_runs",
            run,
            status,
            json.dumps(dict(result)) if status == ReviewRunStatus.DONE else None,
        )
    return run


def unit_of(scenario: Scenario, key: str = KEY) -> dict[str, Any]:
    """Return a single-repository ticket's unit as rendered."""
    [unit] = scenario.ticket_state(key)["units"]
    return unit


def derived(scenario: Scenario, key: str = KEY) -> list[str]:
    """Return the rendered phase rows for a ticket's sole unit."""
    [ticket] = [t for t in scenario.state()["observations"]["tickets"] if t["key"] == key]
    [unit] = ticket["units"]
    return unit.get("derived", [])
