"""The harness repeats the overseer's `wait` on a ticket nothing changed on, on a tick a change woke (issue #2709).

Most of what the overseer decides is the `wait` it recorded a tick before, on a ticket nothing has changed on. To tell
such a ticket from one that changed, each live tick that closes `ok` keeps, for each ticket its overseer waited on, a
digest of what the state block showed of it, and of what a wait can hang on besides (`remember`). Two ticks whose
digests of a ticket are the same put the same question to the overseer, so on a tick a change woke the harness records
the wait again and lists the overseer the rest (`decide`). It repeats only the overseer's own wait, no longer than
`loop.idle_max_minutes` after it, and starts nothing. A tick no change woke, the timer's among them, lists everything:
it is the overseer's second look at what it waited on (DESIGN §6). Whatever is in doubt is listed too.

A digest holds the ticket's part of the block, as a run given it alone would read it (`state.subject_part`), and the
same part of each ticket it waits on; what the whole block says of the workspace, the policy, and the notices; whether
a worker and a review are free to start, and a slot in each repository, whoever holds them; the runs the operator
granted it; and the settings and the definitions the overseer runs under. It leaves out only when each thing was read,
which every tick changes. A ticket the block shows something stale of, whose blocker it does not show, or whose PR no
check has reported on has none: what it waits on is not all there to compare. Nor has one whose closed blocker's PR has
not merged under `policy.stacking` `never`: it waits for that merge (DESIGN §10), and the block shows no PR of a closed
ticket.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Final, assert_never, cast

from canopy.core import db, definitions, observe, pool, recorded_runs, records, review_runs, sql
from canopy.core.items import ACTION_PREFIX
from canopy.core.vocab import Decider, PrState, RunStatus, TicketState
from canopy.loop import harness_reviews, pacing
from canopy.loop.state import SUBJECT_KEYS, subject_part
from canopy.runs import check_ins, epic_runs, policy

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Iterable
    from collections.abc import Set as AbstractSet

    from canopy.core.context import Context
    from canopy.loop.observations import TicketObservation
    from canopy.loop.state import OverseerState
    from canopy.loop.tick import WokenBy

#: The keys of the block that no digest holds, at any depth: when a thing was last read or seen, which moves with every
#: read of the same thing, and the day's count of reviews, which `Room` holds as whether one more may start.
_MOVING: Final = frozenset({"observed_at", "last_seen_at", "started_last_24h"})
#: The keys of the whole block that name the tick, not the world.
_OF_THE_TICK: Final = frozenset({"tick_id", "now", "dry_run"})
#: The overseer's decision this keeps, and repeats.
_WAIT: Final = "wait"
#: How the reason of a wait the harness repeats starts.
_UNCHANGED: Final = "unchanged: "
#: How the decision that a run asked for did not start begins, before the guard that turned it down.
_REFUSED: Final = "refused:"


@dataclass(frozen=True)
class Room:
    """Whether there is room to start something, each as a yes or no: how much is free changes no wait."""

    #: Whether a worker is free, past those the harness's own dispatches to come hold, and no outage of the agent's
    #: runtime holds every dispatch (`policy.outage`).
    worker: bool
    #: Whether a review run is, within the day's limit too.
    review: bool
    #: The repositories whose pool has a slot free.
    slots: AbstractSet[str]


@dataclass(frozen=True)
class Shown:
    """What a tick's state block showed, before its overseer ran."""

    #: Each listed ticket's digest, by key; none for one whose wait may hang on what the block does not show.
    digests: Mapping[str, str]
    #: The tickets each of those waits on, whose part its digest holds too.
    waits_on: Mapping[str, AbstractSet[str]]
    room: Room
    #: When the room was read, a time as the journal writes it.
    read_at: str


