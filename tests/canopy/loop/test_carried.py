"""What the overseer was shown of each ticket it waited on is kept as a digest that moves only as the ticket does."""

from __future__ import annotations

import contextlib
import json
import time
from typing import TYPE_CHECKING, Final
from unittest import mock

import pytest

from canopy.core import db, records
from canopy.core.vocab import ResumeReason, RunKind, RunStatus
from canopy.loop import carried, upkeep
from canopy.runs import dispatch
from tests.canopy.helpers import KEY, LABEL, TRACKER_SOURCE, chore_toml, decides, raises, waits
from tests.canopy.scenario_helpers import BLOCKER_PR, dispatches, fails, github_shows, pushes, with_a_blocker, with_a_pr

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping, Sequence
    from pathlib import Path

    from tests.canopy.scenario_helpers import Scenario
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
