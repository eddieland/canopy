"""Each tick's run of the connectors (DESIGN §30, §6 step 3): the `tracker`, `vcs`, `artifacts`, and `slack` sources.

Each source is asked what the journal watches of its kind, and what it read whole replaces what the journal held; the
`artifacts` source is asked for its store's comment feed past its cursor, and moves it on (§38). A source that fails,
or whose output cannot be recorded, keeps its previous observations, and the tick goes on. The `vcs` run is also §29's
reconcile read, so the drafts it covers are checked after it. The `artifacts` source is in shadow: what it reads
reaches no conversation, state block, or dispatch. The `slack` source is not: a listed operator's reply in the Slack
sink's thread is their message, as `canopy reply` records one (§22, `slack_replies`), except in a dry run.

The sources' connectors run side by side, so a tick's read takes as long as its slowest source, not their sum; what
each printed is recorded on the tick's own thread, in config's order, as it was when they ran one after another.

A tick can take a whole recent poll's read when it covers everything the tick would ask (DESIGN §6). The poll
publishes its completion only after every source and draft check finishes. The tick records the source runs it took
together. The claims check still holds each observation to its age (§35), and a draft recorded after the poll waits
for the next read (§29).
"""

from __future__ import annotations

import contextvars
import json
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Final, assert_never
from urllib.parse import urlsplit, urlunsplit

from canopy.core import connector_runs, conversation, db, epics, observe, plans, records, review_drafts_manage, sql
from canopy.core.vocab import ConnectorRunStatus, PrState, SourceKind
from canopy.infra import logs
from canopy.loop import slack_replies
from canopy.reviews import review_requests, waiting
from canopy.runs import artifact_feed, drafts, drafts_manage, epic_runs, follow_ups

#: The most tickets a `tracker` source is asked for in one request: canopy's connectors refuse a request of more.
MAX_TICKETS: Final = 1000
#: The completion marker for the most recent poll, read and replaced under the tick lock.
COMPLETED_POLL: Final = "completed-poll.json"

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Mapping, Sequence

    from canopy.core.config import Source
    from canopy.core.context import Context


@dataclass(frozen=True)
class Ran:
    """What one run of the connectors did."""

    #: How each source's run ended, by the source's name, in the order they ran.
    observed: Mapping[str, observe.Observed]
    #: The PRs the `vcs` run read whole, which the drafts that wait on them are checked against; none when the tick
    #: took a poll's read, whose drafts that poll checked.
    read: frozenset[str]
    #: The sources whose run a tick took from the loop's poll, each the id of that poll's run, by the source's name.
    reused: Mapping[str, int] = field(default_factory=dict[str, int])
    #: The connector run ids written by this read, by source.
    recorded: Mapping[str, int] = field(default_factory=dict[str, int])


def discard_poll(ctx: Context) -> None:
    """Invalidate the previous poll before changing any observations, while holding the tick lock."""
    (ctx.state_dir / COMPLETED_POLL).unlink(missing_ok=True)


def complete_poll(ctx: Context, ran: Ran, *, dry_run: bool) -> None:
    """Publish the current poll only after its reads and draft checks completed, while holding the tick lock."""
    if not ran.recorded or any(o.status is not ConnectorRunStatus.OK or not o.exited_ok for o in ran.observed.values()):
        return
    path = ctx.state_dir / COMPLETED_POLL
    pending = path.with_suffix(".pending")
    payload = {"dry_run": dry_run, "runs": dict(ran.recorded)}
    logs.write_private(pending, json.dumps(payload))
    pending.replace(path)


