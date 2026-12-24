"""Flaky kicks (DESIGN §23): the pushes canopy made to rerun a PR's checks a worker judged flaky, and their count.

A kick rebases the branch onto its base and pushes it with a lease, so its checks run again on a new head. Each kick
starts from the head the one before it pushed, so the chain back from a branch's head on origin counts the kicks spent
on the work a worker last pushed; a push of anyone's work starts a head no kick made, whose chain is empty.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from canopy.core import db, records

if TYPE_CHECKING:
    import sqlite3


def spent(conn: sqlite3.Connection, repo: str, branch: str, head: str) -> int:
    """Return how many kicks `branch` in `repo` has had since its work was last pushed, as origin has it at `head`.

    Returns:
        The length of the chain of kicks that ends at `head`: 0 when no kick pushed it.
    """
    query = records.select(records.FlakyKick).where("repo = ? AND branch = ?", repo, branch)
    made = {k.to_head: k.from_head for k in query.all(conn)}
    count = 0
    # Bounded by the rows: a commit pushed again after a kick replaced it never loops the walk.
    while head in made and count < len(made):
        head = made[head]
        count += 1
    return count


def spent_on(conn: sqlite3.Connection, key: str, url: str) -> int:
    """Return how many kicks the PR at `url`, one of ticket `key`'s units', has had at the head last observed there.

    Returns:
        As `spent` counts them; 0 for a PR no source has read, or of no unit with a branch.
    """
    pr = records.select(records.ObservedPr).where("url = ?", url).one(conn)
    unit = next((u for u in db.units(conn, key) if u.pr_url == url), None)
    if pr is None or pr.head_sha is None or unit is None or unit.repo is None:
        return 0
    ticket = db.get_ticket(conn, key)
    branch = unit.branch or (ticket.branch if ticket is not None else None)
    return 0 if branch is None else spent(conn, unit.repo, branch, pr.head_sha)


def record(conn: sqlite3.Connection, run_id: int, *, repo: str, branch: str, from_head: str, to_head: str) -> None:
    """Record that run `run_id` kicks `branch` in `repo` from `from_head` to `to_head`, before it pushes (`forget`)."""
    row = records.insert(
        records.FlakyKick,
        run_id=run_id,
        repo=repo,
        branch=branch,
        from_head=from_head,
        to_head=to_head,
        kicked_at=db.now(),
    )
    row.run(conn)


def forget(conn: sqlite3.Connection, run_id: int, repo: str) -> None:
    """Drop run `run_id`'s kick in `repo`, recorded before a push that did not land: the branch was not kicked."""
    records.delete(records.FlakyKick).where("run_id = ? AND repo = ?", run_id, repo).run(conn)
