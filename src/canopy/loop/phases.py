"""The derivation, in shadow (DESIGN §30): §7's phase table derived in code from the observations and the journal.

Each tick, after the connectors, the harness derives what the overseer derives from its live reads: for each ticket
the state block lists, and each the tracker query last returned, whether it is a candidate (§17), and every row of §7's
table that holds for it and for each of its units. §7 has no order between its rows yet, so every row that holds is
recorded. A subject that depends on an observation stale or missing is recorded as stale, naming it, and no phase is
derived for it. The rows go in `derivations`, beside `decisions`; nothing the overseer, a worker, or a guard reads
changes. When the tick closes, the phase the overseer left each subject at is recorded with them, since the journal
keeps only a ticket's latest.

Agreement is computed from those rows and the tick's decisions, never stored (`compare`): a ticket agrees when the
phase the overseer set for each subject is one of the rows that held, and its decision one those rows allow. A ticket
with a stale subject is counted apart. A fix to the comparison reads every tick already recorded.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Final, Literal, assert_never

from canopy.core import (
    connector_runs,
    conversation,
    db,
    item_numbers,
    observe,
    personas,
    plans,
    records,
    review_runs,
    sql,
)
from canopy.core import review_result as result
from canopy.core.config import CANOPY_REVIEWER
from canopy.core.vocab import (
    CheckStatus,
    ConnectorRunStatus,
    Decider,
    Phase,
    PrState,
    ReviewItem,
    ReviewRunStatus,
    ReviewState,
    RunStatus,
    SourceKind,
    TicketState,
    TickStatus,
)
from canopy.core.workspace import CheckRole
from canopy.loop import attention, harness
from canopy.reviews import start as review_start
from canopy.reviews.start import DISPATCH_ACTION as REVIEW_ACTION
from canopy.runs import artifact_authority, drafts

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Set as AbstractSet

    from canopy.core.context import Context

_DISPATCH: Final = "dispatch:"
_ATTENTION: Final = attention.ACTION_PREFIX
_REFUSED: Final = "refused:"
_RESUME: Final = f"{_DISPATCH}resume"
_FEEDBACK_PLAN: Final = f"{_DISPATCH}feedback-plan"
_ATTEMPT_LIMIT: Final = f"{_ATTENTION}attempt_limit"
_NEEDS_AUTHOR: Final = f"{_ATTENTION}needs_author"
#: What the overseer may decide for a subject at each phase: §7's next action, and the attention items it records for
#: it. A dispatch at its attempt limit is an attention item instead (§8); a resume may wait on a feedback plan (§32).
#: A `blocked` ticket may be planned, as a `ready` one may: its plan does not wait on the blocker (§10, §25).
ALLOWS: Final[Mapping[Phase, AbstractSet[str]]] = {
    Phase.READY: frozenset({f"{_DISPATCH}implement", f"{_DISPATCH}plan", _ATTEMPT_LIMIT}),
    Phase.PLAN_PROPOSED: frozenset({f"{_ATTENTION}plan_review", f"{_DISPATCH}plan", _ATTEMPT_LIMIT}),
    Phase.BLOCKED: frozenset({f"{_DISPATCH}implement", f"{_DISPATCH}plan", "wait", _ATTEMPT_LIMIT}),
    Phase.RUNNING: frozenset({"wait"}),
    Phase.PUSHED_NO_PR: frozenset({_RESUME, _ATTEMPT_LIMIT}),
    Phase.CONFLICTED: frozenset({_RESUME, _ATTEMPT_LIMIT}),
    Phase.CI_RUNNING: frozenset({"wait"}),
    Phase.CI_RED: frozenset({_RESUME, _FEEDBACK_PLAN, _ATTEMPT_LIMIT, "wait"}),
    Phase.REVIEW_PENDING: frozenset({REVIEW_ACTION, f"{_ATTENTION}review_limit"}),
    Phase.REVIEW_FINDINGS: frozenset({_RESUME, _FEEDBACK_PLAN, _ATTEMPT_LIMIT, _NEEDS_AUTHOR}),
    Phase.CHANGES_REQUESTED: frozenset({_RESUME, _FEEDBACK_PLAN, _ATTEMPT_LIMIT, _NEEDS_AUTHOR}),
    Phase.UNTRUSTED_REVIEW: frozenset({f"{_ATTENTION}untrusted_review"}),
    Phase.GREEN_UNREVIEWED: frozenset({f"{_ATTENTION}needs_reviewer"}),
    Phase.APPROVED: frozenset({f"{_ATTENTION}ready_to_merge"}),
    Phase.MERGED: frozenset({"done"}),
    Phase.NEEDS_HUMAN: frozenset({"wait"}),
    Phase.HUMAN_REPLIED: frozenset({_RESUME, _ATTEMPT_LIMIT}),
    Phase.SPLIT: frozenset(),
}
#: The phase a decision moves its ticket to within the tick that made it: a worker it dispatched is running, so the
#: overseer sets `running` at once, though the derivation, made before it decided, held the row that dispatched it.
MOVES_TO: Final[Mapping[str, Phase]] = {
    f"{_DISPATCH}implement": Phase.RUNNING,
    f"{_DISPATCH}plan": Phase.RUNNING,
    _RESUME: Phase.RUNNING,
    _FEEDBACK_PLAN: Phase.RUNNING,
}
#: What the overseer may decide for a ticket the tracker says is closed: mark it done (DESIGN §7).
CLOSED_ALLOWS: Final[AbstractSet[str]] = frozenset({"done"})
#: What it may decide for an open ticket no row holds for, such as one without a queue label.
NONE_ALLOWS: Final[AbstractSet[str]] = frozenset({"skip", "wait"})
#: The phase a comparison says the overseer left a subject at when it set none.
NO_PHASE: Final = "no phase"
#: An observed label: its `name`, and `added_at`, None where the tracker does not say.
type Label = dict[str, str | None]
#: How a ticket compares with the overseer in one tick.
type Verdict = Literal["agrees", "disagrees", "stale"]
#: What a disagreement is about: `phase`, the overseer left a subject at a phase no row held for it, though its decision
#: is one the rows that held allow; `action`, its decision is one no row allows, each phase one that held; or `both`.
type Mismatch = Literal["phase", "action", "both"]


@dataclass(frozen=True)
class Derived:
    """One subject a tick derived: a ticket's own phases, or one of its units'."""

    #: The ticket.
    ticket_key: str
    #: The unit's repository; None for the ticket's own.
    repo: str | None
    #: Every phase of §7's table that held, in the vocabulary's order; none when the subject is stale.
    phases: Sequence[Phase] = ()
    #: The stale or missing observation the subject depends on; None when it was derived.
    stale: str | None = None
    #: Whether `stale` is the `tracker` source's: a ticket's own observation, its comments, or a blocker's, old or never
    #: made. False for what no source observes, and for what the `vcs` source left stale.
    stale_tracker: bool = False
    #: Whether `stale` is the `vcs` source's, which the overseer reads no GitHub beside (DESIGN §39): a unit's PR or
    #: branches, the ticket's branches, or an open blocker's PR, old or never read.
    stale_vcs: bool = False
    #: On the ticket's own, unless stale: whether it is a candidate (§17), and whether the tracker said it is closed.
    candidate: bool | None = None
    closed: bool | None = None
    #: Whether `stale` is what no source reads at all, so no read will come: a unit's URL that names no PR.
    unobserved: bool = False


def derive(ctx: Context, now: datetime) -> list[Derived]:
    """Derive every ticket's and unit's phases from the observations and the journal, as they stand at `now`.

    The tickets are those the state block lists, open and not stopped, and those the tracker query last returned.

    Returns:
        Each ticket's own row, then its units', by key.
    """
    world = _World.read(ctx, now)
    found: list[Derived] = []
    for key in world.keys:
        found.append(world.ticket(key))
        found.extend(world.units(key))
    return found


def record(conn: sqlite3.Connection, tick_id: int, derived: Iterable[Derived]) -> None:
    """Record what tick `tick_id` derived, in one transaction."""
    rows = [
        (
            tick_id,
            d.ticket_key,
            d.repo,
            d.candidate,
            d.closed,
            json.dumps([str(p) for p in d.phases]),
            d.stale,
        )
        for d in derived
    ]
    columns = ("tick_id", "ticket_key", "repo", "candidate", "closed", "phases", "stale")
    with db.transaction(conn):
        records.insert_rows(records.Derivation, columns).many(conn, rows)


def recorded(conn: sqlite3.Connection, tick_id: int) -> list[Derived]:
    """What tick `tick_id` derived, read back from the journal as `derive` returned it.

    Returns:
        Each ticket's own row, then its units', by key.
    """
    rows = (
        records.select(records.Derivation)
        .where("tick_id = ?", tick_id)
        .order_by("ticket_key, repo IS NOT NULL, repo")
        .all(conn)
    )
    return [
        Derived(
            r.ticket_key,
            r.repo,
            tuple(Phase(p) for p in json.loads(r.phases)),
            stale=r.stale,
            candidate=r.candidate,
            closed=r.closed,
        )
        for r in rows
    ]


def let_go(conn: sqlite3.Connection, derived: Iterable[Derived]) -> frozenset[str]:
    """The tickets the journal holds that are the loop's no longer: open, unlabeled, and not returned by the query.

    Each is a ticket whose own row in `derived` was read fresh as open and no candidate (§17), with no worker running,
    that the tracker query's newest read did not return: one whose label was removed, or one never labeled that came
    into the journal another way. The state block leaves it out, so no tick is owed a `skip` for it, ever again; the
    `tracker` source still reads it, so labeled again, it is a candidate again. One the operator started since it was
    derived is a candidate now, and stays.

    Returns:
        Their keys.
    """
    queried = set(connector_runs.query_result(conn))
    return frozenset(
        d.ticket_key
        for d in derived
        if d.repo is None
        and d.stale is None
        and d.candidate is False
        and d.closed is False
        and Phase.RUNNING not in d.phases
        and d.ticket_key not in queried
        and not conversation.is_started(conversation.start_of(conn, d.ticket_key))
    )


def record_overseer(conn: sqlite3.Connection, tick_id: int) -> None:
    """Record, on tick `tick_id`'s derivations, the phase the journal holds for each subject as the tick closes.

    The ticket's own phase on its row, each unit's on the unit's: what the overseer left them at.
    """
    ticket = sql.select("phase").from_("tickets").where("key = derivations.ticket_key")
    unit = (
        sql.select("phase")
        .from_("ticket_units")
        .where("ticket_key = derivations.ticket_key AND repo = derivations.repo")
    )
    (
        records.update(records.Derivation)
        .set_to("overseer_phase = CASE WHEN repo IS NULL THEN ({}) ELSE ({}) END", ticket, unit)
        .where("tick_id = ?", tick_id)
        .run(conn)
    )


@dataclass(frozen=True)
class Compared:
    """How one ticket's derivation compares with what the overseer set and decided in one tick."""

    ticket_key: str
    verdict: Verdict
    #: Why it disagrees, or what is stale; None when it agrees.
    why: str | None = None
    #: What a disagreement is about; None when it agrees or is stale.
    mismatch: Mismatch | None = None
    #: On a disagreement, the overseer's decision, its actions in the order recorded; empty otherwise, or when it
    #: decided nothing.
    decided: Sequence[str] = ()
    #: On a disagreement, the actions the rows that held allow, sorted; empty otherwise, or when they allow none.
    allowed: Sequence[str] = ()
    #: On a disagreement about the phase, the phase the overseer left each subject at that no row held for, in the
    #: subjects' order, `no phase` where it set none; empty otherwise.
    left: Sequence[str] = ()
    #: On a disagreement where it decided nothing, what a guard refused it: each guard, after the kind of run asked for
    #: where the journal says it (`resume:unauthorized`), distinct and sorted; empty otherwise.
    refused: Sequence[str] = ()


