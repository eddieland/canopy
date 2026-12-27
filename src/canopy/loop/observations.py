"""The observations in the overseer's state block (DESIGN §35, ROADMAP M37): the world as the connectors last read it.

Every ticket the block lists and every ticket the tracker query last returned is here, by key. Each is `fresh`, read
whole within `connect.max_age_minutes`; `stale`, past it or never read, naming what; or `unobserved`, when no source
can read it, as a unit whose PR is not a PR's URL. A fresh ticket is marked a candidate or not in code, from its
observed labels and state (§17). One that is not is listed by key and why, with none of its text, so a widened query
shows the overseer nothing of it (TRUST_MODEL T7). A fresh candidate carries its title, state, labels, and blockers, its
body until its first unit, and its new comments, each marked in code: whether its author is an authorized replier, and
whether it is a worker's (D069). Each of its units carries its PR, the checks at its head with passing CI only
counted, each person's latest verdict, and the new reviews and review comments, each marked trusted or not in code
(D089). Every subject carries the rows of §7 the tick's derivation found holding (§30): the harness's reading, which the
overseer may overrule.

Text is the observation's, as the connector's validation cut and marked it (§30). A subject shows at most
`MAX_NEW_ITEMS` new items, oldest first, and counts the rest, which stay new for a later tick. A review item's text is
shown once: on the first live tick, closed `ok`, whose overseer decided the ticket with it listed, which marks it shown
(`core.item_numbers`), and not while the ticket or the unit can only wait, on a person, a run, or a read, since then the
hold decides and not the feedback (`Holds`); a later tick lists the item by its number and marks, and the overseer reads
its text again through a tool (§27). Nothing here authorizes: it is what a connector printed, and the overseer's prompt
says what it may use it for.
"""

from __future__ import annotations

import json
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Final, Literal, NotRequired, TypedDict, assert_never

from canopy.core import conversation, db, item_numbers, observe, records, sql
from canopy.core.items import ACTION_PREFIX
from canopy.core.vocab import CheckStatus, Phase, ReviewItem, ReviewState, SourceKind, TicketState
from canopy.core.workspace import CheckRole, CheckRules
from canopy.loop import attention, harness_items, harness_reviews, phases
from canopy.reviews import review_requests
from canopy.runs import artifact_authority, drafts

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Set as AbstractSet

    from canopy.core.context import Context
    from canopy.reviews.view import ReviewsSection

#: How many new items a subject shows, oldest first, before the rest are counted: a ticket's comments, and a unit's
#: reviews and review comments together. The rest stay new, so a later tick shows them. Chosen conservatively, for the
#: operator to set from the measurement's ticks (ROADMAP M37, Open): ten comments at their bound are about
#: 5,000 tokens, and a busier subject waits a tick rather than swelling every tick's block.
MAX_NEW_ITEMS: Final = 10
#: The harness's attention reasons that hold a ticket, or with a repository one unit, for a person (DESIGN §30): while
#: one is recorded this tick, no decision rests on the unit's review items, so their text is left out. The rows of §7
#: that allow a `wait` alone hold the same way: `needs_human` and `running` the ticket, `ci_running` its unit, and so
#: does a ticket whose own observation is stale, which waits for a read (§37).
#: `untrusted_review` holds only the untrusted items of its unit, since a trusted reviewer's feedback on the same unit
#: still goes to a worker (D089); one that comes after the first untrusted item is shown, and so spent, though no
#: `resume` covers it until the operator answers, which is when the overseer judges it either way.
HOLD_REASONS: Final[frozenset[str]] = frozenset(
    {attention.AWAITING_REPLY, harness_items.ATTEMPT_LIMIT, harness_items.PLAN_REVIEW},
)
#: How fresh a subject's observation is (DESIGN §35).
type Freshness = Literal["fresh", "stale", "unobserved"]


class ObservationsState(TypedDict):
    """The state block's `observations`: the world as the connectors last read it, each subject with its age.

    `review_query` only when `review.query` is set, and `review_prs` only when reviews are on: the overseer reads no
    GitHub itself (DESIGN §39).
    """

    max_age_minutes: int
    max_new_items: int
    query: QueryState
    review_query: NotRequired[QueryState]
    #: Each PR an open review request names, then each the review query found fresh, as the `vcs` source read it.
    review_prs: NotRequired[list[ReviewPrObservation]]
    tickets: list[TicketObservation]


class QueryState(TypedDict):
    """A query's result as its source last read it to the end: tracker keys, or the review query's PR URLs.

    `why` says what is stale; `read_at` and `result` are there whenever a run read it.
    """

    observed: Freshness
    why: NotRequired[str]
    read_at: NotRequired[str]
    result: NotRequired[list[str]]


class TicketObservation(TypedDict):
    """A ticket as the tracker source last read it. Only `key`, `observed`, and `why` when it is not fresh.

    A fresh ticket says whether it is a candidate; one that is not has only `why` besides, and nothing of its text. A
    candidate has the rest: `body` only until its first unit, `more_comments` only when some were left out, and
    `derived` only when the tick derived it. `units` are on every ticket but a fresh non-candidate.
    """

    key: str
    observed: Freshness
    why: NotRequired[str]
    candidate: NotRequired[bool]
    observed_at: NotRequired[str]
    title: NotRequired[str]
    state: NotRequired[str]
    labels: NotRequired[list[LabelState]]
    blockers: NotRequired[list[BlockerState]]
    body: NotRequired[str]
    comments: NotRequired[list[CommentState]]
    more_comments: NotRequired[int]
    derived: NotRequired[list[str]]
    units: NotRequired[list[UnitObservation]]


