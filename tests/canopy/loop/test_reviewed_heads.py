"""A PR's head canopy has reviewed: the harness's wait, or the overseer's with a block that says so (#2448, #2681)."""

import json
from collections.abc import Mapping
from functools import partial
from pathlib import Path
from typing import Any, Final
from unittest import mock

import pytest

from canopy.core import db, passed_reviews, review_runs
from canopy.core.vocab import Decider, PassReason, Phase, ReviewRunStatus
from canopy.loop import harness
from canopy.runs import drafts
from tests.canopy.conftest import Ws
from tests.canopy.helpers import context, in_tick, present, review_comment, ticket_sets, waits
from tests.canopy.review_helpers import CLEAN, FINDINGS, PR, REPORT, THEIRS, head, reviewer_reports
from tests.canopy.scenario_helpers import Scenario, reviews
from tests.conftest import GitPool, git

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
def test_the_overseer_sees_a_clean_review_with_one_optional_item_left(
    scenario: Scenario,
    git_pool: GitPool,
    github_state: Path,
) -> None:
    """Reproduce #2681 before #2813's wait, with the same journal rows the current loop reads."""
    sha = reviewed_with_nit(scenario, git_pool, github_state)
    rows = {phase: row for phase, row in harness.UNIT_ROWS.items() if phase is not Phase.GREEN_UNREVIEWED}
    with mock.patch.object(harness, "UNIT_ROWS", rows):
        scenario.tick(*waits(KEY))
        [pr] = reviewed(scenario)
        assert pr == {
            "ticket": KEY,
            "repo": "repo",
            "review_runs": 1,
            "head_review": "Head reviewed clean, awaiting human approval.",
        }
        [unit] = scenario.state()["observations"]["tickets"][0]["units"]
        assert unit["checks"]["passed"] == 1
        assert not unit["verdicts"]
        assert not unit["reviews"]
        assert not unit["derived"]
        assert not scenario.state()["running_workers"]
        assert "phase" not in scenario.ticket_state()["units"][0]

        refused = scenario.refuses(reviews(sha, ticket=KEY))
        [decision] = refused.decisions
        assert (decision.action, decision.pr, decision.review_head) == ("refused:reviewed", PR, sha)
        assert f"already reviewed {sha[:12]}" in decision.rationale
        for _ in range(2):
            scenario.tick(*waits(KEY))
            assert (
                reviewed(scenario)[0]["head_review"] == "Head reviewed clean (repeat refused), awaiting human approval."
            )


@pytest.mark.usefixtures("reviewing")
@pytest.mark.parametrize("new_input", ["feedback", "reply", "unrelated_reply", "push"])
def test_new_input_reopens_the_decision_after_a_reviewed_refusal(
    scenario: Scenario,
    git_pool: GitPool,
    github_state: Path,
    new_input: str,
) -> None:
    sha = head(git_pool)
    scenario.configures(trust={"trusted_reviewers": ["octocat"]})
    github_holds(github_state, {PR: green(sha)})
    scenario.review(reviews(sha, ticket=KEY), reviewer=reviewer_reports(CLEAN))
    scenario.tick(*waits(KEY))
    assert scenario.refuses(reviews(sha, ticket=KEY)).decisions[0].action == "refused:reviewed"

    if new_input == "push":
        new = "b" * 40
        github_holds(github_state, {PR: green(new)})
        ticked = scenario.tick(reviews(new, ticket=KEY), dry_run=True)
        assert any(d.action == "dispatch:review" for d in ticked.decisions)
        assert "head_review" not in reviewed(scenario)[0]
    elif new_input == "feedback":
        github_holds(github_state, {PR: green(sha, review_comment(503, "octocat", "Fix the retry condition."))})
        scenario.tick(*waits(KEY))
        assert reviewed(scenario)[0]["head_review"] == "Head reviewed clean."
        [unit] = scenario.state()["observations"]["tickets"][0]["units"]
        assert unit["derived"] == ["changes_requested"]
        assert unit["reviews"][0]["body"] == "Fix the retry condition."
    else:
        reply = "Use a bounded retry." if new_input == "reply" else "The release is scheduled for Tuesday."
        scenario.operator("reply", KEY, reply)
        scenario.tick(*waits(KEY))
        assert reviewed(scenario)[0]["head_review"].startswith("Head reviewed clean")
        assert "repeat refused" not in reviewed(scenario)[0]["head_review"]
        assert scenario.ticket_state()["operator"]["new_operator_messages"][0]["body"] == reply
        assert scenario.refuses(reviews(sha, ticket=KEY)).decisions[0].action == "refused:reviewed"


def reviewed_with_nit(scenario: Scenario, git_pool: GitPool, github_state: Path) -> str:
    """Leave a clean and green head with no approval and one comment passed as optional. Return its head."""
    sha = head(git_pool)
    scenario.configures(trust={"trusted_reviewers": ["octocat"]})
    github_holds(github_state, {PR: green(sha, review_comment(502, "octocat", "A nit."))})
    assert scenario.review(reviews(sha, ticket=KEY), reviewer=reviewer_reports(CLEAN)).status is ReviewRunStatus.DONE
    scenario.tick(*waits(KEY))
    [unit] = scenario.state()["observations"]["tickets"][0]["units"]
    number = str(unit["reviews"][0]["number"])
    scenario.tick(
        ticket_sets(
            KEY,
            repo="repo",
            phase="green_unreviewed",
            cursors={"review": number},
            passed={number: "optional"},
        ),
        *waits(KEY),
    )
    trust = context(scenario.env).config.trust
    left = passed_reviews.left(scenario.conn, trust, partial(drafts.sent_by_pr, scenario.conn), [KEY])
    [nit] = left[KEY]
    assert nit.reason is PassReason.OPTIONAL
    return sha