def shown(ctx: Context, tick_id: int, state: OverseerState) -> Shown:
    """Digest each ticket that tick `tick_id`'s block `state` lists.

    Args:
        ctx: The tick's context.
        tick_id: The tick, whose settings and harness's dispatches to come the digests hold.
        state: The block's JSON, as built, before any ticket is left out of it as carried.

    Returns:
        Their digests, and the room there was.
    """
    to_come = state.get("dispatches_to_come")
    read_at = db.now()
    room = room_now(
        ctx,
        workers=to_come["holds_workers"] if to_come is not None else 0,
        reviews=harness_reviews.holds(ctx, tick_id),
    )
    tick = db.get_tick(ctx.conn, tick_id)
    everywhere: dict[str, object] = {
        "block": {k: v for k, v in state.items() if k not in SUBJECT_KEYS | _OF_THE_TICK | {"repositories"}},
        # Which slots are leased changes with every run. Whether one is free is all a wait hangs on, in any repository:
        # a ticket with a unit in one may be waiting to start in another.
        "repositories": [{k: v for k, v in r.items() if k != "leased_slots"} for r in state["repositories"]],
        "slots": _slots_free(ctx, state, room),
        "config": tick.config_digest if tick is not None else None,
        "definitions": definitions.digest(ctx.config),
        "worker": room.worker,
        "review": room.review,
    }
    parts = _Parts(state, ctx.config.trust.branch_prefix, _unlanded(ctx))
    grants = policy.grants(ctx.conn)
    planned = policy.ticket_grants(ctx.conn, policy.PLAN)
    digests: dict[str, str] = {}
    waits_on: dict[str, AbstractSet[str]] = {}
    for ticket in state["tickets"]:
        key = ticket["key"]
        waited_on = parts.waited_on(key)
        if waited_on is None:
            continue
        whole = {
            **everywhere,
            "ticket": parts.of(key),
            "waited_on": [parts.of(other) for other in sorted(waited_on)],
            "granted": {str(repo): kinds for (granted, repo), kinds in grants.items() if granted == key},
            "plans_granted": planned.get(key, 0),
        }
        digests[key] = hashlib.sha256(json.dumps(_still(whole), sort_keys=True).encode()).hexdigest()
        waits_on[key] = waited_on
    return Shown(digests, waits_on, room, read_at)


def decide(ctx: Context, tick_id: int, block: Shown, *, woken_by: WokenBy | None, now: datetime) -> list[str]:
    """Record the overseer's `wait` again, as the harness's, on each ticket in `block` nothing changed on since it.

    Call it on a live tick, once its state block is built and before its overseer runs, and build the block again when
    it carried any. The overseer's own row is kept as it is, so how long a wait is repeated counts from the overseer's.

    Args:
        ctx: The tick's context.
        tick_id: The tick.
        block: What its block shows.
        woken_by: What started it; only a tick a change woke carries a wait.
        now: When its block was built.

    Returns:
        The tickets it carried, by key.
    """
    if not _a_change_woke(woken_by):
        return []
    conn = ctx.conn
    oldest = now - timedelta(minutes=ctx.config.loop.idle_max_minutes)
    standing = [
        row
        for row in records.select(records.OverseerWait).order_by("ticket_key").all(conn)
        if block.digests.get(row.ticket_key) == row.digest and db.parse_time(row.decided_at) > oldest
    ]
    opened = {tick: _gate_opened(ctx, tick, now) for tick in {row.tick_id for row in standing}}
    blocking = _blocking(conn) if standing else frozenset[str]()
    carried: list[str] = []
    with db.transaction(conn):
        for row in standing:
            key = row.ticket_key
            # A later tick's overseer may have decided otherwise about it, in one that failed.
            later = records.select(records.Decision).where(
                "ticket_key = ? AND decider = ? AND tick_id > ?",
                key,
                Decider.OVERSEER,
                row.tick_id,
            )
            if opened[row.tick_id] or key in blocking or _stacked_on(conn, key) or later.exists(conn):
                continue
            why = f"{_UNCHANGED}nothing about it has changed since the overseer's wait in tick {row.tick_id}"
            db.record_decision(conn, tick_id, key, _WAIT, why, decider=Decider.HARNESS)
            carried.append(key)
    return carried


def carried_in(conn: sqlite3.Connection, tick_id: int) -> bool:
    """Whether the harness repeated a wait of the overseer's in tick `tick_id`.

    Returns:
        True if it repeated any.
    """
    return any(
        d.decider is Decider.HARNESS and d.action == _WAIT and (d.rationale or "").startswith(_UNCHANGED)
        for d in db.decisions_for_tick(conn, tick_id)
    )