class LabelState(TypedDict):
    """A label on a ticket, and when it was added, None where the tracker does not say."""

    name: str
    added_at: str | None


class BlockerState(TypedDict):
    """A ticket named as blocking another, and its observed state."""

    key: str
    state: str


class CommentState(TypedDict):
    """A tracker comment, cut and marked where it was recorded. `truncated` only when it was cut.

    `number` is its journal number, what the `comment` cursor names (DESIGN §35). `authorized`: its author is in
    `trust.authorized_repliers`. `worker`: it carries the workers' marks (D069). Both are decided in code.
    """

    number: int | None
    id: str
    author: str
    at: str
    authorized: bool
    worker: bool
    body: str
    truncated: NotRequired[bool]


class UnitObservation(TypedDict):
    """One of a ticket's units as the `vcs` source last read it. Only `repo`, `observed`, and `why` when not fresh.

    A unit with a PR has `pr`, `checks`, `verdicts`, and `reviews`, `more_reviews` only when some were left out; one
    without has `branch`, the ticket's branch observed in its repository, or None. `derived` only when the tick derived
    it.
    """

    repo: str
    observed: Freshness
    why: NotRequired[str]
    observed_at: NotRequired[str]
    pr: NotRequired[PrObservation]
    branch: NotRequired[str | None]
    checks: NotRequired[ChecksState]
    verdicts: NotRequired[list[VerdictState]]
    reviews: NotRequired[list[ReviewItemState]]
    more_reviews: NotRequired[int]
    derived: NotRequired[list[str]]


class ReviewPrObservation(TypedDict):
    """A PR a review asks about, as the `vcs` source last read it. Only `url`, `observed`, and `why` when not fresh.

    Its `checks` are summed up as CI, every one: which of the workspace's repositories it is in is the overseer's to
    match, so no repository's check roles are applied.
    """

    url: str
    observed: Freshness
    why: NotRequired[str]
    observed_at: NotRequired[str]
    pr: NotRequired[PrObservation]
    checks: NotRequired[ChecksState]


class PrObservation(TypedDict):
    """A PR's state, head commit, base branch, whether it is a draft, and whether its host says it can merge."""

    url: str
    state: str | None
    head: str | None
    base: str | None
    draft: bool
    mergeable: str | None
    mergeable_state: str | None
    author: str | None


class ChecksState(TypedDict):
    """The named checks at a PR's head, summarized: CI that passed is only counted, so a busy repository's stay short.

    `stale` only when a check ended neither passing nor failing, `human` only when a check at the head is one its
    repository says waits on a person, and `merge` only when one is one it says gates the merge itself: those gates are
    not CI, and count in none of the others. `advisory` only when one is one it says only recommends: not CI either, but
    its failure is in `failed` as well when its repository counts it as CI's. A check its repository calls a rollup, or
    ignores, is in none of them (DESIGN §30).
    """

    passed: int
    pending: list[str]
    failed: list[FailedCheck]
    stale: NotRequired[list[str]]
    human: NotRequired[list[GateCheck]]
    merge: NotRequired[list[GateCheck]]
    advisory: NotRequired[list[GateCheck]]


class FailedCheck(TypedDict):
    """A check that failed at a PR's head: what a `resume` for `ci` names, its run's journal number as the cursor."""

    number: int | None
    name: str
    conclusion: str
    run_id: int | None
    url: str | None


class GateCheck(TypedDict):
    """A check its repository says waits on a person, gates the merge, or only advises, at a PR's head, as it stands."""

    name: str
    status: str
    conclusion: str | None


class VerdictState(TypedDict):
    """A person's latest approval, change request, or dismissed review of a PR, at any time: a bot's never counts."""

    author: str
    state: str
    trusted: bool


class ReviewItemState(TypedDict):
    """A review, review comment, or PR comment past the unit's `review` cursor. `state` only on a review.

    `number` is its journal number, what the `review` cursor names (DESIGN §35). `trusted`: its author is in
    `trust.trusted_reviewers`. `worker`: it carries the workers' marks (D069). Both are decided in code. Exactly one of
    `body`, its text, shown once; `seen`, an overseer that decided the ticket was shown its text already; and `held`,
    the ticket or the unit can only wait this tick, on a person or a run, so the text is left out (DESIGN §30).
    """

    number: int | None
    item: str
    id: int
    author: str | None
    trusted: bool
    worker: bool
    state: NotRequired[str | None]
    at: str | None
    body: NotRequired[str]
    seen: NotRequired[bool]
    held: NotRequired[bool]


