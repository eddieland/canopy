"""A few short seeds of the soak machine (`tests/soak`), and proof that its invariants see a promise broken.

The long soak is run by hand, `python -m tests.soak`; what it finds becomes a regression test of its own, beside the
code it was in.
"""

import json
import os
import sqlite3
import sys
import tempfile
from collections.abc import Callable, Generator, Mapping
from contextlib import AbstractContextManager, contextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any, Final
from unittest import mock

import pytest
from _pytest.mark import ParameterSet

from canopy.core import (
    config,
    conversation,
    db,
    dead_runs,
    exploration_items,
    exploration_rounds,
    explorations,
    recorded_runs,
    records,
    workspace,
)
from canopy.core.context import Context
from canopy.core.vocab import CheckInStatus, ExplorationStatus, RoundOutcome
from canopy.explorations import sources, start
from canopy.infra import logs, procs
from canopy.loop import phases, tick
from canopy.runs import checkpoint, dispatch, ended_slots, policy, reconcile, tasks, tidy, worker
from canopy.runtime.implementation import Version
from tests.soak import invariants, machine, plan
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


def test_a_run_killed_beside_another_at_work_breaks_nothing(settings: Settings) -> None:
    # The first run's process was forked as the second's lifelock was held here: it may not keep it held.
    slow = Step((Event("worker", ("slow",)),))
    held = machine.play([Step((FILES, FILES)), slow, Step((Event("kills", (1,)),)), Step()], settings)
    assert held.ok, str(held)


def test_a_tick_interrupted_after_a_spawn_leaves_the_run_its_slot(settings: Settings) -> None:
    slow = Step((Event("worker", ("slow",)), Event("late"), Event("interrupted")))
    held = machine.play([Step((FILES, FILES)), slow, Step()], settings)
    assert held.ok, str(held)


def test_a_run_whose_tick_was_killed_after_its_spawn_gets_its_decision(settings: Settings) -> None:
    held = machine.play([Step((FILES,)), Step((Event("tick_dies", ("spawn",)),)), Step()], settings)
    assert held.ok, str(held)


@pytest.mark.parametrize("since", [(), (Event("ends", (0, "")),)], ids=["left alone", "stopped before the next tick"])
def test_a_run_that_died_with_its_tick_before_it_claimed_its_row_gets_its_decision(
    since: tuple[Event, ...],
    settings: Settings,
) -> None:
    both = Step((Event("worker", ("crashes",)), Event("tick_dies", ("spawn",))))
    held = machine.play([Step((FILES,)), both, Step(since), Step()], settings)
    assert held.ok, str(held)


def test_a_played_plan_leaves_canopy_logging_to_no_file_of_its_world(settings: Settings) -> None:
    """The world's directory is gone by then, so the next test of the process to log would fail."""
    assert machine.play([Step()], settings).ok
    assert logs.current_file() is None


def test_a_slot_that_cannot_be_tidied_is_kept_and_raised_until_the_operator_puts_it_right(settings: Settings) -> None:
    steps = [Step((FILES,)), Step((Event("untidy"),)), Step(), Step(), Step((Event("puts_right"),)), Step()]
    held = machine.play(steps, settings)
    assert held.ok, str(held)


def test_a_run_whose_end_is_cut_short_once_its_row_is_closed_is_cleaned_up_after(settings: Settings) -> None:
    steps = [
        Step((FILES,)),
        Step((Event("sandboxed"), Event("run_dies", ("pushed",)))),
        Step((Event("tick_dies", ("closed",)),)),
        Step((Event("overseer", ("idle",)),)),
    ]
    held = machine.play(steps, settings, settle=False)
    assert held.ok, str(held)


def test_sandboxed_workers_that_push_break_no_later_fetch(settings: Settings) -> None:
    # What they pushed is in no object directory of the clone's, so no ref of the clone's may name it.
    held = machine.play([Step((FILES, FILES)), Step((Event("sandboxed"),))], settings)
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


def test_the_world_ignores_the_canopy_run_it_is_played_in(settings: Settings) -> None:
    """A canopy worker may run `make soak`, and its own variables name its run and its workspace."""
    with mock.patch.dict(os.environ, {"CANOPY_RUN_ID": "7"}):
        played = machine.play([Step((Event("files"),)), *[Step()] * 3], settings)
    assert played.ok, played