def remember(ctx: Context, tick_id: int, block: Shown) -> None:
    """Keep the digest, in `block`, of each ticket tick `tick_id`'s overseer waited on, and drop that of any other.

    Call it as a live tick closes `ok`. A ticket the overseer recorded anything else about, a dispatch, a review, a
    refusal of either, or `done`, is not one it left waiting; an attention item beside its `wait` says why it waits. A
    ticket it recorded nothing about it was not shown, so what is kept of that one stands. Nothing is kept when the
    room to start something is not what the block said: a wait may then hang on what the tick itself took or let go. So
    each run that held a worker at any time since counts, one the tick started that ended before it closed too. Nor is
    anything kept when a dispatch or a review this tick asked for, the harness's own included, was turned down at its
    start: until then it held a worker, and a slot or a review, that a wait may have been for. Nor is a wait whose
    reason names another ticket the digest does not hold, as one on a run that changes the same files does.
    """
    conn = ctx.conn
    waits: dict[str, str] = {}
    asked = recorded_runs.asked_in(conn, tick_id)
    other = {r.ticket_key for r in asked}
    decided: set[str] = set()
    tickets = {
        *records.fetch_values(conn, str, sql.select("key").from_("tickets")),
        *records.fetch_values(conn, str, sql.select("key").from_("observed_tickets")),
    }
    named: dict[str, AbstractSet[str]] = {}
    turned_down = any(r.run_id is None and r.kind in recorded_runs.HOLDS_WORKER for r in asked)
    for d in db.decisions_for_tick(conn, tick_id):
        # A dispatch or a review of the harness's own that did not start. A chore holds nothing a wait can be for.
        turned_down |= d.decider is Decider.HARNESS and d.chore is None and d.action.startswith(_REFUSED)
        if d.ticket_key is None or d.decider is not Decider.OVERSEER:
            continue
        decided.add(d.ticket_key)
        if d.action == _WAIT:
            # A wait on a review of its PR says nothing of the ticket's own next step.
            if d.pr is None:
                waits[d.ticket_key] = d.created_at
                named[d.ticket_key] = _tickets_named(d.rationale or "", tickets)
        elif not d.action.startswith(ACTION_PREFIX):
            other.add(d.ticket_key)
    as_shown = not turned_down and room_now(ctx, since=block.read_at) == block.room
    for key in sorted(decided):
        records.delete(records.OverseerWait).where("ticket_key = ?", key).run(conn)
        digest = block.digests.get(key)
        # The operator may have removed the ticket while the overseer ran.
        if key not in waits or key in other or digest is None or not as_shown or db.get_ticket(conn, key) is None:
            continue
        if named[key] - {key} - block.waits_on[key]:
            continue
        records.insert(
            records.OverseerWait,
            ticket_key=key,
            tick_id=tick_id,
            digest=digest,
            decided_at=waits[key],
        ).run(conn)


def _slots_free(ctx: Context, state: OverseerState, room: Room) -> dict[str, bool]:
    """Whether each repository's pool has a slot free, for the journal's runs and for what else the block shows leased.

    A brief or a review's evaluation leases a slot no run in the journal holds. The block leaves out a task's.

    Returns:
        A yes or no for each repository, by name.
    """
    running = records.select(records.TaskRun).where("status = ?", RunStatus.RUNNING).all(ctx.conn)
    tasks = Counter(r.repo for r in running)
    return {
        r["name"]: r["name"] in room.slots and len(r["leased_slots"]) + tasks[r["name"]] < _pool_size(ctx, r["name"])
        for r in state["repositories"]
    }


def _pool_size(ctx: Context, repo: str) -> int:
    return ctx.config.capacity.slots_for(repo) or pool.MAX_SLOTS


def _a_change_woke(woken_by: WokenBy | None) -> bool:
    match woken_by:
        case "message" | "starts" | "grant" | "task" | "request" | "notice" | "exploration" | "run" | "poll":
            return True
        # The operator asked for a tick, or ran one by hand, which looks at everything, as the loop's own times do.
        case "key" | "web" | "start" | "timer" | "gate" | None:
            return False
        case _:
            assert_never(woken_by)