def run(ctx: Context, tick_id: int | None, log: logs.TickAdapter, *, dry_run: bool) -> Ran:
    """Run every source that reads, side by side, recording each run in config's order.

    Each source's request is built first, then every connector runs at once, each on a thread of its own: a run is an
    external process and touches no journal. What each printed is recorded on this thread, the journal's, in config's
    order, each as soon as it and those before it have ended, so the tick waits for the slowest read, not their sum.
    `tick_id` is the tick running them, or None for the loop's poll between ticks (`poll.run`). A tick can take a
    whole recent poll instead (`_reused`). In a dry run, the `slack` source records no operator
    message (D036).

    Returns:
        How each source's run ended, the PRs the `vcs` run read whole, and the polls the tick took.
    """
    # No request reads what another source's run records: the `vcs` one reads units, drafts, PRs, and review requests,
    # and the `tracker` run records tickets' observations, comments, and follow-ups.
    now = datetime.now(UTC)
    held: dict[str, observe.Observed] = {}
    asked: list[_Asked] = []
    for name, source in ctx.config.connect.named().items():
        kind = SourceKind(source.kind)
        skipped = observe.rate_limit_skip(ctx.conn, kind, name)
        if skipped is not None:
            held[name] = skipped
        asked.append(_Asked(name, source, kind, _request(ctx, name, source, now, held=skipped is not None)))
    if tick_id is not None:
        reused = dict[str, int]() if held else _reused(ctx, tick_id, asked, log, dry_run=dry_run)
        discard_poll(ctx)
        if reused:
            return Ran({}, frozenset(), reused)
    observed_by: dict[str, observe.Observed] = {}
    recorded: dict[str, int] = {}
    read: frozenset[str] = frozenset()
    with ThreadPoolExecutor(max_workers=max(1, len(asked)), thread_name_prefix="canopy-source") as pool:
        # Each thread runs in a copy of this one's context, so its process's span is the tick's step's child.
        printing: list[tuple[_Asked, str, Future[observe.Printed | observe.Observed] | observe.Observed]] = []
        for a in asked:
            started = db.now()
            skipped = held.get(a.name)
            printed = (
                skipped
                if skipped is not None
                else pool.submit(
                    contextvars.copy_context().run,
                    observe.run,
                    ctx.runner,
                    a.source,
                    a.request,
                    log=log,
                )
            )
            printing.append((a, started, printed))
        for a, started, printed in printing:
            observed = _recorded(ctx, a, printed, started, log, dry_run=dry_run)
            recorded[a.name] = connector_runs.record(
                ctx.conn,
                tick_id,
                name=a.name,
                source=a.source,
                request=a.request,
                observed=observed,
            )
            _note_follow_ups(ctx, a.kind, a.request, observed)
            _keep_tracker_epics(ctx, observed, log)
            counts = {"recorded": observed.recorded, "refused": observed.refused, "ignored": observed.ignored}
            log.info("connector ran", extra={"source": a.name, "status": observed.status, **counts})
            observed_by[a.name] = observed
            # Config allows one source of each kind (`Connect._one_per_kind`), so this is the one `vcs` read.
            if a.kind is SourceKind.VCS:
                read = observed.whole.prs
    return Ran(observed_by, read, recorded=recorded)


@dataclass(frozen=True)
class _Asked:
    """A source the tick runs, and what it asks it."""

    name: str
    source: Source
    kind: SourceKind
    request: observe.Request


def _reused(
    ctx: Context,
    tick_id: int,
    asked: Sequence[_Asked],
    log: logs.TickAdapter,
    *,
    dry_run: bool,
) -> dict[str, int]:
    """Take one whole completed poll, with each source's original observations, or read every source again.

    Returns:
        The id of each connector run taken, by source name, or an empty mapping.
    """
    bound = ctx.config.connect.reuse_poll_seconds
    if bound == 0:
        return {}
    ids = _completed_poll(ctx, dry_run=dry_run)
    if not ids or set(ids) != {a.name for a in asked}:
        return {}
    found: list[records.ConnectorRun] = []
    for a in asked:
        newest = (
            records.select(records.ConnectorRun).where("source = ?", a.name).order_by("id DESC").limit(1).one(ctx.conn)
        )
        if newest is None or newest.id != ids[a.name] or not _stands_for(newest, a):
            return {}
        found.append(newest)
    # Bound the age of the completed read, including any time spent checking drafts before it was published.
    ended = max(db.parse_time(r.ended_at) for r in found)
    age = datetime.now(UTC) - ended
    if not timedelta() <= age <= timedelta(seconds=bound):
        return {}
    # Ticks and polls share one lock. This write keeps the audit whole if the tick dies here.
    reused = {r.source: r.id for r in found}
    records.update(records.ConnectorRun).set(reused_by=tick_id).where("{}", sql.in_("id", reused.values())).run(
        ctx.conn,
    )
    log.info("took a whole poll's read", extra={"connector_runs": reused, "poll_read_ended_at": db.format_time(ended)})
    return reused


def _completed_poll(ctx: Context, *, dry_run: bool) -> dict[str, int]:
    """Read the latest poll's completion marker.

    Returns:
        Its connector run ids by source, or an empty mapping if the marker is absent, invalid, or for another mode.
    """
    try:
        mark = json.loads((ctx.state_dir / COMPLETED_POLL).read_text())
        ids: dict[str, int] = mark["runs"]
        return ids if mark["dry_run"] is dry_run and isinstance(ids, dict) else {}
    except (OSError, KeyError, TypeError, ValueError):
        return {}


def _stands_for(run: records.ConnectorRun, asked: _Asked) -> bool:
    """Whether `run` is an untaken poll read that read everything and covers `asked`'s request.

    Returns:
        True when a tick may take its read for `asked`'s source.
    """
    poll = run.tick_id is None and run.reused_by is None and run.kind is asked.kind
    return poll and run.status is ConnectorRunStatus.OK and _covers(json.loads(run.request), asked.request.to_json())