def test_no_trouble_asked_for_outlasts_the_plan(settings: Settings) -> None:
    """Runs that were to fail and leave their slots untidy, and never started, do neither once all is well again."""
    trouble = (Event("overseer", ("idle",)), Event("untidy"), Event("worker", ("fails",)))
    played = machine.play([Step((*[Event("files")] * 5, *trouble))], settings)
    assert played.ok, played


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


def _planned(
    ctx: object,
    key: str,
    running: object,
    planned: object,
    *,
    spawning: object,
    asking_tick: object,
) -> object:
    """The guard, passing everyone: it gives back the tick's planned runs, which the guards after it read."""
    del ctx, key, running, spawning, asking_tick
    return planned


def _no_running_check() -> AbstractContextManager[Any]:
    return mock.patch.object(dispatch, "_check_running", autospec=True, side_effect=_planned)


def _no_capacity_check() -> AbstractContextManager[Any]:
    return mock.patch.object(dispatch, "_check_capacity", autospec=True, return_value=None)


def _no_disk_check() -> AbstractContextManager[Any]:
    return mock.patch.object(tick, "_check_disk", autospec=True, return_value=None)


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


def _no_hold() -> AbstractContextManager[Any]:
    return mock.patch.object(policy, "outage", autospec=True, return_value=None)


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
    return mock.patch.object(reconcile, "_return_stale", autospec=True, return_value=([], []))


def _kept_slots_returned() -> AbstractContextManager[Any]:
    # As before a tick tidied the slot of an ended run: it returned it as it lay.
    return mock.patch.object(ended_slots, "find", autospec=True, return_value=None)


def _kept_slots_not_raised() -> AbstractContextManager[Any]:
    return mock.patch.object(tick, "_record_pool_items", autospec=True, return_value=None)


def _closed_twice() -> AbstractContextManager[Any]:
    real = conversation.close_run

    def close(conn: sqlite3.Connection, conf: object, run: db.ShownRun, *args: Any, **kwargs: Any) -> object:  # noqa: ANN401
        # As one that lets a second close write over the first's end.
        if run.id > 1:
            conn.execute("UPDATE runs SET ended_at = ended_at || '+' WHERE id = 1")
        return real(conn, conf, run, *args, **kwargs)  # type: ignore[arg-type]

    return mock.patch.object(conversation, "close_run", autospec=True, side_effect=close)


def _agent_pids_not_recorded() -> AbstractContextManager[Any]:
    return mock.patch.object(db, "set_agent_pid", autospec=True, return_value=None)


def _unpushed_work_passed() -> AbstractContextManager[Any]:
    return mock.patch.object(checkpoint, "ensure_pushed", autospec=True, return_value=checkpoint.Pushed(""))


def _shared_refs_moved() -> AbstractContextManager[Any]:
    # A push as git makes it, which moves origin's remote-tracking ref.
    def push(git: checkpoint.Git, branch: str, lease: str | None) -> procs.Result:
        del lease
        return git.result("push", "--quiet", "origin", f"HEAD:refs/heads/{branch}")

    return mock.patch.object(checkpoint, "_push", autospec=True, side_effect=push)


def _slots_not_returned() -> AbstractContextManager[Any]:
    return mock.patch.object(worker, "_return_slot", autospec=True, return_value=None)