def section(
    ctx: Context,
    tick_id: int,
    now: datetime,
    tickets: Iterable[records.Ticket],
    *,
    decided: AbstractSet[str] = frozenset(),
) -> ObservationsState:
    """Read the observations of tick `tick_id` for the state block, as they stand at `now`.

    `tickets` are those the block lists: open and not stopped. The query's tickets join them, less those stopped or
    marked done, as the derivation's do (§30), and less `decided`, those the harness decided this tick (§37).

    Returns:
        The block's `observations`.
    """
    derived = phases.recorded(ctx.conn, tick_id)
    reader = Reader.read(ctx, derived, now, tickets, holds=Holds.read(ctx.conn, tick_id, derived))
    found: ObservationsState = {
        "max_age_minutes": ctx.config.connect.max_age_minutes,
        "max_new_items": MAX_NEW_ITEMS,
        "query": reader.query(SourceKind.TRACKER),
        "tickets": [reader.ticket(key) for key in reader.keys if key not in decided],
    }
    if ctx.config.review.query.strip():
        found["review_query"] = reader.query(SourceKind.VCS)
    # The overseer reads no GitHub (§39): the PRs it reviews are read here for it.
    if review_requests.reviews_on(ctx.conn, ctx.config):
        query = found.get("review_query")
        fresh = query.get("result", []) if query is not None and query["observed"] == "fresh" else []
        # A request the harness answers is not the overseer's to read (DESIGN §37).
        taken = harness_reviews.taken(ctx.conn, tick_id)
        asked = [r.pr_url for r in review_requests.open_requests(ctx.conn) if r.pr_url not in taken]
        urls = dict.fromkeys([*asked, *fresh])
        found["review_prs"] = [reader.review_pr(url) for url in urls]
    return found


def reopen_review_feedback(ctx: Context, reviews: ReviewsSection) -> None:
    """Leave an old review refusal out once the ticket has new feedback or an operator reply."""
    for pr in reviews["prs"]:
        at, key, url = pr.get("refused_at"), pr["ticket"], pr["url"]
        if at is None or key is None:
            continue
        if _reply_after(ctx, key, at) or _feedback_after(ctx, url, at):
            pr.pop("refused_at")


def _reply_after(ctx: Context, key: str, at: str) -> bool:
    after = db.forgotten_message_id(ctx.conn, key)
    replies = conversation.operator_messages_after(ctx.conn, key, after)
    if any(m.at > at and conversation.answers_questions(m) for m in replies):
        return True
    authors = frozenset(ctx.config.artifacts.authorized_authors)
    if any(m.at > at for m in artifact_authority.authorized(ctx.conn, key, authors, after=after)):
        return True
    repliers = set(ctx.config.trust.authorized_repliers)
    if not repliers:
        return False
    numbered = sql.select("number").from_("item_numbers").where("subject = ? AND numbered_at > ?", key, at)
    return (
        records.select(records.ObservedComment)
        .where("ticket = ? AND source = 'tracker' AND NOT ignored AND number IN ({})", key, numbered)
        .where_in("author", sorted(repliers))
        .exists(ctx.conn)
    )


def _feedback_after(ctx: Context, url: str, at: str) -> bool:
    numbered = (
        sql.select("number")
        .from_("item_numbers")
        .where("subject = ? AND numbered_at > ?", url, at)
        .where(
            "number NOT IN ({})",
            sql.select("number").from_("passed_reviews").where("pr_url = ? AND reason = 'optional'", url),
        )
    )
    newer = records.select(records.ObservedReview).where("pr_url = ? AND number IN ({})", url, numbered).all(ctx.conn)
    if not newer:
        return False
    pr = records.select(records.ObservedPr).where("url = ?", url).one(ctx.conn)
    author = ((pr.author or "") if pr is not None else "").lower()
    trust = ctx.config.trust
    sent = drafts.sent_by_pr(ctx.conn, [url])
    return any(
        not r.ignored
        and not r.resolved
        and phases.is_feedback(r)
        and (not author or (r.author or "").lower() != author)
        and not conversation.worker_marked(r.body, trust.comment_prefix, trust.comment_suffix)
        and not drafts.was_sent(r, sent)
        for r in newer
    )


def rendered(
    found: ObservationsState,
    titles: Mapping[str, str | None] | None = None,
    reviewed: AbstractSet[str] = frozenset(),
) -> dict[str, object]:
    """`found` as the state block renders it: without the PR URLs and the titles the block says already.

    A unit's PR is the `pr_url` of its unit in `tickets`, and a PR a review asks about has its `url` beside its `pr`.
    `titles` are the titles of the tickets the block lists in `tickets`, by key: a candidate's observed title that
    equals its ticket's is left out, and one that differs stays, since the difference is news. The claims and the
    harness read `found` itself, whole.

    Returns:
        A copy of `found` without those URLs and titles.
    """
    listed = titles or {}
    tickets = [_said_once(t, listed, reviewed) for t in found["tickets"]]
    shown: dict[str, object] = {**found, "tickets": tickets}
    if "review_prs" in found:
        shown["review_prs"] = [_without_url(p) for p in found["review_prs"]]
    return shown


