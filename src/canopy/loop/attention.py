"""The attention list: what needs a human, derived from the journal (DESIGN §14).

Attention items are decisions with action `attention:<reason>`, recorded every tick the cause holds: by the overseer for
what it judges, and by the harness for runs that ended in a way a human must look at (`from_runs`) and for the causes it
reads from the journal and the observations (`FROM_CAUSES`, `loop.harness_items`), kept while an observation one rests
on is stale. The current list is therefore the items of the latest `ok` tick; an item disappears when a tick no longer
records it. One the overseer recorded is held through a tick that did not give the overseer its subject, such as a
ticket the harness decided, or any subject in a tick that ran no overseer, and goes once its ticket is done or stopped
(`current`, DESIGN §37, §39). The four it keeps, `needs_author`, `multi_repo`, `notice_rerun`, and `flaky_rerun`, it
records once, and each is held until what it names ends it (`core.kept_items`). A tick that could not run the overseer
because `canopy` does not work for it, or its model cannot be used (§13), adds one item of its own to that list, while
it is the latest tick.

A chore's open findings are on the list too, from its latest `ok` run, and a chore whose latest run failed has a
`chore_failed` item the harness records each tick (DESIGN §19). Both are about a chore, named `chore:<name>` where a
ticket key would be, which no ticket key can equal. Only chores configured for this workspace are listed, and no finding
the operator dismissed (`listed`). A one-off task whose run asked a question waits on the operator's reply: its
`awaiting_reply` item is read from the journal as it is listed, named `task:<id>` where a ticket key would be, and gone
once they reply or stop it (DESIGN §36); so is `task_ticket_unrecorded`, for tickets a task's run reported that canopy
did not record. So is an epic's plan waiting on the operator, `plan_review` named `epic:<id>`, gone once they approve
it, reply, or stop the epic (DESIGN §43), and an epic's `epic_finding`, while what its members' runs found its approved
plan could not hold is newer than the operator's last reply to it, its `epic_behind`, while a member's PR merged after
both the plan's latest approval and that reply, and its `epic_plan_failed`, while its latest plan run ended with no plan
and no reply has started the next.

The web UI's list adds one more source (`shown`): a running run whose progress asks the operator a question they have
not answered, read from the journal as it is listed, named `run:<id>` or `review:<id>` where a ticket key would be
(DESIGN §41). It is the operator's to answer, by letter, so it stays out of what `listed` hands on: the overseer's state
block, `attention.md`, and the notification sinks, which hear of what a run ends with.

After every tick, `publish` rewrites `<state_dir>/attention.md` and hands the list to the notification sinks
(`canopy.notify`), each told about each open item once however many ticks it lasts (DESIGN §20).
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Collection, Iterable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final, NotRequired, TypedDict, assert_never

from canopy.core import (
    cards,
    chore_result,
    chore_view,
    connector_runs,
    contract,
    conversation,
    db,
    epic_changes,
    epic_findings,
    epic_merges,
    exploration_items,
    hides,
    kept_items,
    memory,
    overseer_runs,
    records,
    sql,
)
from canopy.core.items import ACTION_PREFIX, Item, age, fingerprint, grouped, one_line, subject
from canopy.core.vocab import CheckInStatus, Decider, Phase, RunKind, RunStatus, TickStatus
from canopy.infra import logs
from canopy.infra.text import printable
from canopy.loop import archive, relabel
from canopy.notify import deliver
from canopy.reviews import impact as review_impact
from canopy.reviews import waiting as review_waiting
from canopy.runs import artifact_authority, drafted, epic_runs, follow_ups, policy, remaining_work, task_tickets, tasks

if TYPE_CHECKING:
    from canopy.core.context import Context

#: Where a ticket key would be, an item about a chore names it so, and one about a PR with no ticket. A ticket key has
#: no colon (DESIGN §17), so neither can equal one.
CHORE_PREFIX: Final = "chore:"
PR_PREFIX: Final = overseer_runs.PR_PREFIX
#: Where a ticket key would be, an item about a one-off task names it so (DESIGN §36).
TASK_PREFIX: Final = "task:"
#: What the overseer's verb about a ticket the harness decided records, refused (DESIGN §37, `loop.tools`); and about
#: anything but its run's subject, when the tick runs it once per subject (§40).
REFUSED_DECIDED: Final = "refused:decided"


def run_reason(status: RunStatus) -> str | None:
    """The attention reason a run that ended in `status` raises.

    `unknown` and `timeout` both mean the worker reported no usable result. `blocked` and `stopped` raise none: a
    blocked worker asked a question, which reaches the operator on the ticket or as `awaiting_reply`, and the operator
    stopped a stopped one (DESIGN §22).

    Returns:
        The reason, or None for a status a human need not look at.
    """
    match status:
        case RunStatus.CRASHED:
            return "crashed"
        case RunStatus.UNPUSHED:
            return "unpushed"
        case RunStatus.UNKNOWN | RunStatus.TIMEOUT:
            return "unknown_result"
        case RunStatus.FAILED:
            return "worker_failed"
        case RunStatus.RUNNING | RunStatus.DONE | RunStatus.BLOCKED | RunStatus.STOPPED:
            return None
        case _:
            assert_never(status)


#: A tick that found `canopy` not working for the overseer closes with this status and raises this item (DESIGN §6).
UNAVAILABLE: Final[str] = TickStatus.CANOPY_UNAVAILABLE
#: A tick that found too little free disk closes with this status and raises this item (DESIGN §6).
DISK_LOW: Final[str] = TickStatus.DISK_LOW
#: The statuses of a tick that did not run the overseer for a cause of canopy's own, each raising an item of its name.
HALTS: Final = frozenset({UNAVAILABLE, DISK_LOW})
#: The statuses of a tick that did not run the overseer because its chosen model cannot be used (DESIGN §13), each
#: raising an item of its name. Kept out of `HALTS` and `HARNESS_REASONS`: a dispatch's refusal raises an item of the
#: same name about its ticket, which the overseer recorded.
MODEL_HALTS: Final[frozenset[str]] = frozenset({TickStatus.MODEL_MISSING, TickStatus.MODEL_LIST_FAILED})
#: A primary clone whose own config leaves git's automatic maintenance on, which sync turns off (DESIGN §18).
MAINTENANCE_ON: Final = "auto_maintenance_on"
#: The newest of the pools' upkeep in a repository's primary clone or a slot of its pool failed (`loop.upkeep`,
#: DESIGN §26).
UPKEEP_FAILED: Final = "upkeep_failed"
#: Slots of a repository's pool canopy could not tidy or return after their run, kept leased for the operator, so the
#: pool is that much smaller (`runs.reconcile`, DESIGN §8 step 6).
SLOT_KEPT: Final = "slot_kept"
#: A run's question the operator has not answered: a private ticket's worker's, or a planner's (DESIGN §22, §25).
AWAITING_REPLY: Final = "awaiting_reply"
#: A git on `PATH` too old to put canopy's marks on a worker's commits (TRUST_MODEL T5).
GIT_TOO_OLD: Final = "git_too_old"
#: A workers' model trial configured past its last day, naming its report (`core.trials`, DESIGN §13).
TRIAL_ENDED: Final = "trial_ended"
#: A check still pending at a PR's head long after its other checks there finished, which may not be CI: the harness
#: raises it from its cause beside `FROM_CAUSES` (`loop.harness_items`, DESIGN §30).
CHECK_STUCK: Final = "check_stuck"
#: A unit of a held ticket whose PR URL names no PR, so no source reads it and the harness waits on the ticket for good:
#: the harness raises it from its cause beside `FROM_CAUSES` (`loop.harness_items`, DESIGN §39).
UNOBSERVED_PR: Final = "unobserved_pr"
#: A ticket whose title or description, as observed, changed since its current plan was approved: the harness warns of
#: it from its cause beside `FROM_CAUSES` and refuses nothing on it (`loop.harness_items`, DESIGN §25).
TICKET_CHANGED: Final = "ticket_changed"
#: A member ticket whose `implement` a change of its epic's plan holds, its approved plan reached and no branch yet:
#: the harness raises it from its cause beside `FROM_CAUSES` while the dispatch guard refuses one (`loop.harness_items`,
#: DESIGN §43).
EPIC_CHANGED: Final = epic_changes.REASON
#: A member ticket's plan, waiting on the operator, whose planner said it departs from its epic's approved plan: the
#: harness raises it from its cause beside `FROM_CAUSES` (`loop.harness_items`, DESIGN §43).
EPIC_DRIFT: Final = "epic_drift"
#: What the harness raises from its causes beside `FROM_CAUSES`, which the overseer never recorded: its attention tool
#: refuses each as it does those.
ONLY_FROM_CAUSES: Final[frozenset[str]] = frozenset(
    {CHECK_STUCK, UNOBSERVED_PR, TICKET_CHANGED, EPIC_CHANGED, EPIC_DRIFT},
)
#: What the harness raises from its causes in the journal (`loop.harness_items`, DESIGN §14, §37), which the overseer
#: recorded until the harness held them: its attention tool refuses each.
FROM_CAUSES: Final[frozenset[str]] = frozenset(
    {
        "needs_reviewer",
        "ready_to_merge",
        "untrusted_review",
        "attempt_limit",
        "review_failed",
        "review_limit",
        "plan_review",
        "plan_changed",
    },
)
#: What only the harness has ever recorded (`tick._record_harness_items`, and `HALTS`), so an item of one is the
#: harness's whether or not its row says who recorded it. One of `FROM_CAUSES` is the harness's only when marked so: an
#: older one the overseer recorded, or one a guard records as it refuses the overseer, is the overseer's.
ALWAYS_HARNESS: Final[frozenset[str]] = frozenset(
    {
        *filter(None, map(run_reason, RunStatus)),
        AWAITING_REPLY,
        chore_view.FAILED_REASON,
        "repo_missing",
        MAINTENANCE_ON,
        UPKEEP_FAILED,
        SLOT_KEPT,
        GIT_TOO_OLD,
        TRIAL_ENDED,
        *ONLY_FROM_CAUSES,
        *HALTS,
        connector_runs.FAILED_REASON,
        archive.REASON,
        *memory.HARNESS_REASONS,
        drafted.WAITING_REASON,
        *review_waiting.REASONS,
        follow_ups.REASON,
        remaining_work.REASON,
        task_tickets.REASON,
        epic_findings.REASON,
        epic_merges.REASON,
        epic_runs.FAILED_REASON,
        artifact_authority.REASON,
        cards.REASON,
        *exploration_items.REASONS,
        policy.RUNTIME_FAILING,
    },
)
#: What the harness records itself, so the overseer does not, and the state block does not list to it.
HARNESS_REASONS: Final[frozenset[str]] = ALWAYS_HARNESS | FROM_CAUSES
#: The harness's reasons, beside every one the overseer records, that ask about a ticket's next step in the queue, so
#: they are retired while it is out of it (`_dequeued`, DESIGN §14): how its latest run ended, work that run said
#: remains, a review's finding held for the operator to send a worker on, and a run's question. Every other stays: an
#: unsent draft or review, a follow-up or comment canopy did not take, or memory asks something of its own, and the
#: harness's causes go by themselves once the ticket is no candidate (`loop.harness_items`).
QUEUED_ONLY: Final[frozenset[str]] = frozenset(
    {
        *filter(None, map(run_reason, RunStatus)),
        remaining_work.REASON,
        review_waiting.REBUTTAL_REASON,
        review_waiting.LATE_REASON,
        AWAITING_REPLY,
    },
)
#: The window the list reads: how far back to look when working out how long an item has been open. Garbage
#: collection keeps every row of a tick inside it (DESIGN §26).
HISTORY_TICKS: Final = 1000
FILE_NAME: Final = "attention.md"
# Kept importable from here: tests and the CLI name items through this module.
__all__ = [
    "ACTION_PREFIX",
    "CHORE_PREFIX",
    "FILE_NAME",
    "Item",
    "age",
    "current",
    "fingerprint",
    "grouped",
    "keys",
    "listed",
    "subject",
]


def decided_about(decision: records.Decision) -> str:
    """Name what a decision is about, for display: its ticket, `chore:<name>`, its repository, or `-` for the tick.

    Returns:
        The chore with its prefix, else the PR with its prefix when there is no ticket, else the ticket key, else the
        repository, else `-`.
    """
    if decision.chore is not None:
        return f"{CHORE_PREFIX}{decision.chore}"
    if decision.ticket_key is None and decision.pr is not None:
        return f"{PR_PREFIX}{decision.pr}"
    return decision.ticket_key or decision.repo or "-"


#: An item is its ticket, reason, repository, and rate-limit episode when present.
type _ItemId = tuple[str | None, str, str | None, int | None]


def keys(items: Iterable[Item]) -> set[tuple[str | None, str, str | None]]:
    """Each item's ticket, reason, and repository.

    Returns:
        One `(ticket_key, reason, repo)` tuple per distinct subject and reason.
    """
    return {(i.ticket_key, i.reason, i.repo) for i in items}


def _sort_key(item_id: _ItemId) -> tuple[str, str, str, int]:
    return (item_id[0] or "", item_id[1], item_id[2] or "", item_id[3] or 0)


def current(conn: sqlite3.Connection) -> list[Item]:
    """Return the current attention list, sorted by ticket key and reason.

    It is the latest `ok` tick's items, each open since the first tick of its unbroken run. An item the harness raises
    is recorded every tick its cause holds, so it is open only while the latest `ok` tick recorded it. One the overseer
    recorded is held besides through every `ok` tick that did not give the overseer its subject (`_gave`), such as a
    ticket the harness decided there (DESIGN §37), a PR no run of a tick that ran it once per subject was given (§40),
    or one that ran no overseer at all (§39): the overseer cannot record again what it was not shown. It goes the first
    tick the overseer is given its subject and leaves it out, or once its ticket is done or stopped. One the overseer
    keeps is open while any record of it is held, whatever the ticks since recorded (`kept_items.held`), open since
    the oldest of them.
    """
    closed = (
        records.view(_Closed).from_("ticks").where("status = 'ok'").order_by("id DESC").limit(HISTORY_TICKS).all(conn)
    )
    ticks = [tick.id for tick in closed]
    if not ticks:
        return _halted(conn, None)
    by_tick = _recorded(conn, ticks)
    subjects = {i[0] for found in by_tick.values() for i, r in found.items() if r.held and i[0] is not None}
    given = _given(conn, ticks, subjects)
    # A tick from before it was recorded that closed `ok` ran its overseer (DESIGN §39).
    ran = frozenset(tick.id for tick in closed if tick.overseer_ran != 0)
    runs = overseer_runs.subjects(conn, ticks)
    open_items: dict[_ItemId, _Open] = {}
    for tick_id in reversed(ticks):
        now: dict[_ItemId, _Open] = {}
        for item_id, r in by_tick[tick_id].items():
            earlier = open_items.get(item_id)
            now[item_id] = r if earlier is None else replace(r, since=earlier.since)
        for item_id, r in open_items.items():
            if item_id not in now and r.held and not _gave(item_id[0], tick_id, given, ran, runs):
                now[item_id] = r
        open_items = now
    ended = kept_items.ended_tickets(conn, {i[0] for i, r in open_items.items() if r.held and i[0] is not None})
    open_items = {i: r for i, r in open_items.items() if not (r.held and i[0] in ended)}
    for found in kept_items.held(conn):
        item_id: _ItemId = (found.ticket_key, found.reason, found.repo, None)
        earlier = open_items.get(item_id)
        since = found.at if earlier is None else min(earlier.since, found.at)
        open_items[item_id] = _Open(found.detail, since, held=True)
    halted = _halted(conn, ticks[0])
    # A halt's item stands in for the same item the latest `ok` tick recorded, such as tasks waiting on the same model.
    shadowed = {item.identity for item in halted}
    items = [
        Item(i[0], i[1], r.detail, r.since, i[2], episode=i[3])
        for i, r in sorted(open_items.items(), key=lambda found: _sort_key(found[0]))
        if i not in shadowed
    ]
    return items + halted


@dataclass(frozen=True)
class _Open:
    """An item as the ticks up to one left it (`current`)."""

    #: Its detail, as the newest tick that recorded it worded it.
    detail: str
    #: When the first tick of its unbroken run recorded it.
    since: str
    #: Whether the overseer recorded it, so it is held through a tick that did not give the overseer its subject.
    held: bool


@dataclass(frozen=True)
class _Closed(records.View):
    """A tick that closed `ok`, and how many runs of its overseer it made: None on one from before canopy kept it."""

    id: int
    overseer_ran: int | None


def _recorded(conn: sqlite3.Connection, ticks: Collection[int]) -> dict[int, dict[_ItemId, _Open]]:
    """The attention items each of `ticks` recorded, each as its first row there words it, but those the overseer keeps.

    Returns:
        By tick, each item, held when the overseer recorded it there: a reason not only the harness records, recorded
        other than by the harness, as by a guard that refused the overseer.
    """
    recorded = (
        records.select(records.Decision)
        .where("action LIKE 'attention:%' AND kept = 0")
        .where_in("tick_id", ticks)
        .order_by("id")
        .all(conn)
    )
    by_tick: dict[int, dict[_ItemId, _Open]] = {t: {} for t in ticks}
    for r in recorded:
        key = r.ticket_key
        if r.chore is not None:
            key = f"{CHORE_PREFIX}{r.chore}"
        elif key is None and r.pr is not None:
            key = f"{PR_PREFIX}{r.pr}"
        reason = r.action.removeprefix(ACTION_PREFIX)
        item_id: _ItemId = (key, reason, r.repo, r.item if reason == connector_runs.FAILED_REASON else None)
        held = r.decider != Decider.HARNESS and reason not in ALWAYS_HARNESS
        found = by_tick[r.tick_id]
        first = found.get(item_id)
        if first is None:
            found[item_id] = _Open(r.rationale, r.created_at, held=held)
        elif held and not first.held:
            found[item_id] = replace(first, held=True)
    return by_tick


def _given(conn: sqlite3.Connection, ticks: Collection[int], keys: Collection[str]) -> dict[int, set[str]]:
    """Which of tickets `keys` the overseer was given in each of `ticks`: those it recorded a decision about there.

    An `ok` tick has a decision about every ticket its state block listed, or its duties check would have failed it
    (DESIGN §6 step 5). A mirror decides nothing, and a refusal `decided` is about a ticket the harness took, which
    the overseer was not shown; neither counts, nor anything the harness recorded.

    Returns:
        By tick, the keys.
    """
    found: dict[int, set[str]] = {t: set() for t in ticks}
    if not keys:
        return found
    decided = (
        records.select(records.Decision)
        .where_in("tick_id", ticks)
        .where_in("ticket_key", keys)
        .where("action NOT IN (?, ?)", conversation.MIRROR_ACTION, REFUSED_DECIDED)
        .all(conn)
    )
    for d in decided:
        raised = d.action.startswith(ACTION_PREFIX) and d.action.removeprefix(ACTION_PREFIX) in ALWAYS_HARNESS
        # Its key is one of `keys`, so it is not None.
        if d.decider != Decider.HARNESS and not raised and d.ticket_key is not None:
            found[d.tick_id].add(d.ticket_key)
    return found


def _gave(
    key: str | None,
    tick_id: int,
    given: Mapping[int, AbstractSet[str]],
    ran: AbstractSet[int],
    runs: Mapping[int, AbstractSet[str | None]],
) -> bool:
    """Whether tick `tick_id` gave the overseer `key`, the subject of an item it recorded (`current`).

    A ticket is given where the overseer recorded a decision about it (`_given`); the workspace wherever the overseer
    ran; and a PR or a chore wherever it ran given the whole state block, or, run once per subject, where one of `runs`,
    the subjects each tick's runs were given, was that PR or the due chores (DESIGN §40).

    Returns:
        True when an item the tick left out ends there.
    """
    if key is not None and not key.startswith((PR_PREFIX, CHORE_PREFIX)):
        return key in given[tick_id]
    if tick_id not in ran:
        return False
    subjects = runs.get(tick_id)
    # A tick from before its runs were recorded gave its one run the whole block.
    if key is None or subjects is None or None in subjects:
        return True
    return key in subjects or (key.startswith(CHORE_PREFIX) and overseer_runs.CHORES in subjects)


def _halted(conn: sqlite3.Connection, last_ok: int | None) -> list[Item]:
    """The item of a `HALTS` or `MODEL_HALTS` status while the latest ended tick closed with it (DESIGN §6 step 5).

    That tick ran no overseer, so it leaves the list standing as a failed tick does, and adds this one item: the cause
    is canopy's own, and the operator hears of it at once rather than after `loop.failing`'s streak. It is gone at the
    first tick that ends otherwise.

    Returns:
        The item, open since the first tick after `last_ok` that raised it, or nothing.
    """
    reason = records.fetch_value(
        conn,
        str,
        sql.select("status").from_("ticks").where("status != 'running'").order_by("id DESC").limit(1),
    )
    if reason is None or reason not in HALTS | MODEL_HALTS:
        return []
    # Only the halted ticks' own items: a refusal in another tick may raise an item of the same name.
    raised = (
        records.select(records.Decision)
        .where("action = ? AND tick_id > ?", f"{ACTION_PREFIX}{reason}", last_ok or 0)
        .where("tick_id IN (SELECT id FROM ticks WHERE status = ?)", reason)
        .order_by("id")
        .all(conn)
    )
    if not raised:
        return []
    return [Item(None, reason, raised[-1].rationale, raised[0].created_at)]


class OpenItem(TypedDict):
    """An open item the overseer recorded: its ticket, or its PR when it has none, and its repository if it has one."""

    ticket: NotRequired[str | None]
    pr: NotRequired[str]
    repo: NotRequired[str]
    reason: str
    since: str
    #: One the overseer keeps, held until what it names ends it: true, and never recorded again (`core.kept_items`).
    kept: NotRequired[bool]
    #: The journal number of what a kept item names, when it names one.
    item: NotRequired[int]


def for_overseer(conn: sqlite3.Connection, *, decided: AbstractSet[str] = frozenset()) -> list[OpenItem]:
    """The open items the overseer recorded, for its state block (DESIGN §6 step 4, ROADMAP M28).

    An item stays open only while each tick that gives the overseer its subject records it again, so the overseer is
    shown what it would drop by leaving one out. Items the harness raises itself, those it raises from their causes
    (`FROM_CAUSES`) even where a guard recorded one, and chores', are left out: the overseer never records those, nor
    one about no ticket and no PR, such as the item of a model tasks wait on. So
    are those about `decided`, the tickets the harness decided this tick, which the block does not list and which hold
    their items until the overseer is given them again (`current`). So is every detail, which may quote a comment: the
    item's subject, reason, and age say which one it is.

    One it keeps is listed once per record still held, `kept`, with what it names (DESIGN §37): the block says so, so
    none is recorded twice. One recorded every tick before the overseer kept these is not listed, so the overseer
    records it once, naming what it is about, if its cause still holds.

    Returns:
        One object per item, or per held record of a kept one: its ticket, or its PR when it has no ticket; its
        repository when it has one; its reason; since when it has been open; and, for a kept one, what it names.
    """
    held: dict[_ItemId, list[kept_items.Held]] = {}
    for record in kept_items.held(conn):
        held.setdefault((record.ticket_key, record.reason, record.repo, None), []).append(record)
    found: list[OpenItem] = []
    for item in current(conn):
        key = item.ticket_key
        if key is None or item.reason in HARNESS_REASONS or key.startswith(CHORE_PREFIX) or key in decided:
            continue
        about: OpenItem = {
            **({"pr": key.removeprefix(PR_PREFIX)} if key.startswith(PR_PREFIX) else {"ticket": key}),
            **({"repo": item.repo} if item.repo is not None else {}),
            "reason": item.reason,
            "since": item.since,
        }
        if item.reason not in kept_items.KEPT:
            found.append(about)
            continue
        found.extend(
            {**about, "since": r.at, "kept": True, **({"item": r.item} if r.item is not None else {})}
            for r in held.get(item.identity, [])
        )
    return found


def listed(ctx: Context) -> list[Item]:
    """Return the attention list as it is shown and notified: every item but those of a ticket the operator hid.

    A hidden ticket's items are held back while its hide holds (`core.hides`, DESIGN §14), and listed again, and
    notified as new, once it lapses or the operator takes it back. What they are is in `_raised`.
    """
    held = {h.ticket_key for h in hides.hidden(ctx.conn)}
    return [i for i in _raised(ctx) if i.ticket_key not in held]


def withheld(ctx: Context) -> list[Item]:
    """Return the items `listed` leaves out: those of the tickets the operator hid, in the list's order."""
    held = {h.ticket_key for h in hides.hidden(ctx.conn)}
    return [i for i in _raised(ctx) if i.ticket_key in held] if held else []


