"""The mock journal's explorations (DESIGN §47): one in each state, with briefs a round could have written."""

from canopy.core import (
    exploration_brief,
    exploration_budget,
    exploration_items,
    exploration_versions,
    explorations,
    records,
)
from canopy.core.exploration_brief import EMPTY
from canopy.core.vocab import ExplorationStatus, RoundOutcome
from canopy.serve.backend import Backend
from canopy.serve.mock import explorations as mock_explorations


def test_the_mock_holds_an_exploration_in_each_state_and_lets_rounds_start(backend: Backend) -> None:
    assert backend.config.capacity.max_explorations == 1
    with backend.open() as ctx:
        every = {e.id: e for e in explorations.every(ctx.conn)}
        assert {e.id: e.status for e in every.values()} == {
            mock_explorations.OPEN: ExplorationStatus.OPEN,
            mock_explorations.STUCK: ExplorationStatus.STUCK,
            mock_explorations.DONE: ExplorationStatus.DONE,
            mock_explorations.SPENT: ExplorationStatus.SPENT,
            mock_explorations.NEW: ExplorationStatus.OPEN,
        }
        first = every[mock_explorations.OPEN]
        rounds = explorations.rounds_of(ctx.conn, first.id)
        assert len(rounds) == 9
        assert explorations.newest_version(ctx.conn, first.id) == mock_explorations.OPEN_VERSIONS
        _version, brief = exploration_versions.current(ctx.conn, first.id)
        assert (len(brief.candidates), len(brief.open_questions), len(brief.dead_ends)) == (3, 2, 3)
        assert any(c.supports and c.against for c in brief.candidates)
        # Two pieces of advice answered and one waiting, and a change of view the operator has not read.
        assert len(explorations.advice_of(ctx.conn, first.id)) == 3
        assert len(explorations.pending_advice(ctx.conn, first.id)) == 1
        digest = exploration_versions.digest(ctx.conn, first.id)
        assert (digest.since, digest.version, digest.view_changed) == (5, 6, True)
        # Stuck on what its last round asks, after rounds that made no version, one refused with canopy's reason.
        flat = explorations.rounds_of(ctx.conn, mock_explorations.STUCK)[-3:]
        assert [r.outcome for r in flat] == [RoundOutcome.UNCHANGED, RoundOutcome.REFUSED, RoundOutcome.STUCK]
        assert [r.said is not None for r in flat] == [False, False, True]
        assert every[mock_explorations.STUCK].status_reason == "round 4 asks you a question"
        # The done one's last round concludes, and no round of the open one says anything of its own.
        assert explorations.rounds_of(ctx.conn, mock_explorations.DONE)[-1].said is not None
        assert all(r.said is None for r in explorations.rounds_of(ctx.conn, mock_explorations.OPEN))
        assert flat[1].refused_reason is not None
        assert all(r.version is None for r in flat)
        spent = every[mock_explorations.SPENT]
        used = exploration_budget.spent(ctx.conn, spent.id)
        assert spent.status_reason == exploration_budget.over_budget(spent, used)
        # Its end alone is unread, which its page offers to mark; the done one was read since it concluded.
        assert not exploration_versions.digest(ctx.conn, spent.id).view_changed
        assert exploration_items.unread_since(ctx.conn, spent) is not None
        assert exploration_items.unread_since(ctx.conn, every[mock_explorations.DONE]) is None
        assert explorations.rounds_of(ctx.conn, mock_explorations.NEW) == []
        # No round runs, so none holds a chore's place.
        assert all(explorations.running_round(ctx.conn, e) is None for e in every)


def test_every_version_of_a_mock_brief_keeps_the_rules_a_revision_is_held_to() -> None:
    for versions in mock_explorations.briefs().values():
        previous, ruled_out = EMPTY, set[str]()
        for brief in versions:
            assert exploration_brief.refusal(brief, previous, ruled_out=ruled_out) is None
            ruled_out |= {end.key for end in brief.dead_ends}
            previous = brief


def test_the_mock_journal_keeps_each_version_as_canopy_stores_one_and_a_read_for_each_file_cited(
    backend: Backend,
) -> None:
    with backend.open() as ctx:
        for exploration_id, versions in mock_explorations.briefs().items():
            rows = exploration_versions.versions(ctx.conn, exploration_id)
            assert [exploration_brief.parse(r.brief_json) for r in rows] == list(versions)
            assert [(r.sha256, r.size) for r in rows] == [
                (exploration_brief.sha256(b), exploration_brief.size(b)) for b in versions
            ]
            read = {
                (r.source, r.path)
                for r in records.select(records.ExplorationRead)
                .where("exploration_id = ?", exploration_id)
                .all(ctx.conn)
            }
            assert all(exploration_brief.uncited(b, read) == () for b in versions)


def test_no_round_of_the_mock_reaches_another_page_of_it(backend: Backend) -> None:
    with backend.open() as ctx:
        runs = records.select(records.ChoreRun).where("chore LIKE 'exploration:%'").all(ctx.conn)
        assert len(runs) == 19
        # Past the year the monthly report reads, with no cost for the spend, no session, and none running.
        assert all(r.started_at < "2025-10-01" and r.ended_at is not None for r in runs)
        assert all((r.cost_usd, r.session_id, r.tick_id) == (None, None, None) for r in runs)
