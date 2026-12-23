"""The tick's part in an exploration (DESIGN §47): it starts a due round in code, and settles one that died."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Final
from unittest import mock

from canopy.core import exploration_rounds, explorations
from canopy.core.vocab import RoundOutcome
from canopy.explorations import round as exploration_round
from canopy.infra import procs
from canopy.loop import pacing
from tests.canopy.exploration_helpers import QUESTION, a_round, opened, sourced
from tests.canopy.helpers import context, last_tick
from tests.canopy.scenario_helpers import Scenario

FILES: Final = {"a.md": "the cache misses nightly"}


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