def _raised(ctx: Context) -> list[Item]:
    """Return every open item, hidden or not: `current`, with the chores this workspace runs.

    A chore deleted from the config, or one whose workspaces leave this one out, is not listed at all, nor is a finding
    the operator dismissed (DESIGN §19). A `drafts_waiting` item says what waits now, not at the tick that recorded
    it, so one a run's drafts raise is listed once the run ends, and one the operator sent or dropped every draft of
    is gone at once (DESIGN §29), and so do a review's
    `review_waiting` and `review_unsettled`, gone once the operator publishes or a read settles it (§34). An item
    about a ticket's next step in the queue is left out while the ticket is out of it (`_dequeued`), and listed again
    should it come back while its cause holds. So do a
    task's `awaiting_reply` and `task_ticket_unrecorded`, which no tick records (DESIGN §36), an epic's
    `plan_review` (§43), and what an exploration raises as it speaks up (§47). An item about a PR whose latest review
    is `high` impact, or about its ticket, comes before the rest (§21), so a notification lists it first.
    """
    configured = set(chore_view.configured(ctx.config, ctx.workspace))
    dequeued = _dequeued(ctx.conn)
    items = [
        i
        for i in _reviews_now(ctx.conn, _drafts_now(ctx.conn, current(ctx.conn)))
        if (
            i.ticket_key is None
            or not i.ticket_key.startswith(CHORE_PREFIX)
            or i.ticket_key.removeprefix(CHORE_PREFIX) in configured
        )
        and not (i.ticket_key in dequeued and (i.reason in QUEUED_ONLY or i.reason not in HARNESS_REASONS))
    ]
    findings = [
        Item(
            f"{CHORE_PREFIX}{f.chore}",
            f.finding.id,
            " ".join(part for part in (f.finding.title, f.finding.link or "") if part),
            f.since,
            finding=True,
        )
        for f in chore_view.open_findings(ctx.conn, ctx.config, ctx.workspace, starts=ctx.finding_starts)
        if not f.dismissed
    ]
    waiting = [_task_item(w) for w in tasks.awaiting(ctx.conn)]
    waiting.extend(
        Item(f"{TASK_PREFIX}{r.task_id}", "check_in_refused", r.blocker or "refused", r.changed_at)
        for r in records.select(records.TaskCheckIn).where("status = ?", CheckInStatus.REFUSED).all(ctx.conn)
    )
    unrecorded = [_unrecorded_item(u) for u in task_tickets.unrecorded(ctx.conn)]
    plans = epic_runs.review_items(ctx.conn) + epic_findings.items(ctx.conn) + epic_merges.items(ctx.conn)
    plans += epic_runs.failed_items(ctx.conn, ctx.config)
    explored = exploration_items.items(ctx.conn)
    return _high_first(ctx.conn, items) + waiting + unrecorded + plans + explored + findings


