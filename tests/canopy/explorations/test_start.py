"""Starting an exploration's round (DESIGN §47): what is due, the guards in code, and the round's prompt."""

from collections.abc import Collection, Iterator, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Final
from unittest import mock

import pytest
from syrupy.assertion import SnapshotAssertion

from canopy.core import chore_runs, exploration_rounds, explorations, records
from canopy.core.context import Context
from canopy.core.exploration_brief import Brief
from canopy.core.vocab import ChoreRunStatus, ExplorationStatus
from canopy.explorations import start
from canopy.infra import logs, procs
from tests.canopy.exploration_helpers import (
    QUESTION,
    a_round,
    advised,
    brief,
    candidate,
    evidence,
    opened,
    reads,
    revised,
    run_round,
    sourced,
)
from tests.canopy.helpers import context, in_tick, present
from tests.canopy.scenario_helpers import Scenario

FILES: Final = {"a.md": "the cache misses nightly", "b.md": "the disk is slow"}


@pytest.fixture
def spawned() -> Iterator[list[list[str]]]:
    """The command of every process canopy would start, started by no one: each round stays running."""
    started: list[list[str]] = []

    def spawn(_runner: procs.SubprocessRunner, argv: Sequence[str], **_how: object) -> int:
        started.append(list(argv))
        return 424242

    with mock.patch.object(procs.SubprocessRunner, "spawn", autospec=True, side_effect=spawn):
        yield started


def allowed(scenario: Scenario, *, rounds: int = 1, chores: int = 1) -> Context:
    """The workspace's context once the operator allows `rounds` rounds at once, within `chores` chore runs."""
    scenario.configures(capacity={"max_explorations": rounds, "max_chores": chores})
    return context(scenario.env)


def start_due(ctx: Context) -> list[start.Started]:
    with in_tick(ctx.conn) as tick_id:
        return start.start_due(ctx, tick_id, logs.for_tick(tick_id))


def explored(
    ctx: Context,
    tmp_path: Path,
    name: str = "docs",
    *,
    max_rounds: int = explorations.DEFAULT_ROUNDS,
    max_cost_usd: float | None = None,
) -> records.Exploration:
    return opened(ctx.conn, QUESTION, sourced(tmp_path, FILES, name), max_rounds=max_rounds, max_cost_usd=max_cost_usd)


def test_nothing_starts_while_the_operator_allows_no_round(
    scenario: Scenario,
    tmp_path: Path,
    spawned: list[list[str]],
) -> None:
    ctx = context(scenario.env)
    exploration = explored(ctx, tmp_path)
    assert ctx.config.capacity.max_explorations == 0
    assert start_due(ctx) == []
    assert explorations.rounds_of(ctx.conn, exploration.id) == []
    assert spawned == []


def test_a_due_round_is_started_once_and_not_again_before_its_time(
    scenario: Scenario,
    tmp_path: Path,
    spawned: Sequence[list[str]],
) -> None:
    ctx = allowed(scenario)
    exploration = explored(ctx, tmp_path)
    [started] = start_due(ctx)
    assert spawned[-1][-2:] == ["_explore", str(started.round_id)]
    run = present(chore_runs.get_chore_run(ctx.conn, started.run_id))
    assert (run.chore, run.status, run.pid) == ("exploration:1", ChoreRunStatus.RUNNING, 424242)
    # One round per exploration at a time.
    assert start_due(ctx) == []
    exploration_rounds.settle(ctx.conn, started.round_id, revised(the_brief(), reads=reads("a.md")))
    assert start_due(ctx) == []
    now = datetime.now(UTC)
    assert start.due(ctx.conn, now + timedelta(minutes=exploration.every_minutes - 1)) == []
    assert [e.id for e in start.due(ctx.conn, now + timedelta(minutes=exploration.every_minutes + 1))] == [1]
    assert exploration_rounds.next_due(ctx.conn, now) is not None
    # The operator's advice makes one due at once.
    advised(ctx.conn, exploration.id, "Look at the disk.")
    assert len(start_due(ctx)) == 1