@dataclass(frozen=True)
class Decisions:
    """What one tick recorded about its tickets, told apart as a comparison reads it."""

    #: By ticket, the overseer's own choices, in the order recorded (`_overseers`).
    decided: Mapping[str, Sequence[str]]
    #: By ticket, what a guard refused the overseer, as `Compared.refused` names it.
    refused: Mapping[str, AbstractSet[str]]
    #: The tickets the harness decided (DESIGN §37), about which the overseer decided nothing.
    by_harness: AbstractSet[str]
    #: Those the harness raised an item from its cause on (`attention.FROM_CAUSES`).
    raised: AbstractSet[str]

    @classmethod
    def read(cls, conn: sqlite3.Connection, tick_id: int) -> Decisions:
        """Read tick `tick_id`'s decisions that name a ticket.

        Returns:
            Them, told apart.
        """
        decided: dict[str, list[str]] = {}
        refused: dict[str, set[str]] = {}
        by_harness: set[str] = set()
        raised: set[str] = set()
        for d in db.decisions_for_tick(conn, tick_id):
            if d.ticket_key is None:
                continue
            ours = d.decider is Decider.HARNESS
            if ours and not d.action.startswith(_ATTENTION) and d.action != harness.CURSOR_ACTION:
                by_harness.add(d.ticket_key)
            elif ours and d.action.removeprefix(_ATTENTION) in attention.FROM_CAUSES:
                raised.add(d.ticket_key)
            elif _overseers(d):
                decided.setdefault(d.ticket_key, []).append(d.action)
            elif d.action.startswith(_REFUSED):
                guard = d.action.removeprefix(_REFUSED)
                refused.setdefault(d.ticket_key, set()).add(guard if d.kind is None else f"{d.kind}:{guard}")
        return cls(decided, refused, by_harness, raised)

    def chosen(self, key: str) -> Sequence[str]:
        """What the overseer decided about ticket `key`: its dispatches, waits, skips, and done marks.

        Returns:
            Them, or with none, the attention items it recorded for it.
        """
        actions = self.decided.get(key, ())
        return [a for a in actions if not a.startswith(_ATTENTION)] or list(actions)