def shown_bodies(found: ObservationsState) -> list[tuple[str, int]]:
    """The review items whose text `found` shows, each its ticket's key and its journal number (DESIGN §30).

    The tick marks those of each ticket the overseer decided as shown (`item_numbers.mark_shown`).

    Returns:
        Each, in the block's order; an item with no number is never marked.
    """
    return [
        (t["key"], r["number"])
        for t in found["tickets"]
        for u in t.get("units", [])
        for r in u.get("reviews", [])
        if "body" in r and r["number"] is not None
    ]


def fresh_query(ctx: Context, now: datetime) -> list[str] | None:
    """The tracker query's result when the block shows it `fresh` at `now`: a source read it whole within its age.

    The harness then records it, so the overseer neither runs nor records it (DESIGN §6).

    Returns:
        The keys, in the order the source read them; None when no source read the query within
        `connect.max_age_minutes`.
    """
    run = _query_run(ctx.conn, SourceKind.TRACKER, "query_result")
    found = _query_state(run, SourceKind.TRACKER, cutoff=_cutoff(ctx, now))
    return found.get("result") if found["observed"] == "fresh" else None


def past_comments(comments: Iterable[records.ObservedComment], cursor: int | None) -> list[records.ObservedComment]:
    """The comments past the `comment` cursor, a journal number (DESIGN §35): first observed after the one it names.

    Returns:
        The comments, in `comments`' order, which is the order they were first observed.
    """
    return [c for c in comments if item_numbers.newer(c.number, cursor)]


def new_reviews(reviews: Iterable[records.ObservedReview], cursor: int | None) -> list[records.ObservedReview]:
    """The reviews and review comments past a unit's `review` cursor, a journal number (DESIGN §35).

    Returns:
        The items, in the order they were first observed, which a late submission does not backdate.
    """
    new = [r for r in reviews if item_numbers.newer(r.number, cursor)]
    return sorted(new, key=lambda r: (r.number is None, r.number or 0))


@dataclass(frozen=True)
class Holds:
    """What can only wait this tick, on a person or a run, so no decision rests on its review items' text (§30)."""

    #: The tickets held whole: `needs_human` with no reply, or `running`, derived on the ticket, the ticket's own
    #: observation stale, or a `HOLD_REASONS` item about it.
    tickets: AbstractSet[str]
    #: The units held whole, each `(key, repo)`: `ci_running` derived on the unit, or a `HOLD_REASONS` item about it.
    units: AbstractSet[tuple[str, str]]
    #: The units whose untrusted items are held, each `(key, repo)`: `untrusted_review` the operator has not answered.
    untrusted: AbstractSet[tuple[str, str]]

    @classmethod
    def read(cls, conn: sqlite3.Connection, tick_id: int, derived: Iterable[phases.Derived]) -> Holds:
        """Read what tick `tick_id` holds: from `derived`, its derivation, and the items it recorded so far.

        The harness records its items and the derivation before the block is rendered (DESIGN §6 step 3), so what it
        recorded this tick is the hold as the overseer is shown it.

        Returns:
            The holds.
        """
        tickets: set[str] = set()
        units: set[tuple[str, str]] = set()
        untrusted: set[tuple[str, str]] = set()
        for d in derived:
            rows = set(d.phases)
            # A reply ends `needs_human` on the tick that acts on it, though the label is still observed (§7).
            waits = Phase.RUNNING in rows or (Phase.NEEDS_HUMAN in rows and Phase.HUMAN_REPLIED not in rows)
            if d.repo is None and (waits or d.stale is not None):
                tickets.add(d.ticket_key)
            elif d.repo is not None and Phase.CI_RUNNING in rows:
                units.add((d.ticket_key, d.repo))
        reasons = [*HOLD_REASONS, harness_items.UNTRUSTED_REVIEW]
        query = (
            records.select(records.Decision)
            .where("tick_id = ? AND ticket_key IS NOT NULL", tick_id)
            .where_in("action", [f"{ACTION_PREFIX}{reason}" for reason in reasons])
        )
        for d in query.all(conn):
            key = str(d.ticket_key)
            if d.action == f"{ACTION_PREFIX}{harness_items.UNTRUSTED_REVIEW}":
                if d.repo is not None:
                    untrusted.add((key, d.repo))
            elif d.repo is None:
                tickets.add(key)
            else:
                units.add((key, d.repo))
        return cls(tickets=frozenset(tickets), units=frozenset(units), untrusted=frozenset(untrusted))

    def holds(self, key: str, repo: str, *, trusted: bool) -> bool:
        """Whether a review item of ticket `key`'s unit in `repo`, by a `trusted` reviewer or not, is held.

        Returns:
            True when the ticket or the unit is held, or the item is untrusted and the unit's untrusted items are.
        """
        if key in self.tickets or (key, repo) in self.units:
            return True
        return not trusted and (key, repo) in self.untrusted


#: No hold: what a read outside a tick takes, such as the loop's poll and a dispatch's claims, which read no text.
NO_HOLDS: Final = Holds(tickets=frozenset(), units=frozenset(), untrusted=frozenset())