def _dequeued(conn: sqlite3.Connection) -> frozenset[str]:
    """The tickets the latest `ok` tick found taken out of the queue: read fresh as open and no candidate (§17).

    Its own derived row says so: not stale, so the tracker read it whole, no candidate, not closed, and no worker of it
    running; and the operator has not started it since. A ticket labeled again is a candidate at the next tick, so its
    items still raised are listed again (#2752).

    Returns:
        Their keys; none before any `ok` tick.
    """
    latest = sql.select("MAX(id)").from_("ticks").where("status = 'ok'")
    rows = (
        records.select(records.Derivation)
        .where("tick_id = ({})", latest)
        .where("repo IS NULL AND stale IS NULL AND candidate = 0 AND closed = 0")
        .all(conn)
    )
    return frozenset(
        r.ticket_key
        for r in rows
        if Phase.RUNNING not in json.loads(r.phases)
        and not conversation.is_started(conversation.start_of(conn, r.ticket_key))
    )


def shown(ctx: Context) -> list[Item]:
    """Return the attention list as the web UI shows it: `listed`, then each running run's question unanswered.

    A question is read from the journal as it is listed (`cards.questions`), so its item opens with the update that
    asks it and goes once the operator answers, the agent asks none, or the run ends (DESIGN §41). Only the web UI
    lists it: its run's progress is the operator's, never handed to an agent or a sink.
    """
    return [i for i in listed(ctx) if i.reason != cards.REASON] + cards.questions(ctx.conn)


