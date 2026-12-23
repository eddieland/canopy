"""A few short seeds of the soak machine (`tests/soak`), and proof that its invariants see a promise broken.

The long soak is run by hand, `python -m tests.soak`; what it finds becomes a regression test of its own, beside the
code it was in.
"""

import json
import tempfile
from collections.abc import Callable, Generator
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path
from typing import Any, Final
from unittest import mock

import pytest

from canopy.core import db, dead_runs
from canopy.loop import phases
from canopy.runs import dispatch, policy
from tests.soak import machine, plan
from tests.soak.events import Event, Step
from tests.soak.world import World, opened

SEEDS: Final = range(4)
FILES: Final = Event("files")


@pytest.mark.parametrize("seed", SEEDS)
def test_a_short_plan_breaks_nothing(seed: int) -> None:
    played = machine.play(plan.draw(seed, 25))
    assert played.ok, str(played)


def test_a_live_run_whose_pid_no_tick_recorded_breaks_nothing() -> None:
    """The tick died between the spawn and the write, and the run goes on: the journal's NULL pid is not a death."""
    steps = [Step((FILES,)), Step((Event("tick_dies", ("spawn",)), Event("worker", ("slow",)))), *[Step()] * 4]
    held = machine.play(steps)
    assert held.ok, str(held)


def test_a_plan_is_the_same_each_time_it_is_played() -> None:
    drawn = plan.draw(3, 20)
    assert drawn == plan.draw(3, 20)
    assert plan.loads(plan.dumps(drawn)) == drawn
    first, second = (machine.play(drawn, settle=False) for _ in range(2))
    assert first.story == second.story


def test_a_ticket_goes_from_filed_to_merged() -> None:
    """The world works: a plan nothing goes wrong in takes a ticket the whole way, so a held plan means something."""
    steps = [
        Step((Event("files"),)),
        *[Step()] * 2,
        Step((Event("ci", (0, 0)),), 60),
        *[Step(minutes=60)] * 2,
        Step((Event("ci", (0, 1)), Event("reviews", (0, 0, 0)))),
        Step((Event("merges", (0,)),)),
        Step(),
    ]
    with played(steps) as world:
        runs = [(r["kind"], r["status"]) for r in world.conn.execute("SELECT kind, status FROM runs ORDER BY id")]
        assert runs == [("implement", "done"), ("resume", "done")], "\n".join(world.story)
        assert world.tickets[0].pr is not None
        assert world.tickets[0].pr.state == "merged"
        assert [t.status for t in world.ticks] == ["ok"] * len(steps), "\n".join(world.story)


@contextmanager
def played(steps: list[Step]) -> Generator[World]:
    """A world in which `steps` have been played, open until the block ends."""
    with tempfile.TemporaryDirectory(prefix="soak-") as tmp, opened(Path(tmp)) as world:
        for step in steps:
            world.play(step)
        yield world


# Each guard of canopy's, taken out: the machine must see it gone, or a plan that holds proves nothing.


def _planned(ctx: object, key: str, running: object, planned: object, *, spawning: object) -> object:
    """The guard, passing everyone: it gives back the tick's planned runs, which the guards after it read."""
    del ctx, key, running, spawning
    return planned


def _no_running_check() -> AbstractContextManager[Any]:
    return mock.patch.object(dispatch, "_check_running", autospec=True, side_effect=_planned)


def _no_capacity_check() -> AbstractContextManager[Any]:
    return mock.patch.object(dispatch, "_check_capacity", autospec=True, return_value=None)


def _no_attempts_counted() -> AbstractContextManager[Any]:
    return mock.patch.object(policy, "attempts", autospec=True, return_value={})


def _dead_runs_missed() -> AbstractContextManager[Any]:
    return mock.patch.object(dead_runs, "find", autospec=True, return_value=[])


def _ticks_not_abandoned() -> AbstractContextManager[Any]:
    return mock.patch.object(db, "abandon_unfinished_ticks", autospec=True, return_value=[])


def _a_step_raises() -> AbstractContextManager[Any]:
    return mock.patch.object(phases, "derive", autospec=True, side_effect=ValueError("a bad row"))


SABOTAGED: Final = [
    pytest.param(
        _no_running_check,
        [Step((FILES,)), Step((Event("overseer", ("greedy",)), Event("worker", ("slow",)))), Step()],
        "one_worker_per_ticket",
        id="one worker per ticket",
    ),
    pytest.param(
        _a_step_raises,
        [Step((FILES,)), Step()],
        "nothing_is_swallowed",
        id="an exception logged and gone on from",
    ),
    pytest.param(
        _no_capacity_check,
        [Step((FILES, FILES, FILES)), Step((Event("worker", ("slow",)),)), Step()],
        "capacity_holds",
        id="capacity",
    ),
    pytest.param(
        _no_attempts_counted,
        [Step((FILES,)), *[Step((Event("worker", ("fails",)), Event("overseer", ("greedy",))))] * 5],
        "attempt_limits_hold",
        id="attempt limits",
    ),
    pytest.param(
        _dead_runs_missed,
        [Step((FILES,)), Step((Event("worker", ("crashes",)),)), Step(), Step()],
        "no_run_outlives_its_process",
        id="dead runs closed",
    ),
    pytest.param(
        _ticks_not_abandoned,
        [Step((FILES,)), Step((Event("tick_dies", ("state",)),)), Step()],
        "no_tick_is_left_running",
        id="dead ticks closed",
    ),
]


@pytest.mark.parametrize(("sabotage", "steps", "caught_by"), SABOTAGED)
def test_the_machine_sees_a_guard_taken_out(
    sabotage: Callable[[], AbstractContextManager[Any]],
    steps: list[Step],
    caught_by: str,
) -> None:
    whole = machine.play(steps)
    assert whole.ok, str(whole)
    with sabotage():
        broken = machine.play(steps)
    assert caught_by in {v.invariant for v in broken.violations}, str(broken)


def test_a_failure_shrinks_to_the_steps_that_make_it() -> None:
    noise = [Step((Event("ci", (n, 1)),), 5) for n in range(4)]
    steps = [*noise, Step((FILES, FILES, FILES)), Step((Event("worker", ("slow",)), Event("late"))), *noise]
    with _no_capacity_check():
        shrunk = machine.Shrinker().shrink(machine.play(steps))
    assert [e.kind for step in shrunk.plan for e in step.events] == ["files", "files", "files", "worker"], shrunk
    assert json.loads(plan.dumps(shrunk.plan))
