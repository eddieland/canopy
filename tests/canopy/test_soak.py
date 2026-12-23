"""A few short seeds of the soak machine (`tests/soak`), and proof that its invariants see a promise broken.

The long soak is run by hand, `python -m tests.soak`; what it finds becomes a regression test of its own, beside the
code it was in.
"""

import json
import sqlite3
import tempfile
from collections.abc import Callable, Generator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any, Final
from unittest import mock

import pytest

from canopy.core import conversation, db, dead_runs, recorded_runs
from canopy.core.context import Context
from canopy.infra import procs
from canopy.loop import phases
from canopy.runs import dispatch, policy, reconcile, tidy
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


def _recorded_runs_left_open() -> AbstractContextManager[Any]:
    return mock.patch.object(recorded_runs, "close_unstarted", autospec=True, return_value=0)


def _dispatches_not_decided() -> AbstractContextManager[Any]:
    real = db.record_decision

    def record(conn: object, tick_id: object, key: object, action: str, *args: object, **kwargs: object) -> object:
        # As a tick that starts a run and never says so.
        return None if action.startswith("dispatch:") else real(conn, tick_id, key, action, *args, **kwargs)  # type: ignore[arg-type]

    return mock.patch.object(db, "record_decision", autospec=True, side_effect=record)


def _cursors_moved_at_the_ask() -> AbstractContextManager[Any]:
    real = dispatch.record

    def record(ctx: Context, **asked: Any) -> object:  # noqa: ANN401  (it takes what the real one does)
        db.set_ticket(ctx.conn, asked["key"], ctx.repo, cursors=asked["request"]["cursors"])
        return real(ctx, **asked)

    return mock.patch.object(dispatch, "record", autospec=True, side_effect=record)


def _no_report() -> AbstractContextManager[Any]:
    return mock.patch.object(conversation, "run_messages", autospec=True, return_value=[])


def _stop_forgotten() -> AbstractContextManager[Any]:
    real = dead_runs.find

    def find(conn: sqlite3.Connection, table: db.RunTable) -> list[Any]:
        return [replace(r, stop_asked_at=None) if isinstance(r, db.ShownRun) else r for r in real(conn, table)]

    return mock.patch.object(dead_runs, "find", autospec=True, side_effect=find)


def _agents_left_at_work() -> AbstractContextManager[Any]:
    return mock.patch.object(dead_runs, "kill_agent", autospec=True, return_value=None)


def _lifelocks_left() -> AbstractContextManager[Any]:
    return mock.patch.object(procs, "drop_lifelock", autospec=True, return_value=None)


def _slots_thought_unheld() -> AbstractContextManager[Any]:
    return mock.patch.object(db, "all_run_slots", autospec=True, return_value={})


def _stale_leases_kept() -> AbstractContextManager[Any]:
    # What is still leased, it says, is nothing: the tick goes on, and the slot is lost to the pool.
    return mock.patch.object(reconcile, "_return_stale", autospec=True, return_value=[])


def _slots_not_tidied() -> AbstractContextManager[Any]:
    return mock.patch.object(tidy, "tidy", autospec=True, return_value=True)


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
    pytest.param(
        _recorded_runs_left_open,
        [Step((FILES,)), Step((Event("late"), Event("tick_dies", ("unspawned",)))), Step()],
        "no_recorded_run_outlives_its_tick",
        id="recorded runs closed with their tick",
    ),
    pytest.param(
        _dispatches_not_decided,
        [Step((FILES,)), Step()],
        "every_run_has_its_decision",
        id="a decision for each run",
    ),
    pytest.param(
        _cursors_moved_at_the_ask,
        [
            Step((FILES,)),
            Step((Event("worker", ("asks",)),)),
            Step((Event("comments", (0, 0)), Event("late"), Event("tick_dies", ("unspawned",)))),
        ],
        "no_cursor_moves_alone",
        id="cursors move with a run",
    ),
    pytest.param(
        _no_report,
        [Step((FILES,)), Step()],
        "a_run_reports_once_as_it_ends",
        id="a report for each ended run",
    ),
    pytest.param(
        _stop_forgotten,
        [Step((FILES,)), Step((Event("worker", ("slow",)),)), Step((Event("ends", (0, "closing")),))],
        "a_run_the_operator_ended_is_no_crash",
        id="a stop that died",
    ),
    pytest.param(
        _agents_left_at_work,
        [Step((FILES,)), Step((Event("run_dies", ("working",)),)), Step()],
        "a_closed_run_has_no_process",
        id="an agent that outlives its run",
    ),
    pytest.param(
        _lifelocks_left,
        [Step((FILES,)), Step()],
        "a_closed_run_leaves_no_files",
        id="a run's files",
    ),
    pytest.param(
        _slots_thought_unheld,
        [Step((FILES,)), Step((Event("worker", ("slow",)),)), Step()],
        "a_run_at_work_holds_its_slots",
        id="a slot returned under its run",
    ),
    pytest.param(
        _stale_leases_kept,
        [Step((FILES,)), Step((Event("tick_dies", ("leased",)),)), Step()],
        "no_slot_is_leaked",
        id="a lease no run holds",
    ),
    pytest.param(
        _slots_not_tidied,
        [Step((FILES,)), Step((Event("sandboxed"),))],
        "no_slot_goes_back_on_lost_objects",
        id="a slot left on its run's own objects",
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


#: A plan that shows each open finding of the soak's, by its name in the log. Fixed, its test passes, which fails it
#: here: the event or the invariant then joins the rest (`events.py`, `invariants.py`), and the plan the tests above.
FINDINGS: Final = [
    pytest.param(
        "R1",
        [Step((FILES, FILES)), Step((Event("worker", ("slow",)), Event("late"), Event("interrupted"))), Step()],
        id="R1: a tick interrupted after a spawn returns the slot of the run it started",
    ),
    pytest.param(
        "R2",
        [Step((FILES,)), Step((Event("tick_dies", ("spawn",)),)), Step()],
        id="R2: a run whose tick was killed after its spawn has no decision",
    ),
    pytest.param(
        "R3",
        [Step((FILES,)), Step((Event("untidy"),)), Step()],
        id="R3: a slot kept for the operator is returned by the next tick",
    ),
    pytest.param(
        "R4",
        [
            Step((FILES,)),
            Step((Event("sandboxed"), Event("run_dies", ("pushed",)))),
            Step((Event("tick_dies", ("closed",)),)),
            Step((Event("overseer", ("idle",)),)),
        ],
        id="R4: a run whose end is cut short once its row is closed is never cleaned up after",
    ),
]


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="an open finding")
@pytest.mark.parametrize(("finding", "steps"), FINDINGS)
def test_an_open_finding(finding: str, steps: list[Step]) -> None:
    held = machine.play(steps, settle=False, findings={finding})
    assert held.ok, str(held)


def test_a_failure_shrinks_to_the_steps_that_make_it() -> None:
    noise = [Step((Event("ci", (n, 1)),), 5) for n in range(4)]
    steps = [*noise, Step((FILES, FILES, FILES)), Step((Event("worker", ("slow",)), Event("late"))), *noise]
    with _no_capacity_check():
        shrunk = machine.Shrinker().shrink(machine.play(steps))
    assert [e.kind for step in shrunk.plan for e in step.events] == ["files", "files", "files", "worker"], shrunk
    assert json.loads(plan.dumps(shrunk.plan))