def _high_first(conn: sqlite3.Connection, items: Sequence[Item]) -> list[Item]:
    """The items about a PR, or its ticket, whose latest reviewed commit has a `high` review first (DESIGN §21).

    Returns:
        `items` in their order, but each such item before every other, and marked `high`.
    """
    prs = {i.ticket_key.removeprefix(PR_PREFIX) for i in items if i.ticket_key and i.ticket_key.startswith(PR_PREFIX)}
    tickets = {i.ticket_key for i in items if i.ticket_key and ":" not in i.ticket_key}
    found = review_impact.high(conn, tickets, prs)
    ranked = {*found.tickets, *(f"{PR_PREFIX}{url}" for url in found.prs)}
    return sorted((replace(i, high=i.ticket_key in ranked) for i in items), key=lambda i: not i.high)


def _task_item(waiting: tasks.Awaiting) -> Item:
    """A task's `awaiting_reply` item: it names the task and where to read its question, never the question (§36).

    Returns:
        The item, open since the run asked.
    """
    ref = f"{TASK_PREFIX}{waiting.task_id}"
    run = f"run {waiting.run_id}" if waiting.run_id is not None else "a run"
    detail = (
        f"{ref}'s {run} asked you a question, message {waiting.message_id}: read it with `canopy show {ref}`, "
        f"and answer with `canopy reply {ref}`"
    )
    return Item(ref, "awaiting_reply", detail, waiting.at)


