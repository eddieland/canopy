"""Each tick's run of the connectors (DESIGN §30, §6 step 3): the `tracker`, `vcs`, `artifacts`, and `slack` sources.

Each source is asked what the journal watches of its kind, and what it read whole replaces what the journal held; the
`artifacts` source is asked for its store's comment feed past its cursor, and moves it on (§38). A source that fails,
or whose output cannot be recorded, keeps its previous observations, and the tick goes on. The `vcs` run is also §29's
reconcile read, so the drafts it covers are checked after it. The `artifacts` source is in shadow: what it reads
reaches no conversation, state block, or dispatch. The `slack` source is not: a listed operator's reply in the Slack
sink's thread is their message, as `canopy reply` records one (§22, `slack_replies`), except in a dry run.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final, assert_never
from urllib.parse import urlsplit, urlunsplit

from canopy.core import connector_runs, conversation, db, observe, records, review_drafts_manage, sql
from canopy.core.vocab import ConnectorRunStatus, PrState, SourceKind
from canopy.loop import slack_replies
from canopy.reviews import review_requests, waiting
from canopy.runs import artifact_feed, drafts, drafts_manage, follow_ups

#: The most tickets a `tracker` source is asked for in one request: canopy's connectors refuse a request of more.
MAX_TICKETS: Final = 1000

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Mapping

    from canopy.core.context import Context
    from canopy.infra import logs


@dataclass(frozen=True)
class Ran:
    """What one run of the connectors did."""

    #: How each source's run ended, by the source's name, in the order they ran.
    observed: Mapping[str, observe.Observed]
    #: The PRs the `vcs` run read whole, which the drafts that wait on them are checked against.
    read: frozenset[str]


def run(ctx: Context, tick_id: int | None, log: logs.TickAdapter, *, dry_run: bool) -> Ran:
    """Run every source that reads, recording each run.

    `tick_id` is the tick running them, or None for the loop's poll between ticks (`poll.run`). In a dry run, the
    `slack` source records no operator message (D036).

    Returns:
        How each source's run ended, and the PRs the `vcs` run read whole.
    """
    observed_by: dict[str, observe.Observed] = {}
    read: frozenset[str] = frozenset()
    for name, source in ctx.config.connect.named().items():
        kind = SourceKind(source.kind)
        match kind:
            case SourceKind.TRACKER:
                request = tracker_request(ctx)
            case SourceKind.VCS:
                request = vcs_request(ctx)
            case SourceKind.ARTIFACTS:
                request = observe.Request(since=artifact_feed.cursor(ctx.conn, name))
            case SourceKind.SLACK:
                request = observe.Request(repo=ctx.repo, operators=source.operators)
            case _:
                assert_never(kind)
        started = db.now()
        try:
            if kind is SourceKind.ARTIFACTS:
                observed = artifact_feed.read(ctx.conn, ctx.config, ctx.runner, source, request, name=name, log=log)
            elif kind is SourceKind.SLACK:
                observed = slack_replies.read(
                    ctx.conn,
                    ctx.config,
                    ctx.runner,
                    source,
                    request,
                    dry_run=dry_run,
                    log=log,
                )
            else:
                observed = observe.observe(ctx.conn, ctx.config, ctx.runner, source, request, log=log)
        except Exception as e:
            # A bug, or a journal constraint the model let through, must not end the tick (DESIGN §30): what the run
            # was recording rolled back with its transaction, so the source keeps its old rows, as a failed run does.
            log.exception("connector's output not recorded", extra={"source": name})
            why = f"its output was not recorded: {type(e).__name__}: {e}"
            observed = observe.Observed(ConnectorRunStatus.FAILED, started, db.now(), missed=why)
        connector_runs.record(ctx.conn, tick_id, name=name, source=source, request=request, observed=observed)
        _note_follow_ups(ctx, kind, request, observed)
        counts = {"recorded": observed.recorded, "refused": observed.refused, "ignored": observed.ignored}
        log.info("connector ran", extra={"source": name, "status": observed.status, **counts})
        observed_by[name] = observed
        # Config allows one source of each kind (`Connect._one_per_kind`), so this is the one `vcs` read.
        if kind is SourceKind.VCS:
            read = observed.whole.prs
    return Ran(observed_by, read)


def _note_follow_ups(ctx: Context, kind: SourceKind, request: observe.Request, observed: observe.Observed) -> None:
    """Count, after a `tracker` read that ended, each follow-up it was asked for and did not read whole (§18)."""
    if kind is SourceKind.TRACKER and observed.status is not ConnectorRunStatus.FAILED:
        follow_ups.note_read(ctx.conn, [t.key for t in request.tickets or ()], observed.whole.tickets)


def tracker_request(ctx: Context) -> observe.Request:
    """What a `tracker` source is asked: the query, and every ticket the state block lists, with its newest comment.

    The newest is the newest the connector recorded, in `observed_comments`: what the overseer mirrored is apart. The
    follow-ups `follow_ups.ask` chooses are asked for too, after them and in the room they leave under `MAX_TICKETS`,
    so what becomes of each is observed (§18); that they were asked for is recorded now. Only a follow-up's state,
    labels, and close are wanted, so each is asked for its comments since now: a connector then reads at most a page
    of them, and prints none.

    Returns:
        The request.
    """
    stopped = conversation.stopped(ctx.conn)
    keys = [t.key for t in db.open_tickets(ctx.conn) if t.key not in stopped]
    commented = (
        records.view(_Commented, "ticket, max(commented_at) AS newest").from_("observed_comments").group_by("ticket")
    )
    newest = {c.ticket: c.newest for c in commented.all(ctx.conn)}
    now = datetime.now(UTC)
    room = MAX_TICKETS - len(keys)
    fates = follow_ups.ask(ctx.conn, now, room=room, skip=frozenset([*keys, *stopped]))
    return observe.Request(
        query=ctx.config.tracker.query,
        tickets=[
            *(observe.AskedTicket(key, newest.get(key)) for key in keys),
            *(observe.AskedTicket(key, db.format_time(now)) for key in fates),
        ],
    )


@dataclass(frozen=True)
class _Commented(records.View):
    """A ticket and when its newest comment the connector recorded was made."""

    ticket: str
    newest: str


def vcs_request(ctx: Context) -> observe.Request:
    """What a `vcs` source is asked: the PRs the journal watches, the map's repositories, and the review query.

    A PR is watched while its unit's ticket is not marked done, merged and closed ones included, while a draft waits
    on a read of it (§29), a review's draft among them (§34), while a requested review's draft waits on the operator
    and no read has seen it merged or closed (§34), and while the reader last saw it open, so no PR's observation stays
    open unread once its ticket is done or forgotten. A PR with the operator's open review request is
    watched too, so its review knows the branch it merges into (§21). The overseer reads no GitHub itself (§39), so
    each PR the review query last found is watched too, which it reviews from the read. A PR that is not a PR's URL
    cannot be read, so it is not asked about.

    Returns:
        The request.
    """
    done = set(records.fetch_values(ctx.conn, str, sql.select("key").from_("tickets").where("done = 1")))
    prs = {
        unit.pr_url
        for key, units in db.all_units(ctx.conn).items()
        if key not in done
        for unit in units
        if unit.pr_url is not None and observe.is_pr_url(unit.pr_url)
    }
    # A publish whose process was killed waits on this read like any post of unknown outcome (§34).
    review_drafts_manage.expire_claims(ctx.conn, ctx.config)
    seen_open = sql.select("url").from_("observed_prs").where("state = ?", PrState.OPEN)
    prs.update(
        drafts.unchecked_prs(ctx.conn),
        drafts_manage.unsettled_prs(ctx.conn),
        review_drafts_manage.unsettled_prs(ctx.conn),
        (pr for pr in waiting.unread_prs(ctx.conn) if observe.is_pr_url(pr)),
        records.fetch_values(ctx.conn, str, seen_open),
        (r.pr_url for r in review_requests.open_requests(ctx.conn) if observe.is_pr_url(r.pr_url)),
    )
    query = ctx.config.review.query.strip()
    if query:
        prs.update(pr for pr in _review_query_found(ctx.conn) if observe.is_pr_url(pr))
    return observe.Request(
        prs=sorted(prs),
        repositories=[
            observe.Repository(repo.name, None if repo.url is None else without_credentials(repo.url))
            for repo in ctx.workspace.repos
        ],
        branch_prefix=ctx.config.trust.branch_prefix,
        review_query=query or None,
    )


def _review_query_found(conn: sqlite3.Connection) -> list[str]:
    """The PRs the review query found on the newest `vcs` run that read it to the end.

    Returns:
        Their URLs; none when no run has.
    """
    found = records.fetch_value(
        conn,
        str,
        sql.select("review_query_result")
        .from_("connector_runs")
        .where("kind = ? AND review_query_result IS NOT NULL", SourceKind.VCS)
        .order_by("id DESC")
        .limit(1),
    )
    return [str(url) for url in json.loads(found)] if found is not None else []


def without_credentials(url: str) -> str:
    """A clone URL with any user and password in an `http(s)` URL dropped: a connector holds its own credentials.

    Returns:
        The URL, its credentials dropped; any other URL, such as an SSH one, unchanged.
    """
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or "@" not in parts.netloc:
        return url
    return urlunsplit(parts._replace(netloc=parts.netloc.rsplit("@", 1)[1]))