def _cut_ends_left() -> AbstractContextManager[Any]:
    return mock.patch.object(reconcile, "_finish_closed_runs", autospec=True, return_value=None)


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
        _no_disk_check,
        [Step((FILES,)), Step((Event("disk_low"),)), Step()],
        "no_run_starts_on_a_full_disk",
        id="the free disk",
    ),
    pytest.param(
        _no_attempts_counted,
        [Step((FILES,)), *[Step((Event("worker", ("fails",)), Event("overseer", ("greedy",))))] * 5],
        "attempt_limits_hold",
        id="attempt limits",
    ),
    pytest.param(
        _no_hold,
        [Step((FILES, FILES, FILES)), Step((Event("worker", ("limited",)),)), Step()],
        "no_run_starts_while_the_runtime_fails",
        id="the hold while the runtime fails",
    ),
    pytest.param(
        _no_hold,
        [
            Step((FILES, FILES, FILES, FILES)),
            Step((Event("worker", ("limited",)),), 40),
            Step((Event("worker", ("limited",)),)),
        ],
        "no_run_starts_while_the_runtime_fails",
        id="one run at a time to try a failing runtime",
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
        _closed_twice,
        [Step((FILES,)), Step(), Step((FILES,)), Step()],
        "a_run_reports_once_as_it_ends",
        id="a closed run keeps its end",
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
        _shared_refs_moved,
        [Step((FILES,)), Step((Event("sandboxed"), Event("worker", ("forgets",))))],
        "no_shared_ref_names_lost_objects",
        id="a shared ref on a run's own objects",
    ),
    pytest.param(
        _slots_not_tidied,
        [Step((FILES,)), Step((Event("sandboxed"),))],
        "no_slot_goes_back_on_lost_objects",
        id="a slot left on its run's own objects",
    ),
    pytest.param(
        _kept_slots_returned,
        [Step((FILES,)), Step((Event("untidy"),)), Step()],
        "an_untidied_slot_is_kept",
        id="a slot kept for the operator",
    ),
    pytest.param(
        _kept_slots_not_raised,
        [Step((FILES,)), Step((Event("untidy"),)), Step()],
        "a_kept_slot_is_raised",
        id="a kept slot the operator hears of",
    ),
    pytest.param(
        _agent_pids_not_recorded,
        [Step((FILES,)), Step((Event("run_dies", ("working",)),)), Step()],
        "the_step_raised",
        id="an agent whose pid canopy lost",
    ),
    pytest.param(
        _unpushed_work_passed,
        [Step((FILES,)), Step((Event("worker", ("forgets",)),)), Step()],
        "work_reached_origin",
        id="work left in its slot",
    ),
    pytest.param(
        _slots_not_returned,
        [Step((FILES,)), Step(), Step()],
        "no_slot_is_leaked",
        id="a slot a run never returned",
    ),
    pytest.param(
        _cut_ends_left,
        [Step((FILES,)), Step((Event("run_dies", ("pushed",)),)), Step((Event("tick_dies", ("closed",)),)), Step()],
        "a_closed_run_leaves_no_files",
        id="a close cut short",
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


OPEN: Final = Event("explores")
YES: Final = Event("decides_source")
START: Final = Step((OPEN, YES), minutes=31)


DIES: Final = Event("round_does", ("dies",))
ASKS: Final = Event("round_does", ("asks",))
ADVICE: Final = Event("steers", ("advise",))
ADD: Final = Event("source", ("file",))


@pytest.mark.parametrize("ending", ["asks", "done"])
def test_a_proposal_keeps_the_standing_notice(settings: Settings, ending: str) -> None:
    steps = [Step((OPEN, YES, Event("round_does", (ending,))), 1), Step((ADD,), 1)]
    with played(steps, settings) as world:
        assert not invariants.check(world, "settled")
        notice = "exploration_stuck" if ending == "asks" else "exploration_ended"
        assert {item.reason for item in exploration_items.items(world.conn)} == {"exploration_sources", notice}


@pytest.mark.parametrize("minutes", [1, 31])
def test_three_crashes_stop_even_after_a_clock_setback(settings: Settings, minutes: int) -> None:
    steps = [
        Step((OPEN, Event("jumps", (-90,)), YES, DIES), 31),
        Step((DIES,), 31),
        Step((DIES,), minutes),
        Step(minutes=1),
    ]
    with played(steps, settings) as world:
        assert not invariants.check(world)
        assert len(explorations.rounds_of(world.conn, 1)) == 3


#: Negative numbers refer to local findings in tests/soak/FINDINGS.md. On a fix, enable the check for all
#: plans and move the example out of the strict expected failures.
FINDINGS: Final[list[ParameterSet]] = [
    pytest.param(
        -3,
        [Step((OPEN, YES, Event("round_does", ("slow_ask",))), 1), Step((ADVICE, Event("finishes")), 1)],
        id="advice during a round",
    ),
]


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="an open finding")
@pytest.mark.parametrize(("finding", "steps"), FINDINGS)
def test_an_open_finding(finding: int, steps: list[Step], settings: Settings) -> None:
    held = machine.play(steps, settings, settle=False, findings={finding})
    expected = {i.name for i in invariants.INVARIANTS if i.finding == finding}
    if any(v.invariant not in expected for v in held.violations):
        pytest.fail(str(held))
    assert held.ok, str(held)