def _unrecorded_item(found: task_tickets.Unrecorded) -> Item:
    """A task's `task_ticket_unrecorded` item: it names the task, its run, and how many, never the keys (§36).

    Returns:
        The item, open since the run ended.
    """
    ref = f"{TASK_PREFIX}{found.task_id}"
    entries = f"{found.count} {'ticket' if found.count == 1 else 'tickets'}"
    detail = (
        f"{ref}'s run {found.run_id} reported {entries} that canopy did not record against it: "
        f"`canopy show {ref}` names each and why. It clears when you reply to the task or stop it"
    )
    return Item(ref, task_tickets.REASON, detail, found.at)


def _drafts_now(conn: sqlite3.Connection, items: Iterable[Item]) -> list[Item]:
    """Check each `drafts_waiting` item against the drafts as they stand, not as the tick that recorded it saw them.

    A unit whose drafts wait with no item recorded yet, such as a run's that ended since the latest tick, is listed
    at once rather than from the next tick. Each item's age runs from its oldest waiting draft, or from the tick that
    first recorded it if that came first, so a tick recording it later does not make it younger.

    Returns:
        The items in order, each `drafts_waiting` one with the drafts that wait now, or left out when none still does,
        then one for each unit with drafts waiting that no item named.
    """
    waiting: dict[tuple[str, str | None], drafted.Item] = {}
    for w in drafted.waiting(conn):
        # The tick records the first of a unit's items, as `current` keeps it.
        waiting.setdefault((w.ticket_key, w.repo), w)
    found: list[Item] = []
    for item in items:
        if item.reason != drafted.WAITING_REASON or item.ticket_key is None:
            found.append(item)
        elif (w := waiting.pop((item.ticket_key, item.repo), None)) is not None:
            found.append(replace(item, detail=w.detail, since=min(item.since, w.since)))
    found += [Item(w.ticket_key, drafted.WAITING_REASON, w.detail, w.since, w.repo) for w in waiting.values()]
    return found


