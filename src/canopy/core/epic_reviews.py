"""An epic's close-out review (DESIGN §43): the operator's ask for one review of its members' merged PRs together.

Only the operator asks for one, or withdraws it, each refusing inside a tick or any agent's run (`inside_run`,
TRUST_MODEL T1): a request authorizes a review run as a review request does (§21), so an agent steered by a PR's text
could otherwise aim the operator's spend. It is never automatic. One is asked only once every member's PRs have merged,
of an epic with an approved plan, not stopped, and at most one is open per epic; a tick starts its run in code and
records the run on it. Its notes reach the reviewer as the operator's instruction. Its findings stay in canopy, on the
epic: nothing is posted.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from canopy.core import conversation, db, epics, records
from canopy.core.conversation import Refused
from canopy.core.vocab import EpicRunKind, PrState, RunStatus

if TYPE_CHECKING:
    from collections.abc import Sequence

#: The most the operator's notes to the reviewer hold, as an operator message does.
MAX_NOTES: Final = conversation.MAX_OPERATOR


@dataclass(frozen=True)
class Merged:
    """What a close-out review reads (DESIGN §43): every member's PR, each merged, in member order."""

    #: One row per PR, the merge base and head the harness counted when it saw it merged.
    prs: Sequence[records.UnitChange]
    #: Members whose work has not all merged: no PR yet, a PR still open, or one closed unmerged, each with why.
    unmerged: Sequence[tuple[str, str]]


def ask(conn: sqlite3.Connection, epic_id: int, *, notes: str | None, channel: str) -> records.EpicReviewRequest:
    """Record the operator's ask for epic `epic_id`'s close-out review, its `notes` to the reviewer (DESIGN §43).

    The next tick starts it. Asked again after one ended, it asks for another: the operator's word alone decides.

    Returns:
        The request, as recorded.

    Raises:
        Refused: `inside_run` inside a tick or a run, `bad_body` for notes over `MAX_NOTES` characters, and the
            guards of `check`.
        DatabaseError: the row was not recorded, which nothing but a broken journal does.
    """
    conversation.check_operator()
    text = None if notes is None else notes.strip() or None
    if text is not None and len(text) > MAX_NOTES:
        raise Refused("bad_body", f"the notes are {len(text)} characters; the most is {MAX_NOTES}")
    with db.transaction(conn):
        # Checked in the transaction that records it, so two asks at once record one.
        check(conn, epic_id)
        insert = records.insert(
            records.EpicReviewRequest,
            epic_id=epic_id,
            asked_at=db.now(),
            asked_channel=channel,
            notes=text,
        )
        request_id = int(insert.run(conn).lastrowid or 0)
    found = records.select(records.EpicReviewRequest).where("id = ?", request_id).one(conn)
    if found is None:
        raise sqlite3.DatabaseError("the close-out review's request was not recorded")
    return found


def check(conn: sqlite3.Connection, epic_id: int) -> Merged:
    """Refuse a close-out review of epic `epic_id` its state does not allow, the guards in code (DESIGN §43).

    Returns:
        Its members' merged PRs, which the review reads.

    Raises:
        Refused: `unknown_epic` for no such epic, `epic_stopped` for one the operator stopped, `no_plan` for one
            with no approved plan to read the work against, `no_members` for one with none, `not_merged` while a
            member's work has not all merged, and `review_asked` while one is asked and not started, or running.
    """
    epic = epics.get(conn, epic_id)
    if epic is None:
        raise Refused("unknown_epic", f"canopy has no epic:{epic_id}")
    if epic.stopped_at is not None:
        raise Refused("epic_stopped", f"epic:{epic_id} is stopped")
    if epics.approved_plan(conn, epic_id) is None:
        raise Refused("no_plan", f"epic:{epic_id} has no approved plan to read its work against")
    if not epics.members_of(conn, epic_id):
        raise Refused("no_members", f"epic:{epic_id} has no members")
    merged = merged_prs(conn, epic_id)
    if merged.unmerged:
        waiting = "; ".join(f"{key} {why}" for key, why in merged.unmerged)
        raise Refused("not_merged", f"every member's PRs must have merged first: {waiting}")
    if open_request(conn, epic_id) is not None:
        raise Refused("review_asked", f"a close-out review of epic:{epic_id} is already asked")
    if running(conn, epic_id) is not None:
        raise Refused("review_asked", f"a close-out review of epic:{epic_id} is running")
    return merged