@dataclass(frozen=True)
class Reader:
    """What one tick's observations read: the journal and the connectors' rows, once.

    The state block's section reads every subject through it, and a dispatch's claims the subjects they rest on
    (`loop.claims`), so a claim is checked against the observation the block showed.
    """

    ctx: Context
    #: Before this, an observation is stale (`connect.max_age_minutes`).
    cutoff: datetime
    keys: Sequence[str]
    journal: Mapping[str, records.Ticket]
    observed: Mapping[str, records.ObservedTicket]
    comments: Mapping[str, Sequence[records.ObservedComment]]
    prs: Mapping[str, records.ObservedPr]
    checks: Mapping[str, Sequence[records.ObservedCheck]]
    reviews: Mapping[str, Sequence[records.ObservedReview]]
    branches: Mapping[str, Sequence[records.ObservedBranch]]
    fresh_repos: AbstractSet[str]
    units_of: Mapping[str, Sequence[records.TicketUnit]]
    #: The tick's derivation, by ticket and unit (None for the ticket's own).
    derived: Mapping[tuple[str, str | None], phases.Derived]
    runs: Mapping[SourceKind, records.ConnectorRun]
    #: The review items of the listed tickets' PRs whose text an overseer was shown, by journal number (DESIGN §30).
    shown: AbstractSet[int]
    #: What can only wait this tick, whose review items' text is left out.
    holds: Holds

    @classmethod
    def read(
        cls,
        ctx: Context,
        derived: Iterable[phases.Derived],
        now: datetime,
        tickets: Iterable[records.Ticket],
        *,
        holds: Holds = NO_HOLDS,
    ) -> Reader:
        """Read the observations as they stand at `now`, with `tickets` the ones the block lists.

        `derived` is the tick's derivation, which a tick has recorded and the loop's poll has not (DESIGN §39); `holds`
        is what can only wait this tick, which only the state block reads (`section`).

        Returns:
            The reader.
        """
        conn = ctx.conn
        cutoff = _cutoff(ctx, now)
        listed = {t.key: t for t in tickets}
        stopped = set(conversation.stopped(conn))
        done = set(records.fetch_values(conn, str, sql.select("key").from_("tickets").where("done = 1")))
        runs = _query_runs(conn)
        tracker = runs.get(SourceKind.TRACKER)
        queried = [] if tracker is None else _result(tracker.query_result)
        keys: list[str] = sorted(set(listed) | (set(queried) - stopped - done))
        journal = {t.key: t for t in records.select(records.Ticket).all(conn)}
        comments: dict[str, list[records.ObservedComment]] = {}
        # In the order they were first observed, as their numbers say (DESIGN §35).
        query = (
            sql.select("*")
            .from_("observed_comments")
            .where_in("ticket", keys)
            .where("ignored = 0")
            .order_by("number IS NULL, number, commented_at, id")
        )
        for c in records.fetch_all(conn, records.ObservedComment, query):
            comments.setdefault(c.ticket, []).append(c)
        checks: dict[str, list[records.ObservedCheck]] = {}
        for c in records.select(records.ObservedCheck).order_by("name").all(conn):
            checks.setdefault(c.pr_url, []).append(c)
        reviews: dict[str, list[records.ObservedReview]] = {}
        query = sql.select("*").from_("observed_reviews").order_by("pr_url, created_at, id")
        for r in observe.heeded(records.fetch_all(conn, records.ObservedReview, query)):
            reviews.setdefault(r.pr_url, []).append(r)
        branches: dict[str, list[records.ObservedBranch]] = {}
        for b in records.select(records.ObservedBranch).all(conn):
            branches.setdefault(b.repository, []).append(b)
        units_of = db.all_units(conn)
        # Every PR of a listed ticket's units: bounded by the queue, where the journal's review items are not.
        urls = sorted({u.pr_url for key in keys for u in units_of.get(key, []) if u.pr_url is not None})
        return cls(
            ctx=ctx,
            cutoff=cutoff,
            keys=keys,
            journal=journal,
            observed={t.key: t for t in records.select(records.ObservedTicket).all(conn)},
            comments=comments,
            prs={p.url: p for p in records.select(records.ObservedPr).all(conn)},
            checks=checks,
            reviews=reviews,
            branches=branches,
            fresh_repos=phases.fresh_repos(conn, branches, cutoff),
            units_of=units_of,
            derived={(d.ticket_key, d.repo): d for d in derived},
            runs=runs,
            shown=item_numbers.shown(conn, urls),
            holds=holds,
        )

    # The queries

    def query(self, kind: SourceKind) -> QueryState:
        """A query's result as the newest run of `kind`'s source that read it to the end left it.

        Returns:
            Its freshness, and the result when a run read it.
        """
        return _query_state(self.runs.get(kind), kind, cutoff=self.cutoff)

    def review_pr(self, url: str) -> ReviewPrObservation:
        """A PR a review asks about: its state, head, and checks at its head, as last read whole.

        Returns:
            The PR's entry.
        """
        if not observe.is_pr_url(url):
            return {"url": url, "observed": "unobserved", "why": f"{url} is not a PR's URL, so it is not observed"}
        pr = self.prs.get(url)
        why = self._age(url, pr)
        if why is not None or pr is None:
            return {"url": url, "observed": "stale", "why": why or f"{url} never observed"}
        return {
            "url": url,
            "observed": "fresh",
            "observed_at": pr.observed_at,
            "pr": _pr(url, pr),
            "checks": _checks([c for c in self.checks.get(url, []) if c.head_sha == pr.head_sha], CheckRules()),
        }

    # A ticket

    def ticket(self, key: str) -> TicketObservation:
        """A ticket's observation: a fresh candidate's whole, a non-candidate's key and why, a stale one's what.

        Returns:
            The ticket's entry.
        """
        seen = self.observed.get(key)
        why = self._age(key, seen)
        if why is None and seen is not None:
            labels = phases.labels_of(seen)
            private = conversation.is_started(conversation.start_of(self.ctx.conn, key))
            closed = seen.state is TicketState.CLOSED
            queued = {label["name"] for label in labels} & set(self.ctx.config.tracker.labels)
            if closed or not (private or queued):
                # A non-candidate's text never reaches the overseer: a widened query shows it nothing (TRUST_MODEL T7).
                why_not = "closed" if closed else "not labeled"
                return {"key": key, "observed": "fresh", "candidate": False, "why": why_not}
            why = self._candidate_stale(key, seen)
            if why is None:
                return self._candidate(key, seen, labels)
        return {
            "key": key,
            "observed": "stale",
            "why": why or f"{key} never observed",
            "units": self.units(key),
        }

    def _candidate(self, key: str, seen: records.ObservedTicket, labels: Iterable[phases.Label]) -> TicketObservation:
        """A fresh candidate's observation: its title, state, labels, blockers, body, new comments, and units.

        Returns:
            The ticket's entry.
        """
        found: TicketObservation = {
            "key": key,
            "observed": "fresh",
            "candidate": True,
            "observed_at": seen.observed_at,
            "title": seen.title,
            "state": seen.state,
            "labels": [{"name": str(x["name"]), "added_at": x.get("added_at")} for x in labels],
            "blockers": [{"key": b, "state": self.observed[b].state} for b in observe.blockers_of(seen)],
        }
        # The repository and the slug are chosen from the body; once the ticket has a unit, its work says the rest.
        if not self.units_of.get(key):
            found["body"] = seen.body
        record = self.journal[key]
        new = past_comments(self.comments.get(key, []), record.comment_cursor)
        found["comments"] = [self._comment(c) for c in new[:MAX_NEW_ITEMS]]
        if len(new) > MAX_NEW_ITEMS:
            found["more_comments"] = len(new) - MAX_NEW_ITEMS
        derived = self.derived.get((key, None))
        if derived is not None and derived.stale is None:
            found["derived"] = [str(p) for p in derived.phases]
        found["units"] = self.units(key)
        return found

    def _candidate_stale(self, key: str, seen: records.ObservedTicket) -> str | None:
        """Say what else a candidate's decision rests on that is stale or missing, as the derivation does.

        Its blockers' observations, its comments since canopy first held it, and, with no PR, its repositories'
        branches, which say whether it is `ready` or has work on origin.

        Returns:
            What, or None when all of it is fresh.
        """
        for blocker in observe.blockers_of(seen):
            why = self._age(f"blocker {blocker}", self.observed.get(blocker))
            if why is not None:
                return why
        record = self.journal.get(key)
        # Comments are recorded only of a ticket canopy holds (§30): one read before then has none recorded.
        if record is None or record.first_seen_at > seen.observed_at:
            return f"comments of {key} not observed since canopy first held it"
        if not any(u.pr_url for u in self.units_of.get(key, [])):
            old = sorted(r.name for r in self.ctx.workspace.repos if r.name not in self.fresh_repos)
            if old:
                return f"branches of {', '.join(old)} not observed since {db.format_time(self.cutoff)}"
        return None

    def _age(self, what: str, seen: records.ObservedTicket | records.ObservedPr | None) -> str | None:
        if seen is None:
            return f"{what} never observed"
        if db.parse_time(seen.observed_at) < self.cutoff:
            return f"{what} last observed {seen.observed_at}"
        return None

    def _comment(self, c: records.ObservedComment) -> CommentState:
        found: CommentState = {
            "number": c.number,
            "id": c.id,
            "author": c.author,
            "at": c.commented_at,
            "authorized": c.author in self.ctx.config.trust.authorized_repliers,
            "worker": c.source == "worker",
            "body": c.body,
        }
        if c.truncated:
            found["truncated"] = True
        return found

    # Its units

    def units(self, key: str) -> list[UnitObservation]:
        """Each of a ticket's units: those the journal holds, and any the tick derived from a branch observed.

        Returns:
            One entry per unit, by repository.
        """
        # A unit with no repository is from before the workspace map named one (D058): no subject to observe.
        units = {u.repo: u for u in self.units_of.get(key, []) if u.repo is not None}
        repos = sorted({*units, *(repo for k, repo in self.derived if k == key and repo is not None)})
        return [self._unit(key, repo, units.get(repo)) for repo in repos]

    def _unit(self, key: str, repo: str, unit: records.TicketUnit | None) -> UnitObservation:
        found: UnitObservation
        if unit is not None and unit.pr_url is not None:
            found = self._pr_unit(repo, unit, unit.pr_url)
        elif repo not in self.fresh_repos:
            why = f"branches of {repo} not observed since {db.format_time(self.cutoff)}"
            found = {"repo": repo, "observed": "stale", "why": why}
        else:
            record = self.journal.get(key)
            branch = None if record is None else record.branch
            prefix = self.ctx.config.trust.branch_prefix
            found = {
                "repo": repo,
                "observed": "fresh",
                "branch": phases.branch_of(self.branches.get(repo, []), prefix, key, branch),
            }
        derived = self.derived.get((key, repo))
        if found["observed"] == "fresh" and derived is not None and derived.stale is None:
            found["derived"] = [str(p) for p in derived.phases]
        return found

    def _pr_unit(self, repo: str, unit: records.TicketUnit, url: str) -> UnitObservation:
        """A unit with a PR: the PR as last read whole, its checks at its head, verdicts, and new review items.

        Returns:
            The unit's entry.
        """
        if not observe.is_pr_url(url):
            return {"repo": repo, "observed": "unobserved", "why": f"{url} is not a PR's URL, so it is not observed"}
        pr = self.prs.get(url)
        why = self._age(url, pr)
        if why is not None or pr is None:
            return {"repo": repo, "observed": "stale", "why": why or f"{url} never observed"}
        roles = self.ctx.workspace.check_roles(repo)
        trusted = {t.lower() for t in self.ctx.config.trust.trusted_reviewers}
        new = new_reviews(self.reviews.get(url, []), unit.review_cursor)
        observed: UnitObservation = {
            "repo": repo,
            "observed": "fresh",
            "observed_at": pr.observed_at,
            "pr": _pr(url, pr),
            "checks": _checks([c for c in self.checks.get(url, []) if c.head_sha == pr.head_sha], roles),
            "verdicts": _verdicts(self.reviews.get(url, []), trusted),
            "reviews": [self._review(r, trusted, key=unit.ticket_key, repo=repo) for r in new[:MAX_NEW_ITEMS]],
        }
        if len(new) > MAX_NEW_ITEMS:
            observed["more_reviews"] = len(new) - MAX_NEW_ITEMS
        return observed

    def _review(self, r: records.ObservedReview, trusted: AbstractSet[str], *, key: str, repo: str) -> ReviewItemState:
        """A review item of ticket `key`'s unit in `repo`, its text shown once and not while held (DESIGN §30).

        Returns:
            The item's entry.
        """
        trust = self.ctx.config.trust
        by_trusted = (r.author or "").lower() in trusted
        found: ReviewItemState = {
            "number": r.number,
            "item": r.item,
            "id": r.id,
            "author": r.author,
            "trusted": by_trusted,
            "worker": conversation.worker_marked(r.body, trust.comment_prefix, trust.comment_suffix),
            "at": r.created_at,
        }
        # An item with no number was numbered by no source (DESIGN §35), so no tick can mark it: its text stays.
        if r.number is not None and r.number in self.shown:
            found["seen"] = True
        elif self.holds.holds(key, repo, trusted=by_trusted):
            found["held"] = True
        else:
            found["body"] = r.body
        if r.item is ReviewItem.REVIEW:
            found["state"] = r.state
        return found