def _reviews_now(conn: sqlite3.Connection, items: Iterable[Item]) -> list[Item]:
    """Check each review's item against its drafts as they stand, as `_drafts_now` does a run's drafts.

    Returns:
        The items in order, each review's with what it says now, or left out once its cause is gone.
    """
    now = {(i.ticket or f"{PR_PREFIX}{i.pr}", i.reason): i.detail for i in review_waiting.items(conn)}
    found: list[Item] = []
    for item in items:
        if item.reason not in review_waiting.REASONS:
            found.append(item)
        elif (detail := now.get((item.ticket_key or "", item.reason))) is not None:
            found.append(replace(item, detail=detail))
    return found


@dataclass(frozen=True)
class RunItem:
    """An attention item the harness raises for a run."""

    ticket_key: str
    reason: str
    detail: str


def from_runs(conn: sqlite3.Connection, *, labels: AbstractSet[str] = frozenset()) -> list[RunItem]:
    """Return an item for each open ticket whose latest run ended in a status that raises a `run_reason`.

    The cause holds until a newer run starts for the ticket, the ticket is marked done, or the operator forgets its
    work. It is set aside while the operator has stopped the ticket, which nothing dispatches, so no reply could answer
    it, and holds again once they start it (DESIGN §14, §22). An old triage raises none, however it ended: the ticket
    is planned next (M55). Nor does a run that found its ticket not authorized once a queue label in `labels`, the
    tracker's, was observed added to it since (`relabel`); with none given, none lifts it.
    """
    done = set(records.fetch_values(conn, str, sql.select("key").from_("tickets").where("done = 1")))
    stopped = set(conversation.stopped(conn))
    latest = db.latest_runs(conn)
    relabeled = relabel.lifted(conn, labels, latest)
    items: list[RunItem] = []
    for key, run in sorted(latest.items()):
        reason = run_reason(run.status)
        if reason is None or key in done or key in stopped or key in relabeled or run.kind == RunKind.NEEDS_PLAN:
            continue
        items.append(RunItem(key, reason, _detail(run)))
    return items