def _gate_opened(ctx: Context, tick_id: int, now: datetime) -> bool:
    """Whether a harness gate, such as a cooldown's end, has opened since tick `tick_id` read the journal (§6).

    Returns:
        True when one has, or when the tick never said when it read.
    """
    tick = db.get_tick(ctx.conn, tick_id)
    if tick is None or tick.read_at is None:
        return True
    if check_ins.changed(ctx.conn, tick.read_at, db.format_time(now)):
        return True
    opens = pacing.gate(ctx, db.parse_time(tick.read_at))
    return opens is not None and opens <= now


def _blocking(conn: sqlite3.Connection) -> frozenset[str]:
    """The tickets that block an open one, as the tracker last said: the overseer's look at one is about the other too.

    Returns:
        Their keys.
    """
    seen = records.select(records.ObservedTicket).where("state = ?", TicketState.OPEN).all(conn)
    return frozenset(b for t in seen for b in observe.blockers_of(t))


def _stacked_on(conn: sqlite3.Connection, key: str) -> bool:
    """Whether an open PR targets a branch of ticket `key`'s, as one stacked on it does (§10).

    Returns:
        True when one does.
    """
    branches = [u.branch for u in db.units(conn, key) if u.branch is not None]
    if not branches:
        return False
    query = records.select(records.ObservedPr).where("state = ?", PrState.OPEN).where_in("base_ref", branches)
    return query.exists(conn)


def _tickets_named(text: str, tickets: Iterable[str]) -> frozenset[str]:
    """Those of `tickets` whose key `text` names, as a word of its own and in any case.

    Returns:
        Their keys.
    """
    return frozenset(key for key in tickets if re.search(rf"(?<![\w-]){re.escape(key)}(?![\w-])", text, re.IGNORECASE))


def room_now(ctx: Context, *, workers: int = 0, reviews: int = 0, since: str | None = None) -> Room:
    """Read from the journal whether anything may start now, past the `workers` and `reviews` held for others.

    With `since`, a time the journal wrote, a run that ended at or after it still holds what it held.

    Returns:
        The room there is.
    """
    conn, capacity = ctx.conn, ctx.config.capacity
    held = _Held.since(conn, since)
    day = db.format_time(datetime.now(UTC) - timedelta(days=1))
    today = len(review_runs.review_runs_since(conn, day, revisions=True)) + reviews
    worker = held.workers + workers < capacity.max_workers
    slots = held.slots(conn)
    return Room(
        worker=worker and policy.outage(conn, ctx.config, datetime.now(UTC)) is None,
        # An outage holds no review (DESIGN §15).
        review=worker and len(held.reviews) + reviews < capacity.max_reviews and today < capacity.max_reviews_per_day,
        slots=frozenset(r.name for r in ctx.workspace.repos if slots[r.name] < _pool_size(ctx, r.name)),
    )


@dataclass(frozen=True)
class _Held:
    """The runs that hold a worker, and a slot of each repository they work in, one list a table (`db.SLOT_TABLES`)."""

    runs: Sequence[records.Run]
    reviews: Sequence[records.ReviewRun]
    tasks: Sequence[records.TaskRun]
    epics: Sequence[records.EpicRun]

    @classmethod
    def since(cls, conn: sqlite3.Connection, since: str | None) -> _Held:
        """Read the running runs, and with `since` those that ended at or after it.

        Returns:
            Them.
        """
        # A NULL `since` matches no ended run.
        held: Final = "status = 'running' OR ended_at >= ?"
        return cls(
            records.select(records.Run).where(held, since).all(conn),
            records.select(records.ReviewRun).where(held, since).all(conn),
            records.select(records.TaskRun).where(held, since).all(conn),
            records.select(records.EpicRun).where(held, since).all(conn),
        )

    @property
    def workers(self) -> int:
        """How many workers they hold, one each."""
        return len(self.runs) + len(self.reviews) + len(self.tasks) + len(self.epics)

    def slots(self, conn: sqlite3.Connection) -> Counter[str | None]:
        """How many slots of each repository's pool they hold, a slot leased by anything else not counted.

        Returns:
            The count by repository; None is a repository no run named.
        """
        leased = db.all_run_slots(conn, [r.id for r in self.runs])
        held = Counter[str | None](s.repo for slots in leased.values() for s in slots)
        held.update(r.repo for r in (*self.reviews, *self.tasks))
        held.update(s.repo for r in self.epics for s in epic_runs.slots_of(conn, r.id))
        return held


