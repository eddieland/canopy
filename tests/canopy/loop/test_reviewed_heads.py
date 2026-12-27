"""A PR's head canopy has reviewed: the harness's wait, or the overseer's with a block that says so (#2448, #2681)."""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Final

import pytest

from canopy.core import db
from canopy.core.vocab import Decider, Phase
from tests.canopy.conftest import Ws
from tests.canopy.helpers import present, review_comment, ticket_sets, waits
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
        assert (pr["repo"], pr["latest"]["run_id"], pr["head_reviewed"]) == ("repo", run, True)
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
        assert (pr["repo"], pr["latest"]["run_id"], pr["head_reviewed"]) == ("api", run, True)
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
    run = scenario.review(reviews(sha, THEIRS), reviewer=reviewer_reports(CLEAN)).id
    scenario.time_passes(hours=LONG_AGO)
    # The first tick reads the query, and the next the PR it found.
    scenario.tick(*waits(KEY), dry_run=True)
    scenario.tick(*waits(KEY), dry_run=True)
    [pr] = reviewed(scenario)
    assert (pr["url"], pr["latest"]["run_id"], pr["head_reviewed"]) == (THEIRS, run, True)
    # Found no more, it is no one's to review.
    github_holds(github_state, {PR: green("b" * 40), THEIRS: green(sha)})
    scenario.tick(*waits(KEY), dry_run=True)
    assert reviewed(scenario) == []


@pytest.mark.usefixtures("reviewing")
def test_reviewed_head_beside_another_unit_still_pending(
    ws: Ws,
    ws_scenario: Scenario,
    github_state: Path,
) -> None:
    """The recorded phase predates the review. Only web still needs one at this tick (#2681)."""
    sha = git("rev-parse", "main", cwd=ws.origins["api"])
    for repo, url in (("api", PR), ("web", WEB)):
        db.set_unit(ws_scenario.conn, KEY, str(ws.root), repo, pr_url=url, phase=Phase.REVIEW_PENDING)
    github_holds(github_state, {PR: green(sha), WEB: green("b" * 40)})
    ask = reviews(sha, ticket=KEY, repo="api")
    ws_scenario.review(ask, reviewer=reviewer_reports(CLEAN))
    ticked = ws_scenario.tick(ask, dry_run=True)
    assert "refused:reviewed" in ticked.actions
    block = ws_scenario.state()
    [pr] = block["reviews"]["prs"]
    api, web = block["tickets"][0]["units"]
    assert api["repo"] == pr["repo"] == "api"
    assert api["phase"] == web["phase"] == Phase.REVIEW_PENDING
    assert api["head_reviewed"] is pr["head_reviewed"] is True
    assert "head_reviewed" not in web
    assert [u["derived"] for u in block["observations"]["tickets"][0]["units"]] == [
        [Phase.GREEN_UNREVIEWED],
        [Phase.REVIEW_PENDING, Phase.GREEN_UNREVIEWED],
    ]
