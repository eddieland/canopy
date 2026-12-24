"""The harness repeats the overseer's wait on a ticket nothing changed on, on a tick a change woke (issue #2709).

What the overseer was shown of each ticket it waited on is kept as a digest, which moves only as the ticket does.
"""

from __future__ import annotations

import contextlib
import json
import time
from datetime import timedelta
from typing import TYPE_CHECKING, Final
from unittest import mock

import pytest

from canopy.core import db, records
from canopy.core.vocab import Decider, ResumeReason, RunKind, RunStatus, TickStatus
from canopy.loop import carried, pacing, upkeep
from canopy.runs import dispatch
from tests.canopy.helpers import (
    DRAFTS_PR,
    KEY,
    LABEL,
    TRACKER_SOURCE,
    chore_toml,
    decides,
    overseer_script,
    present,
    raises,
    titled_overseer,
    waits,
)
from tests.canopy.scenario_helpers import (
    BLOCKER_BRANCH,
    BLOCKER_PR,
    dispatches,
    fails,
    github_shows,
    loops,
    pushes,
    with_a_blocker,
    with_a_pr,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping, Sequence
    from pathlib import Path

    from canopy.loop import tick
    from tests.canopy.scenario_helpers import Scenario, Ticked
    from tests.conftest import CanopyEnv

OTHER: Final = "PROJ-2"
#: A blocker of KEY's.
BLOCKER: Final = "PROJ-9"
#: A check at its PR's head, red, so that the ticket is the overseer's rather than the harness's.
RED: Final = {"name": "build", "status": "completed", "conclusion": "failure"}
TIMED_OUT: Final = {**RED, "conclusion": "timed_out"}
#: What may change of a ticket with no PR between two ticks, given the story and the tracker's state file.
CHANGES: Final[Mapping[str, Callable[[Scenario, Path], object]]] = {
    "the operator's message": lambda s, _: s.operator("reply", KEY, "Use the new parser."),
    "a notice": lambda s, _: s.operator("notice", "The deploys are frozen."),
    "a comment": lambda _, state: tracker_shows(state, comment="Go."),
    "its title": lambda _, state: tracker_shows(state, title="Fix it"),
    "the config": lambda s, _: s.configures(policy={"max_resume_attempts": 9}),
    "the last worker taken": lambda s, _: s.starts(dispatches(OTHER)),
}
#: What may change of a ticket with a PR, given the story and GitHub's state file.
PR_CHANGES: Final[Mapping[str, Callable[[Scenario, Path], object]]] = {
    "its check": lambda _, state: github_shows(state, checks=[TIMED_OUT]),
    "its head": lambda _, state: github_shows(state, checks=[RED], head="def5678"),
    "a conflict": lambda _, state: github_shows(state, checks=[RED], mergeable="conflicting"),
    "a grant": lambda s, _: s.operator("grant", KEY, "resume"),
}


def test_the_digest_of_a_ticket_the_overseer_waited_on_is_the_same_the_next_tick(scenario: Scenario) -> None:
    scenario.seen(KEY, OTHER)
    first = scenario.tick(*waits(KEY, OTHER))
    before = kept(scenario)
    assert {row.tick_id for row in before.values()} == {first.tick.id}
    scenario.time_passes(minutes=31)
    second = scenario.tick(*waits(KEY, OTHER))
    after = kept(scenario)
    assert {k: r.digest for k, r in after.items()} == {k: r.digest for k, r in before.items()}
    assert {r.tick_id for r in after.values()} == {second.tick.id}
    assert after[KEY].digest != after[OTHER].digest


@pytest.mark.parametrize("change", CHANGES)
@pytest.mark.usefixtures("git_pool")
def test_the_digest_changes_with(
    scenario: Scenario,
    connector_state: Path,
    change: str,
) -> None:
    scenario.configures(capacity={"max_workers": 1}, trust={"authorized_repliers": ["acc-1"]})
    tracker_shows(connector_state)
    scenario.seen(KEY)
    before = settled(scenario, KEY)
    CHANGES[change](scenario, connector_state)
    scenario.tick(*waits(KEY))
    assert kept(scenario)[KEY].digest != before


@pytest.mark.parametrize("change", PR_CHANGES)
@pytest.mark.usefixtures("git_pool")
def test_the_digest_of_a_ticket_with_a_pr_changes_with(
    scenario: Scenario,
    github_state: Path,
    change: str,
) -> None:
    with_a_pr(scenario, approve=False)
    github_shows(github_state, checks=[RED])
    before = settled(scenario, KEY)
    PR_CHANGES[change](scenario, github_state)
    scenario.tick(*waits(KEY))
    assert kept(scenario)[KEY].digest != before


@pytest.mark.usefixtures("git_pool")
def test_the_digest_changes_with_the_blocker_whose_pr_it_would_stack_on(
    scenario: Scenario,
    connector_state: Path,
    github_state: Path,
) -> None:
    with_a_blocker(scenario)
    tracker_shows(connector_state, blockers=[BLOCKER])
    blocker_shows(github_state, "fed4321")
    scenario.seen(KEY)
    before = settled(scenario, KEY, BLOCKER)
    blocker_shows(github_state, "fed8765")
    scenario.tick(*waits(KEY, BLOCKER))
    assert kept(scenario)[KEY].digest != before


@pytest.mark.usefixtures("git_pool")
def test_a_ticket_whose_blocker_the_block_does_not_show_has_no_digest(
    scenario: Scenario,
    connector_state: Path,
    github_state: Path,
) -> None:
    """A worker is on its blocker, so the blocker is the harness's wait and its changes would go unseen."""
    with_a_blocker(scenario)
    tracker_shows(connector_state, blockers=[BLOCKER])
    blocker_shows(github_state, "fed4321")
    scenario.polls()
    scenario.starts(dispatches(BLOCKER, RunKind.RESUME, reasons=[ResumeReason.CI]))
    scenario.seen(KEY)
    scenario.tick(*waits(KEY))
    assert kept(scenario) == {}


@pytest.mark.usefixtures("git_pool")
def test_a_ticket_whose_pr_no_check_has_reported_on_has_no_digest(scenario: Scenario, github_state: Path) -> None:
    """How long none has reported is what the overseer judges, and nothing in the block says it."""
    with_a_pr(scenario, approve=False)
    github_shows(github_state, checks=[], mergeable="conflicting")
    scenario.tick(*waits(KEY))
    assert kept(scenario) == {}


@pytest.mark.usefixtures("git_pool")
def test_a_ticket_whose_closed_blockers_pr_has_not_merged_has_no_digest_when_nothing_stacks(
    scenario: Scenario,
    connector_state: Path,
    github_state: Path,
) -> None:
    """Under `policy.stacking` `never` the merge is what ends its wait, and the block shows no PR of a closed ticket."""
    scenario.configures(policy={"stacking": "never"})
    with_a_blocker(scenario)
    tracker_shows(connector_state, blockers=[BLOCKER], closed=[BLOCKER])
    blocker_shows(github_state, "fed4321")
    scenario.seen(KEY)
    scenario.tick(*waits(KEY, BLOCKER))
    assert KEY not in kept(scenario)
    blocker_shows(github_state, "fed4321", state="merged")
    scenario.tick(*waits(KEY, BLOCKER))
    assert KEY in kept(scenario)


@pytest.mark.usefixtures("git_pool")
def test_a_ticket_whose_blocker_is_closed_has_a_digest_whatever_its_pr_when_tickets_stack(
    scenario: Scenario,
    connector_state: Path,
    github_state: Path,
) -> None:
    with_a_blocker(scenario)
    tracker_shows(connector_state, blockers=[BLOCKER], closed=[BLOCKER])
    blocker_shows(github_state, "fed4321")
    scenario.seen(KEY)
    scenario.tick(*waits(KEY, BLOCKER))
    assert KEY in kept(scenario)


@pytest.mark.usefixtures("git_pool")
def test_a_wait_beside_a_run_that_took_the_last_worker_and_ended_within_the_tick_is_not_kept(
    scenario: Scenario,
) -> None:
    scenario.configures(capacity={"max_workers": 1})
    scenario.seen(KEY, OTHER)
    with its_runs_end_first(scenario):
        ticked = scenario.tick(dispatches(OTHER), *waits(KEY), worker=fails())
    assert [run.status for run in ticked.runs] == [RunStatus.FAILED]
    assert kept(scenario) == {}


@pytest.mark.usefixtures("git_pool")
def test_a_wait_beside_a_run_that_ended_within_the_tick_and_left_a_worker_free_is_kept(scenario: Scenario) -> None:
    scenario.configures(capacity={"max_workers": 2})
    scenario.seen(KEY, OTHER)
    with its_runs_end_first(scenario):
        scenario.tick(dispatches(OTHER), *waits(KEY), worker=fails())
    assert kept(scenario).keys() == {KEY}


@pytest.mark.usefixtures("git_pool")
def test_a_wait_beside_an_ask_for_the_last_worker_that_never_started_is_not_kept(scenario: Scenario) -> None:
    """The ask held the worker while the overseer ran, until its start was refused."""
    scenario.configures(capacity={"max_workers": 1})
    scenario.seen(KEY, OTHER)
    refusal = dispatch.Refusal("no_slot", "the pool has none")
    with mock.patch.object(dispatch, "start", autospec=True, side_effect=refusal):
        ticked = scenario.tick(dispatches(OTHER), *waits(KEY))
    assert "refused:no_slot" in ticked.actions
    assert kept(scenario) == {}


@pytest.mark.usefixtures("git_pool")
def test_a_wait_beside_an_ask_for_the_last_slot_that_never_started_is_not_kept(scenario: Scenario) -> None:
    """A worker is free throughout: the ask held the repository's one slot, until its start was refused."""
    scenario.configures(capacity={"max_workers": 2, "slots_per_repo": 1})
    scenario.seen(KEY, OTHER)
    refusal = dispatch.Refusal("no_worktree", "the pool gave none")
    with mock.patch.object(dispatch, "start", autospec=True, side_effect=refusal):
        ticked = scenario.tick(dispatches(OTHER), *waits(KEY))
    assert "refused:no_worktree" in ticked.actions
    assert kept(scenario) == {}


@pytest.mark.usefixtures("git_pool")
def test_the_digest_changes_with_a_last_slot_no_run_of_the_journals_holds(
    scenario: Scenario,
    treehouse_state: Path,
) -> None:
    """A brief leases a slot as its own holder: the block shows it leased, and the journal has no run in it."""
    free = treehouse_state.read_text()
    scenario.configures(capacity={"max_workers": 4, "slots_per_repo": 2})
    scenario.seen(KEY)
    all_leased(treehouse_state)
    before = settled(scenario, KEY)
    treehouse_state.write_text(free)
    scenario.tick(*waits(KEY))
    assert kept(scenario)[KEY].digest != before


def test_the_digest_changes_with_the_last_slot_of_a_repository_the_ticket_has_no_unit_in(
    ws_scenario: Scenario,
    github_state: Path,
) -> None:
    ws_scenario.configures(capacity={"max_workers": 4, "slots_per_repo": 1})
    with_a_unit_in_api(ws_scenario, github_state)
    before = settled(ws_scenario, KEY)
    ws_scenario.starts(dispatches(OTHER, repo="web"))
    ws_scenario.tick(*waits(KEY))
    assert kept(ws_scenario)[KEY].digest != before


@pytest.mark.parametrize(
    ("why", "keeps"),
    [
        (f"its text says it starts after {OTHER} closes", False),
        (f"{OTHER.lower()}'s worker is changing the same files", False),
        (f"{KEY} waits for its reviewer, as {OTHER}0 did", True),
    ],
)
def test_a_wait_whose_reason_names_another_ticket_is_not_kept(scenario: Scenario, why: str, keeps: bool) -> None:  # noqa: FBT001
    """The digest holds only the tickets that block it, so what it waits for in another could change unseen."""
    scenario.seen(KEY, OTHER)
    scenario.tick(decides(KEY, "wait", why), *waits(OTHER))
    assert (KEY in kept(scenario)) == keeps


@pytest.mark.usefixtures("git_pool")
def test_a_wait_whose_reason_names_its_open_blocker_is_kept(
    scenario: Scenario,
    connector_state: Path,
    github_state: Path,
) -> None:
    with_a_blocker(scenario)
    tracker_shows(connector_state, blockers=[BLOCKER])
    blocker_shows(github_state, "fed4321")
    scenario.seen(KEY)
    settled(scenario, KEY, BLOCKER)
    scenario.tick(decides(KEY, "wait", f"blocked by {BLOCKER}"), *waits(BLOCKER))
    assert KEY in kept(scenario)


def test_a_wait_beside_a_chore_that_was_turned_down_is_kept(scenario: Scenario, canopy_env: CanopyEnv) -> None:
    """Two chores of the harness's are due, and one may run: a chore holds no worker and no slot."""
    (canopy_env.home / "chores").mkdir()
    for name in ("build-health", "queue-age"):
        (canopy_env.home / "chores" / f"{name}.md").write_text("Look.\n")
        canopy_env.append_user(chore_toml(name))
    scenario.seen(KEY)
    ticked = scenario.tick(*waits(KEY))
    assert "refused:chore_capacity" in ticked.actions
    assert set(kept(scenario)) == {KEY}


def test_a_wait_in_a_tick_that_failed_is_not_kept(scenario: Scenario) -> None:
    scenario.seen(KEY)
    scenario.tick(*waits(KEY), exit_code=1, code=1)
    assert kept(scenario) == {}


def test_a_dry_run_keeps_nothing(scenario: Scenario) -> None:
    scenario.seen(KEY)
    scenario.tick(*waits(KEY), dry_run=True)
    assert kept(scenario) == {}


@pytest.mark.usefixtures("git_pool")
def test_a_dispatch_drops_the_wait_and_an_attention_item_beside_it_does_not(scenario: Scenario) -> None:
    scenario.seen(KEY, OTHER)
    scenario.tick(*waits(KEY, OTHER), raises(OTHER, "needs_human"))
    assert kept(scenario).keys() == {KEY, OTHER}
    scenario.tick(dispatches(), *waits(OTHER))
    assert kept(scenario).keys() == {OTHER}


def test_a_dispatch_a_guard_refused_beside_a_wait_is_not_kept(scenario: Scenario) -> None:
    scenario.configures(policy={"max_implement_attempts": 0})
    scenario.seen(KEY)
    scenario.tick(dispatches(), *waits(KEY))
    assert kept(scenario) == {}


def test_a_ticket_taken_off_the_board_takes_what_is_kept_of_it(scenario: Scenario) -> None:
    scenario.seen(KEY, OTHER)
    scenario.tick(*waits(KEY, OTHER))
    db.forget_ticket(scenario.conn, KEY, channel="cli", branch=None, prs=[])
    assert kept(scenario).keys() == {OTHER}


def test_a_block_that_cannot_be_digested_fails_no_tick(scenario: Scenario) -> None:
    scenario.seen(KEY)
    with mock.patch.object(carried, "shown", autospec=True, side_effect=ValueError("no")):
        scenario.tick(*waits(KEY))
    assert kept(scenario) == {}


@pytest.mark.parametrize(
    "woken_by",
    ["message", "starts", "grant", "task", "request", "notice", "exploration", "run", "poll"],
)
def test_a_tick_a_change_woke_lists_the_overseer_no_ticket_that_did_not_change(
    scenario: Scenario,
    woken_by: tick.WokenBy,
) -> None:
    scenario.seen(KEY, OTHER)
    waited = scenario.tick(*waits(KEY, OTHER))
    ticked = scenario.tick(woken_by=woken_by)
    assert (ticked.tick.status, ticked.tick.overseer_ran, ticked.tick.left) == (TickStatus.OK, 0, 0)
    why = f"unchanged: nothing about it has changed since the overseer's wait in tick {waited.tick.id}"
    assert carries(ticked) == {KEY: why, OTHER: why}


def test_a_comment_on_one_ticket_of_many_lists_the_overseer_that_one(scenario: Scenario, connector_state: Path) -> None:
    others = [f"PROJ-{n}" for n in range(2, 13)]
    scenario.configures(trust={"authorized_repliers": ["acc-1"]})
    tracker_shows(connector_state)
    scenario.seen(KEY, *others)
    scenario.tick(*waits(KEY, *others))
    tracker_shows(connector_state, comment="Go.")
    ticked = scenario.tick(*waits(KEY), woken_by="poll")
    assert listed(scenario) == [KEY]
    assert {h["ticket"] for h in scenario.state()["harness"]} == set(others)
    assert carries(ticked).keys() == set(others)


@pytest.mark.parametrize("woken_by", ["timer", "gate", "start", "key", "web", None])
def test_a_tick_no_change_woke_lists_every_ticket(scenario: Scenario, woken_by: tick.WokenBy | None) -> None:
    scenario.seen(KEY, OTHER)
    scenario.tick(*waits(KEY, OTHER))
    ticked = scenario.tick(*waits(KEY, OTHER), woken_by=woken_by)
    assert (carries(ticked), listed(scenario)) == ({}, [KEY, OTHER])


def test_a_dry_run_carries_nothing(scenario: Scenario) -> None:
    scenario.seen(KEY)
    scenario.tick(*waits(KEY))
    assert carries(scenario.tick(*waits(KEY), dry_run=True, woken_by="poll")) == {}


def test_a_wait_is_carried_no_longer_than_idle_max_minutes_after_the_overseers_own(scenario: Scenario) -> None:
    scenario.configures(loop={"interval_minutes": 30, "idle_max_minutes": 120})
    scenario.seen(KEY)
    scenario.tick(*waits(KEY))
    scenario.time_passes(minutes=60)
    assert carries(scenario.tick(woken_by="poll")).keys() == {KEY}
    scenario.time_passes(minutes=59)
    # A carried wait does not start the time again.
    assert carries(scenario.tick(woken_by="poll")).keys() == {KEY}
    scenario.time_passes(minutes=2)
    assert carries(scenario.tick(*waits(KEY), woken_by="poll")) == {}


@pytest.mark.usefixtures("git_pool")
def test_a_slot_a_brief_gave_back_lists_the_ticket_that_waited_for_it(
    scenario: Scenario,
    treehouse_state: Path,
) -> None:
    free = treehouse_state.read_text()
    scenario.configures(capacity={"max_workers": 4, "slots_per_repo": 2})
    scenario.seen(KEY)
    all_leased(treehouse_state)
    settled(scenario, KEY)
    treehouse_state.write_text(free)
    assert carries(scenario.tick(*waits(KEY), woken_by="poll")) == {}


def test_a_last_slot_let_go_in_a_repository_it_has_no_unit_in_lists_the_ticket_that_waited_for_it(
    ws_scenario: Scenario,
    github_state: Path,
) -> None:
    ws_scenario.configures(capacity={"max_workers": 4, "slots_per_repo": 1})
    with_a_unit_in_api(ws_scenario, github_state)
    working = ws_scenario.starts(dispatches(OTHER, repo="web"))
    settled(ws_scenario, KEY)
    working.finishes()
    assert KEY not in carries(ws_scenario.tick(*waits(KEY, OTHER), woken_by="run"))


@pytest.mark.usefixtures("git_pool")
def test_a_dispatch_of_a_carried_ticket_is_refused(scenario: Scenario, connector_state: Path) -> None:
    scenario.configures(trust={"authorized_repliers": ["acc-1"]})
    tracker_shows(connector_state)
    scenario.seen(KEY, OTHER)
    scenario.tick(*waits(KEY, OTHER))
    tracker_shows(connector_state, comment="Go.")
    ticked = scenario.tick(*waits(KEY), dispatches(OTHER), woken_by="poll")
    assert "refused:decided" in ticked.actions
    assert ticked.runs == []


@pytest.mark.usefixtures("git_pool")
def test_the_last_worker_let_go_lists_every_ticket(scenario: Scenario) -> None:
    scenario.configures(capacity={"max_workers": 1})
    scenario.seen(KEY)
    working = scenario.starts(dispatches(OTHER))
    settled(scenario, KEY)
    assert carries(scenario.tick(woken_by="poll")).keys() >= {KEY}
    working.finishes()
    assert KEY not in carries(scenario.tick(*waits(KEY, OTHER), woken_by="run"))


@pytest.mark.usefixtures("git_pool")
def test_a_last_worker_taken_and_let_go_within_a_tick_lists_the_ticket_that_waited_for_it(scenario: Scenario) -> None:
    scenario.configures(capacity={"max_workers": 1})
    scenario.seen(KEY, OTHER)
    with its_runs_end_first(scenario):
        scenario.tick(dispatches(OTHER), *waits(KEY), worker=fails())
    assert KEY not in carries(scenario.tick(*waits(KEY, OTHER), woken_by="run"))


@pytest.mark.usefixtures("git_pool")
def test_a_last_slot_let_go_by_a_start_refused_within_a_tick_lists_the_ticket_that_waited_for_it(
    scenario: Scenario,
) -> None:
    scenario.configures(capacity={"max_workers": 2, "slots_per_repo": 1})
    scenario.seen(KEY, OTHER)
    refusal = dispatch.Refusal("no_worktree", "the pool gave none")
    with mock.patch.object(dispatch, "start", autospec=True, side_effect=refusal):
        scenario.tick(dispatches(OTHER), *waits(KEY))
    assert KEY not in carries(scenario.tick(*waits(KEY, OTHER), woken_by="run"))


@pytest.mark.usefixtures("git_pool")
def test_the_merge_of_a_closed_blockers_pr_lists_the_ticket_it_unblocks_when_nothing_stacks(
    scenario: Scenario,
    connector_state: Path,
    github_state: Path,
) -> None:
    scenario.configures(policy={"stacking": "never"})
    with_a_blocker(scenario)
    tracker_shows(connector_state, blockers=[BLOCKER], closed=[BLOCKER])
    blocker_shows(github_state, "fed4321")
    scenario.seen(KEY)
    for _ in range(3):
        scenario.tick(*waits(KEY, BLOCKER))
    blocker_shows(github_state, "fed4321", state="merged")
    scenario.tick(*waits(KEY, BLOCKER), woken_by="poll")
    assert KEY in listed(scenario)


def test_a_tick_that_carried_every_wait_starts_the_idle_count_again(scenario: Scenario) -> None:
    """The overseer's second look at the wait comes an interval after it, as after a tick that ran the overseer."""
    scenario.configures(
        loop={"interval_minutes": 1, "idle_max_minutes": 8, "min_gap_minutes": 1},
        tracker={"query_every_minutes": 60},
    )
    scenario.seen(KEY)
    scenario.operator("start", OTHER)
    scenario.tick(*waits(KEY, OTHER))
    # Three idle ticks in a row, then the operator stops the other ticket at minute 7, which leaves KEY as it was.
    stops = {7.0: lambda: scenario.operator("stop", OTHER)}
    looped = loops(scenario, *waits(KEY, OTHER), ticks=5, at=stops, dry_run=False)
    assert looped.woken_by == ["start", "timer", "timer", "starts", "timer"]
    assert [t.overseer_ran for t in looped.ticks] == [1, 1, 1, 0, 1]
    assert looped.started[:3] == [0, 2, 6]
    assert looped.started[4] - looped.started[3] == 1


@pytest.mark.usefixtures("git_pool")
def test_a_ticket_that_blocks_an_open_one_is_never_carried(
    scenario: Scenario,
    connector_state: Path,
    github_state: Path,
) -> None:
    with_a_blocker(scenario)
    tracker_shows(connector_state, blockers=[BLOCKER])
    blocker_shows(github_state, "fed4321")
    scenario.seen(KEY)
    settled(scenario, KEY, BLOCKER)
    assert carries(scenario.tick(*waits(BLOCKER), woken_by="poll")).keys() == {KEY}
    blocker_shows(github_state, "fed8765")
    assert carries(scenario.tick(*waits(KEY, BLOCKER), woken_by="poll")) == {}


@pytest.mark.usefixtures("git_pool")
def test_a_ticket_an_open_pr_is_stacked_on_is_never_carried(scenario: Scenario, github_state: Path) -> None:
    with_a_blocker(scenario)
    with_a_pr(scenario, approve=False)
    stacked = {"pr": {"head_sha": "abc1234", "base_ref": BLOCKER_BRANCH}, "checks": [RED]}
    below = {"pr": {"head_sha": "fed4321"}, "checks": [RED]}
    github_state.write_text(json.dumps({"prs": {DRAFTS_PR: stacked, BLOCKER_PR: below}}))
    settled(scenario, KEY, BLOCKER)
    assert carries(scenario.tick(*waits(BLOCKER), woken_by="poll")).keys() == {KEY}


def test_a_gate_opened_since_the_wait_lists_every_ticket(scenario: Scenario) -> None:
    scenario.seen(KEY)
    waited = scenario.tick(*waits(KEY))
    read = db.parse_time(present(waited.tick.read_at))
    with mock.patch.object(pacing, "gate", autospec=True, return_value=read):
        assert carries(scenario.tick(*waits(KEY), woken_by="poll")) == {}
    ahead = read + timedelta(hours=1)
    with mock.patch.object(pacing, "gate", autospec=True, return_value=ahead):
        assert carries(scenario.tick(woken_by="poll")).keys() == {KEY}


def test_a_wait_before_a_tick_that_failed_is_not_carried(scenario: Scenario) -> None:
    """The overseer decided about the ticket in it, and what it would have recorded beside that is unknown."""
    scenario.seen(KEY)
    scenario.tick(*waits(KEY))
    scenario.tick(*waits(KEY), exit_code=1, code=1)
    assert carries(scenario.tick(*waits(KEY), woken_by="poll")) == {}


def test_the_overseers_item_on_a_carried_ticket_stays_on_the_list(scenario: Scenario) -> None:
    scenario.seen(KEY)
    for _ in range(3):
        scenario.tick(*waits(KEY), raises(KEY, "needs_human"))
    assert carries(scenario.tick(woken_by="poll")).keys() == {KEY}
    assert scenario.attention() == [(KEY, "needs_human")]


def test_a_carried_ticket_is_no_subject_of_its_own(scenario: Scenario, connector_state: Path) -> None:
    scenario.configures(loop={"overseer_per_subject": True}, trust={"authorized_repliers": ["acc-1"]})
    tracker_shows(connector_state)
    scenario.seen(KEY, OTHER)
    scripts = {key: overseer_script(*waits(key)) for key in (KEY, OTHER)}
    titled_overseer(scenario.env)
    scenario.tick(overseers=scripts)
    tracker_shows(connector_state, comment="Go.")
    ticked = scenario.tick(overseers=scripts, woken_by="poll")
    assert (carries(ticked).keys(), ticked.tick.left) == ({OTHER}, 1)


def test_a_failure_to_carry_lists_every_ticket(scenario: Scenario) -> None:
    scenario.seen(KEY)
    scenario.tick(*waits(KEY))
    with mock.patch.object(carried, "decide", autospec=True, side_effect=ValueError("no")):
        assert carries(scenario.tick(*waits(KEY), woken_by="poll")) == {}


def listed(scenario: Scenario) -> list[str]:
    """The tickets the latest overseer was listed to decide."""
    return [t["key"] for t in scenario.state()["tickets"]]


def carries(ticked: Ticked) -> dict[str, str]:
    """The tickets the harness carried a wait on in the tick, each with what it recorded."""
    return {
        str(d.ticket_key): str(d.rationale)
        for d in ticked.decisions
        if d.decider is Decider.HARNESS and d.action == "wait" and str(d.rationale).startswith("unchanged: ")
    }


@contextlib.contextmanager
def its_runs_end_first(scenario: Scenario) -> Iterator[None]:
    """Each tick within has the runs it started end before it closes, as those of a worker that fails at once may."""

    def ended(*_: object) -> None:
        deadline = time.monotonic() + 30
        while db.busy_workers(scenario.conn):
            assert time.monotonic() < deadline, "the tick's run did not end"
            time.sleep(0.02)

    with mock.patch.object(upkeep, "run", autospec=True, side_effect=ended):
        yield


def kept(scenario: Scenario) -> dict[str, records.OverseerWait]:
    """What is kept of each ticket the overseer waited on, by key."""
    return {r.ticket_key: r for r in records.select(records.OverseerWait).all(scenario.conn)}


def settled(scenario: Scenario, *keys: str) -> str:
    """The first of `keys`' digest, once two ticks that each waited on them all kept the same one."""
    scenario.tick(*waits(*keys))
    for _ in range(3):
        before = kept(scenario)[keys[0]].digest
        scenario.tick(*waits(*keys))
        if kept(scenario)[keys[0]].digest == before:
            return before
    raise AssertionError(f"{keys[0]}'s digest never settled")


def all_leased(treehouse: Path) -> None:
    """Every slot of every pool is leased by a brief, which is no run in the journal."""
    state = json.loads(treehouse.read_text())
    for held in state["pools"].values():
        for slot in held["slots"]:
            slot.update(status="leased", lease_id="b1", lease_holder="brief", leased_at="2026-10-20T10:00:00Z")
    treehouse.write_text(json.dumps(state))


def with_a_unit_in_api(story: Scenario, github: Path) -> None:
    """KEY's one unit is in `api`, its PR's check red, so that the ticket is the overseer's."""
    url = "https://github.com/acme/api/pull/77"
    github.write_text(json.dumps({"prs": {url: {"pr": {"head_sha": "abc1234"}, "checks": [RED]}}}))
    story.run(dispatches(KEY, repo="api", slug="work"), worker=pushes(repos=("api",), prs={"api": url}))


def tracker_shows(
    state: Path,
    *,
    title: str = "Fix",
    comment: str | None = None,
    blockers: Sequence[str] = (),
    closed: Sequence[str] = (),
) -> None:
    """The tracker holds KEY open and labeled, with `comment` by an authorized replier and `blockers`.

    Each is open but those `closed`.
    """
    labels = [{"name": LABEL}]
    ticket = {"kind": "ticket", "key": KEY, "title": title, "state": "open", "labels": labels, "blockers": [*blockers]}
    said = {"kind": "comment", "ticket": KEY, "id": "1", "author": "acc-1", "time": "2026-10-20T10:00Z"}
    lines = [ticket, *([{**said, "body": comment}] if comment is not None else [])]
    lines += [{**ticket, "key": key, "state": "closed", "blockers": []} for key in closed]
    state.write_text(json.dumps({TRACKER_SOURCE: {"lines": lines}}))


def blocker_shows(github: Path, head: str, *, state: str = "open") -> None:
    """The fake GitHub holds BLOCKER_PR at `head`, `state`, its check red."""
    github.write_text(json.dumps({"prs": {BLOCKER_PR: {"pr": {"head_sha": head, "state": state}, "checks": [RED]}}}))