def _unlanded(ctx: Context) -> frozenset[str]:
    """The tickets with a PR not seen merged, which block another until it is, closed too, when nothing stacks (§10).

    Returns:
        Their keys; none unless `policy.stacking` is `never`, since a closed blocker is otherwise resolved.
    """
    if ctx.config.policy.stacking != "never":
        return frozenset()
    query = records.select(records.TicketUnit).where(
        "pr_url IS NOT NULL AND NOT EXISTS "
        "(SELECT 1 FROM observed_prs p WHERE p.url = ticket_units.pr_url AND p.state = ?)",
        PrState.MERGED,
    )
    return frozenset(u.ticket_key for u in query.all(ctx.conn))


@dataclass(frozen=True)
class _Parts:
    """The block, read a ticket at a time."""

    state: OverseerState
    #: What the loop's own branches start with (`trust.branch_prefix`).
    prefix: str
    #: The tickets that block another until their PR merges, closed or not (`_unlanded`).
    unlanded: AbstractSet[str]

    def of(self, key: str) -> dict[str, object]:
        """What the block says of ticket `key`, as a run given it alone would read it.

        Returns:
            Its part.
        """
        prs = {u["pr_url"] for t in self.state["tickets"] if t["key"] == key for u in t["units"] if u["pr_url"]}
        return subject_part(self.state, ticket=key, prs=prs)

    def waited_on(self, key: str) -> frozenset[str] | None:
        """The tickets whose change could end a wait on `key`: its open blockers, and those its PRs are stacked on.

        Returns:
            Their keys; None when the block does not show `key`, or one of them, whole and fresh, so a change could go
            unseen, when a closed blocker still blocks it, and when no check has reported at a PR's head, since how
            long none has is itself the news.
        """
        seen = self._fresh(key)
        if seen is None:
            return None
        if any(b["state"] != TicketState.OPEN and b["key"] in self.unlanded for b in seen.get("blockers", [])):
            return None
        found = {b["key"] for b in seen.get("blockers", []) if b["state"] == TicketState.OPEN}
        for unit in seen.get("units", []):
            pr = unit.get("pr")
            checks = unit.get("checks")
            if pr is not None and (checks is None or not any(checks.values())):
                return None
            if pr is None or (pr["base"] is not None and not pr["base"].startswith(self.prefix)):
                continue
            owners = {t["key"] for t in self.state["tickets"] if pr["base"] in {t["branch"], *_branches(t["units"])}}
            if pr["base"] is None or not owners:
                return None
            found |= owners
        return frozenset(found) if all(self._fresh(other) is not None for other in found) else None

    def _fresh(self, key: str) -> TicketObservation | None:
        """Ticket `key`'s observation, when the block lists it and nothing of it is stale or unobserved.

        Returns:
            It, or None.
        """
        if not any(t["key"] == key for t in self.state["tickets"]):
            return None
        for seen in self.state["observations"]["tickets"]:
            if seen["key"] == key and all(o == "fresh" for o in _ages(seen)):
                return seen
        return None


def _still(value: object) -> object:
    """`value` without the keys that move from tick to tick while nothing changes, at any depth.

    Returns:
        A copy of `value`.
    """
    if isinstance(value, Mapping):
        items = cast("Mapping[object, object]", value).items()
        return {str(k): _still(v) for k, v in items if k not in _MOVING}
    if isinstance(value, Sequence) and not isinstance(value, str):
        return [_still(v) for v in cast("Sequence[object]", value)]
    return value


def _ages(seen: TicketObservation) -> Iterable[str]:
    return [seen["observed"], *(u["observed"] for u in seen.get("units", []))]


def _branches(units: Iterable[Mapping[str, object]]) -> list[object]:
    return [u["branch"] for u in units if u["branch"] is not None]
