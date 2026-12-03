"""The comment canopy posts on a public ticket it marks done, with `trust.done_comment` (DESIGN §46, TRUST_MODEL T1).

canopy marks a ticket done in its journal and leaves the tracker's own transition to a person (§7), so a ticket whose
PRs merged stays open with nothing on it saying so. With the key on, the transaction that marks a ticket done also
notes one comment for it (`note`), and the same live tick posts it (`post`) through the `tracker` source's `post_cmd`,
the program that posts a ticket's drafts (§29); the harness opens no connection itself (D003).

What is posted is the harness's own fixed words, naming the PRs, with the workers' marks (D069): no model writes it,
and a comment carrying the marks is never authority, though it posts as the operator (D010). The done mark is the
overseer's word, so a comment is noted only where the harness's own journal agrees: a public ticket, which the
`tracker` source last saw open, every unit of which has a PR the `vcs` source saw merged. A ticket the tracker closed
needs no comment, and a private ticket's work never reaches the tracker (§22).

A ticket gets one comment, ever: its row is claimed before the post runs, and a post that did not say how it ended is
never run again, so a comment is posted at most once. A post that said nothing was posted is tried again by a later
tick, `MAX_ATTEMPTS` times in all.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Final

from pydantic import BaseModel, ConfigDict, StrictBool, StrictInt, StrictStr, ValidationError

from canopy.core import conversation, db, records
from canopy.core.config import notify_words
from canopy.core.vocab import DoneCommentStatus, PrState, TicketState
from canopy.infra import procs

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Sequence

    from canopy.core.config import Trust
    from canopy.core.context import Context
    from canopy.infra import logs

#: How many posts that said nothing was posted a comment gets before it is left as failed.
MAX_ATTEMPTS: Final = 3
#: How many comments one tick posts at most: each runs under the tick's lock, for up to the source's timeout.
POST_LIMIT: Final = 3
#: How much of what a post said on stderr a row keeps as why it was not posted.
_MAX_WHY: Final = 300
#: The longest id and URL of a posted comment a row keeps; a longer one is left out.
_MAX_ID: Final = 200
_MAX_URL: Final = 2000


def note(ctx: Context, key: str) -> bool:
    """Note the comment for ticket `key`, which the caller's transaction marks done, where one is owed.

    Call it inside the transaction that sets the done mark, in a live tick alone, so the row commits with the mark.

    Returns:
        True when it noted one: `trust.done_comment` is on, the ticket is public and has no comment's row, the tracker
        source last saw it open, and each of its units has a PR the `vcs` source saw merged.
    """
    conn = ctx.conn
    if not ctx.config.trust.done_comment or conversation.start_of(conn, key) is not None:
        return False
    if records.select(records.DoneComment).where("ticket_key = ?", key).exists(conn) or not _seen_open(conn, key):
        return False
    merged = _merged_prs(conn, key)
    if not merged:
        return False
    body = text(ctx.config.trust, merged)
    if not conversation.worker_marked(body, ctx.config.trust.comment_prefix, ctx.config.trust.comment_suffix):
        # Unmarked, it would read as the operator's own reply. Config requires a mark, so this holds only for one
        # that does not read as a mark, such as a suffix that starts a quote.
        return False
    records.insert(
        records.DoneComment,
        ticket_key=key,
        status=DoneCommentStatus.WAITING,
        body=body,
        noted_at=db.now(),
    ).run(conn)
    return True


def post(ctx: Context, log: logs.TickAdapter, *, limit: int = POST_LIMIT) -> int:
    """Post up to `limit` of the comments that wait, the oldest first, and record how each post ended.

    A row a dead tick left claimed is recorded as unknown first: its post may have reached the tracker. A comment
    whose ticket is no longer done, or which the tracker source has since seen closed, is dropped unposted.

    Returns:
        How many it posted.
    """
    conn = ctx.conn
    (
        records.update(records.DoneComment)
        .set(status=DoneCommentStatus.UNKNOWN, why="the tick that was posting it ended before it recorded how")
        .where("status = ?", DoneCommentStatus.POSTING)
        .run(conn)
    )
    source = ctx.config.connect.tracker()
    argv = notify_words(source.post_cmd)
    if not ctx.config.trust.done_comment or not argv:
        return 0
    waiting = (
        records.select(records.DoneComment)
        .where("status = ?", DoneCommentStatus.WAITING)
        .order_by("noted_at, ticket_key")
        .limit(limit)
        .all(conn)
    )
    posted = 0
    for row in waiting:
        ticket = db.get_ticket(conn, row.ticket_key)
        if ticket is None or not ticket.done or not _seen_open(conn, row.ticket_key):
            records.delete(records.DoneComment).where("ticket_key = ?", row.ticket_key).run(conn)
            log.info("done comment dropped", extra={"ticket": row.ticket_key})
            continue
        _claim(conn, row.ticket_key)
        outcome = _run(ctx.runner, argv, row, timeout=source.timeout_minutes * 60)
        status = _record(conn, row, outcome)
        posted += status is DoneCommentStatus.SENT
        said = {"ticket": row.ticket_key, "outcome": status.value, "why": outcome.why}
        if status in {DoneCommentStatus.FAILED, DoneCommentStatus.UNKNOWN}:
            # The ticket gets no comment now, and nothing else tells the operator.
            log.warning("done comment left unposted", extra=said)
        elif status is DoneCommentStatus.SENT:
            log.info("done comment posted", extra=said)
        else:
            log.info("done comment not posted", extra=said)
    return posted


def text(trust: Trust, prs: Sequence[str]) -> str:
    """The comment for a ticket whose PRs, `prs`, all merged: the harness's own words, with the workers' marks.

    Nothing in it is a tracker's command: it names no ticket, and a PR's URL in a comment closes nothing.

    Returns:
        The text, starting with `trust.comment_prefix` and ending with `trust.comment_suffix`, whichever are set.
    """
    if len(prs) == 1:
        said = f"This looks done: {prs[0]} has merged."
    else:
        said = f"This looks done: its pull requests have all merged ({', '.join(prs)})."
    said += " canopy closes no ticket, so this one is left open for a person to close."
    marked = f"{trust.comment_prefix} {said}" if trust.comment_prefix else said
    return f"{marked}\n\n{trust.comment_suffix}" if trust.comment_suffix else marked


class _Outcome(BaseModel):
    """How one post ended, as its row records it."""

    model_config = ConfigDict(frozen=True, defer_build=True)

    status: DoneCommentStatus
    why: str | None = None
    comment_id: str | None = None
    url: str | None = None


class _Line(BaseModel):
    """A line the post command printed: its `comment`, naming what it posted, or its `end`, saying whether it did."""

    model_config = ConfigDict(extra="ignore", defer_build=True)

    kind: StrictStr
    submitted: StrictBool | None = None
    id: StrictInt | StrictStr | None = None
    url: StrictStr | None = None


def _seen_open(conn: sqlite3.Connection, key: str) -> bool:
    """Whether the `tracker` source last saw ticket `key` open.

    Returns:
        True when it did; False for one it never read, or saw closed, which gets no comment.
    """
    seen = records.select(records.ObservedTicket).where("key = ?", key).one(conn)
    return seen is not None and seen.state is TicketState.OPEN


def _merged_prs(conn: sqlite3.Connection, key: str) -> list[str]:
    """The PRs of ticket `key`'s units, when it has one and the `vcs` source saw each merged.

    A merged PR stays merged, so the observation's age does not matter.

    Returns:
        Each unit's PR, by repository; none when the ticket has no unit, or a unit has no PR or one not seen merged.
    """
    urls = [unit.pr_url for unit in db.units(conn, key)]
    found: list[str] = []
    for url in urls:
        seen = records.select(records.ObservedPr).where("url = ?", url).one(conn) if url else None
        if url is None or seen is None or seen.state is not PrState.MERGED:
            return []
        found.append(url)
    return found


def _claim(conn: sqlite3.Connection, key: str) -> None:
    """Mark `key`'s comment as being posted, committed before the post runs, so a tick that dies posts no second."""
    (
        records.update(records.DoneComment)
        .set(status=DoneCommentStatus.POSTING)
        .where("ticket_key = ? AND status = ?", key, DoneCommentStatus.WAITING)
        .run(conn)
    )


