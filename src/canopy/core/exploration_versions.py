"""The versions of an exploration's brief, as the journal keeps them (DESIGN §47), and what changed since one was read.

Each round that revises the brief leaves a version, kept whole. This module reads them, and writes none: the newest,
the one a number names, every key ever ruled out, and the digest of what the versions after the one the operator last
read changed. The digest's lines are canopy's words around titles of the brief's, a model's text: they are shown to
the operator where they read an exploration, and are data wherever else they go.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from canopy.core import exploration_brief, explorations, records
from canopy.core.exploration_brief import EMPTY, Brief

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Sequence


@dataclass(frozen=True)
class Digest:
    """What an exploration's brief changed since the version the operator last read, and what its rounds did since."""

    #: The version the operator last read; 0 for none.
    since: int
    #: The newest version; 0 while no round has made one.
    version: int
    #: What changed from `since` to `version`, a short line for each kind of change, then the advice answered and the
    #: rounds that ended since, when there are any. Titles in them are the model's text.
    lines: Sequence[str]
    #: Whether the exploration's view changed: its leading idea, that idea's title, or how sure it is of it.
    view_changed: bool


def digest(conn: sqlite3.Connection, exploration_id: int) -> Digest:
    """Say what exploration `exploration_id`'s brief changed since the version the operator last read.

    The rounds counted are those that ended after the round that made the version last read, every round that ended
    when none was read; their cost is said when the run of any reported one.

    Returns:
        The digest; one with no lines when nothing changed and no round ended since, or canopy has no such exploration.
    """
    found = explorations.get(conn, exploration_id)
    since = found.seen_version if found is not None else 0
    version, newest = current(conn, exploration_id)
    changed = exploration_brief.changes(at(conn, exploration_id, since) or EMPTY, newest)
    after = _round_of(conn, exploration_id, since)
    lines = exploration_brief.lines(changed)
    answered = records.select(records.ExplorationAnswer).where(
        "exploration_id = ? AND round_id IN (SELECT id FROM exploration_rounds WHERE exploration_id = ? AND n > ?)",
        exploration_id,
        exploration_id,
        after,
    )
    if answers := answered.count(conn):
        lines.append(f"Advice answered: {answers}")
    ended = _ended_after(conn, exploration_id, after)
    if ended.rounds:
        cost = f", ${ended.cost_usd:.2f}" if ended.priced else ""
        lines.append(f"Rounds since: {ended.rounds}{cost}")
    return Digest(since=since, version=version, lines=tuple(lines), view_changed=changed.view_changed)


def current(conn: sqlite3.Connection, exploration_id: int) -> tuple[int, Brief]:
    """Return the newest version of exploration `exploration_id`'s brief, and the brief it holds.

    Returns:
        The version and its brief; 0 and `EMPTY` while no round has made one. A version whose stored text is no brief
        reads as `EMPTY` under its number.
    """
    query = records.select(records.ExplorationBrief).where("exploration_id = ?", exploration_id)
    newest = query.order_by("version DESC").limit(1).one(conn)
    if newest is None:
        return 0, EMPTY
    return newest.version, exploration_brief.parse(newest.brief_json) or EMPTY


def at(conn: sqlite3.Connection, exploration_id: int, version: int) -> Brief | None:
    """Return version `version` of exploration `exploration_id`'s brief.

    Returns:
        The brief, or None when the exploration has no such version, or its stored text is no brief.
    """
    query = records.select(records.ExplorationBrief).where(
        "exploration_id = ? AND version = ?",
        exploration_id,
        version,
    )
    found = query.one(conn)
    return exploration_brief.parse(found.brief_json) if found is not None else None


def versions(conn: sqlite3.Connection, exploration_id: int) -> list[records.ExplorationBrief]:
    """Return every version of exploration `exploration_id`'s brief, as the journal's rows, the oldest first."""
    query = records.select(records.ExplorationBrief).where("exploration_id = ?", exploration_id)
    return query.order_by("version").all(conn)


def ruled_out(conn: sqlite3.Connection, exploration_id: int) -> frozenset[str]:
    """Return the key of every idea exploration `exploration_id` ever ruled out, over all versions of its brief.

    A dead end pruned from the brief stays ruled out here, which is what keeps an idea from coming back under its key.

    Returns:
        The keys of the dead ends of every version; none while no round has made one.
    """
    briefs = (exploration_brief.parse(row.brief_json) for row in versions(conn, exploration_id))
    return frozenset(end.key for brief in briefs if brief is not None for end in brief.dead_ends)


@dataclass(frozen=True)
class _Ended(records.View):
    """The rounds of an exploration that ended after one of them."""

    rounds: int
    #: What their runs cost in dollars, as the runtime reported it, and how many of them reported a cost.
    cost_usd: float
    priced: int


def _round_of(conn: sqlite3.Connection, exploration_id: int, version: int) -> int:
    """Return the number of the round of exploration `exploration_id` that made `version` of its brief; 0 for none."""
    brief = records.select(records.ExplorationBrief).where(
        "exploration_id = ? AND version = ?",
        exploration_id,
        version,
    )
    made = brief.one(conn)
    if made is None:
        return 0
    found = records.select(records.ExplorationRound).where("id = ?", made.round_id).one(conn)
    return found.n if found is not None else 0


def _ended_after(conn: sqlite3.Connection, exploration_id: int, n: int) -> _Ended:
    query = (
        records.view(_Ended, "count(*) AS rounds, total(c.cost_usd) AS cost_usd, count(c.cost_usd) AS priced")
        .from_("exploration_rounds r")
        .join("chore_runs c ON c.id = r.run_id")
        .where("r.exploration_id = ? AND r.n > ? AND r.outcome IS NOT NULL", exploration_id, n)
    )
    found = query.one(conn)
    return found if found is not None else _Ended(rounds=0, cost_usd=0.0, priced=0)