def _detail(run: records.Run) -> str:
    note = contract.stored_note(contract.stored_object(run.result_json))
    # A plan works on no branch. The run is named as `canopy show` reads it, and as the web UI names it.
    what = f"{run.kind}, {run.branch}" if run.branch else str(run.kind)
    text = f"run:{run.id} ({what}) ended {run.status}"
    if note:
        text += f": {note}"
    return f"{text}; log {run.log_path}"[:2000]


def awaiting_detail(waiting: conversation.Awaiting) -> str:
    """The `awaiting_reply` item's detail: the question, and how to answer it (DESIGN §22).

    Returns:
        The message id and the question, its line breaks kept, cut to 1800 characters, then the `canopy reply` to
        answer it.
    """
    text = f"message {waiting.message_id}: {printable(waiting.question).strip()}"
    return f"{text[:1800]}; answer with `canopy reply {waiting.key}`"


def render(items: Sequence[Item], now: datetime, more: Mapping[str, int] | None = None) -> str:
    """Return `attention.md`: the items grouped by ticket (`items.grouped`), one line each with reason, age, and detail.

    `more` holds, by `chore:<name>`, how many findings a chore's latest `ok` run found past its `max_findings` and did
    not list (DESIGN §19), said in the chore's section after the ones it did.
    """
    more = {chore: n for chore, n in (more or {}).items() if n > 0}
    stamp = now.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")
    lines = ["# canopy attention", ""]
    if not items:
        # A count of findings not listed is no item: the list still needs nothing, and says so above it.
        lines += [f"Nothing needs you. Updated {stamp}.", ""]
        if not more:
            return "\n".join(lines)
    else:
        count = f"{len(items)} item{'s' if len(items) != 1 else ''}"
        lines += [f"{count}, updated {stamp}. An item leaves this list when its cause is gone.", ""]
    groups = grouped(items)
    for group in (g for g in groups if not g.finding):
        lines += [f"## {group.about}", ""]
        lines += [f"- {named(i)}, {age(i.since, now)}: {one_line(i.detail)}" for i in group.items]
        lines.append("")
    # A section per chore after the ticket items: one line per finding, with its title, age, and link (DESIGN §19).
    findings = {g.about: g.items for g in groups if g.finding}
    for chore in [*findings, *sorted(set(more) - set(findings))]:
        lines += [f"## {chore} findings", ""]
        lines += [f"- {one_line(i.detail)}, {age(i.since, now)} ({i.reason})" for i in findings.get(chore, ())]
        if chore in more:
            lines.append(f"- {chore_result.more_text(more[chore])}")
        lines.append("")
    return "\n".join(lines)