def _pr(url: str, pr: records.ObservedPr) -> PrObservation:
    return {
        "url": url,
        "state": pr.state,
        "head": pr.head_sha,
        "base": pr.base_ref,
        "draft": pr.draft,
        "mergeable": pr.mergeable,
        "mergeable_state": pr.mergeable_state,
        "author": pr.author,
    }


def _said_once(
    ticket: TicketObservation,
    titles: Mapping[str, str | None],
    reviewed: AbstractSet[str],
) -> dict[str, object]:
    shown: dict[str, object] = dict(ticket)
    if "units" in ticket:
        units = []
        for unit in ticket["units"]:
            entry = _without_url(unit)
            derived = unit.get("derived", [])
            pr = unit.get("pr")
            if Phase.REVIEW_PENDING in derived or (pr is not None and pr["url"] in reviewed):
                entry["derived"] = [row for row in derived if row != Phase.GREEN_UNREVIEWED]
            units.append(entry)
        shown["units"] = units
    key = ticket["key"]
    if "title" in ticket and key in titles and ticket["title"] == titles[key]:
        del shown["title"]
    return shown


def _without_url(entry: UnitObservation | ReviewPrObservation) -> dict[str, object]:
    pr = entry.get("pr")
    if pr is None:
        return dict(entry)
    return {**entry, "pr": {k: v for k, v in pr.items() if k != "url"}}