def test_a_failure_shrinks_to_the_steps_that_make_it(settings: Settings) -> None:
    noise = [Step((Event("ci", (n, 1)),), 5) for n in range(2)]
    steps = [*noise, Step((FILES, FILES, FILES)), Step((Event("worker", ("slow",)), Event("late"))), *noise]
    with _no_capacity_check():
        shrunk = machine.Shrinker(settings).shrink(machine.play(steps, settings))
    # Three tickets and a tick to dispatch them: the check is made while their runs are at work, however short.
    assert [e.kind for step in shrunk.plan for e in step.events] == ["files", "files", "files"], shrunk
    assert len(shrunk.plan) == 2, shrunk
    assert json.loads(plan.dumps(shrunk.plan))


def test_the_machine_sees_a_stop_that_left_a_check_in_authorized(settings: Settings) -> None:
    with played([], settings) as world:
        task = tasks.submit(
            world.conn,
            workspace.load(world.env.root),
            "Compare rollouts",
            repo=None,
            project=None,
            channel="cli",
            allow_check_in=True,
            runtime=config.Runtime(),
        )
        assert not invariants.check(world)
        # Sabotage the stop by skipping its revocation in tasks.stop.
        records.update(records.Task).set(stopped_at=db.now()).where("id = ?", task.id).run(world.conn)
        assert [v.invariant for v in invariants.check(world)] == ["a_check_in_belongs_to_its_task"]


def test_round_waits_for_every_decision(settings: Settings) -> None:
    """Remove both checks, at preparation and again in the transaction that starts the round."""

    def unchecked(ctx: Context, e: records.Exploration, _sources: object) -> tuple[Path, str]:
        return sources.desk_of(ctx.state_dir, e.id), start.command(ctx.config)

    with played([Step((OPEN, YES, Event("source", ("file",))))], settings) as world:
        assert not invariants.check(world)
        assert not explorations.rounds_of(world.conn, 1)
        with (
            mock.patch.object(explorations, "waiting", autospec=True, return_value=None),
            mock.patch.object(
                start,
                "_checked",
                autospec=True,
                side_effect=unchecked,
            ),
        ):
            world.play(Step())
        assert "sources_decided_before_start" in {v.invariant for v in invariants.check(world)}


def test_a_refused_file_never_reaches_a_round(settings: Settings) -> None:
    steps = [Step((OPEN, YES, Event("source", ("file",)), Event("decides_source", ("no",))))]
    with played(steps, settings) as world:
        assert not invariants.check(world)
        [made] = explorations.rounds_of(world.conn, 1)
        refused = explorations.resources(world.conn, 1)[1]
        # Pretend the copier included the refused file too.
        snapshot = [*json.loads(made.sources_json), {"name": refused.name}]
        records.update(records.ExplorationRound).set(sources_json=json.dumps(snapshot)).where("id = ?", made.id).run(
            world.conn,
        )
        assert "only_accepted_sources" in {v.invariant for v in invariants.check(world)}


def test_a_failed_refresh_keeps_the_copy(settings: Settings) -> None:
    steps = [
        Step((Event("explores", ("page",)), YES)),
        Step((Event("page", ("changes",)),)),
        Step((Event("page", ("slow",)),)),
        Step((Event("page", ("gone",)),)),
    ]
    with played(steps, settings) as world:
        assert not invariants.check(world)
        [source] = explorations.resources(world.conn, 1)
        assert source.page_text
        assert "revision 1" in source.page_text
        assert records.select(records.ExplorationFetch).count(world.conn) == 4
        records.update(records.ExplorationSource).set(page_text="lost").where("id = ?", source.id).run(world.conn)
        assert "page_checks_hold" in {v.invariant for v in invariants.check(world)}


