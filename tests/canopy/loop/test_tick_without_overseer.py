"""A tick without the overseer (DESIGN §39, ROADMAP M39).

When the harness's decisions leave it nothing, the tick makes the harness's dispatches and closes `ok` with the
attention list as it stands, running no overseer and costing nothing.

Each story spaces the tracker query an hour apart and runs it once in a first tick, so a later one owes no query, the
one duty no ticket is needed for.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Final

import pytest

from canopy.core import db, records
from canopy.core.vocab import Decider, TickStatus
from canopy.loop import pacing, tick
from tests.canopy.helpers import KEY, agent_runs, chore_waits, context, in_tick, present, raises, waits
from tests.canopy.observation_helpers import branches_read
from tests.canopy.scenario_helpers import (
    chores_ended,
    dispatches,
    due_chore,
    loops,
)
from tests.conftest import TRACKER_SOURCE

if TYPE_CHECKING:
    import sqlite3
    from pathlib import Path

    from tests.canopy.scenario_helpers import Scenario, Working
    from tests.conftest import CanopyEnv, GitPool

#: A chore with no `when`, which the harness runs (DESIGN §37), and one with a `when`, which the overseer decides.
MINE, THEIRS = "deps", "build-health"
#: Idle pacing on: a minute after a tick, doubling per idle tick in a row up to eight.
# Short, since each tick and each half-second step of a wait take real time: a long timeline overran CI's timeout.
PACED: Final = {"interval_minutes": 1, "idle_max_minutes": 8, "min_gap_minutes": 1}


@pytest.fixture
def quiet(scenario: Scenario) -> Scenario:
    """The query spaced an hour apart, and run by a first tick, so no tick after it owes one."""
    scenario.configures(tracker={"query_every_minutes": 60})
    scenario.tick()
    return scenario


def test_a_tick_with_nothing_left_runs_no_overseer_makes_the_harnesss_dispatches_and_keeps_the_list(
    quiet: Scenario,
    git_pool: GitPool,
) -> None:
    working = at_work_with_an_item(quiet)
    due_chore(quiet, MINE)
    overseers = overseer_runs(quiet.agent_log)
    ticked = quiet.tick()
    assert overseer_runs(quiet.agent_log) == overseers
    assert (ticked.tick.status, ticked.tick.overseer_ran, ticked.tick.cost_usd) == (TickStatus.OK, False, None)
    assert present(ticked.tick.summary).startswith(f"{tick.NO_OVERSEER}; 2 decisions")
    assert [(d.ticket_key, d.chore, d.action, d.decider) for d in ticked.decisions if d.decider is not None] == [
        (KEY, None, "wait", Decider.HARNESS),
        (None, MINE, "dispatch:chore", Decider.HARNESS),
    ]
    # The overseer's item stands, and the list is published as it stands.
    assert quiet.attention() == [(KEY, "needs_author")]
    assert f"## {KEY}\n\n- needs_author, " in (quiet.env.state_dir / "attention.md").read_text()
    chores_ended(quiet.conn)
    working.finishes()


def test_every_decision_of_a_tick_that_runs_no_overseer_names_the_harness(
    scenario: Scenario,
    connector_state: Path,
) -> None:
    """With no overseer to make one, each decision the tick records is the harness's, the query's included (§37)."""
    scenario.seen("PROJ-1")
    due_chore(scenario, MINE)
    # The query finds PROJ-1, its label taken off, which the harness skips, and PROJ-9, which no source has read yet.
    unlabeled: dict[str, object] = {"kind": "ticket", "key": "PROJ-1", "title": "PROJ-1", "state": "open", "labels": []}
    connector_state.write_text(json.dumps({TRACKER_SOURCE: {"query": ["PROJ-1", "PROJ-9"], "lines": [unlabeled]}}))
    ticked = scenario.tick(dry_run=True)
    assert (ticked.tick.status, ticked.tick.overseer_ran) == (TickStatus.OK, False)
    assert sorted(ticked.actions) == ["dispatch:chore", "queried", "skip", "wait"]
    assert {d.decider for d in ticked.decisions} == {Decider.HARNESS}


def test_a_tick_with_a_ticket_left_runs_the_overseer(quiet: Scenario) -> None:
    quiet.seen("PROJ-2")
    ticked = quiet.tick(*waits("PROJ-2"))
    assert (ticked.tick.status, ticked.tick.overseer_ran) == (TickStatus.OK, True)
    # The first tick's query, the `tracker` source's to read, left it nothing (DESIGN §39).
    assert overseer_runs(quiet.agent_log) == 1


def test_a_tick_journals_how_many_kinds_of_work_its_block_left_the_overseer(quiet: Scenario) -> None:
    """`ticks.left` counts the duties' kinds the block left the overseer: none, and a ticket and a chore (#389)."""
    due_chore(quiet, MINE)
    idle = quiet.tick()
    quiet.seen("PROJ-2")
    due_chore(quiet, THEIRS, when="Weekdays only.")
    busy = quiet.tick(*waits("PROJ-2"), chore_waits(THEIRS, "not a weekday"))
    ticks = records.select(records.Tick).where_in("id", (idle.tick.id, busy.tick.id)).order_by("id").all(quiet.conn)
    assert [(t.left, t.overseer_ran) for t in ticks] == [(0, False), (2, True)]
    chores_ended(quiet.conn)