def compare(conn: sqlite3.Connection, tick_id: int) -> list[Compared]:
    """Compare tick `tick_id`'s derivation with the phases the overseer set and the decisions it recorded, by ticket.

    A ticket agrees when the phase the overseer left each subject at is one of the rows that held for it, wherever any
    did, and its decision is one those rows allow. Its decision is its dispatches, waits, skips, and done marks, or,
    with none, the attention items the overseer recorded for it; the harness's items, refusals, and mirrors are not
    the overseer's choice. Where the harness raised an item from its cause on the ticket (`attention.FROM_CAUSES`), a
    `wait` is allowed too: that item is the action its row names. So it is where an item the overseer keeps stands on
    the ticket (`core.kept_items`): it records the item once and a `wait` beside it from then on. A phase the ticket's
    own decision moved it to this tick (`MOVES_TO`), such as `running` after a dispatch, stands for the row that
    allowed the decision. A subject left at a phase no row held for is a disagreement, and the decision is then held
    to what the rows that did hold allow, so the comparison says whether it is about the phase alone (`Mismatch`). A
    subject with no rows held is compared on the decision only, not its phase. A ticket with a stale subject is
    `stale`, never a disagreement. A ticket the harness decided (DESIGN §37) is not compared: the overseer decided
    nothing about it.

    Returns:
        One comparison per ticket the tick derived, by key.
    """
    rows = (
        records.select(records.Derivation)
        .where("tick_id = ?", tick_id)
        .order_by("ticket_key, repo IS NOT NULL, repo")
        .all(conn)
    )
    by_ticket: dict[str, list[records.Derivation]] = {}
    for row in rows:
        by_ticket.setdefault(row.ticket_key, []).append(row)
    said = Decisions.read(conn, tick_id)
    compared = [key for key, subjects in by_ticket.items() if key in said.decided or not _unlisted(subjects)]
    may_wait = said.raised | _kept(conn, tick_id, [key for key in compared if key not in said.by_harness])
    return [
        _compared(key, by_ticket[key], said.chosen(key), said.refused.get(key, ()), may_wait=key in may_wait)
        for key in compared
        if key not in said.by_harness
    ]


def tally(conn: sqlite3.Connection, tick_id: int) -> Counter[Verdict]:
    """Count tick `tick_id`'s tickets by how their derivation compares with the overseer.

    Returns:
        How many agree, disagree, and are stale; empty when the tick derived nothing.
    """
    return Counter(c.verdict for c in compare(conn, tick_id))


def describe(counts: Counter[Verdict]) -> str:
    """Say how a tick's derivation compared, for the loop's per-tick block.

    Returns:
        Such as `derived 3 agree, 1 disagree, 2 stale`, or an empty string when the tick derived nothing.
    """
    if not counts:
        return ""
    return f"derived {counts['agrees']} agree, {counts['disagrees']} disagree, {counts['stale']} stale"


def fresh_repos(
    conn: sqlite3.Connection,
    branches: Mapping[str, Sequence[records.ObservedBranch]],
    cutoff: datetime,
) -> frozenset[str]:
    """The repositories whose branches were read whole since `cutoff`.

    One with a branch observed since then was; so was every repository a `vcs` run read everything of, since a
    repository with no branch under the prefix has no row to date.

    Returns:
        Their names.
    """
    fresh = {repo for repo, found in branches.items() if any(db.parse_time(b.observed_at) >= cutoff for b in found)}
    runs = (
        records.select(records.ConnectorRun)
        .where(
            "kind = ? AND status = ? AND ended_at >= ?",
            SourceKind.VCS,
            ConnectorRunStatus.OK,
            db.format_time(cutoff),
        )
        .all(conn)
    )
    for run in runs:
        asked = json.loads(run.request)
        for repo in asked.get("repositories", []) if isinstance(asked, dict) else []:
            if isinstance(repo, dict) and isinstance(repo.get("name"), str):
                fresh.add(repo["name"])
    return frozenset(fresh)


def labels_of(seen: records.ObservedTicket) -> list[Label]:
    """A ticket's observed labels, each a `{"name", "added_at"}`, `added_at` None where the tracker does not say.

    Returns:
        The labels, less any entry that names none.
    """
    found = json.loads(seen.labels)
    return [x for x in found if isinstance(x, dict) and isinstance(x.get("name"), str)]