def _cutoff(ctx: Context, now: datetime) -> datetime:
    # Before this, an observation is stale.
    return now - timedelta(minutes=ctx.config.connect.max_age_minutes)


def _query_state(run: records.ConnectorRun | None, kind: SourceKind, *, cutoff: datetime) -> QueryState:
    """A query's result as `run`, the newest run of `kind`'s source that read it to the end, left it.

    Returns:
        Its freshness, and the result when a run read it.
    """
    if run is None:
        return {"observed": "stale", "why": "never read to its end"}
    found: QueryState = {"observed": "fresh", "read_at": run.ended_at, "result": _result(_query_of(run, kind))}
    if db.parse_time(run.ended_at) < cutoff:
        found["observed"] = "stale"
        found["why"] = f"last read {run.ended_at}"
    return found


def _query_runs(conn: sqlite3.Connection) -> dict[SourceKind, records.ConnectorRun]:
    """The newest run of each kind of source that read its query to the end.

    Returns:
        The runs, by kind: the tracker query's, and the review query's.
    """
    found = {
        SourceKind.TRACKER: _query_run(conn, SourceKind.TRACKER, "query_result"),
        SourceKind.VCS: _query_run(conn, SourceKind.VCS, "review_query_result"),
    }
    return {kind: run for kind, run in found.items() if run is not None}


