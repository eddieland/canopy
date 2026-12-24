"""The tick's part in an exploration (DESIGN §47): it starts a due round in code, and settles one that died."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Final
from unittest import mock

import pytest

from canopy.core import db, exploration_rounds, explorations
from canopy.core.vocab import ExplorationStatus, RoundOutcome
from canopy.explorations import round as exploration_round
from canopy.infra import procs
from canopy.loop import pacing, repeat
from tests.canopy.exploration_helpers import QUESTION, a_round, advised, opened, sourced
from tests.canopy.helpers import FakeTime, console, context, last_tick, overseer_does
from tests.canopy.scenario_helpers import Scenario

FILES: Final = {"a.md": "the cache misses nightly"}
#: A journal time before every test's.
OLD: Final = "2020-01-01T00:00:00.000Z"


def test_a_live_tick_starts_a_due_round_a_dry_one_none_and_the_next_settles_it_dead(
    scenario: Scenario,
    tmp_path: Path,
) -> None:
    scenario.configures(capacity={"max_explorations": 1})
    exploration = opened(scenario.conn, QUESTION, sourced(tmp_path, FILES))
    # No process is started: the round's `_explore` is as one that died before it began.
    with mock.patch.object(procs.SubprocessRunner, "spawn", autospec=True, return_value=424242) as spawn:
        scenario.tick(dry_run=True)
        assert explorations.rounds_of(scenario.conn, exploration.id) == []
        scenario.tick()
        [started] = explorations.rounds_of(scenario.conn, exploration.id)
        assert (started.n, started.outcome, started.tick_id) == (1, None, last_tick(scenario.conn).id)
        assert spawn.call_args.args[1][-2:] == ["_explore", str(started.id)]
        # A round never reaches the overseer: the tick that started it recorded no decision about it.
        scenario.tick()
    [settled] = explorations.rounds_of(scenario.conn, exploration.id)
    assert (settled.outcome, settled.summary) == (RoundOutcome.FAILED, exploration_round.GONE)


def test_no_round_starts_with_too_little_free_disk(scenario: Scenario, tmp_path: Path) -> None:
    scenario.configures(capacity={"max_explorations": 1}, loop={"min_free_disk_mib": 10**9})
    exploration = opened(scenario.conn, QUESTION, sourced(tmp_path, FILES))
    scenario.tick(code=1)
    assert explorations.rounds_of(scenario.conn, exploration.id) == []


def test_only_the_operators_acts_on_an_open_exploration_wake_the_loop_and_only_while_rounds_may_start(
    scenario: Scenario,
    tmp_path: Path,
) -> None:
    before = db.format_time(datetime.now(UTC) - timedelta(minutes=1))
    exploration = opened(scenario.conn, QUESTION, sourced(tmp_path, FILES))
    assert not pacing.explorations_moved(context(scenario.env), before), "off, which no round is waited for"
    scenario.configures(capacity={"max_explorations": 1})
    ctx = context(scenario.env)
    assert pacing.explorations_moved(ctx, before)
    # Later than all of that, a round or canopy leaves it stuck: that asks for no round.
    scenario.conn.execute("UPDATE explorations SET opened_at = ?, status_at = ?", (OLD, OLD))
    assert not pacing.explorations_moved(ctx, before)
    explorations.set_status(scenario.conn, exploration.id, ExplorationStatus.STUCK, "a round asks you a question")
    assert not pacing.explorations_moved(ctx, before)
    # The operator's reply opens it again.
    advised(scenario.conn, exploration.id, "Look at the nightly's log.")
    assert pacing.explorations_moved(ctx, before)
    explorations.stop(scenario.conn, exploration.id)
    assert not pacing.explorations_moved(ctx, before)


def test_advice_ends_the_loops_wait(scenario: Scenario, tmp_path: Path) -> None:
    scenario.configures(capacity={"max_explorations": 1}, loop={"interval_minutes": 15, "idle_max_minutes": 15})
    exploration = opened(scenario.conn, QUESTION, sourced(tmp_path, FILES))
    a_round(scenario.conn, exploration.id)
    scenario.conn.execute("UPDATE explorations SET opened_at = ?, status_at = ?", (OLD, OLD))
    time = FakeTime()

    def advises_once() -> None:
        if len(time.slept) == 1:
            advised(scenario.conn, exploration.id, "Look at the nightly's log.")

    time.on_sleep = advises_once
    with overseer_does():
        repeat.run(
            context(scenario.env),
            dry_run=True,
            interval_minutes=None,
            max_ticks=2,
            console=console()[0],
            stop=repeat.Stop(),
            sleep=time.sleep,
            clock=time.clock,
        )
    assert sum(time.slept) == pytest.approx(60)  # loop.min_gap_minutes, by default
    assert last_tick(scenario.conn).woken_by == "exploration"


def test_the_loop_wakes_for_the_next_round_only_while_rounds_may_start(scenario: Scenario, tmp_path: Path) -> None:
    exploration = opened(scenario.conn, QUESTION, sourced(tmp_path, FILES))
    a_round(scenario.conn, exploration.id)
    now = datetime.now(UTC)
    assert pacing.gate(context(scenario.env), now) is None
    scenario.configures(capacity={"max_explorations": 1})
    due = pacing.gate(context(scenario.env), now)
    assert due is not None
    assert timedelta(minutes=exploration.every_minutes - 1) < due - now <= timedelta(minutes=exploration.every_minutes)
    assert exploration_rounds.due(scenario.conn, now) == []
