"""The harness decides what needs no judgment (DESIGN §37, ROADMAP M38): its decisions, recorded before the overseer.

Each tick, after the derivation (§30), the harness takes a ticket whole when every row of §7 that holds for it and for
each of its units is one it decides, and none rests on a stale observation. It records the ticket's decision, marked as
its own (`decisions.decider`), and the phase that row names, and the state block names it instead of listing the
ticket. One row it does not decide, anywhere on the ticket, leaves the ticket whole to the overseer, which reads the
derivation's rows beside the observations. So does a ticket that is not a fresh, open candidate, but for one whose
observation the `tracker` source left stale: the overseer reads no tracker where a source does (§39), so the harness
records its `wait`, naming what is old. Where the `vcs` source runs beside it, the overseer reads no GitHub either, so a
candidate with a PR, branches, or an open blocker's PR that source left stale is the harness's `wait` too, and so is one
with a unit's PR no source reads at all, its URL naming no PR, until the operator forgets its work. So does one with a
`merged` row while an item the overseer keeps (`kept_items.KEPT`) is open on it: a part may remain. An item it holds
open on any other ticket the harness takes stands while the overseer is not given the ticket (`attention.current`).

The rows it decides are `ROWS`: those it reads from its own journal alone, which need no measurement (§37, The
evidence gate); `CLOSED`, a ticket the tracker says is closed, which it marks done; `UNLABELED`, an open ticket with
no queue label the query returned, which it skips; and `BLOCKED`, `SEVERAL_BLOCKERS`, and `NOT_STACKING`, a ticket
with no blocker to stack on, which waits; and `UNIT_ROWS`, a ticket whose PRs all hold the same one row, which waits,
or is done where that row is `merged` and no repository is left to change (`_finished`).
A row that rests on what a connector observed joins them only by a PR citing the measurement that shows the derivation
right on it; no switch in config turns one on.

Whatever the overseer records about a ticket the harness decided, through any of its tools, is refused `decided`
(`loop.tools`), and the duties check owes it nothing about one (§6). A cursor the harness moves, past what needs no
handling or what its own run handles (`loop.harness_cursors`), is its decision too, `CURSOR_ACTION`, but decides
nothing about the ticket.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, TypedDict

from canopy.core import connector_runs, conversation, db, kept_items, memory, observe, plans, records, sandboxing
from canopy.core.vocab import Decider, Phase, PrState, RunKind, TicketState
from canopy.loop import attention, done_comments
from canopy.reviews import review_requests
from canopy.runs import remaining_work

if TYPE_CHECKING:
    import sqlite3

    from canopy.core.context import Context
    from canopy.loop.phases import Derived


#: The decision a cursor the harness moved is recorded as (`loop.harness_cursors`): its own, about the ticket, yet no
#: decision of the ticket's.
CURSOR_ACTION: Final = "cursor"


@dataclass(frozen=True)
class Row:
    """A row of §7 the harness decides: what it records for it, and on which tickets."""

    #: What it records, as the overseer's `decide` would.
    action: str
    #: Why, the decision's rationale.
    why: str
    #: Whether only a private ticket's row is read from the journal alone (§22): a public one's is the tracker's.
    private_only: bool = False


#: The rows the harness decides, each read from its own journal alone. `running`: a worker of the ticket is running,
#: in `runs`. `needs_human` on a private ticket: its latest run ended `blocked` and no operator message came after,
#: both in the journal; a public ticket's rests on the tracker's label, which a connector observes.
ROWS: Final[Mapping[Phase, Row]] = {
    Phase.RUNNING: Row("wait", "a worker of it is running"),
    Phase.NEEDS_HUMAN: Row("wait", "its latest run asked the operator, who has not answered", private_only=True),
}
#: The row of a ticket the tracker says is closed, with no worker of it running and none of its units holding a row or
#: stale: marked `done` (§7). Enabled on MEASUREMENTS "2026-11-10: M38, the derivation against the overseer over two
#: weeks": five situations, no disagreement. One with a worker running, or with a unit's PR holding a row or not read
#: fresh, stays the overseer's: none was measured.
CLOSED: Final = Row("done", "the tracker says it is closed")
#: The row `none` of an open ticket with no queue label, not one the operator started, that the tracker query returned:
#: `skip` (§7, §17). Enabled on the same measurement: six situations, no disagreement. One with a worker running, or a
#: unit holding a row or stale, holds a row, and is the overseer's; one the query did not return is let go, unlisted
#: (`phases.let_go`), so neither decides it; and a candidate no row holds for stays the overseer's, its `wait` or `skip`
#: judgment.
UNLABELED: Final = Row("skip", "open, with no queue label")
#: The row `blocked` of a ticket none of whose open blockers has a PR, so there is none to stack on (§10): `wait`, as
#: the overseer records it, naming its blockers, whether or not it needs a plan, since its plan too is dispatched only
#: with a blocker to stack on (§25). Enabled on MEASUREMENTS "2026-12-02: M38, the blocked row": 14 situations, every
#: disagreement ruled. One with an open blocker's PR, open or closed, stays the overseer's: whether to plan or stack on
#: it is judgment, and one closed unmerged wants its `needs_author`.
BLOCKED: Final = Row("wait", "none of its open blockers has a PR to stack on")
#: The row `blocked` of a ticket with more than one open blocker, whatever their PRs: the overseer stacks only on
#: exactly one unresolved blocker (§10), so it could only `wait`. On MEASUREMENTS "2026-12-19: M38, the blocked row
#: with several open blockers", it recorded only that `wait`, and twice failed the tick by leaving it out. One with a
#: blocker's PR closed unmerged stays the overseer's, for its `needs_author`.
SEVERAL_BLOCKERS: Final = Row("wait", "more than one open blocker, so none to stack on")
#: The row `blocked` under `policy.stacking` `never`, which rules out stacking however the blocker's PR looks (§10):
#: `wait` until it lands. One with a blocker's PR closed unmerged stays the overseer's, as above.
NOT_STACKING: Final = Row("wait", "policy.stacking is never, so it waits for its blocker to land")

#: The rows of a unit's PR the harness decides, each on a ticket every unit of which holds that row and no other, with
#: none of its own: the tickets the measurement counts a row over as held alone. A ticket with a unit that holds another
#: row, or none, stays the overseer's, and so does one with a stacked PR, which its blocker's merge gives work no row
#: says (§10, `retarget`), and one that blocks another open ticket, which the overseer stacks on it only where it is
#: listed. So does one whose PR the operator asked to have reviewed (§21). `ci_running`: enabled on MEASUREMENTS
#: "2026-12-22: M38, the rows one alone held": 44 situations, every disagreement about the phase alone. `approved`: on
#: the same measurement, 33 situations, its one other disagreement ruled the overseer's mistake; the harness raises its
#: `ready_to_merge` whoever decides it. `green_unreviewed`: on MEASUREMENTS "2026-12-22: M38, the green row's
#: disagreements", 26 situations, every one but the phase's a review asked of a head already reviewed, ruled the
#: overseer's mistake. A head owed canopy's review holds `review_pending` too, so it stays the overseer's; the harness
#: raises `needs_reviewer` itself. `merged`: on "2026-12-22: M38, the rows one alone held", 31 situations, no
#: disagreement; that measurement could not show one change of a sequence, whose first PR merged while another
#: repository's part is to start (§18), so the harness marks done only a ticket its journal says is finished
#: (`_finished`).
UNIT_ROWS: Final[Mapping[Phase, Row]] = {
    Phase.CI_RUNNING: Row("wait", "its PR's checks are still running"),
    Phase.APPROVED: Row("wait", "a person approved its PR, which waits to be merged"),
    Phase.GREEN_UNREVIEWED: Row("wait", "its PR passes its checks and waits for a person to approve it"),
    Phase.MERGED: Row("done", "every PR of it merged, and no repository is left to change"),
}


@dataclass(frozen=True)
class Decision:
    """A ticket the harness decides this tick: what it records, and the phase it sets."""

    key: str
    #: None where no row of §7 sets one, so its phase stays as it was: a ticket stale, closed, or with no queue label.
    phase: Phase | None
    action: str
    rationale: str
    #: The units `phase` is of, by repository, where the row is one of `UNIT_ROWS`; none where it is the ticket's own.
    repos: Sequence[str] = ()


class Decided(TypedDict):
    """A ticket the harness decided this tick, as the state block names it: its key, action, and why."""

    ticket: str
    action: str
    why: str


def decide(ctx: Context, derived: Iterable[Derived]) -> list[Decision]:
    """Decide each ticket every row of whose derivation is one of `ROWS`, from the tick's derivation `derived`.

    Returns:
        A decision per ticket the harness takes, by key; none for a ticket left to the overseer.
    """
    by_ticket: dict[str, list[Derived]] = {}
    for d in derived:
        by_ticket.setdefault(d.ticket_key, []).append(d)
    merged = any(Phase.MERGED in d.phases for subjects in by_ticket.values() for d in subjects)
    # What the overseer holds open would end with the ticket: whether it is moot is judgment.
    apart = {i.ticket_key for i in attention.current(ctx.conn) if i.reason in kept_items.KEPT} if merged else set()
    queried = frozenset(connector_runs.query_result(ctx.conn))
    blocking = _blocking(ctx.conn, by_ticket)
    found: list[Decision] = []
    for key in sorted(by_ticket):
        subjects = by_ticket[key]
        if key in apart and any(Phase.MERGED in s.phases for s in subjects):
            continue
        decision = _decided(ctx, key, subjects, queried)
        if decision is not None and decision.repos and key in blocking:
            continue
        if decision is not None:
            found.append(decision)
    return found


def record(ctx: Context, tick_id: int, decisions: Iterable[Decision]) -> None:
    """Record the harness's `decisions` in tick `tick_id`, each marked as its own, with its phase, in one transaction.

    A dry run records them too: they are decisions, not actions, and its corpus holds who made each (D036). Only a live
    tick marks a `done` ticket done, and notes the comment it is owed (§46), as only a live tick's `ticket set` does, or
    the first live tick would never see the ticket.
    """
    conn, repo = ctx.conn, ctx.repo
    tick = db.get_tick(conn, tick_id)
    live = tick is not None and not tick.dry_run
    with db.transaction(conn):
        for d in decisions:
            db.touch_ticket(conn, d.key, repo)
            for unit in d.repos:
                db.set_unit(conn, d.key, repo, unit, phase=d.phase)
            if d.phase is not None and not d.repos:
                db.change_ticket(conn, d.key, "phase", d.phase)
            if d.action == CLOSED.action and live:
                db.change_ticket(conn, d.key, "done", 1)
                # A done ticket's notes are invalidated: its work merged or was closed (DESIGN §28, Retention).
                memory.end_ticket_notes(conn, d.key, "ticket done")
                done_comments.note(ctx, d.key)
            db.record_decision(conn, tick_id, d.key, d.action, d.rationale, decider=Decider.HARNESS)


def recorded(conn: sqlite3.Connection, tick_id: int) -> list[records.Decision]:
    """The decisions the harness recorded about tickets in tick `tick_id`: not its attention items, nor cursors moved.

    Returns:
        Them, in the order they were recorded.
    """
    return (
        records.select(records.Decision)
        .where("tick_id = ? AND decider = ? AND ticket_key IS NOT NULL", tick_id, Decider.HARNESS)
        .where("action NOT LIKE ? AND action != ?", f"{attention.ACTION_PREFIX}%", CURSOR_ACTION)
        .order_by("id")
        .all(conn)
    )


def decided(conn: sqlite3.Connection, tick_id: int, key: str) -> bool:
    """Whether the harness decided ticket `key` in tick `tick_id`.

    Returns:
        True when it recorded a decision about it there, not counting an attention item.
    """
    return any(d.ticket_key == key for d in recorded(conn, tick_id))


def section(decisions: Iterable[records.Decision]) -> list[Decided]:
    """The state block's `harness`: each ticket the harness decided, so the overseer leaves it out (DESIGN §37).

    Returns:
        One entry per decision, in the order they were recorded.
    """
    return [{"ticket": str(d.ticket_key), "action": d.action, "why": d.rationale} for d in decisions]


def _decided(
    ctx: Context,
    key: str,
    subjects: Sequence[Derived],
    queried: AbstractSet[str],
) -> Decision | None:
    """The harness's decision about ticket `key`, from its derived `subjects`: its own row first, then its units'.

    `queried` is what the tracker query last returned.

    Returns:
        The decision, or None when the ticket is left to the overseer.
    """
    conn = ctx.conn
    own = subjects[0]
    stale = _stale(subjects)
    if stale is not None:
        # The ticket waits for a read that is whole, and the source that left it stale has raised `connector_failed`
        # (§30). One marked done, which the query still finds, is owed nothing (§7).
        ticket = db.get_ticket(conn, key)
        if ticket is not None and ticket.done:
            return None
        what, source = stale
        if source is None:
            why = f"unobserved: {what}; no source reads it, so it waits until the operator forgets the ticket's work"
        else:
            why = f"stale: {what}; it waits for the {source} source to read it again"
        return Decision(key, None, "wait", why)
    if own.repo is None and own.stale is None and not own.candidate:
        return _closed(conn, key, subjects) if own.closed else _unlabeled(key, subjects, queried)
    if own.repo is not None or own.stale is not None:
        return None
    return _rowed(ctx, key, subjects) if own.phases else _of_units(ctx, key, subjects[1:])


def _rowed(ctx: Context, key: str, subjects: Sequence[Derived]) -> Decision | None:
    """The harness's decision about ticket `key`, fresh and a candidate, from the rows that held for its `subjects`.

    Returns:
        The decision its own row names, or None when the ticket is left to the overseer: a row of it or a unit's is not
        one the harness decides.
    """
    own = subjects[0]
    private = conversation.is_started(conversation.start_of(ctx.conn, key))
    if not all(_takes(s, private=private) for s in subjects[1:]):
        return None
    if tuple(own.phases) == (Phase.BLOCKED,):
        return _blocked(ctx, key)
    if not _takes(own, private=private):
        return None
    phase = own.phases[0]
    row = ROWS[phase]
    return Decision(key, phase, row.action, f"{phase}: {row.why}")


def _of_units(ctx: Context, key: str, units: Sequence[Derived]) -> Decision | None:
    """The harness's decision about ticket `key`, fresh and a candidate, no row of whose own holds, from its `units`'.

    Returns:
        The decision of the one row of `UNIT_ROWS` every unit holds, or None when the ticket is left to the overseer:
        its units hold different rows, more than one, or none, one is stale, or one's PR is stacked, or is one the
        operator asked to have reviewed, or all merged and a repository may be left to change.
    """
    held = {tuple(u.phases) for u in units}
    if len(held) != 1 or any(u.stale is not None for u in units):
        return None
    [phases] = held
    if len(phases) != 1 or phases[0] not in UNIT_ROWS or _stacked(ctx, key) or _asked(ctx.conn, key):
        return None
    phase = phases[0]
    row = UNIT_ROWS[phase]
    repos = tuple(u.repo for u in units if u.repo is not None)
    if phase is Phase.MERGED and not _finished(ctx, key, repos):
        return None
    return Decision(key, phase, row.action, f"{phase}: {row.why}", repos)


def _finished(ctx: Context, key: str, merged: Collection[str]) -> bool:
    """Whether ticket `key`, whose units are the repositories `merged` and all merged, has no other part to come (§18).

    The journal tells a finished ticket from the first change of a sequence by the repositories the work covers. With no
    plan, only every repository of the workspace is sure to hold them. A ticket with a plan covers those the overseer
    dispatched any of its plans over, which it is to name whole; where one plan could not name them all as the workspace
    is now (`_plans_reach`), only every repository will do. What the plan's text says of a repository it was not
    dispatched over is not read, nor what the workspace was when it was made. A run that named work it left
    (`remaining`), answered since or not, says there is more, and so may a plan that is not the one the work followed,
    whole, for the ticket as it reads now (`_followed`): what became of it is judgment.

    Returns:
        True when each repository the work covers is in `merged`, and nothing says work remains.
    """
    conn = ctx.conn
    if remaining_work.named(conn, key):
        return False
    everywhere = {r.name for r in ctx.workspace.repos}
    ticket = db.get_ticket(conn, key)
    since = (ticket.forgotten_run_id or 0) if ticket is not None else 0
    made = [p for p in plans.history(conn, key) if p.run_id > since]
    current = plans.current(conn, key)
    if any(p.approved_split for p in made) or _approved_late(conn, key, made):
        return False
    if current is not None and not _followed(ctx, current):
        return False
    if current is None or not _plans_reach(ctx):
        return bool(everywhere) and everywhere <= set(merged)
    covered = {s.repo for slots in db.all_run_slots(conn, [p.run_id for p in made]).values() for s in slots}
    return bool(covered) and covered <= set(merged)


def _followed(ctx: Context, plan: records.Plan) -> bool:
    """Whether the ticket's current `plan` is the one its work followed, and is still of the ticket as it reads now.

    Returns:
        False for a plan that waits, and one whose file or whose ticket's text changed since its approval.
    """
    return plans.approved_text(ctx.state_dir, plan) is not None and not plans.ticket_changed(ctx.conn, plan)


def _approved_late(conn: sqlite3.Connection, key: str, made: Iterable[records.Plan]) -> bool:
    """Whether one of ticket `key`'s plans `made`, replaced since or not, was approved with no `implement` after it.

    Returns:
        True for one approved again whole after its first part was done, say, which the journal keeps no other sign of.
    """
    approved = [p.approved_at for p in made if p.approved_at is not None]
    [work] = (
        records.select(records.Run)
        .where("ticket_key = ? AND kind = ?", key, RunKind.IMPLEMENT)
        .order_by("id DESC")
        .limit(1)
        .all(conn)
    ) or [None]
    return any(work is None or at > work.started_at for at in approved)


def _plans_reach(ctx: Context) -> bool:
    """Whether one plan could now be dispatched over every repository of the workspace (`dispatch`, §18, §24).

    Returns:
        False when one has no clone, or some are sandboxed and some not: a plan then leaves out what it could not name.
    """
    repos = ctx.workspace.repos
    return all(r.cloned for r in repos) and sandboxing.mixed(ctx.config.runtime, [r.name for r in repos]) is None


def _blocking(conn: sqlite3.Connection, keys: Collection[str]) -> frozenset[str]:
    """The tickets that block one of the open tickets `keys`, as the tracker last said.

    Returns:
        Their keys.
    """
    seen = records.select(records.ObservedTicket).where_in("key", keys).all(conn) if keys else []
    return frozenset(b for t in seen if t.state is TicketState.OPEN for b in observe.blockers_of(t))


def _stacked(ctx: Context, key: str) -> bool:
    """Whether a PR of ticket `key`'s units targets one of the loop's own branches, a blocker's (§10), or may.

    Returns:
        True for one whose base is under `trust.branch_prefix`, or whose base no source said.
    """
    urls = [u.pr_url for u in db.units(ctx.conn, key) if u.pr_url is not None]
    prs = records.select(records.ObservedPr).where_in("url", urls).all(ctx.conn) if urls else []
    prefix = ctx.config.trust.branch_prefix
    return any(pr.base_ref is None or pr.base_ref.startswith(prefix) for pr in prs)


def _asked(conn: sqlite3.Connection, key: str) -> bool:
    """Whether the operator's request for a review of one of ticket `key`'s PRs is open, which the overseer answers.

    Returns:
        True for one asked before the PR was the ticket's: a request on one of the loop's own PRs is refused (§21).
    """
    urls = [u.pr_url for u in db.units(conn, key) if u.pr_url is not None]
    return any(review_requests.open_request(conn, url) is not None for url in urls)


def _closed(conn: sqlite3.Connection, key: str, subjects: Sequence[Derived]) -> Decision | None:
    """The harness's `done` for ticket `key`, which the tracker says is closed, as `CLOSED` takes it.

    Returns:
        The decision, or None when it is left to the overseer: a worker of it is running, which the derivation of a
        closed ticket does not show, or one of its units holds a row or is stale.
    """
    if any(s.phases or s.stale is not None for s in subjects) or db.running_run_of(conn, key) is not None:
        return None
    ticket = db.get_ticket(conn, key)
    if ticket is not None and ticket.done:
        return None
    return Decision(key, None, CLOSED.action, f"closed: {CLOSED.why}")


def _unlabeled(key: str, subjects: Sequence[Derived], queried: AbstractSet[str]) -> Decision | None:
    """The harness's `skip` for ticket `key`, open and no candidate, as `UNLABELED` takes it.

    Returns:
        The decision, or None when it is left to the overseer, a row holding for it or a unit stale, or to no one, the
        query not having returned it.
    """
    if key not in queried or any(s.phases or s.stale is not None for s in subjects):
        return None
    return Decision(key, None, UNLABELED.action, f"not_labeled: {UNLABELED.why}")


def _blocked(ctx: Context, key: str) -> Decision | None:
    """The harness's `wait` for ticket `key`, which only `blocked` holds for, with no blocker it could stack on.

    That is `BLOCKED`, no open blocker with a PR; `SEVERAL_BLOCKERS`, more than one open blocker; or `NOT_STACKING`,
    `policy.stacking` `never`. The derivation found each blocker observed fresh, so each is read here as it was then.

    Returns:
        The decision, or None when it is left to the overseer: exactly one open blocker has a PR, which it may plan and
        stack on, or a blocker's PR closed unmerged, which wants its `needs_author` (§10, §25).
    """
    conn = ctx.conn
    seen = records.select(records.ObservedTicket).where("key = ?", key).one(conn)
    if seen is None:
        return None
    open_blockers = [
        b
        for b in observe.blockers_of(seen)
        if (blocker := records.select(records.ObservedTicket).where("key = ?", b).one(conn)) is not None
        and blocker.state is TicketState.OPEN
    ]
    if not open_blockers:
        return None
    # A URL that names no PR is never observed, so nothing could be stacked on it, as the derivation reads it (§30).
    prs = [
        u.pr_url
        for b in open_blockers
        for u in db.units(conn, b)
        if u.pr_url is not None and observe.is_pr_url(u.pr_url)
    ]
    if not prs:
        row = BLOCKED
    elif any(_closed_unmerged(conn, url) for url in prs):
        return None
    elif len(open_blockers) > 1:
        row = SEVERAL_BLOCKERS
    elif ctx.config.policy.stacking == "never":
        row = NOT_STACKING
    else:
        return None
    blockers = ", ".join(open_blockers)
    return Decision(key, Phase.BLOCKED, row.action, f"blocked_by: {blockers}; {row.why}")


def _closed_unmerged(conn: sqlite3.Connection, url: str) -> bool:
    """Whether the PR at `url` was last read closed without merging, so its ticket never lands (§10).

    Returns:
        True for a PR observed `closed`; False for one open, merged, or not observed.
    """
    pr = records.select(records.ObservedPr).where("url = ?", url).one(conn)
    return pr is not None and pr.state is PrState.CLOSED


def _stale(subjects: Sequence[Derived]) -> tuple[str, str | None] | None:
    """What a ticket's decision rests on that a source left stale, or none reads, where the overseer reads it no longer.

    The overseer reads no tracker where a `tracker` source does, nor GitHub where the `vcs` source runs beside it
    (§39). The ticket's own observation is the `tracker` source's; on a candidate fresh, or stale only by what the
    `vcs` source reads, the first subject that source left stale, or that no source reads, is its. A closed or
    unlabeled ticket is decided without its PRs.

    Returns:
        What is stale, and the kind of source that left it so, None for what no source reads; None when nothing is.
    """
    own = subjects[0]
    if own.repo is None and own.stale is not None and own.stale_tracker:
        return own.stale, "tracker"
    if not (own.stale_vcs or (own.stale is None and own.candidate is True and not own.closed)):
        return None
    waited = (s for s in subjects if s.stale is not None and (s.stale_vcs or s.unobserved))
    return next(((str(s.stale), None if s.unobserved else "vcs") for s in waited), None)


def _takes(subject: Derived, *, private: bool) -> bool:
    """Whether every row that held for `subject` is one the harness decides, on a ticket `private` or not.

    Returns:
        False for a stale subject, or one with a row not in `ROWS`.
    """
    if subject.stale is not None:
        return False
    return all(p in ROWS and (private or not ROWS[p].private_only) for p in subject.phases)