def test_the_capacity_for_rounds_and_for_chore_runs_holds(
    scenario: Scenario,
    tmp_path: Path,
    spawned: Collection[list[str]],
) -> None:
    ctx = allowed(scenario, rounds=1, chores=2)
    explored(ctx, tmp_path, "one")
    explored(ctx, tmp_path, "two")
    assert [s.exploration_id for s in start_due(ctx)] == [1]
    assert start_due(ctx) == []
    ctx = allowed(scenario, rounds=2, chores=1)
    # The round running is a chore run, and fills `max_chores`.
    assert start_due(ctx) == []
    ctx = allowed(scenario, rounds=2, chores=2)
    assert [s.exploration_id for s in start_due(ctx)] == [2]
    assert len(spawned) == 2


def test_a_budget_used_up_leaves_it_spent_and_starts_nothing(
    scenario: Scenario,
    tmp_path: Path,
    spawned: list[list[str]],
) -> None:
    ctx = allowed(scenario, rounds=2, chores=2)
    by_rounds = explored(ctx, tmp_path, "one", max_rounds=1)
    by_dollars = explored(ctx, tmp_path, "two", max_cost_usd=5.0)
    a_round(ctx.conn, by_rounds.id)
    a_round(ctx.conn, by_dollars.id, cost_usd=5.02)
    with mock.patch.object(exploration_rounds, "_due_at", autospec=True, return_value=None):
        assert start_due(ctx) == []
    assert spawned == []
    stands = [present(explorations.get(ctx.conn, e.id)) for e in (by_rounds, by_dollars)]
    assert [e.status for e in stands] == [ExplorationStatus.SPENT, ExplorationStatus.SPENT]
    assert stands[1].status_reason == "its rounds cost $5.02 of the $5.00 its budget allows"


def test_an_exploration_no_source_of_which_can_be_read_is_stuck(
    scenario: Scenario,
    tmp_path: Path,
    spawned: list[list[str]],
) -> None:
    ctx = allowed(scenario)
    exploration = opened(ctx.conn, QUESTION, explorations.Source("gone", str(tmp_path / "gone")))
    assert start_due(ctx) == []
    assert spawned == []
    now = present(explorations.get(ctx.conn, exploration.id))
    assert (now.status, now.status_reason) == (ExplorationStatus.STUCK, "no source could be read: gone: it is missing")
    assert chore_runs.get_chore_run(ctx.conn, 1) is None


def test_a_round_that_cannot_be_spawned_is_closed_failed(scenario: Scenario, tmp_path: Path) -> None:
    ctx = allowed(scenario)
    exploration = explored(ctx, tmp_path)
    refusing = mock.patch.object(procs.SubprocessRunner, "spawn", autospec=True, side_effect=procs.ProcError("no"))
    with refusing:
        assert start_due(ctx) == []
    [failed] = explorations.rounds_of(ctx.conn, exploration.id)
    assert failed.summary == "could not start the round: no"
    assert present(chore_runs.get_chore_run(ctx.conn, failed.run_id)).status == ChoreRunStatus.CRASHED


def the_brief() -> Brief:
    return brief(candidates=[candidate("cache", supports=[evidence(path="a.md")])], leading="cache")


def test_the_exploration_prompt(ctx: Context, tmp_path: Path, markdown_snapshot: SnapshotAssertion) -> None:
    """A second round's prompt: a brief in force, a file read, a file not yet read, and advice waiting."""
    source = sourced(tmp_path, FILES)
    exploration = explorations.open_(ctx.conn, QUESTION, sources=[source], until="When one fix is costed.")
    run_round(ctx, exploration.id, revised(the_brief(), reads=reads("a.md")))
    advised(ctx.conn, exploration.id, "Look at the disk before anything else.")
    prepared = start.prepare(ctx, exploration, tick_id=None)
    assert prepared.prompt_path.read_text(encoding="utf-8") == prepared.prompt
    assert prepared.prompt.replace(source.path, "/srv/docs") == markdown_snapshot
