"""A question on a past round is not necessarily the reason an exploration is stuck now."""

from pathlib import Path

import pytest

from canopy.core import db, exploration_rounds, explorations, records
from canopy.core.vocab import ExplorationStatus, RoundOutcome
from canopy.infra import resources
from tests.canopy.exploration_helpers import NOTES, legacy_open, legacy_round
from tests.canopy.helpers import journal_at
from tests.conftest import Journals


@pytest.mark.parametrize("version", [70, 73])
@pytest.mark.parametrize("answered", [True, False])
@pytest.mark.parametrize("lost_source", [True, False])
def test_only_an_outstanding_question_survives_upgrade(
    journals: Journals,
    tmp_path: Path,
    version: int,
    *,
    answered: bool,
    lost_source: bool,
) -> None:
    conn = journal_at(journals, tmp_path, version)
    legacy_open(conn, NOTES)
    legacy_round(conn, outcome=RoundOutcome.STUCK)
    records.update(records.ExplorationRound).set(said="Which cluster?").where("n = ?", 1).run(conn)
    reason = "no source could be read" if lost_source else "round 1 asks you a question"
    update = records.update(records.Exploration).set(status=ExplorationStatus.STUCK, status_reason=reason)
    if version == 73:
        update = update.set(waiting_after=1)
    update.where("id = ?", 1).run(conn)
    if answered:
        records.insert(
            records.Message,
            subject_kind="exploration",
            subject_id="1",
            at=db.now(),
            source="operator",
            kind="reply",
            channel="cli",
            body="The southern one.",
        ).run(conn)
    db.migrate(conn, resources.migrations_dir())
    [found] = explorations.every(conn)
    [asked] = explorations.rounds_of(conn, found.id)
    assert found.status is ExplorationStatus.STUCK
    assert found.status_reason == reason
    assert asked.said == "Which cluster?"
    assert (exploration_rounds.waiting_question(found, asked) is not None) == (not answered and not lost_source)
    assert bool(explorations.pending_advice(conn, found.id)) == answered
