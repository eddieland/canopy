"""What the overseer was shown of each ticket it waited on is kept as a digest that moves only as the ticket does."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Final
from unittest import mock

import pytest

from canopy.core import db, records
from canopy.core.vocab import ResumeReason, RunKind
from canopy.loop import carried
from tests.canopy.helpers import KEY, LABEL, TRACKER_SOURCE, raises, waits
from tests.canopy.scenario_helpers import BLOCKER_PR, dispatches, github_shows, with_a_blocker, with_a_pr

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from pathlib import Path

    from tests.canopy.scenario_helpers import Scenario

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


def tracker_shows(state: Path, *, title: str = "Fix", comment: str | None = None, blockers: Sequence[str] = ()) -> None:
    """The tracker holds KEY open and labeled, with `comment` by an authorized replier and `blockers` open."""
    labels = [{"name": LABEL}]
    ticket = {"kind": "ticket", "key": KEY, "title": title, "state": "open", "labels": labels, "blockers": [*blockers]}
    said = {"kind": "comment", "ticket": KEY, "id": "1", "author": "acc-1", "time": "2026-10-20T10:00Z"}
    lines = [ticket, *([{**said, "body": comment}] if comment is not None else [])]
    state.write_text(json.dumps({TRACKER_SOURCE: {"lines": lines}}))


def blocker_shows(state: Path, head: str) -> None:
    """The fake GitHub holds BLOCKER_PR open at `head`, its check red."""
    state.write_text(json.dumps({"prs": {BLOCKER_PR: {"pr": {"head_sha": head}, "checks": [RED]}}}))