def named(item: Item) -> str:
    """Name `item` within its ticket's group: its reason, and its repository when it is about one of the ticket's.

    Returns:
        `ready_to_merge`, or `ready_to_merge (api)`.
    """
    return f"{item.reason} ({item.repo})" if item.repo is not None and item.ticket_key is not None else item.reason


def publish(ctx: Context, log: logs.TickAdapter, *, ui: str | None = None, between_ticks: bool = False) -> list[Item]:
    """Rewrite `attention.md` and deliver to the notification sinks (DESIGN §6 step 7, §20), linking to `ui` if set.

    Failures are logged, never raised: the tick is already closed. A delivery that fails is tried again next tick,
    and not by the deliveries the loop makes `between_ticks` (`flush`). Between ticks the file is rewritten only when
    a sink was sent something, so that the list a message points to is the one it was made from, and a quiet wait
    leaves the file as the tick wrote it.

    Returns:
        The list as published.
    """
    items = listed(ctx) if between_ticks else write(ctx, log)
    dismissed = {
        fingerprint(f"{CHORE_PREFIX}{f.chore}", f.finding.id, None)
        for f in chore_view.open_findings(ctx.conn, ctx.config, ctx.workspace)
        if f.dismissed
    }
    # A hidden ticket's item leaves a sink's list as a dismissed finding does: by the operator's word, its cause open.
    dismissed |= {fingerprint(*i.identity) for i in withheld(ctx)}
    try:
        deliveries = deliver.publish(
            ctx,
            items,
            ctx.state_dir / FILE_NAME,
            log,
            dismissed=dismissed,
            ui=ui,
            between_ticks=between_ticks,
        )
    except Exception as e:
        log.exception("notification failed", extra={"error": str(e)})
        return items
    if between_ticks and any(d.outcome is deliver.Delivered.DELIVERED for d in deliveries):
        write(ctx, log)
    return items


def write(ctx: Context, log: logs.TickAdapter) -> list[Item]:
    """Rewrite `attention.md` from the journal: after a tick, and after the operator dismisses a finding.

    A failure is logged, never raised.

    Returns:
        The list as written.
    """
    items = listed(ctx)
    more = {
        f"{CHORE_PREFIX}{state.name}": state.more_findings()
        for state in chore_view.states(ctx.conn, ctx.config, ctx.workspace, starts=ctx.finding_starts)
    }
    path = ctx.state_dir / FILE_NAME
    try:
        logs.write_private(path, render(items, datetime.now(UTC), more))
    except OSError as e:
        log.error("could not write the attention list", extra={"path": str(path), "error": str(e)})  # noqa: TRY400
    return items