def _covers(polled: Mapping[str, Any], asked: Mapping[str, Any]) -> bool:
    """Whether a poll asked `polled`, as its run recorded it, read all a tick's `asked` would, both as `to_json` makes.

    Each value asked must be one the poll asked: the same query, review query, branch prefix, and workspace; every
    PR, repository, operator, and ticket among the poll's; each ticket's comments since no later than the tick asks;
    and an `artifacts` feed from no later a cursor.

    Returns:
        True when the poll's read stands for the tick's.
    """
    return all(key in polled and _value_covers(key, polled[key], value) for key, value in asked.items())


def _value_covers(key: str, polled: Any, asked: Any) -> bool:  # noqa: ANN401 - a request's JSON value, by its key
    """Whether `polled`, the poll's value of request key `key`, asked for all that `asked`, the tick's, does.

    Returns:
        True when it does.
    """
    match key:
        case "prs" | "operators":
            return set(asked) <= set(polled)
        case "repositories":
            return {json.dumps(r, sort_keys=True) for r in asked} <= {json.dumps(r, sort_keys=True) for r in polled}
        case "tickets":
            since = {t["key"]: t.get("comments_since") for t in polled}
            return all(t["key"] in since and _no_later(since[t["key"]], t.get("comments_since")) for t in asked)
        case "since":
            return polled <= asked
        case _:
            return polled == asked


def _no_later(polled: str | None, asked: str | None) -> bool:
    """Whether comments read since `polled` include all those since `asked`: None is every comment.

    Returns:
        True when they do; False when either time cannot be read.
    """
    if polled is None or polled == asked:
        return True
    if asked is None:
        return False
    try:
        return db.parse_time(polled) <= db.parse_time(asked)
    except ValueError:
        return False


def _request(ctx: Context, name: str, source: Source, now: datetime, *, held: bool) -> observe.Request:
    """What source `name` is asked, by its kind.

    Returns:
        The request.
    """
    kind = SourceKind(source.kind)
    match kind:
        case SourceKind.TRACKER:
            return tracker_request(ctx, held=held)
        case SourceKind.VCS:
            return vcs_request(ctx, now=now)
        case SourceKind.ARTIFACTS:
            return observe.Request(since=artifact_feed.cursor(ctx.conn, name))
        case SourceKind.SLACK:
            return observe.Request(repo=ctx.repo, operators=source.operators)
        case _:
            assert_never(kind)


def _recorded(
    ctx: Context,
    asked: _Asked,
    printed: Future[observe.Printed | observe.Observed] | observe.Observed,
    started: str,
    log: logs.TickAdapter,
    *,
    dry_run: bool,
) -> observe.Observed:
    """Wait for `asked`'s connector to end, `printed`, and record what it printed by its source's kind.

    Returns:
        How its run ended: `failed`, from `started`, when running it or recording its output raised.
    """
    if isinstance(printed, observe.Observed):
        return printed
    try:
        ran = printed.result()
        match asked.kind:
            case SourceKind.ARTIFACTS:
                observed = artifact_feed.recorded(ctx.conn, ctx.config, asked.request, ran, name=asked.name, log=log)
            case SourceKind.SLACK:
                observed = slack_replies.recorded(ctx.conn, ctx.config, asked.source, ran, dry_run=dry_run, log=log)
            case SourceKind.TRACKER | SourceKind.VCS:
                observed = observe.recorded(
                    ctx.conn,
                    ctx.config,
                    asked.source,
                    asked.request,
                    ran,
                    log=log,
                    name=asked.name,
                )
            case _:
                assert_never(asked.kind)
        return replace(observed, exited_ok=ran.exited_ok) if isinstance(ran, observe.Printed) else observed
    except Exception as e:
        # A bug, or a journal constraint the model let through, must not end the tick (DESIGN §30): what the run
        # was recording rolled back with its transaction, so the source keeps its old rows, as a failed run does.
        log.exception("connector's output not recorded", extra={"source": asked.name})
        why = f"its output was not recorded: {type(e).__name__}: {e}"
        return observe.Observed(ConnectorRunStatus.FAILED, started, db.now(), missed=why)


def _note_follow_ups(ctx: Context, kind: SourceKind, request: observe.Request, observed: observe.Observed) -> None:
    """Count, after a `tracker` read that ended, each follow-up it was asked for and did not read whole (§18)."""
    if (
        kind is SourceKind.TRACKER
        and observed.rate_limit_until is None
        and observed.status is not ConnectorRunStatus.FAILED
    ):
        follow_ups.note_read(ctx.conn, [t.key for t in request.tickets or ()], observed.whole.tickets)


