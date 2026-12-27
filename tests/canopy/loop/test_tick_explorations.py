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
from tests.canopy.helpers import FakeTime, console, context, last_tick, overseer_does, present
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


def test_what_makes_a_round_due_at_once_wakes_the_loop_and_only_while_rounds_may_start(
    scenario: Scenario,
    tmp_path: Path,
) -> None:
    conn = scenario.conn

    def moved() -> bool:
        """Whether the operator asked for a round this minute; then a minute passes."""
        since = db.format_time(datetime.now(UTC) - timedelta(seconds=30))
        asked = pacing.explorations_moved(ctx, since)
        scenario.time_passes(minutes=1)
        return asked

    exploration = opened(conn, QUESTION, sourced(tmp_path, FILES), max_rounds=1)
    ctx = context(scenario.env)
    assert not moved(), "off, which no round is waited for"
    conn.execute("UPDATE explorations SET opened_at = ?", (db.now(),))
    scenario.configures(capacity={"max_explorations": 1})
    ctx = context(scenario.env)
    assert moved()
    assert not moved(), "once"
    a_round(conn, exploration.id)
    explorations.set_status(conn, exploration.id, ExplorationStatus.SPENT, "it has run 1 of its 1 rounds")
    assert not moved()
    # More budget opens it again, and its next round waits for its time, as any does.
    explorations.set_budget(conn, exploration.id, max_rounds=3)
    assert not moved()
    advised(conn, exploration.id, "Look at the nightly's log.")
    assert moved()
    # A round that began since took the advice with it.
    advised(conn, exploration.id, "And at the disk.")
    a_round(conn, exploration.id)
    conn.execute("UPDATE exploration_rounds SET message_id = (SELECT max(id) FROM messages) WHERE n = 2")
    assert not moved()
    explorations.edit(conn, exploration.id, question="What about weekends?")
    assert moved()
    assert not moved(), "the same edit does not keep waking the loop"
    explorations.stop(conn, exploration.id)
    assert not moved()


def test_a_budget_that_lets_waiting_advice_be_read_wakes_the_loop(scenario: Scenario, tmp_path: Path) -> None:
    scenario.configures(capacity={"max_explorations": 1})
    exploration = opened(scenario.conn, QUESTION, sourced(tmp_path, FILES), max_rounds=1)
    a_round(scenario.conn, exploration.id)
    explorations.set_status(scenario.conn, exploration.id, ExplorationStatus.SPENT, "it has run 1 of its 1 rounds")
    advised(scenario.conn, exploration.id, "Look at the nightly's log.")
    scenario.time_passes(minutes=1)
    since = db.format_time(datetime.now(UTC) - timedelta(seconds=30))
    ctx = context(scenario.env)
    assert not pacing.explorations_moved(ctx, since)
    explorations.set_budget(scenario.conn, exploration.id, max_rounds=2)
    assert pacing.explorations_moved(ctx, since)


def test_advice_sent_while_a_tick_works_is_not_missed(scenario: Scenario, tmp_path: Path) -> None:
    """A tick starts its rounds before it reads the journal: advice between the two waits for the next tick's."""
    scenario.configures(capacity={"max_explorations": 1})
    exploration = opened(scenario.conn, QUESTION, sourced(tmp_path, FILES))
    a_round(scenario.conn, exploration.id)
    scenario.time_passes(minutes=5)
    scenario.tick(dry_run=True)
    tick = last_tick(scenario.conn)
    ctx = context(scenario.env)
    assert not pacing.explorations_moved(ctx, present(tick.read_at))
    advised(scenario.conn, exploration.id, "Look at the nightly's log.")
    scenario.conn.execute("UPDATE messages SET at = ?", (tick.started_at,))
    scenario.conn.execute("UPDATE ticks SET started_at = ?", (OLD,))
    assert pacing.explorations_moved(ctx, present(tick.read_at))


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
