"""The operator's verbs on drafts (DESIGN §29, Sending): editing, dropping, sending, staging, and settling one.

Each refuses inside canopy's ticks and runs (`conversation.check_operator`): an agent that could send a draft could post
as the operator. The CLI's `canopy draft` and the web UI call the same functions, so with the same guards.

Sending posts exactly the text and the reaction the operator last saw, named by their hash, with no comment marks. The
drafts sent together for one PR go through the `vcs` source's `post_cmd` as one comment review, their reactions added
before it; a ticket's, through the `tracker` source's. Each is posted at most once: a send claims its drafts before it
posts, and one whose post ends without saying whether it submitted is `unconfirmed`, never posted again by canopy until
a whole read of its PR, or the operator for a ticket's, settles it.

A run's comment on its ticket is not held for the operator: the harness posts it itself once the run closes
(`post_ticket`), with the workers' marks, through the same claim and the same post. One it cannot post waits for the
operator as any draft does, so nothing the run said is lost.

Staging is sending without the submit: one PR's drafts go into a pending review, left on GitHub for the operator to
finish there, and stay `staged` until a whole read finds that review submitted, when they are sent, or gone, when they
wait again. GitHub has no pending reaction, so a stage adds its reactions at once, as a send does, and a draft that is a
reaction alone is sent. While a PR holds a staged review, nothing else is sent or staged on it, since GitHub keeps one
pending review a person. Where the operator has a pending review of their own on the PR already, the poster adds the
drafts to it, keeping what it holds (`joined`). canopy deletes a pending review only by the node id it keeps for one it
opened, so it never keeps a joined review's: it knows that one by its id alone, which a read settles the drafts by.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final, assert_never

from canopy.core import agent_models, conversation, db, observe, records, run_models, sql
from canopy.core.config import notify_words
from canopy.core.memory_text import TextRefused
from canopy.core.replies import run_replies
from canopy.core.vocab import (
    DraftAuthor,
    DraftKind,
    DraftStatus,
    Reaction,
    ReviewDraftStatus,
    ReviewItem,
    ReviewState,
)
from canopy.infra import logs, procs
from canopy.runs import drafts
from canopy.runtime.definitions import MODEL_RE

if TYPE_CHECKING:
    from canopy.core.config import Config, Source

#: How many hex characters of a text's SHA-256 name it, in the CLI and the web UI alike.
HASH_CHARS: Final = 12
#: The channel a run's ticket comment the harness posts itself is recorded with, beside the operator's `cli` and `web`.
HARNESS: Final = "harness"
#: How a draft's `why` starts when a send posted nothing and it waits again, as a refused post leaves it.
NOT_POSTED: Final = "nothing was posted"
#: How much of a comment a `thread_changed` refusal quotes, and of the poster's stderr a failure says.
_MAX_QUOTED: Final = 100
_MAX_STDERR: Final = 300


def hash_of(text: str, reaction: Reaction | None) -> str:
    """Return the name of a draft's words as the operator saw them: the start of their SHA-256, hex.

    A draft with no reaction is named by its text alone, as it was before a draft could stage one.
    """
    words = text if reaction is None else f"{text}\0{reaction}"
    return hashlib.sha256(words.encode()).hexdigest()[:HASH_CHARS]


def hash_of_version(version: records.DraftVersion) -> str:
    """Return the name of a version of a draft: its text and its reaction, as `hash_of` names them."""
    return hash_of(version.body, version.reaction)


def find(conn: sqlite3.Connection, run_id: int, number: int) -> records.Draft:
    """Return draft `number` of run `run_id`.

    Returns:
        The draft.

    Raises:
        Refused: (`unknown`) the run has no such draft.
    """
    found = records.select(records.Draft).where("run_id = ?", run_id).where("number = ?", number).one(conn)
    if found is None:
        raise conversation.Refused("unknown", f"run {run_id} has no draft {number}")
    return found


def edit(
    conn: sqlite3.Connection,
    run_id: int,
    number: int,
    text: str,
    reaction: Reaction | None,
    *,
    channel: str,
) -> records.DraftVersion:
    """Make the operator's `text` and `reaction` the draft's, as a new version beside the run's own.

    The text may be empty beside a reaction, which then goes alone.

    Returns:
        The draft's words as they now stand.

    Raises:
        Refused: (`inside_run`) inside one of canopy's ticks or runs; (`unknown`) no such draft; a status that takes no
            edit, named for it, such as `sent`; (`bad_text`) a text canopy would not keep, for the reason a run's
            draft would be refused, or none without a reaction; (`no_reaction`) a reaction on a draft that is not a
            thread's.
    """
    conversation.check_operator()
    draft = find(conn, run_id, number)
    _check_open(draft)
    if reaction is not None and draft.kind is not DraftKind.THREAD:
        raise conversation.Refused(
            "no_reaction",
            f"run {run_id}'s draft {number} is not a thread's; only a review comment takes a reaction",
        )
    try:
        body = drafts.check_words(text, reaction)
    except TextRefused as e:
        raise conversation.Refused("bad_text", str(e)) from e
    current = drafts.text_of(conn, draft.id)
    if (body, reaction) == (current.body, current.reaction):
        return current
    with db.transaction(conn):
        records.insert(
            records.DraftVersion,
            draft_id=draft.id,
            version=current.version + 1,
            body=body,
            author=DraftAuthor.OPERATOR,
            channel=channel,
            created_at=db.now(),
            reaction=reaction,
        ).run(conn)
    return drafts.text_of(conn, draft.id)


def to_ticket(conn: sqlite3.Connection, config: Config, run_id: int, number: int) -> records.Draft:
    """Point a ticket's draft at its run's own ticket: the page `tracker.ticket_url` names for the ticket's key.

    An older run's draft records the URL its worker gave, and a typo in it leaves a draft the poster refuses every
    send of (#2621). This puts the ticket's page in its place, which a send names, so the poster checks it as before.
    The draft's words, and so its hash, stay as they are. Pointing one at the page it names already changes nothing.

    Returns:
        The draft as it now stands.

    Raises:
        Refused: (`inside_run`); (`unknown`) no such draft; a status that takes no edit, named for it; (`not_ticket`)
            a PR's draft, which goes where its PR is; (`no_page`) `tracker.ticket_url` is unset, so canopy knows no
            page for the ticket.
    """
    conversation.check_operator()
    draft = find(conn, run_id, number)
    _check_open(draft)
    where = f"run {run_id}'s draft {number}"
    if draft.kind is not DraftKind.TICKET:
        raise conversation.Refused("not_ticket", f"{where} is not a ticket's; it goes to {draft.pr_url}")
    page = config.tracker.page_of(draft.ticket_key)
    if page is None:
        raise conversation.Refused(
            "no_page",
            f"tracker.ticket_url is unset, so canopy knows no page for {draft.ticket_key}; set it, or drop {where} "
            "and post its words yourself",
        )
    if page == draft.issue_url:
        return draft
    with db.transaction(conn):
        # Only while it still waits: a send that claimed it since names the page it had. The refusal its last send met
        # was about the page it no longer names, so it goes too.
        changed = (
            records.update(records.Draft)
            .set(issue_url=page, why=None)
            .where("id = ?", draft.id)
            .where("status = ?", DraftStatus.WAITING)
            .run(conn)
        ).rowcount
    found = find(conn, run_id, number)
    if not changed:
        raise conversation.Refused(found.status, f"{where} is {found.status}")
    return found


def drop(conn: sqlite3.Connection, run_id: int, numbers: Iterable[int], *, undo: bool = False) -> list[records.Draft]:
    """Drop drafts, so nobody sends them, or with `undo` take a drop back. Dropping one already dropped changes nothing.

    Returns:
        The drafts as they now stand, in the order named.

    Raises:
        Refused: (`inside_run`); (`unknown`) no such draft; a status that cannot be dropped or taken back, named for it.
    """
    conversation.check_operator()
    found = [find(conn, run_id, n) for n in dict.fromkeys(numbers)]
    with db.transaction(conn):
        for draft in found:
            if undo:
                if draft.status is not DraftStatus.DROPPED:
                    raise conversation.Refused(draft.status, f"run {run_id}'s draft {draft.number} is not dropped")
                # Back to where it stood: a draft no read has checked yet waits on one again.
                back = DraftStatus.UNCHECKED if draft.kind is not DraftKind.TICKET and not draft.checked_at else None
                status, why = back or DraftStatus.WAITING, None
            elif draft.status is DraftStatus.DROPPED:
                continue
            else:
                _check_open(draft)
                status, why = DraftStatus.DROPPED, "dropped by the operator"
            records.update(records.Draft).set(status=status, why=why).where("id = ?", draft.id).run(conn)
    return [d for d in (drafts.get(conn, d.id) for d in found) if d is not None]


def settle(conn: sqlite3.Connection, run_id: int, number: int, *, sent: bool) -> records.Draft:
    """Settle an unconfirmed draft by the operator's word: it was posted, or it was not and may be sent again.

    A PR's drafts are settled by a whole read of the PR (`settle_unconfirmed`); a ticket's has no reader, so the
    operator looks at the ticket and says.

    Returns:
        The draft as it now stands.

    Raises:
        Refused: (`inside_run`); (`unknown`) no such draft; (`not_unconfirmed`) it is not.
    """
    conversation.check_operator()
    draft = find(conn, run_id, number)
    if draft.status is not DraftStatus.UNCONFIRMED:
        raise conversation.Refused("not_unconfirmed", f"run {run_id}'s draft {number} is {draft.status}")
    with db.transaction(conn):
        if sent:
            (
                records.update(records.Draft)
                .set(status=DraftStatus.SENT, sent_at=db.now(), why="settled sent by the operator")
                .where("id = ?", draft.id)
                .run(conn)
            )
        else:
            _unclaim(conn, [draft.id], why="settled unsent by the operator")
    found = drafts.get(conn, draft.id)
    if found is None:
        raise conversation.Refused("unknown", f"run {run_id} has no draft {number}")
    return found


def _check_open(draft: records.Draft) -> None:
    """Refuse an edit or a drop of a draft past both: one sent, sending, staged, superseded, refused, or unconfirmed.

    Raises:
        Refused: Named for the draft's status.
    """
    if draft.status not in (DraftStatus.WAITING, DraftStatus.UNCHECKED):
        raise conversation.Refused(draft.status, f"run {draft.run_id}'s draft {draft.number} is {draft.status}")


@dataclass(frozen=True)
class Wanted:
    """A draft the operator sends: its run, its number, and the hash of its text as they last saw it."""

    run_id: int
    number: int
    hash: str


@dataclass
class Sent:
    """What a send or a stage did: the drafts posted, staged, posted before, failed, and unconfirmed."""

    posted: list[records.Draft] = field(default_factory=list)
    already: list[records.Draft] = field(default_factory=list)
    failed: list[tuple[records.Draft, str]] = field(default_factory=list)
    unconfirmed: list[records.Draft] = field(default_factory=list)
    staged: list[records.Draft] = field(default_factory=list)
    #: The PRs whose drafts went into the operator's own pending review there, rather than one canopy opened.
    joined: list[str] = field(default_factory=list)


def send(
    conn: sqlite3.Connection,
    config: Config,
    runner: procs.Runner,
    wanted: Sequence[Wanted],
    *,
    channel: str,
    log: logs.TickAdapter,
) -> Sent:
    """Send drafts, each exactly as the operator last saw it, as their own words (DESIGN §29, Sending).

    Every check runs before anything posts, and a refusal posts nothing: each draft must wait on the operator, with the
    text its hash names; each PR is read again whole; and a comment on a draft's thread since its basis refuses
    `thread_changed`, moving the basis so sending again posts. A draft already sent records nothing new.

    Returns:
        What was posted, already posted, failed, or left unconfirmed.

    Raises:
        Refused: (`inside_run`); (`unknown`); a status that cannot be sent, named for it; (`stale`) a text changed since
            the operator saw it; (`unchecked`) a PR not read whole now; (`thread_changed`); (`staged`) its PR holds a
            review the operator staged; (`no_post`) no command posts there.
    """
    return _deliver(conn, config, runner, wanted, channel=channel, log=log, submit=True)


def stage(
    conn: sqlite3.Connection,
    config: Config,
    runner: procs.Runner,
    wanted: Sequence[Wanted],
    *,
    channel: str,
    log: logs.TickAdapter,
) -> Sent:
    """Stage drafts in a pending review on each one's PR, for the operator to finish and submit there themselves.

    Every check a send makes runs first, and each draft must be a PR's. Each PR's drafts go into one review, its own
    comment as the review's body, and are `staged` until a whole read of the PR settles them. Their reactions are
    added at once, since GitHub has no pending one, and a draft that is a reaction alone is sent.

    Returns:
        What was staged, sent (a reaction alone), already posted, failed, or left unconfirmed.

    Raises:
        Refused: As `send` does; (`not_pr`) a ticket's draft, which has no review.
    """
    return _deliver(conn, config, runner, wanted, channel=channel, log=log, submit=False)


def post_ticket(
    conn: sqlite3.Connection,
    config: Config,
    runner: procs.Runner,
    run_id: int,
    *,
    log: logs.TickAdapter,
) -> Sent:
    """Post run `run_id`'s comment on its ticket, its report or its question, as the harness, not the operator (§29).

    Call once the run is closed. Only a run whose prompt asked for its ticket's comment in its drafts has one, and only
    on a public ticket with a `tracker` source that posts. It goes through that source's `post_cmd`, with the workers'
    marks added (D069), since it is the run's word, not the operator's. It names the ticket by its key alone, so the
    poster puts it on that ticket at the site the operator named, and never where a worker's URL points. It is claimed
    as a send is, so it is posted at most once. A comment the post refused, or that cannot be posted now, waits for the
    operator to send, edit, or drop, as any draft does; one whose post ended without saying is `unconfirmed`. A run on a
    router posts it naming the models that served the run (`_routed`), so call it once the run's session is read.

    Returns:
        What was posted, failed, or left unconfirmed; nothing for a run with no ticket comment waiting.
    """
    outcome = Sent()
    rendered = run_replies(conn, run_id)
    if rendered is None or not rendered.ticket_drafts:
        return outcome
    trust = config.trust
    # One transaction reads the draft, its text, and the ticket's privacy, and claims it, so an edit, a drop, or a
    # private start lands wholly before the claim, and is seen, or after it.
    with db.transaction(conn):
        found = (
            records.select(records.Draft)
            .where("run_id = ?", run_id)
            .where("kind = ?", DraftKind.TICKET)
            .where("status = ?", DraftStatus.WAITING)
            .one(conn)
        )
        if found is None:
            return outcome
        version = drafts.text_of(conn, found.id)
        text = version.body + _routed(conn, config, run_id)
        body = conversation.mark(text, trust.comment_prefix, trust.comment_suffix)
        said = {"run_id": run_id, "draft": found.number, "ticket": found.ticket_key}
        left = _not_postable(conn, config, found, body)
        if left is not None:
            _unclaim(conn, [found.id], why=f"canopy did not post it: {left}; send it yourself, or drop it")
        else:
            (
                records.update(records.Draft)
                .set(
                    status=DraftStatus.SENDING,
                    send_started_at=db.now(),
                    send_version=version.version,
                    sent_channel=HARNESS,
                )
                .where("id = ?", found.id)
                .run(conn)
            )
    if left is not None:
        log.warning("ticket comment left for the operator", extra={**said, "why": left})
        return outcome
    key = _Key(pr=None, issue=None, ticket=found.ticket_key)
    source = _poster(config, key)
    try:
        _post(conn, source, runner, key=key, group=[found], outcome=outcome, log=log, submit=True, body=body)
    except BaseException:
        # Cut short, by a stop signal or anything else, after the claim: the post may have reached the tracker.
        _unconfirmed(conn, [found], None, outcome)
        raise
    if outcome.failed:
        log.warning("ticket comment left for the operator", extra={**said, "why": outcome.failed[0][1]})
    return outcome


def _routed(conn: sqlite3.Connection, config: Config, run_id: int) -> str:
    """Return what the harness adds to run `run_id`'s ticket comment of the models that served it, when a router did.

    Its commits' trailer names the router canopy asked for, as a router, since it is written before the run
    (`prompts.commit_trailer`); which models it routed to is known only once the run's session is read (`run_models`),
    so the comment, posted after, names them, in the harness's own words. A name not shaped as a model's is left out.

    Returns:
        A paragraph to append, or "" for a run on no router, or whose session named no model.
    """
    run = records.select(records.Run).where("id = ?", run_id).one(conn)
    if run is None or run.model is None or not agent_models.is_router(run.model, config.runtime.routers):
        return ""
    served = [m.model for m in run_models.of_run(conn, "runs", run_id) if MODEL_RE.fullmatch(m.model)]
    if not served:
        return ""
    return f"\n\nThe router {run.model} served this run with {', '.join(served)}."


def _not_postable(conn: sqlite3.Connection, config: Config, draft: records.Draft, body: str) -> str | None:
    """Why the harness does not post a run's ticket comment now, or None when it may.

    Returns:
        The reason, in the harness's words: the ticket became private, no `tracker` source posts any more, or the
        marks are not ones a reader would know the comment by.
    """
    trust = config.trust
    if conversation.start_of(conn, draft.ticket_key) is not None:
        return "the ticket is private now, and a private ticket's work never reaches the tracker"
    if not notify_words(config.connect.tracker().post_cmd):
        return "no [connect.sources] post_cmd posts to the ticket now"
    if not conversation.worker_marked(body, trust.comment_prefix, trust.comment_suffix):
        # Unmarked, it would read as the operator's own words, as `done_comments.note` refuses one too.
        return "the workers' marks would not mark it, so it would read as your own"
    return None


def _deliver(
    conn: sqlite3.Connection,
    config: Config,
    runner: procs.Runner,
    wanted: Sequence[Wanted],
    *,
    channel: str,
    log: logs.TickAdapter,
    submit: bool,
) -> Sent:
    conversation.check_operator()
    outcome = Sent()
    chosen: dict[int, records.Draft] = {}
    seen: dict[int, str] = {}
    for w in wanted:
        draft = find(conn, w.run_id, w.number)
        if draft.status is DraftStatus.SENT:
            outcome.already.append(draft)
            continue
        _check_sendable(conn, draft, w.hash)
        if not submit and draft.kind is DraftKind.TICKET:
            where = f"run {draft.run_id}'s draft {draft.number}"
            raise conversation.Refused("not_pr", f"{where} is a ticket's comment, which no review holds; send it")
        chosen[draft.id] = draft
        seen[draft.id] = w.hash
    if not chosen:
        return outcome
    groups = _groups(chosen.values())
    sources = {key: _poster(config, key) for key in groups}
    prs = [k for k in groups if k.pr is not None]
    _check_threads(conn, config, runner, keys=prs, groups=groups, log=log)
    _check_none_staged(conn, [k.pr for k in prs if k.pr is not None])
    _claim(conn, chosen.values(), seen, channel)
    for key, group in groups.items():
        _post(conn, sources[key], runner, key=key, group=group, outcome=outcome, log=log, submit=submit)
    return outcome


def _check_sendable(conn: sqlite3.Connection, draft: records.Draft, seen: str) -> None:
    """Refuse a draft that does not wait on the operator, or whose text is not the one they saw.

    Raises:
        Refused: Named for its status, or `stale`.
    """
    where = f"run {draft.run_id}'s draft {draft.number}"
    match draft.status:
        case DraftStatus.WAITING:
            pass
        case DraftStatus.UNCHECKED:
            raise conversation.Refused("unchecked", f"{where} waits on a whole read of {draft.pr_url}")
        case DraftStatus.UNCONFIRMED:
            raise conversation.Refused(
                "unconfirmed",
                f"{where} may have been posted already; a read of its PR, or `canopy draft settle`, says",
            )
        case DraftStatus.STAGED:
            raise conversation.Refused("staged", f"{where} is in the review you staged on {draft.pr_url}: {_FINISH}")
        case DraftStatus.SUPERSEDED | DraftStatus.DROPPED | DraftStatus.REFUSED | DraftStatus.SENDING:
            raise conversation.Refused(draft.status, f"{where} is {draft.status}: {draft.why or 'not sendable'}")
        case DraftStatus.SENT:
            pass
        case _:
            assert_never(draft.status)
    current = hash_of_version(drafts.text_of(conn, draft.id))
    if current != seen:
        raise conversation.Refused("stale", _changed(draft, current))


#: What the operator does with a review they staged, which a refusal for it says.
_FINISH: Final = "submit or delete it on GitHub, and the next read of the PR settles it"


def _check_none_staged(conn: sqlite3.Connection, prs: Iterable[str]) -> None:
    """Refuse to post on a PR that holds a review the operator staged: GitHub keeps one pending review a person.

    Raises:
        Refused: (`staged`), naming the PR.
    """
    for pr in prs:
        # A review's draft staged on the PR holds GitHub's pending review as well (DESIGN §34).
        staged = sql.union(
            sql.select("1").from_("drafts").where("pr_url = ?", pr).where("status = ?", DraftStatus.STAGED),
            sql.select("1")
            .from_("review_drafts")
            .where("pr_url = ?", pr)
            .where("status = ?", ReviewDraftStatus.STAGED),
        )
        if records.exists(conn, staged):
            raise conversation.Refused("staged", f"{pr} holds a review you staged: {_FINISH}")


def _changed(draft: records.Draft, current: str) -> str:
    return f"run {draft.run_id}'s draft {draft.number}'s text changed since you saw it: it is {current} now"


@dataclass(frozen=True)
class _Key:
    """Where a group of drafts posts: a PR, or a ticket's issue."""

    pr: str | None
    issue: str | None
    ticket: str


def _groups(chosen: Iterable[records.Draft]) -> dict[_Key, list[records.Draft]]:
    found: dict[_Key, list[records.Draft]] = {}
    for d in sorted(chosen, key=lambda d: (d.run_id, d.number)):
        key = (
            _Key(pr=None, issue=d.issue_url, ticket=d.ticket_key)
            if d.kind is DraftKind.TICKET
            else _Key(pr=d.pr_url, issue=None, ticket=d.ticket_key)
        )
        found.setdefault(key, []).append(d)
    return found


def _poster(config: Config, key: _Key) -> Source:
    """The source whose `post_cmd` posts the group at `key`.

    Returns:
        The `vcs` source for a PR, the `tracker` source for a ticket.

    Raises:
        Refused: (`no_post`) no source posts there.
    """
    source = config.connect.vcs() if key.pr is not None else config.connect.tracker()
    if not notify_words(source.post_cmd):
        where = key.pr or f"{key.ticket}'s ticket"
        raise conversation.Refused("no_post", f"no [connect.sources] post_cmd posts to {where}")
    return source


def _check_threads(
    conn: sqlite3.Connection,
    config: Config,
    runner: procs.Runner,
    *,
    keys: Sequence[_Key],
    groups: Mapping[_Key, Sequence[records.Draft]],
    log: logs.TickAdapter,
) -> None:
    """Read each PR again whole, and refuse a draft whose thread has a comment newer than its basis.

    Raises:
        Refused: (`unchecked`) a PR not read whole now; (`thread_changed`) a comment arrived, which the refusal names.
    """
    prs = [k.pr for k in keys if k.pr is not None]
    if not prs:
        return
    read = observe.read(conn, config, runner, prs, log)
    missed = [pr for pr in prs if pr not in read.whole]
    if missed:
        raise conversation.Refused("unchecked", f"could not read {', '.join(missed)} whole now: {read.failure}")
    settle_by_read(conn, read.whole)
    changed: list[str] = []
    with db.transaction(conn):
        for key in keys:
            for draft in groups[key]:
                if draft.kind is not DraftKind.THREAD:
                    continue
                newer = _newer_comments(conn, draft)
                if newer:
                    records.update(records.Draft).set(basis=newer[-1].created_at).where("id = ?", draft.id).run(conn)
                    changed.extend(_quoted(draft, c) for c in newer)
    if changed:
        raise conversation.Refused(
            "thread_changed",
            "a comment arrived after the draft was made; read it, then send again: " + "; ".join(changed),
        )


def _newer_comments(conn: sqlite3.Connection, draft: records.Draft) -> list[records.ObservedReview]:
    """The comments on the draft's thread newer than its basis, but the operator's sent ones and a pending review's.

    The operator sent theirs through canopy, and nobody else sees a pending review's. Nor one the operator ignores
    (DESIGN §30): a sign-off on the thread changes nothing a reply answers.

    Returns:
        The comments, oldest first.
    """
    sent = (
        sql.select("sent_comment_id")
        .from_("drafts")
        .where("pr_url = ?", draft.pr_url)
        .where("sent_comment_id IS NOT NULL")
    )
    pending = (
        sql.select("1")
        .from_("observed_reviews r")
        .where("r.pr_url = o.pr_url")
        .where("r.item = ?", ReviewItem.REVIEW)
        .where("r.id = o.review_id")
        .where("r.state = ?", ReviewState.PENDING)
    )
    return (
        records.select(records.ObservedReview, "o")
        .where("o.pr_url = ?", draft.pr_url)
        .where("o.item = ?", ReviewItem.COMMENT)
        .where("o.thread_id = ?", draft.thread_id)
        .where("o.created_at > ?", draft.basis)
        .where("o.ignored = 0")
        .where("o.id NOT IN ({})", sent)
        .where("NOT EXISTS ({})", pending)
        .order_by("o.created_at, o.id")
        .all(conn)
    )


def _quoted(draft: records.Draft, comment: records.ObservedReview) -> str:
    body = " ".join(comment.body.split())
    cut = body if len(body) <= _MAX_QUOTED else f"{body[:_MAX_QUOTED]}…"
    return f"draft {draft.number} of run {draft.run_id}: comment {comment.id} by {comment.author}: {cut}"


def _claim(conn: sqlite3.Connection, chosen: Iterable[records.Draft], seen: Mapping[int, str], channel: str) -> None:
    """Claim the drafts for this send, so two sends at once post them once, each at the text the operator saw.

    The hash is checked again here, since the PRs were read between the first check and this one, and an edit may have
    come in meanwhile; once claimed, a draft takes no edit, so what posts is the version claimed.

    Raises:
        Refused: (`stale`) a text changed since the operator saw it; (`moved`) a ticket's draft was pointed at another
            page since it was read; (`sending`, or the status it now has) another send claimed one first, or it changed
            since it was read.
    """
    now = db.now()
    with db.transaction(conn):
        for draft in chosen:
            text = drafts.text_of(conn, draft.id)
            current = hash_of_version(text)
            if current != seen[draft.id]:
                raise conversation.Refused("stale", _changed(draft, current))
            version = text.version
            claimed = (
                records.update(records.Draft)
                .set(status=DraftStatus.SENDING, send_started_at=now, send_version=version, sent_channel=channel)
                .where("id = ?", draft.id)
                .where("status = ?", DraftStatus.WAITING)
                # A ticket's draft pointed elsewhere since it was read (`to_ticket`) would post where it no longer goes.
                .where("issue_url IS ?", draft.issue_url)
                .run(conn)
            ).rowcount
            if not claimed:
                now_is = drafts.get(conn, draft.id)
                where = f"run {draft.run_id}'s draft {draft.number}"
                if now_is is not None and now_is.issue_url != draft.issue_url:
                    raise conversation.Refused(
                        "moved",
                        f"{where} was pointed at {now_is.issue_url} as this send checked it",
                    )
                status = now_is.status if now_is is not None else "unknown"
                raise conversation.Refused(status, f"{where} became {status} while this send checked it")


def _post(
    conn: sqlite3.Connection,
    source: Source,
    runner: procs.Runner,
    *,
    key: _Key,
    group: Sequence[records.Draft],
    outcome: Sent,
    log: logs.TickAdapter,
    submit: bool,
    body: str | None = None,
) -> None:
    """Post one PR's drafts as one review, or stage them, or a ticket's draft as one comment, and record each's fate.

    `body`, for a ticket's draft, is the text to post in place of the draft's own: the harness's, marked.
    """
    versions = {d.id: drafts.text_of(conn, d.id) for d in group}
    texts = {i: v.body for i, v in versions.items()}
    if key.pr is not None:
        body = next((texts[d.id] for d in group if d.kind is DraftKind.PR), None)
        replies = [_reply(d, versions[d.id]) for d in group if d.kind is DraftKind.THREAD]
        request: dict[str, object] = {
            "pr": key.pr,
            "delete_pending": _left_pending(conn, key.pr),
            "body": body,
            "replies": replies,
        }
        if not submit:
            request["submit"] = False
    else:
        [draft] = group
        # A ticket named by its key alone goes where the poster's own site names: the harness's ticket comments do.
        named = {"issue": key.issue} if key.issue is not None else {}
        request = {**named, "ticket": key.ticket, "body": texts[draft.id] if body is None else body}
    try:
        result = runner.run(
            notify_words(source.post_cmd),
            stdin=json.dumps(request),
            timeout=source.timeout_minutes * 60,
        )
    except procs.ProcError as e:
        # It never started, so it posted nothing.
        _back(conn, group, outcome, f"the post command did not start: {e}", None)
        log.warning("drafts not posted", extra={"drafts": [d.id for d in group], "reason": str(e)})
        return
    lines = _post_lines(result.stdout)
    _reacted(conn, group, versions, lines)
    said = result.stderr.strip()[-_MAX_STDERR:]
    end = lines.get("end")
    pending = lines.get("pending")
    if end is not None and end.get("submitted") is True:
        _posted(conn, group, lines, outcome)
    elif end is not None and end.get("staged") is True:
        # A reaction alone went at once, so it is sent; the rest wait in the review.
        alone = [d for d in group if d.kind is DraftKind.THREAD and not versions[d.id].body]
        held = [d for d in group if d not in alone]
        # A staged review, or a reply in it, that a read cannot find by its id is not one canopy can settle as staged.
        if pending is not None and _int(pending.get("id")) is not None and _replies_known(held, lines):
            # Before `_staged`, since `_posted` clears the PR's pending review, which is the staged one.
            if alone:
                _posted(conn, alone, lines, outcome)
            _staged(conn, held, lines, pending, outcome)
        else:
            _unconfirmed(conn, group, pending, outcome)
    elif end is not None:
        # Nothing was posted; or a stage stopped part way into the operator's own pending review, left as it was.
        why = f"{NOT_POSTED}: {said or 'the post command refused'}"
        _back(conn, group, outcome, _stopped_in_joined(group, lines, said) if end.get("joined") is True else why, end)
    elif key.pr is not None and pending is None:
        # It opened no review, so it posted nothing. A ticket's comment has no review: without an end it may be posted.
        _back(conn, group, outcome, f"{NOT_POSTED}: {said or 'the post command failed'}", None)
    else:
        _unconfirmed(conn, group, pending, outcome)
    log.info(
        "drafts sent",
        extra={
            "drafts": [d.id for d in group],
            "submitted": bool(end and end.get("submitted")),
            "staged": bool(end and end.get("staged")),
            "stderr": said,
        },
    )


def _stopped_in_joined(group: Sequence[records.Draft], lines: Mapping[str, Mapping[str, object]], said: str) -> str:
    """Why a stage into the operator's own pending review stopped part way, by the replies the post says it holds.

    Returns:
        The reason, as each draft's `why` says it.
    """
    refused = said or "the post command refused"
    replies = [d for d in group if d.kind is DraftKind.THREAD]
    held = sum(1 for d in replies if f"comment:{d.comment_id}" in lines)
    if not held:
        # Counted by its replies alone: whether GitHub took the body before it stopped is not known, so not said.
        return (
            f"none of its replies are in your pending review on GitHub, which canopy left as it was, and staging again "
            f"adds only what is missing: {refused}"
        )
    return (
        f"GitHub refused part of it: {held} of its {len(replies)} replies are in your pending review on GitHub, which "
        f"canopy left as it was, and staging again adds only what is missing: {refused}"
    )


def _reply(draft: records.Draft, version: records.DraftVersion) -> dict[str, object]:
    """A thread's draft as the post command takes it: the comment it answers, its text, and its reaction, if any.

    Returns:
        The reply, with no `text` for a reaction sent alone and no `reaction` for a draft with none.
    """
    reply: dict[str, object] = {"comment": draft.comment_id}
    if version.body:
        reply["text"] = version.body
    if version.reaction is not None:
        reply["reaction"] = version.reaction
    return reply


def _reacted(
    conn: sqlite3.Connection,
    group: Sequence[records.Draft],
    versions: Mapping[int, records.DraftVersion],
    lines: Mapping[str, Mapping[str, object]],
) -> None:
    """Record each reaction the post command says it added, whatever became of the rest of the post.

    A reaction is added before the review is opened, and stays on GitHub if the review then fails, so the draft keeps
    it even when it waits again.
    """
    now = db.now()
    with db.transaction(conn):
        for d in group:
            # Only a thread's draft holds a reaction.
            reaction = versions[d.id].reaction
            if reaction is not None and lines.get(f"reaction:{d.comment_id}", {}).get("reaction") == reaction:
                records.update(records.Draft).set(reacted=reaction, reacted_at=now).where("id = ?", d.id).run(conn)


def _left_pending(conn: sqlite3.Connection, pr: str) -> str | None:
    """The pending review an earlier post left on `pr`, which this one deletes first; never one the operator staged.

    Returns:
        Its node id, or None when no post left one.
    """
    return records.fetch_value(
        conn,
        str,
        sql.select("pending_review")
        .from_("drafts")
        .where("pr_url = ?", pr)
        .where("pending_review IS NOT NULL")
        .where_not_in("status", (DraftStatus.UNCONFIRMED, DraftStatus.STAGED))
        .limit(1),
    )


def _post_lines(stdout: str) -> dict[str, dict[str, object]]:
    """The post command's lines by kind, the last of each.

    A comment's or a reaction's is keyed by the comment it names, `comment:<id>` or `reaction:<id>`.

    Returns:
        The lines, each a JSON object.
    """
    found: dict[str, dict[str, object]] = {}
    for text in stdout.splitlines():
        try:
            raw: object = json.loads(text)
        except json.JSONDecodeError:
            continue
        if not isinstance(raw, dict):
            continue
        line = {str(k): v for k, v in raw.items()}
        kind = str(line.get("kind"))
        if kind in {"comment", "reaction"} and "comment" in line:
            kind = f"{kind}:{line['comment']}"
        found[kind] = line
    return found


def _int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _str(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _posted(
    conn: sqlite3.Connection,
    group: Sequence[records.Draft],
    lines: Mapping[str, Mapping[str, object]],
    outcome: Sent,
) -> None:
    review = lines.get("review", {})
    issue_comment = lines.get("comment", {})
    now = db.now()
    with db.transaction(conn):
        for d in group:
            match d.kind:
                case DraftKind.THREAD:
                    # A reaction sent alone posts no comment: its line names the comment it went on.
                    line = lines.get(f"comment:{d.comment_id}") or lines.get(f"reaction:{d.comment_id}", {})
                case DraftKind.PR:
                    line = review
                case DraftKind.TICKET:
                    line = issue_comment
                case _:
                    assert_never(d.kind)
            (
                records.update(records.Draft)
                .set(
                    status=DraftStatus.SENT,
                    sent_at=now,
                    sent_comment_id=_int(line.get("id")) if d.kind is not DraftKind.PR else None,
                    sent_review_id=_int(review.get("id")),
                    sent_url=_str(line.get("url")),
                    pending_review=None,
                    pending_review_id=None,
                    why=None,
                )
                .where("id = ?", d.id)
                .run(conn)
            )
        pr = group[0].pr_url
        if pr is not None:
            # The pending review an earlier post left was deleted first.
            (
                records.update(records.Draft)
                .set(pending_review=None, pending_review_id=None)
                .where("pr_url = ?", pr)
                .run(conn)
            )
    outcome.posted.extend(d for d in (drafts.get(conn, d.id) for d in group) if d is not None)


def _replies_known(group: Sequence[records.Draft], lines: Mapping[str, Mapping[str, object]]) -> bool:
    """Whether the post named each thread's draft's new comment by its id, which a staged draft is known by.

    Returns:
        True when every reply in `group` has its `comment` line, with an id.
    """
    return all(
        _int(lines.get(f"comment:{d.comment_id}", {}).get("id")) is not None
        for d in group
        if d.kind is DraftKind.THREAD
    )


def _staged(
    conn: sqlite3.Connection,
    group: Sequence[records.Draft],
    lines: Mapping[str, Mapping[str, object]],
    pending: Mapping[str, object],
    outcome: Sent,
) -> None:
    """A stage that holds every draft in its pending review: each is `staged`, a reply known by its comment's id."""
    node, review_id = _opened(pending), _int(pending.get("id"))
    with db.transaction(conn):
        for d in group:
            # A thread's line names the comment it answered; the PR's own draft is the review's body.
            comment: Mapping[str, object] = (
                lines.get(f"comment:{d.comment_id}", {}) if d.kind is DraftKind.THREAD else {}
            )
            (
                records.update(records.Draft)
                .set(
                    status=DraftStatus.STAGED,
                    why=None,
                    pending_review=node,
                    pending_review_id=review_id,
                    sent_comment_id=_int(comment.get("id")),
                    sent_url=_str(comment.get("url")),
                )
                .where("id = ?", d.id)
                .run(conn)
            )
    outcome.staged.extend(d for d in (drafts.get(conn, d.id) for d in group) if d is not None)
    pr = group[0].pr_url if group else None
    if pending.get("joined") is True and pr is not None:
        outcome.joined.append(pr)


def _opened(pending: Mapping[str, object]) -> str | None:
    """The node id of the pending review the poster's `pending` line names, kept only for one canopy opened.

    A later post deletes the pending review by that id, so a review the poster joined, the operator's own, keeps none.

    Returns:
        The node id, or None.
    """
    return None if pending.get("joined") is True else _str(pending.get("review"))


def _back(
    conn: sqlite3.Connection,
    group: Sequence[records.Draft],
    outcome: Sent,
    why: str,
    end: Mapping[str, object] | None,
) -> None:
    """A post that posted nothing: its drafts wait again, keeping a pending review it could not delete."""
    left = _str(end.get("pending")) if end is not None else None
    with db.transaction(conn):
        _unclaim(conn, [d.id for d in group], why=why)
        if left is not None:
            records.update(records.Draft).set(pending_review=left).where_in("id", [d.id for d in group]).run(conn)
    outcome.failed.extend((d, why) for d in group)


def _unclaim(conn: sqlite3.Connection, ids: Sequence[int], *, why: str) -> None:
    (
        records.update(records.Draft)
        .set(status=DraftStatus.WAITING, why=why, send_started_at=None, send_version=None, sent_channel=None)
        .where_in("id", ids)
        .run(conn)
    )


def _unconfirmed(
    conn: sqlite3.Connection,
    group: Sequence[records.Draft],
    pending: Mapping[str, object] | None,
    outcome: Sent,
) -> None:
    """A post that may have posted: its drafts are unconfirmed until a read, or the operator, settles them."""
    node = _opened(pending) if pending is not None else None
    review_id = _int(pending.get("id")) if pending is not None else None
    with db.transaction(conn):
        (
            records.update(records.Draft)
            .set(
                status=DraftStatus.UNCONFIRMED,
                why="the post ended without saying whether it submitted",
                pending_review=node,
                pending_review_id=review_id,
            )
            .where_in("id", [d.id for d in group])
            .run(conn)
        )
    outcome.unconfirmed.extend(d for d in (drafts.get(conn, d.id) for d in group) if d is not None)


def settle_by_read(conn: sqlite3.Connection, whole: Iterable[str]) -> list[records.Draft]:
    """Settle the unconfirmed and staged drafts of the PRs just read whole, by their pending review's id, never by text.

    For an unconfirmed send, that review submitted means the drafts were posted, each reply known by its thread; still
    pending, or gone, means nothing was, and they wait again, a pending one to be deleted by the next post. A staged
    draft is the operator's to submit on GitHub, so one still pending stays staged; see `_settle_staged`.

    Returns:
        The drafts settled, as they now stand: those a staged review still holds are not among them.
    """
    settled: list[int] = []
    prs = sorted(set(whole))
    with db.transaction(conn):
        for pr in prs:
            for d in (
                records.select(records.Draft)
                .where("pr_url = ?", pr)
                .where_in("status", (DraftStatus.UNCONFIRMED, DraftStatus.STAGED))
                .where("pending_review_id IS NOT NULL")
                .all(conn)
            ):
                if d.status is DraftStatus.UNCONFIRMED:
                    _settle_one(conn, d)
                    settled.append(d.id)
                elif _settle_staged(conn, d):
                    settled.append(d.id)
    return [d for d in (drafts.get(conn, i) for i in settled) if d is not None]


def _settle_staged(conn: sqlite3.Connection, draft: records.Draft) -> bool:
    """Settle a staged draft by what the read found of its review: still pending, submitted, or gone.

    Submitted, the draft is sent, unless the operator took its reply out of the review first, when it is dropped. Gone,
    the operator deleted the review on GitHub, and the draft waits on them again.

    Returns:
        Whether it is settled; False while the review is pending.
    """
    review = records.fetch_one(conn, records.ObservedReview, _review_of(draft))
    if review is not None and review.state is ReviewState.PENDING:
        return False
    if review is None:
        _unclaim(conn, [draft.id], why="the review you staged was deleted on GitHub")
        (
            records.update(records.Draft)
            .set(pending_review=None, pending_review_id=None, sent_comment_id=None, sent_url=None)
            .where("id = ?", draft.id)
            .run(conn)
        )
        return True
    comment = None
    if draft.kind is DraftKind.THREAD:
        comment = records.fetch_one(
            conn,
            records.ObservedReview,
            _comments_of(draft.pr_url, review.id).where("id = ?", draft.sent_comment_id),
        )
        if comment is None:
            (
                records.update(records.Draft)
                .set(
                    status=DraftStatus.DROPPED,
                    why="taken out of the review you staged before you submitted it",
                    pending_review=None,
                    pending_review_id=None,
                    sent_comment_id=None,
                    sent_url=None,
                )
                .where("id = ?", draft.id)
                .run(conn)
            )
            return True
    (
        records.update(records.Draft)
        .set(
            status=DraftStatus.SENT,
            sent_at=db.now(),
            sent_review_id=review.id,
            sent_url=comment.url if comment is not None else review.url,
            pending_review=None,
            pending_review_id=None,
            why="submitted by the operator on GitHub",
        )
        .where("id = ?", draft.id)
        .run(conn)
    )
    return True


def _settle_one(conn: sqlite3.Connection, draft: records.Draft) -> None:
    review = records.fetch_one(conn, records.ObservedReview, _review_of(draft))
    if review is None or review.state is ReviewState.PENDING:
        pending = draft.pending_review if review is not None else None
        _unclaim(conn, [draft.id], why="the read found nothing posted")
        (
            records.update(records.Draft)
            .set(pending_review=pending, pending_review_id=None)
            .where("id = ?", draft.id)
            .run(conn)
        )
        return
    comment = None
    if draft.kind is DraftKind.THREAD:
        comment = records.fetch_one(
            conn,
            records.ObservedReview,
            _comments_of(draft.pr_url, review.id).where("thread_id = ?", draft.thread_id),
        )
    (
        records.update(records.Draft)
        .set(
            status=DraftStatus.SENT,
            sent_at=db.now(),
            sent_comment_id=None if comment is None else comment.id,
            sent_review_id=review.id,
            sent_url=(comment.url if comment is not None else review.url),
            pending_review=None,
            pending_review_id=None,
            why="settled sent by a read",
        )
        .where("id = ?", draft.id)
        .run(conn)
    )


def _review_of(draft: records.Draft) -> sql.Select:
    """The observed review a draft's send left pending, by its id.

    Returns:
        The query of its row.
    """
    return (
        sql.select("*")
        .from_("observed_reviews")
        .where("pr_url = ?", draft.pr_url)
        .where("item = ?", ReviewItem.REVIEW)
        .where("id = ?", draft.pending_review_id)
    )


def _comments_of(pr: str | None, review_id: int) -> sql.Select:
    """The observed comments of review `review_id` on `pr`, for a caller to narrow to one.

    Returns:
        The query of their rows.
    """
    return (
        sql.select("*")
        .from_("observed_reviews")
        .where("pr_url = ?", pr)
        .where("item = ?", ReviewItem.COMMENT)
        .where("review_id = ?", review_id)
    )


def unsettled_prs(conn: sqlite3.Connection) -> list[str]:
    """Return the PRs with an unconfirmed or staged draft a read can settle, which each tick's reconcile reads again.

    A staged review is read each tick so the loop knows the operator submitted it before its overseer reads the PR.

    Returns:
        The PRs' URLs, in order.
    """
    rows = (
        records.view(_Pr)
        .unique()
        .from_("drafts")
        .where_in("status", (DraftStatus.UNCONFIRMED, DraftStatus.STAGED))
        .where("pending_review_id IS NOT NULL")
        .order_by("pr_url")
        .all(conn)
    )
    return [str(r.pr_url) for r in rows]


@dataclass(frozen=True)
class _Pr(records.View):
    """A PR some draft names, by its URL."""

    pr_url: str | None