def test_overlapping_rounds_are_seen_before_either_finishes(settings: Settings) -> None:
    with played([], settings) as world:
        seen: list[str] = []
        with mock.patch.object(start, "_held", autospec=True, return_value=None):
            world.play(
                Step((OPEN, YES, OPEN, YES)),
                between=lambda: seen.extend(v.invariant for v in invariants.check(world)),
            )
        assert "round_capacity" in seen


def test_a_round_cannot_take_a_ticket_slot(settings: Settings) -> None:
    with played([START], settings) as world:
        assert not invariants.check(world)
        with mock.patch.object(
            invariants,
            "slots",
            autospec=True,
            return_value=[{"lease_holder": "canopy:exploration:1", "path": "slot"}],
        ):
            assert list(invariants.ticket_capacity_is_reserved(world))


def test_a_round_paid_twice_is_seen(settings: Settings) -> None:
    with played([START], settings) as world:
        assert not invariants.check(world)
        records.update(records.ChoreRun).set(cost_usd=0.50).where("id = ?", 1).run(world.conn)
        assert "rounds_paid_once" in {v.invariant for v in invariants.check(world)}


@pytest.mark.parametrize("limit", [{"max_rounds": 1}, {"max_cost_usd": 0.25}])
def test_round_limits_apply_before_the_next_start(settings: Settings, limit: Mapping[str, int | float]) -> None:
    with played([START, Step()], settings) as world:
        assert not invariants.check(world)
        assert len(explorations.rounds_of(world.conn, 1)) == 2
        records.update(records.Exploration).set(**limit).where("id = ?", 1).run(world.conn)
        assert "round_budgets_hold" in {v.invariant for v in invariants.check(world)}


def test_a_stop_remains_final(settings: Settings) -> None:
    with played([START, Step((Event("steers", ("stop",)),))], settings) as world:
        assert not invariants.check(world)
        records.update(records.Exploration).set(status=ExplorationStatus.OPEN).where("id = ?", 1).run(world.conn)
        assert "operator_controls_rounds" in {v.invariant for v in invariants.check(world)}


def test_competing_explorations_settle_after_the_sixth_quiet_tick(settings: Settings) -> None:
    """One chore slot. Four rounds for the first and three for the second precede the third's first turn."""
    steps = [Step((Event("pauses"), OPEN, YES, OPEN, YES, OPEN, YES))]
    result = machine.play(steps, settings)
    assert result.ok, str(result)


def test_quiet_work_does_not_disappear(settings: Settings) -> None:
    with mock.patch.object(start, "start_due", autospec=True, return_value=[]):
        result = machine.play([START], settings)
    assert "exploration_makes_progress" in {v.invariant for v in result.violations}
    assert result.ticks <= 1 + len(machine.SETTLING) + 6


def test_source_and_stuck_notices_can_coexist_in_either_order(settings: Settings) -> None:
    with played([Step((OPEN, YES, ASKS))], settings) as world:
        [stuck] = exploration_items.items(world.conn)
        world.play(Step((ADD,)))
        [pending] = [i for i in exploration_items.items(world.conn) if i.reason == exploration_items.DECISIONS]
        for notices in ([pending, stuck], [stuck, pending]):
            with mock.patch.object(exploration_items, "items", autospec=True, return_value=notices):
                assert not invariants.check(world, "settled")
        with mock.patch.object(exploration_items, "items", autospec=True, return_value=[stuck]):
            assert list(invariants.exploration_makes_progress(world))


def test_early_round_is_seen(settings: Settings) -> None:
    with played([Step((OPEN, YES))], settings) as world:
        with mock.patch.object(exploration_rounds, "_due_at", autospec=True, return_value=None):
            world.play(Step())
        assert "round_cadence" in {v.invariant for v in invariants.check(world)}