def branch_of(branches: Iterable[records.ObservedBranch], prefix: str, key: str, branch: str | None) -> str | None:
    """A ticket's branch among a repository's observed `branches`: `branch`, as recorded, or one named for it.

    `prefix` is `trust.branch_prefix`: a branch named for the ticket is `<prefix><key>`, or that and a slug.

    Returns:
        The branch's name, or None.
    """
    named = f"{prefix}{key}"
    for b in branches:
        if (branch is not None and b.name == branch) or b.name == named or b.name.startswith(f"{named}-"):
            return b.name
    return None


def is_feedback(review: records.ObservedReview) -> bool:
    """Whether an observed review item is feedback (DESIGN §7).

    A bot's comment on the PR's conversation is not: bots write and rewrite their summaries there (MEASUREMENTS
    2026-10-15), while a bot's comment on a line of the diff says something of that line.

    Returns:
        True for a review comment, a person's comment on the PR's conversation, a change request, and a review with
        something to say; False for an approval, a dismissal, an empty review, and a bot's comment on the conversation.
    """
    match review.item:
        case ReviewItem.COMMENT:
            return True
        case ReviewItem.PR_COMMENT:
            return not review.bot
        case ReviewItem.REVIEW:
            return review.state is ReviewState.CHANGES_REQUESTED or (
                review.state is ReviewState.COMMENTED and bool(review.body.strip())
            )
        case _:
            assert_never(review.item)


def _overseers(decision: records.Decision) -> bool:
    """Whether `decision` is the overseer's own choice about a ticket, not the harness's or a guard's.

    Returns:
        False for one the harness recorded, a harness's attention item from before the journal said who recorded it,
        a refusal, or an older tick's mirror.
    """
    action = decision.action
    if decision.decider is Decider.HARNESS or action.startswith(_REFUSED) or action == conversation.MIRROR_ACTION:
        return False
    return not (action.startswith(_ATTENTION) and action.removeprefix(_ATTENTION) in attention.ALWAYS_HARNESS)


def _kept(conn: sqlite3.Connection, tick_id: int, keys: Collection[str]) -> set[str]:
    """The tickets among `keys` on which an item the overseer keeps stood in tick `tick_id` (`core.kept_items`).

    One it recorded in that tick, or in an earlier live `ok` tick with no decision of its own about the ticket since,
    outside a dry run, but a `wait` or an attention item. What ended an item then is not in the journal as it stands
    now, a cursor having moved on, so it is read from what the overseer did: whatever ends one gives it something to
    decide, and a dispatch or a `done` after the record is taken as its end.

    Returns:
        Their keys.
    """
    if not keys:
        return set()
    recorded = (
        records.select(records.Decision)
        .where("kept = 1 AND tick_id <= ?", tick_id)
        .where_in("ticket_key", keys)
        .order_by("id")
        .all(conn)
    )
    earlier = {r.tick_id for r in recorded if r.tick_id != tick_id}
    live = (
        {
            t.id
            for t in records.select(records.Tick)
            .where("status = ? AND NOT dry_run", TickStatus.OK)
            .where_in("id", earlier)
            .all(conn)
        }
        if earlier
        else set[int]()
    )
    # The newest record of each ticket, read last, is the one that stands or not.
    latest = {str(r.ticket_key): r.tick_id for r in recorded if r.tick_id == tick_id or r.tick_id in live}
    stood = {key for key, tick in latest.items() if tick == tick_id}
    before = {key: tick for key, tick in latest.items() if tick != tick_id}
    if not before:
        return stood
    since = (
        records.select(records.Decision)
        .where("tick_id > ? AND tick_id < ?", min(before.values()), tick_id)
        .where_in("ticket_key", before)
        .all(conn)
    )
    # A dry run starts nothing, so what it decided ends nothing (D036).
    ticks = {d.tick_id for d in since}
    dry = (
        {t.id for t in records.select(records.Tick).where("dry_run").where_in("id", ticks).all(conn)}
        if ticks
        else set[int]()
    )
    acted = {
        str(d.ticket_key)
        for d in since
        if d.tick_id > before[str(d.ticket_key)]
        and d.tick_id not in dry
        and _overseers(d)
        and d.action != "wait"
        and not d.action.startswith(_ATTENTION)
    }
    return stood | (before.keys() - acted)


def _unlisted(subjects: Sequence[records.Derivation]) -> bool:
    """Whether a ticket's own row is one `let_go` may have left out of the block: open, no candidate, none running.

    A tick that listed it and got no decision for it failed its duties, so leaving it out of the comparison too loses
    nothing; one it left out was decided by no one.

    Returns:
        True if it is.
    """
    own = subjects[0]
    running = Phase.RUNNING in json.loads(own.phases)
    return own.repo is None and own.stale is None and own.candidate is False and own.closed is False and not running


def _compared(
    key: str,
    subjects: Sequence[records.Derivation],
    chosen: Sequence[str],
    refused: Iterable[str],
    *,
    may_wait: bool,
) -> Compared:
    stale = [f"{_subject(s)}: {s.stale}" for s in subjects if s.stale is not None]
    if stale:
        return Compared(key, "stale", "; ".join(stale))
    allowed, phase_wrong, left = _allowed(subjects, chosen)
    if may_wait:
        allowed.add("wait")
    action_wrong = not any(a in allowed for a in chosen)
    if not phase_wrong and not action_wrong:
        return Compared(key, "agrees")
    allows = tuple(sorted(allowed))
    wrong = list(phase_wrong)
    if action_wrong:
        wrong.append(f"decided {', '.join(chosen) or 'nothing'}, allowed {', '.join(allows) or 'nothing'}")
    mismatch: Mismatch = "both" if phase_wrong and action_wrong else "phase" if phase_wrong else "action"
    return Compared(
        key,
        "disagrees",
        "; ".join(wrong),
        mismatch,
        decided=tuple(chosen),
        allowed=allows,
        left=tuple(left),
        refused=() if chosen else tuple(sorted(refused)),
    )


