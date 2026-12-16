"""Reading the threads a run's drafts answer (DESIGN §29): once the run closes, and each tick until a read is whole.

Once the run closes, its comment on its ticket is posted first, as the harness's, never held for the operator.

A draft for a PR waits `unchecked` until a whole read of that PR says its thread exists. `_run` reads its own PRs as
soon as it has closed the run, its slots already returned, and each tick's `vcs` connector run reads every PR a draft
still waits on (DESIGN §30). A read that fails refuses nothing: the drafts stay unchecked, so an outage delays the
replies and never drops them.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from canopy.core import observe, records, review_drafts_manage
from canopy.core.vocab import DraftStatus, PrState
from canopy.runs import drafts, drafts_manage

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Collection

    from canopy.core.context import Context
    from canopy.infra import logs


def after_run(ctx: Context, run_id: int, log: logs.TickAdapter) -> None:
    """Post run `run_id`'s comment on its ticket, then read the PRs its drafts wait on and check them against the read.

    The ticket's comment is the run's report or question, posted with the workers' marks rather than held for the
    operator (`drafts_manage.post_ticket`); its PRs' drafts are the operator's to send.
    """
    sent = drafts_manage.post_ticket(ctx.conn, ctx.config, ctx.runner, run_id, log=log)
    if sent.posted:
        log.info("ticket comment posted", extra={"run_id": run_id, "drafts": [d.id for d in sent.posted]})
    rows = (
        records.view(_Pr)
        .unique()
        .from_("drafts")
        .where("run_id = ?", run_id)
        .where("status = ?", DraftStatus.UNCHECKED)
        .all(ctx.conn)
    )
    _read_and_check(ctx, [str(r.pr_url) for r in rows], log)


@dataclass(frozen=True)
class _Pr(records.View):
    """A PR some draft names, by its URL."""

    pr_url: str | None


def reconcile(ctx: Context, whole: Collection[str], log: logs.TickAdapter) -> None:
    """Check or settle the drafts of the PRs the `vcs` run read whole (§6 step 3, DESIGN §30).

    That run's request names every PR a draft waits on, a send or a review's publish left unconfirmed, or one staged,
    so it is this tick's read of them.
    """
    _check(ctx, whole, log)


def _read_and_check(ctx: Context, prs: Collection[str], log: logs.TickAdapter) -> None:
    if not prs:
        return
    _check(ctx, observe.read(ctx.conn, ctx.config, ctx.runner, prs, log).whole, log)


def _check(ctx: Context, whole: Collection[str], log: logs.TickAdapter) -> None:
    settled = drafts_manage.settle_by_read(ctx.conn, whole)
    if settled:
        log.info("drafts settled", extra={"drafts": {d.id: d.status for d in settled}})
    # A review's draft the operator published or staged on a PR the loop does not own (DESIGN §34).
    reviews = review_drafts_manage.settle_by_read(ctx.conn, whole)
    if reviews:
        log.info("review drafts settled", extra={"review_drafts": {d.id: d.status for d in reviews}})
    checked = drafts.check(ctx.conn, whole)
    if checked:
        counts = {s: sum(d.status is s for d in checked) for s in (DraftStatus.WAITING, DraftStatus.REFUSED)}
        log.info("drafts checked", extra={"prs": sorted(whole), **counts})


#: The statuses of a draft that waits on the operator: to send it, once a read has checked it, or to submit on GitHub
#: the review they staged it in.
_UNSENT: Final = (DraftStatus.UNCHECKED, DraftStatus.WAITING, DraftStatus.STAGED)

#: The attention reason drafts waiting on the operator raise (DESIGN §14, §29): the harness's, and the operator's alone.
WAITING_REASON: Final = "drafts_waiting"


@dataclass(frozen=True)
class Item:
    """One `drafts_waiting` item: its ticket, its unit's repository, how many drafts wait, its detail, and since when.

    The repository is None for a ticket's own draft.
    """

    ticket_key: str
    repo: str | None
    count: int
    detail: str
    #: When the oldest of the drafts that wait was drafted: what the item's age runs from before a tick records it.
    since: str


def waiting(conn: sqlite3.Connection) -> list[Item]:
    """Return a `drafts_waiting` item for each unit with a PR's draft unsent, and each ticket with a ticket's.

    A PR's drafts stop waiting once the reader saw the PR merged or closed; they can still be sent. A staged draft
    waits on the operator to submit its review on GitHub. Superseded, refused, dropped, and sent drafts wait on nobody.

    Returns:
        The items, by ticket, then repository, the ticket's own after its units'.
    """
    rows = (
        records.view(
            _Unsent,
            "d.ticket_key, d.repo, d.pr_url, count(*) AS n, sum(d.status = ?) AS unchecked, "
            "sum(d.status = ?) AS staged, min(d.created_at) AS since",
            DraftStatus.UNCHECKED,
            DraftStatus.STAGED,
        )
        .from_("drafts d")
        .left_join("observed_prs p ON p.url = d.pr_url")
        .where_in("d.status", _UNSENT)
        .where("p.state IS NULL OR p.state = ?", PrState.OPEN)
        .group_by("d.ticket_key, d.repo, d.pr_url")
        .order_by("d.ticket_key, d.repo IS NULL, d.repo, d.pr_url")
        .all(conn)
    )
    found: list[Item] = []
    for r in rows:
        what = f"{r.n} drafts wait on you" if r.n > 1 else "1 draft waits on you"
        if r.pr_url is None:
            found.append(Item(r.ticket_key, None, r.n, f"{what}, for the ticket", r.since))
            continue
        detail = f"{what}, for {r.pr_url}"
        if r.staged:
            detail += f"; {r.staged} in the review you staged there, for you to submit on GitHub"
        if r.unchecked:
            detail += f"; its threads could not be read yet, so {r.unchecked} cannot be sent until they are"
        found.append(Item(r.ticket_key, str(r.repo), r.n, detail, r.since))
    return found


@dataclass(frozen=True)
class _Unsent(records.View):
    """The unsent drafts of one ticket, repository, and PR, counted."""

    ticket_key: str
    repo: str | None
    pr_url: str | None
    n: int
    #: How many of them wait on a whole read of the PR, and how many are in a review the operator staged.
    unchecked: int
    staged: int
    #: When the oldest was written.
    since: str


def unsent(conn: sqlite3.Connection) -> list[records.Draft]:
    """Return the drafts `waiting` counts, each whole, in its items' order, then by run and number.

    Every one, as `waiting` counts every one: a cut list would count fewer than the attention list says wait.
    """
    return (
        records.select(records.Draft, "d")
        .where_in("d.status", _UNSENT)
        .where("NOT EXISTS (SELECT 1 FROM observed_prs p WHERE p.url = d.pr_url AND p.state != ?)", PrState.OPEN)
        .order_by("d.ticket_key, d.repo IS NULL, d.repo, d.pr_url, d.run_id, d.number")
        .all(conn)
    )