def withdraw(conn: sqlite3.Connection, epic_id: int) -> records.EpicReviewRequest:
    """End the operator's open ask for epic `epic_id`'s close-out review before a tick starts it, the operator's word.

    A review already running is stopped as any of the epic's runs is, by `canopy stop --now`.

    Returns:
        The request withdrawn.

    Raises:
        Refused: `inside_run` inside a tick or a run, `unknown_epic` for no such epic, and `no_request` for one with
            no ask open.
    """
    conversation.check_operator()
    with db.transaction(conn):
        if epics.get(conn, epic_id) is None:
            raise Refused("unknown_epic", f"canopy has no epic:{epic_id}")
        found = open_request(conn, epic_id)
        if found is None:
            raise Refused("no_request", f"no close-out review of epic:{epic_id} is waiting to start")
        update = records.update(records.EpicReviewRequest).set(withdrawn_at=db.now())
        update.where("id = ? AND run_id IS NULL AND withdrawn_at IS NULL", found.id).run(conn)
    return found


def merged_prs(conn: sqlite3.Connection, epic_id: int) -> Merged:
    """Return epic `epic_id`'s members' PRs, each its unit's latest, and the members whose work has not all merged.

    A member's PRs are its units' (D058); each is merged once the harness has counted it so (DESIGN §45). A member with
    no PR has nothing to review, so it waits as one still open does: the operator removes it to review without it.

    Returns:
        The merged PRs in member order, and each member still waiting with why.
    """
    prs: list[records.UnitChange] = []
    unmerged: list[tuple[str, str]] = []
    for member in epics.members_of(conn, epic_id):
        units = records.select(records.TicketUnit).where("ticket_key = ? AND pr_url IS NOT NULL", member.ticket_key)
        opened = units.order_by("rowid").all(conn)
        if not opened:
            unmerged.append((member.ticket_key, "has no PR"))
            continue
        for unit in opened:
            ended = records.select(records.UnitChange).where(
                "ticket_key = ? AND pr_url = ?",
                member.ticket_key,
                unit.pr_url,
            )
            change = ended.order_by("rowid DESC").one(conn)
            if change is None:
                unmerged.append((member.ticket_key, f"has {unit.pr_url} open"))
            elif change.state is not PrState.MERGED:
                unmerged.append((member.ticket_key, f"had {unit.pr_url} closed unmerged"))
            else:
                prs.append(change)
    return Merged(prs=tuple(prs), unmerged=tuple(unmerged))


def due(conn: sqlite3.Connection) -> list[records.EpicReviewRequest]:
    """Return the open asks for a close-out review a tick may start now, the oldest first (DESIGN §43).

    One waits while any run of its epic works, since every run of an epic works in its desk, and none of a stopped
    epic starts. Whether its members' work is still all merged is the start's to check.

    Returns:
        The requests, by when they were asked.
    """
    query = (
        records.select(records.EpicReviewRequest, "q")
        .join("epics e ON e.id = q.epic_id")
        .where("q.run_id IS NULL AND q.withdrawn_at IS NULL AND e.stopped_at IS NULL")
        .where(
            "NOT EXISTS (SELECT 1 FROM epic_runs r WHERE r.epic_id = q.epic_id AND r.status = ?)",
            RunStatus.RUNNING,
        )
        .order_by("q.id")
    )
    return query.all(conn)


def open_request(conn: sqlite3.Connection, epic_id: int) -> records.EpicReviewRequest | None:
    """Return epic `epic_id`'s ask for a close-out review that no run has taken up and no one withdrew, if any."""
    query = records.select(records.EpicReviewRequest).where(
        "epic_id = ? AND run_id IS NULL AND withdrawn_at IS NULL",
        epic_id,
    )
    return query.one(conn)


def requests_of(conn: sqlite3.Connection, epic_id: int) -> list[records.EpicReviewRequest]:
    """Return every ask for epic `epic_id`'s close-out review, the newest first: none is ever deleted."""
    return records.select(records.EpicReviewRequest).where("epic_id = ?", epic_id).order_by("id DESC").all(conn)


def running(conn: sqlite3.Connection, epic_id: int) -> records.EpicRun | None:
    """Return epic `epic_id`'s close-out review still running, if one is."""
    query = records.select(records.EpicRun).where(
        "epic_id = ? AND kind = ? AND status = ?",
        epic_id,
        EpicRunKind.REVIEW,
        RunStatus.RUNNING,
    )
    return query.one(conn)