def _allowed(
    subjects: Sequence[records.Derivation],
    chosen: Sequence[str],
) -> tuple[set[str], list[str], list[str]]:
    """What a ticket's rows allow the overseer to decide, and each subject it left at a phase no row held for.

    Returns:
        The actions allowed, a sentence per subject whose phase is wrong, and the phase it left each such subject at.
    """
    allowed: set[str] = set()
    phase_wrong: list[str] = []
    left: list[str] = []
    for s in subjects:
        held = [Phase(p) for p in json.loads(s.phases)]
        if s.closed:
            allowed |= CLOSED_ALLOWS
        if not held:
            continue
        # The overseer sets the phase its own decision leads to: a ticket derived `ready` it dispatched closes the tick
        # `running`. That phase stands for the row whose decision led there.
        led = [p for p in held if any(a in ALLOWS[p] and MOVES_TO.get(a) == s.overseer_phase for a in chosen)]
        if s.overseer_phase in held:
            allowed |= ALLOWS[s.overseer_phase]
        elif led:
            allowed.update(*(ALLOWS[p] for p in led))
        else:
            # Left at a phase no row held for: the decision is held to what the rows that did hold allow, so a
            # disagreement about the phase alone is told from one about what the overseer did.
            allowed.update(*(ALLOWS[p] for p in held))
            left.append(str(s.overseer_phase or NO_PHASE))
            phase_wrong.append(f"{_subject(s)} set {left[-1]}, held {', '.join(held)}")
    if not allowed and not phase_wrong:
        allowed |= NONE_ALLOWS
    return allowed, phase_wrong, left


def _subject(row: records.Derivation) -> str:
    return row.ticket_key if row.repo is None else attention.subject(row.ticket_key, row.repo)


# `phases` once each, in the vocabulary's order, so a recorded list reads the same whatever derived it first.
def _in_order(phases: Iterable[Phase]) -> tuple[Phase, ...]:
    order = list(Phase)
    return tuple(sorted(set(phases), key=order.index))