def _query_run(
    conn: sqlite3.Connection,
    kind: SourceKind,
    column: Literal["query_result", "review_query_result"],
) -> records.ConnectorRun | None:
    return (
        records.select(records.ConnectorRun)
        .where("kind = ? AND {} IS NOT NULL", kind, sql.name(column))
        .order_by("id DESC")
        .limit(1)
        .one(conn)
    )


def _query_of(run: records.ConnectorRun, kind: SourceKind) -> str | None:
    return run.query_result if kind is SourceKind.TRACKER else run.review_query_result


def _result(stored: str | None) -> list[str]:
    return [str(x) for x in json.loads(stored)] if stored is not None else []


def _checks(checks: Collection[records.ObservedCheck], roles: CheckRules) -> ChecksState:
    """Summarize the checks at a PR's head as the phase table reads them (DESIGN §7): passed, pending, or failed.

    Args:
        checks: The checks at the head.
        roles: The role its repository gives each check, and the checks it requires (DESIGN §30).

    Returns:
        How many passed, the names of those pending, a required one not reported among them, each failure whole, and
        the stale, human, merge, and advisory checks when any.
    """
    found: ChecksState = {"passed": 0, "pending": [], "failed": []}
    stale: list[str] = []
    shown: dict[CheckRole, list[GateCheck]] = {CheckRole.HUMAN: [], CheckRole.MERGE: [], CheckRole.ADVISORY: []}
    found["pending"].extend(sorted(roles.required - {c.name for c in checks}))
    for c in checks:
        role = roles.role(c.name)
        match role:
            case CheckRole.CI:
                _count_ci(found, stale, c)
            case CheckRole.HUMAN | CheckRole.MERGE | CheckRole.ADVISORY:
                shown[role].append({"name": c.name, "status": c.status, "conclusion": c.conclusion})
                # Only an advisory check's failure is ever CI's, and only where its map says so.
                _count_shown(found, c, as_ci=roles.fails_ci(c.name))
            case CheckRole.IGNORE | CheckRole.ROLLUP:
                pass
            case _:
                assert_never(role)
    if stale:
        found["stale"] = stale
    if shown[CheckRole.HUMAN]:
        found["human"] = shown[CheckRole.HUMAN]
    if shown[CheckRole.MERGE]:
        found["merge"] = shown[CheckRole.MERGE]
    if shown[CheckRole.ADVISORY]:
        found["advisory"] = shown[CheckRole.ADVISORY]
    return found


def _count_ci(found: ChecksState, stale: list[str], c: records.ObservedCheck) -> None:
    """Count CI check `c` in `found` as pending, passed, or failed, or name it in `stale` if it ended neither way."""
    if c.status is not CheckStatus.COMPLETED:
        found["pending"].append(c.name)
    elif c.conclusion in observe.PASSED:
        found["passed"] += 1
    elif c.conclusion is not None and c.conclusion in observe.FAILED:
        found["failed"].append(_failure(c, c.conclusion))
    else:
        stale.append(c.name)


def _count_shown(found: ChecksState, c: records.ObservedCheck, *, as_ci: bool) -> None:
    """Count check `c`, shown apart from CI, in `found` as failed if it failed and its map says that is CI's (`as_ci`).

    Pending, it is never CI's, an advisory one included; passed, or failed as the operator's, it is only shown apart.
    """
    if as_ci and c.status is CheckStatus.COMPLETED and c.conclusion is not None and c.conclusion in observe.FAILED:
        found["failed"].append(_failure(c, c.conclusion))


def _failure(c: records.ObservedCheck, conclusion: str) -> FailedCheck:
    """Return check `c`, which failed with `conclusion`, as a `resume` for `ci` names it."""
    return {"number": c.number, "name": c.name, "conclusion": conclusion, "run_id": c.run_id, "url": c.url}


def _verdicts(reviews: Collection[records.ObservedReview], trusted: AbstractSet[str]) -> list[VerdictState]:
    """Each person's latest approval, change request, or dismissed review: what `approved` is read from (DESIGN §7).

    Returns:
        One per author, by when their verdict came; a bot's is left out, since it never counts.
    """
    latest: dict[str, tuple[str, ReviewState]] = {}
    kinds = {ReviewState.APPROVED, ReviewState.CHANGES_REQUESTED, ReviewState.DISMISSED}
    for r in reviews:
        if r.item is ReviewItem.REVIEW and not r.bot and r.author is not None and r.state in kinds:
            latest.pop(r.author.lower(), None)
            latest[r.author.lower()] = (r.author, r.state)
    return [{"author": a, "state": s, "trusted": a.lower() in trusted} for a, s in latest.values()]