def _keep_tracker_epics(ctx: Context, observed: observe.Observed, log: logs.TickAdapter) -> None:
    """Keep the text of each tracker epic a `tracker` read was asked for, for its epics' plan runs (DESIGN §43).

    One that cannot be kept is logged, and never ends the tick: the planner is told canopy could not read it.
    """
    for key, text in observed.texts.items():
        try:
            epics.keep_tracker_epic(ctx.conn, ctx.state_dir, key, text.title, text.body)
        except (plans.PlanFileError, OSError) as e:
            log.warning("tracker epic's text not kept", extra={"ticket": key, "error": str(e)})


def tracker_request(ctx: Context, *, held: bool = False) -> observe.Request:
    """What a `tracker` source is asked: the query, and every ticket the state block lists, with its newest comment.

    The newest is the newest the connector recorded, in `observed_comments`: what the overseer mirrored is apart. The
    follow-ups `follow_ups.ask` chooses are asked for too, after them and in the room they leave under `MAX_TICKETS`,
    so what becomes of each is observed (§18); that they were asked for is recorded now. Only a follow-up's state,
    labels, and close are wanted, so each is asked for its comments since now: a connector then reads at most a page
    of them, and prints none. So is the tracker epic of each epic due a plan run (§43), whose text the run then reads.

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
    due = epic_runs.due(ctx.conn, ctx.config.policy.max_plan_attempts)
    named = {epic.tracker_epic for epic in due if epic.tracker_epic is not None}
    tracked = sorted(named - set(keys))[: max(0, MAX_TICKETS - len(keys))]
    room = MAX_TICKETS - len(keys) - len(tracked)
    fates: list[str] = (
        [] if held else follow_ups.ask(ctx.conn, now, room=room, skip=frozenset([*keys, *stopped, *tracked]))
    )
    return observe.Request(
        query=ctx.config.tracker.query,
        tickets=[
            *(observe.AskedTicket(key, newest.get(key)) for key in keys),
            *(observe.AskedTicket(key, db.format_time(now)) for key in (*tracked, *fates)),
        ],
        whole_texts=frozenset(named),
    )


@dataclass(frozen=True)
class _Commented(records.View):
    """A ticket and when its newest comment the connector recorded was made."""

    ticket: str
    newest: str


def vcs_request(ctx: Context, *, now: datetime | None = None) -> observe.Request:
    """What a `vcs` source is asked: the PRs the journal watches, the map's repositories, and the review query.

    A PR is watched while its unit's ticket is not marked done and its terminal grace period has not passed,
    while a dispatch waits on a fresh read of a terminal PR's state, while a draft waits on a read of it (§29),
    a review's draft among them (§34),
    while a requested review's draft waits on the operator
    and no read has seen it merged or closed (§34), and while the reader last saw it open, so no PR's observation stays
    open unread once its ticket is done or forgotten. A PR with the operator's open review request is
    watched too, so its review knows the branch it merges into (§21). The overseer reads no GitHub itself (§39), so
    each PR the review query last found is watched too, which it reviews from the read. A PR that is not a PR's URL
    cannot be read, so it is not asked about. With `review.watch`, its search is asked too, whose PRs are read as
    facts alone (DESIGN §21).

    Returns:
        The request.
    """
    done = set(records.fetch_values(ctx.conn, str, sql.select("key").from_("tickets").where("done = 1")))
    now = now or datetime.now(UTC)
    cutoff = db.format_time(now - observe.TERMINAL_PR_GRACE)
    expired = set(
        records.fetch_values(
            ctx.conn,
            str,
            sql.select("url")
            .from_("observed_prs")
            .where("state IN (?, ?) AND terminal_observed_at <= ?", PrState.MERGED, PrState.CLOSED, cutoff),
        ),
    )
    prs = {
        unit.pr_url
        for key, units in db.all_units(ctx.conn).items()
        if key not in done
        for unit in units
        if unit.pr_url is not None and unit.pr_url not in expired and observe.is_pr_url(unit.pr_url)
    }
    # A publish whose process was killed waits on this read like any post of unknown outcome (§34).
    review_drafts_manage.expire_claims(ctx.conn, ctx.config)
    due = (
        sql.select("url")
        .from_("observed_prs")
        .where(
            "state = ? OR terminal_retry_until > ?",
            PrState.OPEN,
            db.format_time(now),
        )
    )
    prs.update(
        drafts.unchecked_prs(ctx.conn),
        drafts_manage.unsettled_prs(ctx.conn),
        review_drafts_manage.unsettled_prs(ctx.conn),
        (pr for pr in waiting.unread_prs(ctx.conn) if observe.is_pr_url(pr)),
        records.fetch_values(ctx.conn, str, due),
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
        watch=None if ctx.config.review.watch is None else ctx.config.review.watch.query,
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
