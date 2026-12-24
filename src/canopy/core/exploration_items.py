"""When an exploration speaks up: its items on the attention list, read from the journal (DESIGN §47, §14).

An exploration reaches the operator in three cases, each decided here from what the journal holds, never by a round:
its view changed since the version of its brief they last read, it is stuck, or it ended and they have not read it
since. This module writes nothing: a changed view and an end go when the operator reads the brief, a stuck one
when they advise it, and any when they stop it.

An item's words are canopy's, around the exploration's reference, counts, version numbers, and a brief's confidence:
never its question, an idea's key or title, or anything else an agent or a source wrote. A sink may carry an item's
text off the machine (TRUST_MODEL T6).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, assert_never

from canopy.core import exploration_brief, exploration_versions, explorations, records
from canopy.core.exploration_brief import EMPTY
from canopy.core.explorations import PREFIX
from canopy.core.items import Item
from canopy.core.vocab import ExplorationStatus

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Sequence

    from canopy.core.exploration_brief import Brief

#: Its brief leads with another idea, or is more or less sure of it, than the version the operator last read.
CHANGED: Final = "exploration_changed"
#: It is stuck: no round starts until the operator advises it.
STUCK: Final = "exploration_stuck"
#: A round concluded, or its budget is spent, and the operator has not read it since.
ENDED: Final = "exploration_ended"
#: Every reason an exploration raises, each the harness's alone.
REASONS: Final = frozenset({CHANGED, STUCK, ENDED})


@dataclass(frozen=True)
class Standing:
    """How many explorations stand where, of those the operator has not stopped: `canopy status`'s line."""

    #: Those a round of is due, now or later.
    open: int
    stuck: int
    #: Those that concluded or spent their budget, and how many of them the operator has not read since.
    ended: int
    unread: int

    @property
    def any(self) -> bool:
        """Whether there is one at all."""
        return bool(self.open or self.stuck or self.ended)


def items(conn: sqlite3.Connection) -> list[Item]:
    """Return the attention items the explorations raise now, the oldest exploration's first (DESIGN §47).

    `exploration_changed` for an open one whose brief's view differs between the version the operator last read, the
    empty brief when they read none, and the newest: open since the view came to differ so. `exploration_stuck` for a
    stuck one, since it was found so. `exploration_ended` for one that concluded or spent its budget, until the
    operator reads it. A stopped one raises nothing.

    Returns:
        The items, each keyed `exploration:<id>`; at most one for an exploration.
    """
    found = (_item(conn, exploration) for exploration in _standing(conn))
    return [item for item in found if item is not None]


def standing(conn: sqlite3.Connection) -> Standing:
    """Count the explorations the operator has not stopped, by where each stands.

    Returns:
        The counts; all zero when there is none, or each is stopped.
    """
    live = _standing(conn)
    ended = [e for e in live if e.status in {ExplorationStatus.DONE, ExplorationStatus.SPENT}]
    return Standing(
        open=sum(e.status is ExplorationStatus.OPEN for e in live),
        stuck=sum(e.status is ExplorationStatus.STUCK for e in live),
        ended=len(ended),
        unread=sum(unread_since(conn, e) is not None for e in ended),
    )


def unread_since(conn: sqlite3.Connection, exploration: records.Exploration) -> str | None:
    """Say since when `exploration`, which concluded or spent its budget, holds an end the operator has not read.

    They have not read it since it came to stand so, or a round that ran on after that made a version of its brief
    newer than the one they read.

    Returns:
        When it came to stand so, or when the oldest such version was made; None once they have read it, and for one
        that has not ended.
    """
    if exploration.status not in {ExplorationStatus.DONE, ExplorationStatus.SPENT}:
        return None
    if exploration.seen_at is None or exploration.seen_at < exploration.status_at:
        return exploration.status_at
    after = _versions_after(exploration).order_by("version").limit(1).one(conn)
    return after.created_at if after is not None else None


def _versions_after(exploration: records.Exploration) -> records.Query[records.ExplorationBrief]:
    # The versions of its brief newer than the one the operator last read.
    return records.select(records.ExplorationBrief).where(
        "exploration_id = ? AND version > ?",
        exploration.id,
        exploration.seen_version,
    )


def _standing(conn: sqlite3.Connection) -> list[records.Exploration]:
    query = records.select(records.Exploration).where("status != ?", ExplorationStatus.STOPPED)
    return query.order_by("id").all(conn)