def _run(runner: procs.Runner, argv: Sequence[str], row: records.DoneComment, *, timeout: float) -> _Outcome:
    """Run the post command for `row`, and read how it ended from what it printed, never from its exit code.

    Returns:
        `sent` once its `end` line says it submitted; `waiting`, to try again, when it did not start or its `end` line
        says nothing was posted; `unknown` without an `end` line, as after a timeout: it may have posted.
    """
    request = {"ticket": row.ticket_key, "body": row.body}
    try:
        result = runner.run(argv, stdin=json.dumps(request), timeout=timeout)
    except procs.ProcError as e:
        return _Outcome(status=DoneCommentStatus.WAITING, why=f"the post command did not start: {e}"[:_MAX_WHY])
    lines = _lines(result.stdout)
    said = result.stderr.strip()[-_MAX_WHY:]
    end = lines.get("end")
    if end is None or end.submitted is None:
        return _Outcome(status=DoneCommentStatus.UNKNOWN, why=said or "the post command did not say how it ended")
    if not end.submitted:
        return _Outcome(status=DoneCommentStatus.WAITING, why=said or "the post command posted nothing")
    comment = lines.get("comment")
    posted_id = str(comment.id) if comment is not None and comment.id is not None else None
    url = comment.url if comment is not None else None
    return _Outcome(
        status=DoneCommentStatus.SENT,
        comment_id=posted_id if posted_id and len(posted_id) <= _MAX_ID else None,
        url=url if url and url.startswith("https://") and len(url) <= _MAX_URL and url.isprintable() else None,
    )


def _lines(stdout: str) -> dict[str, _Line]:
    """The post command's lines by kind, the last of each.

    Returns:
        Them; a line that is not a JSON object naming its kind is passed over.
    """
    found: dict[str, _Line] = {}
    for printed in stdout.splitlines():
        try:
            line = _Line.model_validate_json(printed)
        except ValidationError:
            continue
        found[line.kind] = line
    return found


def _record(conn: sqlite3.Connection, row: records.DoneComment, outcome: _Outcome) -> DoneCommentStatus:
    """Record how `row`'s post ended: sent, unknown, or not posted, which waits for a later tick or has failed.

    Returns:
        The status its row now holds.
    """
    status, attempts = outcome.status, row.attempts
    if status is DoneCommentStatus.WAITING:
        attempts += 1
        if attempts >= MAX_ATTEMPTS:
            status = DoneCommentStatus.FAILED
    (
        records.update(records.DoneComment)
        .set(
            status=status,
            attempts=attempts,
            why=outcome.why,
            comment_id=outcome.comment_id,
            url=outcome.url,
            posted_at=db.now() if status is DoneCommentStatus.SENT else None,
        )
        .where("ticket_key = ?", row.ticket_key)
        .run(conn)
    )
    return status
