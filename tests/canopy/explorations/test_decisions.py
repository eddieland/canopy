"""Only a decided set of sources can start a round, including when a writer races the tick."""

from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier
from unittest import mock

import pytest

from canopy.core import conversation, exploration_items, exploration_rounds, explorations, records
from canopy.core.context import Context
from canopy.core.vocab import SourceState
from canopy.explorations import sources, start
from canopy.runtime.implementation import Version
from tests.canopy.exploration_helpers import QUESTION, advised, decision, opened, report, sourced
from tests.conftest import Journals


def test_even_opening_sources_wait_and_only_a_yes_is_copied(ctx: Context, tmp_path: Path) -> None:
    docs = sourced(tmp_path, {"one": "yes"})
    secret = sourced(tmp_path, {"two": "private"}, "secret")
    e = explorations.open_(ctx.conn, QUESTION, sources=[docs, secret])
    yes, no = explorations.resources(ctx.conn, e.id)
    assert all(s.state is SourceState.PROPOSED for s in (yes, no))
    assert "waiting for 2 source decisions" in exploration_items.items(ctx.conn)[0].detail
    explorations.decide(ctx.conn, e.id, yes.id, accept=True)
    advised(ctx.conn, e.id, "Go ahead")
    assert not start.due(ctx.conn)
    [item] = exploration_items.items(ctx.conn)
    assert "waiting for 1 source decision" in item.detail
    assert "secret" not in item.detail
    with mock.patch.object(sources, "snapshot", autospec=True) as copy, pytest.raises(start.NotStarted):
        start.prepare(ctx, e, tick_id=None)
    copy.assert_not_called()
    explorations.decide(ctx.conn, e.id, no.id, accept=False)
    assert not exploration_items.items(ctx.conn)
    ready = start.prepare(ctx, e, tick_id=None)
    assert set(ready.standing.sources) == {"docs"}
    assert "secret" not in ready.prompt
    assert not (ready.desk / "sources" / "secret").exists()


def test_deciding_during_a_round_cannot_change_its_inputs_or_lose_the_next_round(ctx: Context, tmp_path: Path) -> None:
    e = opened(ctx.conn, QUESTION, sourced(tmp_path, {"one": "yes"}))
    running = start.prepare(ctx, e, tick_id=None)
    new = explorations.propose(ctx.conn, e.id, sourced(tmp_path, {"more": "later"}, "next"), reason="new")
    assert explorations.waiting(ctx.conn, e.id)
    explorations.decide(ctx.conn, e.id, new.id, accept=True)
    assert not start.due(ctx.conn)
    assert "next" not in exploration_rounds.standing_of(ctx.conn, running.round).sources
    exploration_rounds.settle(ctx.conn, running.round.id, report("stuck", decision=decision(), question="why?"))
    assert not start.due(ctx.conn)
    advised(ctx.conn, e.id, "Check the new source.", question_id=running.round.id)
    assert set(start.prepare(ctx, e, tick_id=None).standing.sources) == {"docs", "next"}


def test_addition_during_copy_aborts_the_start_without_spending_a_round(ctx: Context, tmp_path: Path) -> None:
    e = opened(ctx.conn, QUESTION, sourced(tmp_path, {"one": "yes"}))
    copied = sources.snapshot(
        explorations.resources(ctx.conn, e.id),
        sources.desk_of(ctx.state_dir, e.id),
        version=ctx.config.runtime.version,
    )

    def add(*_args: object, **_kwargs: object) -> sources.Snapshot:
        explorations.propose(ctx.conn, e.id, explorations.Source("new", "/new"), reason="new")
        return copied

    with mock.patch.object(sources, "snapshot", autospec=True, side_effect=add), pytest.raises(start.NotStarted):
        start.prepare(ctx, e, tick_id=None)
    assert not explorations.rounds_of(ctx.conn, e.id)
    assert not start.due(ctx.conn)


def test_two_decisions_have_one_winner(ctx: Context) -> None:
    e = explorations.open_(ctx.conn, QUESTION, sources=[explorations.Source("one", "/one")])
    [source] = explorations.resources(ctx.conn, e.id)
    gate = Barrier(2)

    def decide(vote: int) -> str:
        with closing(Journals()) as connections:
            conn = connections.open(ctx.state_dir / "canopy.db")
            gate.wait(timeout=5)
            try:
                explorations.decide(conn, e.id, source.id, accept=bool(vote))
            except conversation.Refused as refusal:
                return refusal.guard
            return "ok"

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(decide, [1, 0])) == ["not_proposed", "ok"]
    assert not explorations.waiting(ctx.conn, e.id)


def test_a_yes_during_a_failed_copy_keeps_work_open(ctx: Context, tmp_path: Path) -> None:
    e = opened(ctx.conn, QUESTION, sourced(tmp_path, {}))
    copy = sources.snapshot

    def decide_while_copying(
        proposals: Sequence[records.ExplorationSource],
        desk: Path,
        *,
        version: Version,
    ) -> sources.Snapshot:
        result = copy(proposals, desk, version=version)
        s = explorations.propose(ctx.conn, e.id, sourced(tmp_path, {"file": "text"}, "new"), reason="first data")
        explorations.decide(ctx.conn, e.id, s.id, accept=True)
        return result

    with (
        mock.patch.object(sources, "snapshot", autospec=True, side_effect=decide_while_copying),
        pytest.raises(start.NotStarted),
    ):
        start.prepare(ctx, e, tick_id=None)
    assert start.due(ctx.conn) == [e]
    assert start.prepare(ctx, e, tick_id=None).standing.sources["new"]