def test_a_task_returns_as_an_edited_round_is_due(settings: Settings) -> None:
    if settings.runtime is Version.ONE:
        pytest.skip("§50 requires runtime 2")
    steps = [
        Step((OPEN, YES, Event("round_does", ("slow",)), Event("timed_task")), minutes=5),
        Step((Event("steers", ("edit",)), Event("finishes")), minutes=11),
        Step(minutes=16),
        Step(),
    ]
    with played(steps, settings) as world:
        assert not invariants.check(world)
        check, returned = records.select(records.TaskCheckIn).order_by("number").all(world.conn)
        assert check.status is returned.status is CheckInStatus.FINISHED
        assert returned.number == 2
        assert returned.parent_id == check.child_id
        assert returned.child_id is not None
        [child] = records.select(records.TaskRun).where("id = ?", check.child_id).all(world.conn)
        first, second = explorations.rounds_of(world.conn, 1)
        assert first.outcome is second.outcome is RoundOutcome.UNCHANGED
        assert second.tick_id == child.tick_id == 3
        # Sabotage the second return by restoring time spent on the first.
        assert check.active_seconds is not None
        records.update(records.TaskCheckIn).set(active_seconds=check.active_seconds + 1).where(
            "id = ?",
            returned.id,
        ).run(world.conn)
        assert [v.invariant for v in invariants.check(world)] == ["a_check_in_belongs_to_its_task"]


def test_a_missing_notice_is_seen(settings: Settings) -> None:
    with played([Step((OPEN, YES, ASKS))], settings) as world:
        assert not invariants.check(world)
        with mock.patch.object(exploration_items, "items", autospec=True, return_value=[]):
            assert [v.invariant for v in invariants.check(world)] == ["a_proposal_hides_no_notice"]


def test_three_dead_rounds_held_open_are_seen(settings: Settings) -> None:
    steps = [Step((OPEN, YES, DIES), 31), Step((DIES,), 31), Step((DIES,), 1), Step()]
    with (
        mock.patch.object(exploration_rounds, "_flat", autospec=True, return_value=None),
        played(steps, settings) as world,
    ):
        assert [v.invariant for v in invariants.check(world)] == ["failed_rounds_stop"]


def test_advice_after_a_question_can_find_no_source(settings: Settings) -> None:
    steps = [Step((OPEN, YES, ASKS)), Step((Event("source", ("remove",)), ADVICE))]
    with played(steps, settings) as world:
        [question] = explorations.every(world.conn)
        assert question.status is ExplorationStatus.STUCK
        assert "no source could be read" in (question.status_reason or "")
        assert explorations.pending_advice(world.conn, question.id)
        assert not invariants.check(world, findings={-3})


def test_advice_left_waiting_is_seen(settings: Settings) -> None:
    with played([Step((OPEN, YES, Event("round_does", ("slow_ask",))))], settings) as world:
        assert explorations.running_round(world.conn, 1)
        world.play(Step((ADVICE, Event("finishes"))))
        # Force the old result's hold even once canopy learns to honour the concurrent advice.
        records.update(records.Exploration).set(status=ExplorationStatus.STUCK).where("id = ?", 1).run(world.conn)
        assert [v.invariant for v in invariants.check(world, findings={-3})] == ["advice_survives_a_running_round"]


def test_an_old_question_cannot_end_the_new_work(settings: Settings) -> None:
    steps = [
        Step((OPEN, YES, Event("round_does", ("slow_ask",)))),
        Step((Event("steers", ("edit",)), Event("finishes"))),
    ]
    with played(steps, settings) as world:
        assert not invariants.check(world)
        [old] = explorations.rounds_of(world.conn, 1)
        assert old.outcome is RoundOutcome.STUCK
        world.play(Step())
        assert len(explorations.rounds_of(world.conn, 1)) == 2


def test_an_edit_after_a_question_can_still_find_no_file(settings: Settings) -> None:
    """Seeds 275 and 277. The new work can have a hold of its own without another round row."""
    steps = [Step((OPEN, YES, ASKS)), Step((Event("source", ("remove",)), Event("steers", ("edit",))))]
    with played(steps, settings) as world:
        [question] = explorations.every(world.conn)
        assert question.status is ExplorationStatus.STUCK
        assert not invariants.check(world)


def test_an_old_result_that_stops_edited_work_is_seen(settings: Settings) -> None:
    steps = [
        Step((OPEN, YES, Event("round_does", ("slow_ask",)))),
        Step((Event("steers", ("edit",)), Event("finishes"))),
    ]
    with (
        mock.patch.object(explorations, "new_input", autospec=True, return_value=False),
        played(steps, settings) as world,
    ):
        assert "operator_controls_rounds" in {v.invariant for v in invariants.check(world)}