@pytest.mark.usefixtures("reviewing")
def test_review_offers_in_a_workspace_with_twenty_open_prs(
    scenario: Scenario,
    git_pool: GitPool,
    github_state: Path,
) -> None:
    """Six #2681 situations, five genuinely owed reviews, and nine other reviewed PRs, without a model."""
    sha = reviewed_with_nit(scenario, git_pool, github_state)
    scenario.configures(
        capacity={"max_workers": 6, "max_reviews": 5, "max_reviews_per_day": 30},
        personas={"reviewers": ["skeptic"]},
    )
    # The clean run above used the default persona. Keep that ticket on its single-review policy.
    scenario.operator("persona", KEY, "canopy", "--agent", "reviewer")
    keys = [f"PROJ-{n}" for n in range(1, 21)]
    urls = {key: PR if n == 1 else f"https://github.com/acme/api/pull/{100 + n}" for n, key in enumerate(keys, 1)}
    scenario.seen(*keys)
    with in_tick(scenario.conn, ends_ok=True) as earlier:
        for n, key in enumerate(keys[1:], 2):
            db.set_unit(scenario.conn, key, str(scenario.env.root), "repo", pr_url=urls[key])
            if n == 7:  # No review yet.
                continue
            status = {9: ReviewRunStatus.FAILED, 11: ReviewRunStatus.TIMEOUT}.get(n, ReviewRunStatus.DONE)
            run = review_runs.insert_review_run(
                scenario.conn,
                tick_id=earlier,
                pr_url=urls[key],
                sha="c" * 40 if n == 8 else sha,
                ticket=key,
                repo="repo",
                purpose="own",
                logs_dir=scenario.env.state_dir / "reviews",
                persona="explainer" if n == 10 else "skeptic",
                persona_digest="fixture-explainer" if n == 10 else "fixture-skeptic",
            )
            report = FINDINGS if n <= 6 else CLEAN
            db.finish_run(scenario.conn, "review_runs", run, status, json.dumps(report) if status == "done" else None)
    github_holds(
        github_state,
        {url: green(sha) for url in urls.values()}
        | {
            PR: green(sha, review_comment(502, "octocat", "A nit.")),
        },
    )
    rows = {phase: row for phase, row in harness.UNIT_ROWS.items() if phase is not Phase.GREEN_UNREVIEWED}
    owed = keys[6:11]
    moves = [reviews(sha, urls[key], ticket=key) for key in owed]
    with mock.patch.object(harness, "UNIT_ROWS", rows):
        ticked = scenario.tick(*moves, *waits(*(k for k in keys if k not in owed)), dry_run=True)
    offered = {
        t["key"] for t in scenario.state()["observations"]["tickets"] if "review_pending" in t["units"][0]["derived"]
    }
    assert offered == set(owed)
    assert [d.ticket_key for d in ticked.decisions if d.action == "dispatch:review"] == owed
    summaries = {p["ticket"]: p for p in reviewed(scenario)}
    assert summaries[KEY]["head_review"] == "Head reviewed clean, awaiting human approval."
    for key in keys[1:6]:
        pr = summaries[key]
        assert pr["head_review"] == "Head reviewed, findings held for the operator."
        assert pr["latest"]["findings"] == ["retry never stops"]
    assert summaries["PROJ-10"]["owed"] == ["skeptic"]


@pytest.mark.usefixtures("reviewing")
def test_a_review_before_the_pr_had_a_ticket_does_not_hide_its_owed_persona(
    scenario: Scenario,
    git_pool: GitPool,
    github_state: Path,
) -> None:
    sha = head(git_pool)
    github_holds(github_state, {PR: green(sha)})
    scenario.review(reviews(sha), reviewer=reviewer_reports(CLEAN))
    scenario.configures(personas={"reviewers": ["skeptic"]})
    ticked = scenario.tick(reviews(sha, ticket=KEY), dry_run=True)
    [pr] = reviewed(scenario)
    assert "head_review" not in pr
    assert any(d.action == "dispatch:review" for d in ticked.decisions)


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
        assert pr["head_review"].endswith(", findings held for the operator.")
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
    ws_scenario.review(reviews(sha, ticket=KEY, repo="api"), reviewer=reviewer_reports(report))
    for _ in range(2):
        ws_scenario.tick(*waits(KEY), dry_run=True)
        assert "harness" not in ws_scenario.state()
        [pr] = reviewed(ws_scenario)
        assert pr["repo"] == "api"
        assert pr["head_review"].startswith("Head reviewed")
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
    github_holds(github_state, {PR: green("b" * 40), THEIRS: green(sha)}, review=[THEIRS])
    scenario.review(reviews(sha, THEIRS), reviewer=reviewer_reports(CLEAN))
    scenario.time_passes(hours=LONG_AGO)
    # The first tick reads the query, and the next the PR it found.
    scenario.tick(*waits(KEY), dry_run=True)
    scenario.tick(*waits(KEY), dry_run=True)
    [pr] = reviewed(scenario)
    assert (pr["url"], pr["head_review"]) == (THEIRS, "Head reviewed clean.")
    # Found no more, it is no one's to review.
    github_holds(github_state, {PR: green("b" * 40), THEIRS: green(sha)})
    scenario.tick(*waits(KEY), dry_run=True)
    assert reviewed(scenario) == []