def test_a_tick_with_a_due_chore_with_a_when_runs_the_overseer(quiet: Scenario) -> None:
    due_chore(quiet, THEIRS, when="Weekdays only.")
    ticked = quiet.tick(chore_waits(THEIRS, "not a weekday"))
    assert ticked.tick.overseer_ran == 1


def test_a_dry_run_with_nothing_left_runs_no_overseer_and_starts_nothing(quiet: Scenario) -> None:
    due_chore(quiet, MINE)
    ticked = quiet.tick(dry_run=True)
    assert (ticked.tick.status, ticked.tick.overseer_ran) == (TickStatus.OK, False)
    assert present(ticked.tick.summary).startswith(f"dry run; {tick.NO_OVERSEER}")
    assert overseer_runs(quiet.agent_log) == 0
    assert quiet.conn.execute("SELECT count(*) FROM chore_runs").fetchone()[0] == 0


def test_a_tick_with_nothing_left_and_too_little_disk_closes_disk_low_and_starts_nothing(quiet: Scenario) -> None:
    due_chore(quiet, MINE)
    quiet.configures(loop={"min_free_disk_mib": 2**40})  # more than any disk the tests run on has free
    ticked = quiet.tick(code=1)
    assert (ticked.tick.status, ticked.tick.overseer_ran) == (TickStatus.DISK_LOW, False)
    assert ticked.actions == ["attention:disk_low"]
    assert quiet.conn.execute("SELECT count(*) FROM chore_runs").fetchone()[0] == 0


def test_a_tick_that_ran_no_overseer_leaves_the_idle_count_as_it_was(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
) -> None:
    # Idle pacing paces the overseer's runs alone (DESIGN §39); any other tick counts as it did.
    with in_tick(conn, ends_ok=True) as without:
        db.set_tick_overseer(conn, without, runs=0)
    with in_tick(conn, ends_ok=True) as ran:
        db.set_tick_overseer(conn, ran, runs=1)
    ctx = context(canopy_env)
    assert pacing.count(ctx, tick.Outcome(without, TickStatus.OK, ""), 3, idle=True, on=True) == 3
    assert pacing.count(ctx, tick.Outcome(without, TickStatus.OK, ""), 3, idle=False, on=True) == 3
    assert pacing.count(ctx, tick.Outcome(ran, TickStatus.OK, ""), 3, idle=True, on=True) == 4
    assert pacing.count(ctx, tick.Outcome(ran, TickStatus.OK, ""), 3, idle=False, on=True) == 0
    assert pacing.count(ctx, tick.Outcome(None, "lock_busy", ""), 3, idle=False, on=True) == 0


def test_idle_ticks_that_ran_the_overseer_lengthen_the_wait(quiet: Scenario) -> None:
    # The overseer is left KEY, and waits on it every tick: the timer is its second look, finding nothing new.
    quiet.seen(KEY)
    quiet.configures(loop=PACED)
    looped = loops(quiet, *waits(KEY), ticks=4)
    assert [(t.overseer_ran, t.idle) for t in looped.ticks] == [(True, True)] * 4
    assert (looped.woken_by, looped.started) == (["start", "timer", "timer", "timer"], [0, 2, 6, 14])


def test_idle_ticks_that_ran_no_overseer_leave_the_wait(quiet: Scenario) -> None:
    quiet.configures(loop=PACED)
    looped = loops(quiet, ticks=4)
    # Idle for spend, but costing nothing, so the wait stays the interval.
    assert [(t.overseer_ran, t.idle) for t in looped.ticks] == [(False, True)] * 4
    assert (looped.woken_by, looped.started) == (["start", "timer", "timer", "timer"], [0, 1, 2, 3])


def at_work_with_an_item(scenario: Scenario) -> Working:
    """KEY started privately, its worker held at work, and an item the overseer raised on it.

    Its repository's branches are read whole, so every row the derivation finds for it is `running`: the harness's.

    Returns:
        The run at work.
    """
    scenario.operator("start", KEY)
    [working] = scenario.tick(dispatches(label=None), raises(KEY, "needs_author"), hold=True).working
    branches_read(scenario.conn, at=db.now())
    scenario.conn.commit()
    return working


def overseer_runs(agent_log: Path) -> int:
    """How many overseer runs the fake agent logged."""
    return sum(run["argv"][:3] == ["run", "--agent", "canopy-overseer"] for run in agent_runs(agent_log))
