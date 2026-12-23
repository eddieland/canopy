"""A few short seeds of the soak machine (`tests/soak`), and proof that its invariants see a promise broken.

The long soak is run by hand, `python -m tests.soak`; what it finds becomes a regression test of its own, beside the
code it was in.
"""

import json
import sys
import tempfile
from collections.abc import Callable, Generator
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path
from typing import Any, Final
from unittest import mock

import pytest

from canopy.core import db, dead_runs
from canopy.infra import procs
from canopy.loop import phases, tick
from canopy.runs import dispatch, policy
from canopy.runtime.implementation import Version
from tests.soak import machine, plan
from tests.soak.events import Event, Step
from tests.soak.world import Settings, World, opened

SEEDS: Final = range(3)
FILES: Final = Event("files")


@pytest.fixture
def settings(runtime: Version) -> Settings:
    """A world that runs the runtime version `--runtime` names, as the rest of the suite does."""
    return Settings(runtime=runtime)


@pytest.mark.parametrize("seed", SEEDS)
def test_a_short_plan_breaks_nothing(seed: int, settings: Settings) -> None:
    played = machine.play(plan.draw(seed, 25), settings)
    assert played.ok, str(played)


def test_a_live_run_whose_pid_no_tick_recorded_breaks_nothing(settings: Settings) -> None:
    """The tick died between the spawn and the write, and the run goes on: the journal's NULL pid is not a death."""
    steps = [Step((FILES,)), Step((Event("tick_dies", ("spawn",)), Event("worker", ("slow",)))), *[Step()] * 4]
    held = machine.play(steps, settings)
    assert held.ok, str(held)


def test_a_tick_that_died_as_the_loop_was_paused_breaks_nothing(settings: Settings) -> None:
    """No tick runs to close it until the loop is resumed."""
    dies, pauses = Event("tick_dies", ("state",)), Event("pauses")
    held = machine.play([Step((FILES,)), Step((dies,)), Step((pauses,)), Step()], settings)
    assert held.ok, str(held)


def test_the_command_line_starts() -> None:
    """In a process of its own: here every module of canopy is imported already, whatever the machine imports first."""
    ran = procs.SubprocessRunner().run(
        [sys.executable, "-m", "tests.soak", "--help"],
        cwd=Path(__file__).parents[2],
        timeout=60,
    )
    assert ran.returncode == 0, ran.stderr
    assert "--seeds" in ran.stdout


def test_a_plan_is_the_same_each_time_it_is_played(settings: Settings) -> None:
    drawn = plan.draw(3, 10)
    assert drawn == plan.draw(3, 10)
    assert plan.loads(plan.dumps(drawn)) == drawn
    first, second = (machine.play(drawn, settings, settle=False) for _ in range(2))
    assert first.story == second.story


def test_a_ticket_goes_from_filed_to_merged(settings: Settings) -> None:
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
    with played(steps, settings) as world:
        runs = [(r["kind"], r["status"]) for r in world.conn.execute("SELECT kind, status FROM runs ORDER BY id")]
        assert runs == [("implement", "done"), ("resume", "done")], "\n".join(world.story)
        assert world.tickets[0].pr is not None
        assert world.tickets[0].pr.state == "merged"
        assert [t.status for t in world.ticks] == ["ok"] * len(steps), "\n".join(world.story)


@contextmanager
def played(steps: list[Step], settings: Settings) -> Generator[World]:
    """A world in which `steps` have been played, open until the block ends."""
    with tempfile.TemporaryDirectory(prefix="soak-") as tmp, opened(Path(tmp), settings) as world:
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


def _every_run_refused() -> AbstractContextManager[Any]:
    refusal = dispatch.Refusal("capacity", "no worker is free")
    return mock.patch.object(dispatch, "_check_capacity", autospec=True, side_effect=refusal)


def _the_lock_is_always_busy() -> AbstractContextManager[Any]:
    busy = tick.Outcome(None, "lock_busy", "another tick holds the lock")
    return mock.patch.object(tick, "run", autospec=True, return_value=busy)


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
        _no_running_check,
        [Step((FILES,)), Step((Event("overseer", ("greedy",)),)), Step()],
        "one_worker_per_ticket",
        id="one worker per ticket, when each ends in its step",
    ),
    pytest.param(
        _no_capacity_check,
        [Step((FILES, FILES, FILES)), Step((Event("overseer", ("greedy",)),)), Step()],
        "capacity_holds",
        id="capacity, when each run ends in its step",
    ),
    pytest.param(_the_lock_is_always_busy, [Step((FILES,)), Step()], "every_tick_runs", id="ticks that never run"),
    pytest.param(_every_run_refused, [Step((FILES,)), Step()], "a_new_ticket_is_worked", id="a loop that never works"),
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
    settings: Settings,
) -> None:
    whole = machine.play(steps, settings)
    assert whole.ok, str(whole)
    with sabotage():
        broken = machine.play(steps, settings)
    assert caught_by in {v.invariant for v in broken.violations}, str(broken)


def test_a_failure_shrinks_to_the_steps_that_make_it(settings: Settings) -> None:
    noise = [Step((Event("ci", (n, 1)),), 5) for n in range(2)]
    steps = [*noise, Step((FILES, FILES, FILES)), Step((Event("worker", ("slow",)), Event("late"))), *noise]
    with _no_capacity_check():
        shrunk = machine.Shrinker(settings).shrink(machine.play(steps, settings))
    # Three tickets and a tick to dispatch them: the check is made while their runs are at work, however short.
    assert [e.kind for step in shrunk.plan for e in step.events] == ["files", "files", "files"], shrunk
    assert len(shrunk.plan) == 2, shrunk
    assert json.loads(plan.dumps(shrunk.plan))