def _item(conn: sqlite3.Connection, exploration: records.Exploration) -> Item | None:
    match exploration.status:
        case ExplorationStatus.OPEN:
            return _changed(conn, exploration)
        case ExplorationStatus.STUCK:
            return _stuck(conn, exploration)
        case ExplorationStatus.DONE | ExplorationStatus.SPENT:
            since = unread_since(conn, exploration)
            return _ended(conn, exploration, since) if since is not None else None
        case ExplorationStatus.STOPPED:
            return None
        case _:
            assert_never(exploration.status)


def _changed(conn: sqlite3.Connection, exploration: records.Exploration) -> Item | None:
    """Build the `exploration_changed` item of an open exploration.

    A version newer than the one read that only adds evidence, rewords, or prunes raises nothing: the view is the
    leading idea and how sure the brief is of it, read from the brief's structure. Nor does a newest version whose
    stored text is no brief, which says nothing of the view.

    Returns:
        The item, or None while its view is the one the operator read.
    """
    unread = _versions_after(exploration).order_by("version DESC").all(conn)
    now = exploration_brief.parse(unread[0].brief_json) if unread else None
    if now is None:
        return None
    read = exploration_versions.at(conn, exploration.id, exploration.seen_version) or EMPTY
    changed = exploration_brief.changes(read, now)
    if not changed.view_changed:
        return None
    ref = _ref(exploration)
    last = f"version {exploration.seen_version}" if exploration.seen_version else "none"
    detail = (
        f"{ref}'s brief changed its view by version {unread[0].version}, and you have read {last}: "
        f"{_view(changed)}. Read it with `canopy exploration brief {ref}`"
    )
    return Item(ref, CHANGED, detail, _since(read, unread))


def _since(read: Brief, unread: Sequence[records.ExplorationBrief]) -> str:
    """Say since when the view has differed from `read`, the brief the operator last read.

    `unread` is the versions after it, the newest first, and the newest's view differs. The time is that of the
    oldest version from which every one up to the newest differs so, not the newest's: a later round that only adds
    evidence leaves the item as old as it is, and new to nobody again.

    Returns:
        When that version was kept.
    """
    since = unread[0].created_at
    for version in unread[1:]:
        held = exploration_brief.parse(version.brief_json)
        if held is None or not exploration_brief.changes(read, held).view_changed:
            break
        since = version.created_at
    return since


def _view(changed: exploration_brief.Changes) -> str:
    # How the view changed, from whether an idea leads and the confidence, one of canopy's three words: never an
    # idea's key or its title, which are the brief's text.
    said: list[str] = []
    if changed.leading is not None:
        before, after = changed.leading
        if before is None:
            said.append("it leads with an idea, where none led")
        elif after is None:
            said.append("no idea leads it now")
        else:
            said.append("it leads with another idea")
    elif changed.leading_retitled is not None:
        said.append("it leads with another idea")
    if changed.confidence is not None:
        was, now = changed.confidence
        said.append(f"its confidence went from {was.value} to {now.value}")
    return " and ".join(said)


def _stuck(conn: sqlite3.Connection, exploration: records.Exploration) -> Item:
    # It names the exploration and where to read why, never the reason's words, which may be a round's question.
    ref = _ref(exploration)
    detail = (
        f"{ref} is stuck after {_rounds(conn, exploration)}, and starts none until you advise it: read why with "
        f"`canopy show {ref}`, then advise it with `canopy reply {ref}` or stop it with `canopy stop {ref}`"
    )
    return Item(ref, STUCK, detail, exploration.status_at)


def _ended(conn: sqlite3.Connection, exploration: records.Exploration, since: str) -> Item:
    # How it ended and after how many rounds, never its conclusion, a round's words.
    ref = _ref(exploration)
    rounds = _rounds(conn, exploration)
    if explorations.newest_version(conn, exploration.id):
        read = f"read its brief with `canopy exploration brief {ref}`"
    else:
        read = f"it made no brief, and `canopy exploration brief {ref}` marks that read"
    if exploration.status is ExplorationStatus.SPENT:
        detail = f"{ref} spent its budget after {rounds}: {read}; `canopy exploration budget {ref}` gives it more"
    else:
        detail = f"{ref} concluded after {rounds}: {read}"
    return Item(ref, ENDED, detail, since)


def _rounds(conn: sqlite3.Connection, exploration: records.Exploration) -> str:
    count = records.select(records.ExplorationRound).where("exploration_id = ?", exploration.id).count(conn)
    return f"{count} {'round' if count == 1 else 'rounds'}"


def _ref(exploration: records.Exploration) -> str:
    return f"{PREFIX}{exploration.id}"
