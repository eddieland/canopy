"""Explorations written by hand, for the tests of what reads them (DESIGN §47).

The operator's side is played through canopy's own functions, as their commands call them: `opened` opens one and
`advised` sends it advice. What a round leaves is written as rows: `a_round` is a round with its run, `a_version` the
version of the brief it made, and `answered` its answer to a word of advice. Nothing here runs an agent.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from canopy.core import conversation, db, explorations, records
from canopy.core.vocab import ChoreRunStatus, Confidence, RoundOutcome
from tests.canopy.helpers import present

if TYPE_CHECKING:
    import sqlite3

#: A question an operator might open an exploration of.
QUESTION: Final = "Why are the nightly builds slow, and what is the cheapest fix?"
#: The source the explorations opened here read: a name, and a path nothing reads.
NOTES: Final = explorations.Source("notes", "/srv/notes")
#: Why the harness found an exploration stuck, in the tests that need a reason.
FLAT: Final = "its last 3 rounds left the brief as it was"


def opened(
    conn: sqlite3.Connection,
    question: str = QUESTION,
    *sources: explorations.Source,
    max_rounds: int = explorations.DEFAULT_ROUNDS,
    max_cost_usd: float | None = None,
) -> records.Exploration:
    """An exploration of `question` the operator opened from the CLI, reading `sources`, `NOTES` if none."""
    return explorations.open_(
        conn,
        question,
        sources=sources or (NOTES,),
        max_rounds=max_rounds,
        max_cost_usd=max_cost_usd,
        channel="cli",
    )


def advised(conn: sqlite3.Connection, exploration_id: int, text: str) -> int:
    """The operator's advice `text` to exploration `exploration_id`, as `canopy reply` records it: its message's id."""
    ref = conversation.Ref(conversation.EXPLORATION, str(exploration_id))
    return conversation.reply(conn, ref, text, channel="cli").message_id


def a_round(
    conn: sqlite3.Connection,
    exploration_id: int,
    *,
    outcome: RoundOutcome | None = RoundOutcome.UNCHANGED,
    cost_usd: float | None = None,
    summary: str | None = None,
) -> records.ExplorationRound:
    """The next round of exploration `exploration_id`, ended with `outcome`, or still running when it is None.

    Its run is a chore run named for the exploration, which cost `cost_usd`, or reported no cost when that is None.
    """
    now = db.now()
    ended = None if outcome is None else now
    run = records.insert(
        records.ChoreRun,
        chore=f"{explorations.PREFIX}{exploration_id}",
        started_at=now,
        ended_at=ended,
        status=ChoreRunStatus.RUNNING if outcome is None else ChoreRunStatus.OK,
        log_path="round.log",
        cost_usd=cost_usd,
    ).run(conn)
    [made] = records.insert(
        records.ExplorationRound,
        exploration_id=exploration_id,
        n=len(explorations.rounds_of(conn, exploration_id)) + 1,
        run_id=present(run.lastrowid),
        sources_json="[]",
        duties_json="{}",
        outcome=outcome,
        summary=summary,
        started_at=now,
        ended_at=ended,
    ).returned(conn)
    return made


def a_version(
    conn: sqlite3.Connection,
    made_by: records.ExplorationRound,
    *,
    leading: str | None = None,
    confidence: Confidence = Confidence.LOW,
) -> records.ExplorationBrief:
    """The next version of the brief of `made_by`'s exploration, which that round made, as its row names."""
    version = explorations.newest_version(conn, made_by.exploration_id) + 1
    [made] = records.insert(
        records.ExplorationBrief,
        exploration_id=made_by.exploration_id,
        version=version,
        round_id=made_by.id,
        brief_json="{}",
        sha256=f"brief-{version}",
        leading=leading,
        confidence=confidence,
        size=2,
        created_at=db.now(),
    ).returned(conn)
    records.update(records.ExplorationRound).set(version=version).where("id = ?", made_by.id).run(conn)
    return made


def answered(conn: sqlite3.Connection, by: records.ExplorationRound, message_id: int, answer: str) -> None:
    """Round `by`'s answer to the operator's advice `message_id`."""
    records.insert(
        records.ExplorationAnswer,
        exploration_id=by.exploration_id,
        round_id=by.id,
        message_id=message_id,
        answer=answer,
        answered_at=db.now(),
    ).run(conn)
