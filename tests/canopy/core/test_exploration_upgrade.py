"""Questions and pending advice in a journal written before replies named a round."""

from dataclasses import replace
from pathlib import Path
from typing import Final

import pytest

from canopy.core import db, exploration_rounds, explorations, records
from canopy.core.context import Context
from canopy.core.vocab import ExplorationStatus, RoundOutcome
from canopy.explorations import start
from canopy.infra import resources
from tests.canopy.exploration_helpers import advised, legacy_open, legacy_round, sourced
from tests.canopy.helpers import journal_at, present
from tests.conftest import Journals

WHEN: Final = "2026-01-01T00:00:00.000Z"


@pytest.mark.parametrize("state", ["waiting", "open", "missing", "spent", "failed", "stopped"])
@pytest.mark.parametrize("count", [1, 2])
def test_an_upgrade_never_guesses_which_advice_answered_a_question(
    journals: Journals,
    ctx: Context,
    tmp_path: Path,
    state: str,
    count: int,
) -> None:
    conn = journal_at(journals, tmp_path, 70)
    old = replace(ctx, conn=conn)
    source = sourced(tmp_path, {"log": "No response."})
    legacy_open(conn, source)
    records.insert(
        records.ExplorationSource,
        exploration_id=1,
        name=source.name,
        path=source.path,
        kind="directory",
        origin="opening",
        proposer="operator",
        reason="Named at opening",
        proposed_at=WHEN,
        state="accepted",
        decided_at=WHEN,
    ).run(conn)
    asked = legacy_round(conn, outcome=RoundOutcome.STUCK)
    records.update(records.ExplorationRound).set(said="Which cluster?", ended_at=WHEN).where("id = ?", asked).run(conn)
    reason = "round 1 asks you a question" if state == "waiting" else "no source could be read"
    status = ExplorationStatus.STUCK if state in ("waiting", "missing", "failed") else ExplorationStatus(state)
    if state == "failed":
        reason = "3 rounds in a row failed or were refused: no result"
    records.update(records.Exploration).set(
        status=status,
        status_reason=reason if status is ExplorationStatus.STUCK else None,
        status_at=WHEN,
    ).where("id = ?", 1).run(conn)
    # On main these words could arrive while a round was finishing or after it asked. Same clock reading.
    words = ["The second one.", "Only on weekdays."][:count]
    message_ids: list[int] = []
    for body in words:
        written = records.insert(
            records.Message,
            subject_kind="exploration",
            subject_id="1",
            at=WHEN,
            source="operator",
            kind="reply",
            channel="cli",
            body=body,
        ).run(conn)
        message_ids.append(db.rowid(written))
    if state == "failed":
        # Main already tried to use the advice. Its question is now older than the last five summaries.
        for n in range(2, 8):
            retry = legacy_round(conn, outcome=RoundOutcome.FAILED, n=n)
            sent = records.update(records.ExplorationRound).set(message_id=message_ids[-1])
            sent.where("id = ?", retry).run(conn)
    db.migrate(conn, resources.migrations_dir())
    [found] = explorations.every(conn)
    rows = explorations.rounds_of(conn, found.id)
    row = rows[0]
    assert row.reply_message_id is None
    assert row.said == "Which cluster?"
    assert [m.body for m in explorations.pending_advice(conn, 1)] == words
    assert not start.due(conn)
    waiting = exploration_rounds.waiting_question(found, rows[-1])
    if state in ("waiting", "open"):
        assert present(waiting).id == asked
        reply = advised(conn, 1, "The southern one.", question_id=asked)
        assert present(explorations.latest_round(conn, 1)).reply_message_id == reply
    else:
        assert waiting is None
        assert found.status is status
        if state == "stopped":
            return
        if state == "spent":
            explorations.set_budget(conn, 1, max_rounds=25)
        else:
            advised(conn, 1, "Please try again.")
        reply = None
    [due] = start.due(conn)
    ready = start.prepare(old, due, tick_id=None)
    assert all(word in ready.prompt for word in words)
    assert '"question": "Which cluster?"' in ready.prompt
    assert f'"question_id": {asked}' in ready.prompt
    expected = str(reply) if reply else "null"
    assert f'"answered_by_advice": {expected}' in ready.prompt