@dataclass
class _World:
    """What one derivation reads: the observations and the journal, once, as they stand at `now`."""

    ctx: Context
    now: datetime
    #: Before this, an observation is stale (`connect.max_age_minutes`).
    cutoff: datetime
    keys: Sequence[str]
    tickets: Mapping[str, records.Ticket]
    observed: Mapping[str, records.ObservedTicket]
    comments: Mapping[str, Sequence[records.ObservedComment]]
    prs: Mapping[str, records.ObservedPr]
    checks: Mapping[str, Sequence[records.ObservedCheck]]
    reviews: Mapping[str, Sequence[records.ObservedReview]]
    #: What the operator sent through canopy on each PR (`drafts.sent_by_pr`), never feedback.
    sent: Mapping[str, Mapping[str, Sequence[int]]]
    branches: Mapping[str, Sequence[records.ObservedBranch]]
    #: The repositories whose branches were read whole since the cutoff.
    fresh_repos: AbstractSet[str]
    units_of: Mapping[str, Sequence[records.TicketUnit]]
    running: AbstractSet[str]
    #: The tickets the journal has marked done.
    done: AbstractSet[str]
    latest_runs: Mapping[str, records.Run]
    _review_runs: dict[str, list[records.ReviewRun]] = field(default_factory=dict[str, list[records.ReviewRun]])

    @classmethod
    def read(cls, ctx: Context, now: datetime) -> _World:
        conn, config = ctx.conn, ctx.config
        cutoff = now - timedelta(minutes=config.connect.max_age_minutes)
        stopped = set(conversation.stopped(conn))
        tickets = {t.key: t for t in db.open_tickets(conn) if t.key not in stopped}
        done = _done(conn)
        keys = sorted(set(tickets) | (set(connector_runs.query_result(conn)) - stopped - done))
        comments: dict[str, list[records.ObservedComment]] = {}
        query = (
            sql.select("*")
            .from_("observed_comments")
            .where_in("ticket", keys)
            .where("ignored = 0")
            .order_by("commented_at, id")
        )
        for c in records.fetch_all(conn, records.ObservedComment, query):
            comments.setdefault(c.ticket, []).append(c)
        checks: dict[str, list[records.ObservedCheck]] = {}
        for c in records.select(records.ObservedCheck).all(conn):
            checks.setdefault(c.pr_url, []).append(c)
        reviews: dict[str, list[records.ObservedReview]] = {}
        query = sql.select("*").from_("observed_reviews").order_by("pr_url, created_at, id")
        for r in observe.heeded(records.fetch_all(conn, records.ObservedReview, query)):
            reviews.setdefault(r.pr_url, []).append(r)
        branches: dict[str, list[records.ObservedBranch]] = {}
        for b in records.select(records.ObservedBranch).all(conn):
            branches.setdefault(b.repository, []).append(b)
        running = {str(r.ticket_key) for r in db.running_runs(conn, "runs")}
        return cls(
            ctx=ctx,
            now=now,
            cutoff=cutoff,
            keys=keys,
            tickets=tickets,
            observed={t.key: t for t in records.select(records.ObservedTicket).all(conn)},
            comments=comments,
            prs={p.url: p for p in records.select(records.ObservedPr).all(conn)},
            checks=checks,
            reviews=reviews,
            sent=drafts.sent_by_pr(conn),
            branches=branches,
            fresh_repos=fresh_repos(conn, branches, cutoff),
            units_of=db.all_units(conn),
            running=running,
            done=done,
            latest_runs=db.latest_runs(conn),
        )

    # A ticket's own row

    def ticket(self, key: str) -> Derived:
        """Derive a ticket's own row: a private one's from the journal, a public one's from its observation too.

        Returns:
            The row.
        """
        journal = self.tickets.get(key)
        private = conversation.is_started(conversation.start_of(self.ctx.conn, key))
        seen: records.ObservedTicket | None = None
        if private:
            candidate, closed = True, False
            blockers_open = bool(self._private_blockers(key))
        else:
            stale = self._ticket_stale(key)
            if stale is not None:
                return Derived(key, None, stale=stale, stale_tracker=True)
            seen = self.observed[key]
            closed = seen.state is TicketState.CLOSED
            candidate = self._queued(seen)
            blockers_open = any(self.observed[b].state is TicketState.OPEN for b in observe.blockers_of(seen))
        if closed:
            return Derived(key, None, candidate=False, closed=True)
        phases: list[Phase] = []
        running = key in self.running
        if running:
            phases.append(Phase.RUNNING)
        if journal is not None and plans.waits(self.ctx.conn, journal):
            phases.append(Phase.PLAN_PROPOSED)
        phases.extend(self._needs_human(key, journal, private=private))
        if candidate and not running:
            branch = self._has_branch(key, journal)
            if branch is None:
                return Derived(key, None, stale=self._branches_stale(), stale_vcs=True)
            if not branch:
                # Only a ticket with no branch of its own may be stacked, so only its row reads a blocker's PR.
                if seen is not None and (stale := self._blocker_prs_stale(seen)) is not None:
                    return Derived(key, None, stale=stale, stale_vcs=True)
                phases.append(Phase.BLOCKED if blockers_open else Phase.READY)
        return Derived(key, None, _in_order(phases), candidate=candidate, closed=False)

    def _private_blockers(self, key: str) -> list[str]:
        """The open blockers of private ticket `key`, as the `tracker` source last read it and them.

        A private ticket's row is the journal's (§22), so it waits on no read: one never read, or whose blocker never
        was, counts no blocker. Read, it is `blocked` while a blocker is open, as a public ticket is (§10), so a split's
        pieces started together wait on the one before (§25).

        Returns:
            The open blockers' keys, in the tracker's order.
        """
        seen = self.observed.get(key)
        if seen is None:
            return []
        return [
            b
            for b in observe.blockers_of(seen)
            if (blocker := self.observed.get(b)) is not None and blocker.state is TicketState.OPEN
        ]

    def _ticket_stale(self, key: str) -> str | None:
        """Say what a public ticket's row rests on that is stale or missing: its observation, a blocker's, or comments.

        Comments are recorded only of a ticket canopy holds (§30), and a candidate's rows read them: one read before
        canopy held it, such as one the query found that was read as another's blocker, waits for a read since.

        Returns:
            What, or None when everything it depends on is fresh.
        """
        seen = self.observed.get(key)
        stale = self._age(key, seen)
        if stale is not None or seen is None:
            return stale
        for blocker in observe.blockers_of(seen):
            stale = self._age(f"blocker {blocker}", self.observed.get(blocker))
            if stale is not None:
                return stale
        held = self.tickets.get(key)
        if self._queued(seen) and (held is None or held.first_seen_at > seen.observed_at):
            return f"comments of {key} not observed since canopy first held it"
        return None

    def _queued(self, seen: records.ObservedTicket) -> bool:
        """Whether an observed ticket is open and carries a queue label: a public candidate (§17).

        Returns:
            True if it is.
        """
        labels = {label["name"] for label in labels_of(seen)}
        return seen.state is not TicketState.CLOSED and bool(labels & set(self.ctx.config.tracker.labels))

    def _age(
        self,
        what: str,
        seen: records.ObservedTicket | records.ObservedPr | None,
        *,
        lifecycle: bool = False,
    ) -> str | None:
        if seen is None:
            return f"{what} never observed"
        # A unit's lifecycle still derives from a terminal observation left out of routine polling.
        if lifecycle and isinstance(seen, records.ObservedPr) and seen.terminal_observed_at is not None:
            return None
        if db.parse_time(seen.observed_at) < self.cutoff:
            return f"{what} last observed {seen.observed_at}"
        return None

    def _blocker_prs_stale(self, seen: records.ObservedTicket) -> str | None:
        """Say which PR of an open blocker, one the journal has not marked done, the `vcs` source left stale (§39).

        Whether to stack on it, and how a ticket stacked on it goes on, is read from that PR (§10), which the overseer
        reads no longer.

        Returns:
            What, or None when each such PR is fresh.
        """
        for blocker in observe.blockers_of(seen):
            if self.observed[blocker].state is not TicketState.OPEN or blocker in self.done:
                continue
            for unit in self.units_of.get(blocker, []):
                if unit.pr_url is not None and observe.is_pr_url(unit.pr_url):
                    stale = self._age(
                        f"blocker {blocker}'s PR {unit.pr_url}",
                        self.prs.get(unit.pr_url),
                        lifecycle=True,
                    )
                    if stale is not None:
                        return stale
        return None

    def _needs_human(self, key: str, record: records.Ticket | None, *, private: bool) -> list[Phase]:
        """Derive `needs_human` and `human_replied` (DESIGN §7): a private ticket's from the journal alone (§22).

        Returns:
            The two phases' rows that hold.
        """
        cursor = 0 if record is None else max(record.last_message_id or 0, record.forgotten_message_id or 0)
        operator: list[records.Message] = (
            conversation.operator_messages_after(self.ctx.conn, key, cursor) if record is not None else []
        )
        found: list[Phase] = []
        if private:
            latest = self.latest_runs.get(key)
            if latest is not None and latest.status is RunStatus.BLOCKED:
                ended = latest.ended_at or latest.started_at
                if not any(m.at > ended and conversation.answers_questions(m) for m in operator):
                    found.append(Phase.NEEDS_HUMAN)
            if operator:
                found.append(Phase.HUMAN_REPLIED)
            return found
        seen = self.observed[key]
        label = next((x for x in labels_of(seen) if x["name"] == self.ctx.config.tracker.needs_human_label), None)
        comments = self.comments.get(key, [])
        repliers = set(self.ctx.config.trust.authorized_repliers)
        # Without the label, an authorized replier's tracker comment past the `comment` cursor is a reply: the one the
        # claims check takes for a `resume` for `reply` (§35), every comment when the cursor is unset, as there.
        replied = (
            label is None
            and record is not None
            and any(
                c.source == "tracker" and c.author in repliers and item_numbers.newer(c.number, record.comment_cursor)
                for c in comments
            )
        )
        if label is not None:
            # Without label history, the worker's question comment is the reference point (DESIGN §17).
            since = label.get("added_at") or next(
                (c.commented_at for c in reversed(comments) if c.source == "worker"),
                None,
            )
            answered = since is not None and any(
                c.source == "tracker" and c.author in repliers and c.commented_at > since for c in comments
            )
            # While the label is on, only a reply newer than it counts, so `needs_human` and `human_replied` never
            # both hold.
            replied = answered
            if not answered:
                found.append(Phase.NEEDS_HUMAN)
        # A comment on one of its artifacts that is authority is a reply as an operator message is (DESIGN §38).
        authors = frozenset(self.ctx.config.artifacts.authorized_authors)
        commented = record is not None and bool(
            artifact_authority.authorized(self.ctx.conn, key, authors, after=cursor),
        )
        if replied or operator or commented:
            found.append(Phase.HUMAN_REPLIED)
        return found

    def _has_branch(self, key: str, record: records.Ticket | None) -> bool | None:
        """Whether the ticket has a branch: a unit's PR, or one observed under the branch prefix in any repository.

        Returns:
            True or False, or None when a repository's branches are stale and the ticket has no PR to say so.
        """
        if any(u.pr_url for u in self.units_of.get(key, [])):
            return True
        if any(self._branch_in(repo.name, key, record) for repo in self.ctx.workspace.repos):
            return True
        return None if self._branches_stale() else False

    def _branches_stale(self) -> str | None:
        stale = sorted(r.name for r in self.ctx.workspace.repos if r.name not in self.fresh_repos)
        return f"branches of {', '.join(stale)} not observed since {db.format_time(self.cutoff)}" if stale else None

    def _branch_in(self, repo: str, key: str, record: records.Ticket | None) -> str | None:
        """The ticket's branch observed in `repo`: its recorded branch, or one named for it under the prefix.

        Returns:
            The branch's name, or None.
        """
        branch = None if record is None else record.branch
        return branch_of(self.branches.get(repo, []), self.ctx.config.trust.branch_prefix, key, branch)

    # A unit's rows

    def units(self, key: str) -> list[Derived]:
        """Derive each of a ticket's units: those the journal has, and a branch observed in a repository with none.

        Returns:
            One row per unit, by repository.
        """
        record = self.tickets.get(key)
        # A unit with no repository is from before the workspace map named one (D058): no subject to compare.
        units = {u.repo: u for u in self.units_of.get(key, []) if u.repo is not None}
        found: list[Derived] = []
        for repo in sorted(
            {*units, *(r.name for r in self.ctx.workspace.repos if self._branch_in(r.name, key, record))},
        ):
            unit = units.get(repo)
            if unit is not None and unit.pr_url is not None:
                found.append(self._pr_unit(key, repo, unit, unit.pr_url))
            elif repo not in self.fresh_repos:
                stale = f"branches of {repo} not observed since {db.format_time(self.cutoff)}"
                found.append(Derived(key, repo, stale=stale, stale_vcs=True))
            else:
                branch = self._branch_in(repo, key, record)
                found.append(Derived(key, repo, (Phase.PUSHED_NO_PR,) if branch is not None else ()))
        return found

    def _pr_unit(self, key: str, repo: str, unit: records.TicketUnit, url: str) -> Derived:
        """Derive a unit with a PR from its observation: its state, mergeability, checks at its head, and reviews.

        Returns:
            The unit's row.
        """
        if not observe.is_pr_url(url):
            return Derived(key, repo, stale=f"{url} is not a PR's URL, so it is not observed", unobserved=True)
        pr = self.prs.get(url)
        stale = self._age(url, pr, lifecycle=True)
        if stale is not None or pr is None:
            return Derived(key, repo, stale=stale, stale_vcs=True)
        if pr.state is PrState.MERGED:
            return Derived(key, repo, (Phase.MERGED,))
        if pr.state is not PrState.OPEN:
            return Derived(key, repo)
        phases: list[Phase] = []
        if observe.conflicts(pr):
            phases.append(Phase.CONFLICTED)
        ci, passed = self._ci(repo, pr, unit)
        feedback, waiting = self._feedback(key, pr, unit)
        if Phase.CI_RUNNING in ci and self._waited_on_ci(waiting):
            ci.remove(Phase.CI_RUNNING)
        phases.extend(ci)
        approved = _approved(self.reviews.get(url, []))
        phases.extend(feedback)
        if passed and not approved:
            phases.append(Phase.GREEN_UNREVIEWED)
            if self.ctx.config.review.agent_prs and not self._reviewed(key, url, pr.head_sha):
                phases.append(Phase.REVIEW_PENDING)
        if approved:
            phases.append(Phase.APPROVED)
        return Derived(key, repo, _in_order(phases))

    def _ci(self, repo: str, pr: records.ObservedPr, unit: records.TicketUnit) -> tuple[list[Phase], bool]:
        """Derive the CI rows from the PR's checks at its head, those its repository gives no other role (§30).

        A failure is new when its run, a check run or a commit status's, was first observed ended after the unit's `ci`
        cursor, a journal number (§35); one with no number, a status run that ended before runs were numbered, only
        while the cursor is empty. A check the repository requires that has not reported at the head is pending. Once
        every check it requires has completed there, the build has given its verdict, so a check still pending beside
        them, such as a stage's status an aborted build left, holds nothing (#2746).

        Returns:
            The rows that hold of `ci_running` and `ci_red`, and whether every check passed, as none at all do.
        """
        roles = self.ctx.workspace.check_roles(repo)
        head = [c for c in self.checks.get(pr.url, []) if c.head_sha == pr.head_sha]
        ci = [c for c in head if roles.role(c.name) is CheckRole.CI]
        missing = roles.required - {c.name for c in ci}
        required = [c for c in ci if c.name in roles.required]
        if roles.required and not missing and all(c.status is CheckStatus.COMPLETED for c in required):
            ci = [c for c in ci if c.status is CheckStatus.COMPLETED]
        pending = bool(missing) or any(c.status is not CheckStatus.COMPLETED for c in ci)
        # An advisory check whose map counts its failure as CI's fails as CI does, though pending it holds nothing.
        failed = [
            c
            for c in head
            if roles.fails_ci(c.name) and c.status is CheckStatus.COMPLETED and c.conclusion in observe.FAILED
        ]
        phases = [Phase.CI_RUNNING] if pending else []
        cursor = unit.ci_cursor
        if any(cursor is None or (c.number is not None and c.number > cursor) for c in failed):
            phases.append(Phase.CI_RED)
        return phases, not pending and not failed and all(c.conclusion in observe.PASSED for c in ci)

    def _feedback(
        self,
        key: str,
        pr: records.ObservedPr,
        unit: records.TicketUnit,
    ) -> tuple[list[Phase], list[int]]:
        """Derive the review rows (DESIGN §7, D089): feedback past the unit's `review` cursor, by whom it is from.

        Feedback is a review that says something, a review comment, or a person's comment on the PR's conversation
        (`is_feedback`); an approval is not feedback. What the PR's own author writes is not either: canopy's workers
        post as the operator, who opens the PR. Nor is what the operator sent through canopy, known by its id whoever
        opened the PR.

        Returns:
            The rows that hold of `review_findings`, `changes_requested`, and `untrusted_review`, and the journal
            numbers of the items behind the first two, which a worker may address.
        """
        cursor = unit.review_cursor
        trusted = {t.lower() for t in self.ctx.config.trust.trusted_reviewers}
        found: list[Phase] = []
        new = [
            r
            for r in self.reviews.get(pr.url, [])
            if is_feedback(r)
            and (pr.author is None or (r.author or "").lower() != pr.author.lower())
            and not drafts.was_sent(r, self.sent)
            and item_numbers.newer(r.number, cursor)
        ]
        waiting = [r.number for r in new if (r.author or "").lower() in trusted and r.number is not None]
        if any((r.author or "").lower() in trusted for r in new):
            found.append(Phase.CHANGES_REQUESTED)
        operator = self._operator_times(key)
        untrusted = [r for r in new if (r.author or "").lower() not in trusted]
        if any(not any(at > (r.created_at or "") for at in operator) for r in untrusted):
            found.append(Phase.UNTRUSTED_REVIEW)
        reviewed = self._findings(pr, cursor) if self.ctx.config.review.agent_prs else []
        if reviewed and CANOPY_REVIEWER in trusted:
            found.append(Phase.REVIEW_FINDINGS)
            waiting.extend(r.number for r in reviewed if r.number is not None)
        # Untrusted, canopy's review waits on the operator as anyone's does (DESIGN §21).
        elif any(not any(at > (r.ended_at or r.started_at) for at in operator) for r in reviewed):
            found.append(Phase.UNTRUSTED_REVIEW)
        return found, waiting

    def _waited_on_ci(self, numbers: Collection[int]) -> bool:
        """Whether the feedback numbered `numbers` has waited long enough on pending checks (DESIGN §7).

        It waits `policy.feedback_ci_wait_minutes` from when a source first observed the oldest of it, so a queue of
        builds holds a trusted reviewer's feedback no longer than that.

        Returns:
            True once it has; False for no feedback.
        """
        seen = item_numbers.named(self.ctx.conn, numbers).values()
        if not seen:
            return False
        first = min(db.parse_time(n.numbered_at) for n in seen)
        return self.now - first >= timedelta(minutes=self.ctx.config.policy.feedback_ci_wait_minutes)

    def _operator_times(self, key: str) -> list[str]:
        record = self.tickets.get(key)
        if record is None:
            return []
        # A verb's instruction, such as a feedback plan's approval, is not the operator speaking to the feedback.
        return [
            m.at
            for m in conversation.operator_messages_after(self.ctx.conn, key, record.forgotten_message_id or 0)
            if conversation.answers_questions(m)
        ]

    def _runs_of(self, url: str) -> list[records.ReviewRun]:
        if url not in self._review_runs:
            self._review_runs[url] = review_runs.review_runs_of(self.ctx.conn, url)
        return self._review_runs[url]

    # Whether canopy's reviewer reviewed the PR's head commit: a run on it that ended `done` (DESIGN §21), in each
    # persona of `[personas] reviewers` when it names any (§31).
    def _reviewed(self, key: str, url: str, sha: str | None) -> bool:
        chosen = personas.reviewers_of(self.ctx.conn, self.ctx.config, key)
        return sha is not None and review_start.reviewed_at(self._runs_of(url), sha, chosen)

    # The reviews of the head with findings the operator did not dismiss, which ended after the `review` cursor: its
    # latest, or each persona's when several review it (§31).
    def _findings(self, pr: records.ObservedPr, cursor: int | None) -> list[records.ReviewRun]:
        done = [r for r in self._runs_of(pr.url) if r.sha == pr.head_sha and r.status is ReviewRunStatus.DONE]
        latest = {r.persona: r for r in reversed(done)}.values()
        return [r for r in latest if self._kept_findings(r) and item_numbers.newer(r.number, cursor)]

    def _kept_findings(self, run: records.ReviewRun) -> bool:
        stored = result.stored(run.result_json)
        if stored is None:
            return False
        withheld = review_runs.withheld(self.ctx.conn, run.id)
        return any(i not in withheld for i in range(1, len(stored.findings) + 1))


def _done(conn: sqlite3.Connection) -> set[str]:
    return set(records.fetch_values(conn, str, sql.select("key").from_("tickets").where("done = 1")))


def _approved(reviews: Collection[records.ObservedReview]) -> bool:
    """Whether a person approved the PR: an author's latest approval or change request is an approval.

    A bot's approval is not approval (DESIGN §7), and a dismissed review leaves its author with none.

    Returns:
        True if some person's latest verdict approves.
    """
    latest: dict[str, ReviewState] = {}
    verdicts = {ReviewState.APPROVED, ReviewState.CHANGES_REQUESTED, ReviewState.DISMISSED}
    for r in reviews:
        if r.item is ReviewItem.REVIEW and not r.bot and r.author is not None and r.state in verdicts:
            latest[r.author.lower()] = r.state
    return any(state is ReviewState.APPROVED for state in latest.values())
