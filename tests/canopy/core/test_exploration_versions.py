"""The versions of an exploration's brief in the journal (DESIGN §47): the newest, each by number, and the digest."""

import sqlite3
from typing import Final

from canopy.core import exploration_brief, exploration_versions, explorations, records
from canopy.core.exploration_brief import EMPTY, Brief
from canopy.core.exploration_versions import Digest
from canopy.core.vocab import Confidence, RoundOutcome
from tests.canopy.exploration_helpers import (
    a_round,
    a_version,
    advised,
    answered,
    brief,
    candidate,
    dead_end,
    evidence,
    opened,
    question,
)

#: The brief a first round leaves: two candidates, and none leading.
FIRST: Final = brief(candidates=[candidate("cache"), candidate("runners")], open_questions=[question("keys")])
#: What a later round makes of it: the cache leads, on evidence, and the runners are ruled out.
SECOND: Final = brief(
    "The cache is rebuilt every night.",
    leading="cache",
    confidence=Confidence.MEDIUM,
    candidates=[candidate("cache", supports=[evidence()])],
    dead_ends=[dead_end("runners", why="the runners were idle")],
)


def _adopted(
    conn: sqlite3.Connection,
    exploration_id: int,
    found: Brief,
    *,
    cost_usd: float | None = None,
) -> records.ExplorationRound:
    """A round of exploration `exploration_id` that revised its brief to `found`, kept as its next version."""
    made_by = a_round(conn, exploration_id, outcome=RoundOutcome.REVISED, cost_usd=cost_usd)
    row = a_version(conn, made_by, leading=found.leading, confidence=found.confidence)
    kept = records.update(records.ExplorationBrief).set(
        brief_json=exploration_brief.stored(found),
        sha256=exploration_brief.sha256(found),
        size=exploration_brief.size(found),
    )
    kept.where("id = ?", row.id).run(conn)
    return made_by


def test_an_exploration_with_no_version_reads_as_the_empty_brief(conn: sqlite3.Connection) -> None:
    """Before its first round, the newest version is 0 and thinks nothing, and nothing changed."""
    opened(conn)
    assert exploration_versions.current(conn, 1) == (0, EMPTY)
    assert exploration_versions.at(conn, 1, 1) is None
    assert exploration_versions.versions(conn, 1) == []
    assert exploration_versions.ruled_out(conn, 1) == frozenset()
    assert exploration_versions.digest(conn, 1) == Digest(since=0, version=0, lines=(), view_changed=False)


def test_each_version_is_read_back_as_the_brief_it_kept(conn: sqlite3.Connection) -> None:
    """The newest is the last one made, each is read by its number, and another exploration's are not its own."""
    opened(conn)
    other = opened(conn, "Another question?")
    _adopted(conn, 1, FIRST)
    _adopted(conn, other.id, SECOND)
    _adopted(conn, 1, SECOND)
    assert exploration_versions.current(conn, 1) == (2, SECOND)
    assert exploration_versions.at(conn, 1, 1) == FIRST
    assert exploration_versions.at(conn, 1, 2) == SECOND
    assert exploration_versions.at(conn, 1, 3) is None
    assert exploration_versions.current(conn, other.id) == (1, SECOND)
    assert [(row.version, row.leading) for row in exploration_versions.versions(conn, 1)] == [(1, None), (2, "cache")]


def test_a_version_whose_text_is_no_brief_reads_as_empty(conn: sqlite3.Connection) -> None:
    """A stored version canopy cannot read is no brief by its number, and the empty one as the newest."""
    opened(conn)
    a_version(conn, a_round(conn, 1, outcome=RoundOutcome.REVISED))
    assert exploration_versions.current(conn, 1) == (1, EMPTY)
    assert exploration_versions.at(conn, 1, 1) is None
    assert exploration_versions.ruled_out(conn, 1) == frozenset()


def test_a_key_ruled_out_stays_so_once_pruned_from_the_brief(conn: sqlite3.Connection) -> None:
    """Every dead end of every version is remembered, whichever version still lists it."""
    opened(conn)
    _adopted(conn, 1, FIRST)
    assert exploration_versions.ruled_out(conn, 1) == frozenset()
    _adopted(conn, 1, SECOND)
    _adopted(conn, 1, brief(candidates=[candidate("cache")], dead_ends=[dead_end("disks")]))
    assert exploration_versions.ruled_out(conn, 1) == {"runners", "disks"}


def test_the_digest_says_what_changed_since_the_version_last_read(conn: sqlite3.Connection) -> None:
    """It reads the change from the version read to the newest, then the advice answered and the rounds since."""
    opened(conn)
    _adopted(conn, 1, FIRST, cost_usd=1.0)
    assert explorations.mark_read(conn, 1) == 1
    assert exploration_versions.digest(conn, 1) == Digest(since=1, version=1, lines=(), view_changed=False)
    advice = advised(conn, 1, "Look at the cache first.")
    answered(conn, a_round(conn, 1, cost_usd=0.25), advice, "Read.")
    _adopted(conn, 1, SECOND, cost_usd=0.5)
    a_round(conn, 1, outcome=None, cost_usd=4.0)
    found = exploration_versions.digest(conn, 1)
    assert (found.since, found.version, found.view_changed) == (1, 2, True)
    assert found.lines == (
        "Leading idea: The cache idea, where there was none",
        "Confidence: medium, was low",
        "Ruled out: The runners idea (the runners were idle)",
        "Evidence: 1 for, 0 against, added",
        "Open questions: 0 opened, 1 closed",
        "Advice answered: 1",
        "Rounds since: 2, $0.75",
    )


def test_the_digest_of_a_brief_never_read_starts_from_the_empty_one(conn: sqlite3.Connection) -> None:
    """With no version read, every round counts, and their cost is left unsaid when none reported one."""
    opened(conn)
    a_round(conn, 1)
    _adopted(conn, 1, FIRST)
    found = exploration_versions.digest(conn, 1)
    assert (found.since, found.version, found.view_changed) == (0, 1, False)
    assert found.lines == (
        "New candidate: The cache idea",
        "New candidate: The runners idea",
        "Open questions: 1 opened, 0 closed",
        "Rounds since: 2",
    )


def test_rounds_that_left_the_brief_alone_are_still_counted(conn: sqlite3.Connection) -> None:
    """A round after the version read that made none adds its line, and no change of view."""
    opened(conn)
    _adopted(conn, 1, FIRST)
    explorations.mark_read(conn, 1)
    a_round(conn, 1, outcome=RoundOutcome.REFUSED, cost_usd=0.1)
    assert exploration_versions.digest(conn, 1) == Digest(
        since=1,
        version=1,
        lines=("Rounds since: 1, $0.10",),
        view_changed=False,
    )
