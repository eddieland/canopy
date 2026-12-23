"""The review queue (DESIGN §21, ROADMAP M77 stage 1): a watch's PRs, ranked in code from facts, for the operator.

`[review.watch]` names a search; the `vcs` source records each PR it returns as facts alone (`watched_prs`). This
module ranks them, the same on every read and from nothing a PR's author wrote but names, paths, and sizes, by three
signals in order: **ownership**, whether the review is the operator's to give; **risk**, what a miss would cost; and
**value**, what a review now would buy. Each signal is a set of facts, shown beside the PR as its reasons, so its place
can be explained in a sentence. A PR merged, closed, approved by GitHub's rules, opened by the loop, in no repository
of the workspace, or reviewed by the operator at its head is left out, counted by why.

The queue authorizes nothing: it starts no review, and is recorded nowhere. Asking for a review of a PR in it is the
operator's request (M42), as for any other PR.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final

from canopy.core import db, records
from canopy.core import review_result as result
from canopy.core.vocab import PrState, ReviewDecision, ReviewDraftStatus, ReviewRunStatus
from canopy.core.workspace import covers
from canopy.reviews import impact, review_requests

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Collection, Iterable, Mapping, Sequence
    from collections.abc import Set as AbstractSet

    from canopy.core.config import Config, Watch
    from canopy.core.workspace import Repo, Workspace

#: Why a watched PR is not in the queue, as `Queue.left_out` counts them.
CLOSED: Final = "merged or closed"
APPROVED: Final = "approved"
OWN: Final = "the loop's own"
ELSEWHERE: Final = "in no repository of the workspace"
REVIEWED: Final = "reviewed by you at its head"
#: The order the reasons a PR is left out are shown in.
LEFT_OUT: Final = (REVIEWED, APPROVED, OWN, CLOSED, ELSEWHERE)
#: How many paths a reason names before it counts the rest.
_NAMED: Final = 2


@dataclass(frozen=True)
class Canopy:
    """What canopy has of a PR's head: its review, running or ended, and whether the operator asked for one."""

    #: The latest review of the head, by id, and how it stands: `running`, or how it ended.
    review_id: int | None = None
    status: ReviewRunStatus | None = None
    #: A `done` review's verdict and impact, None otherwise.
    verdict: str | None = None
    impact: str | None = None
    #: Whether the operator's request for a review of the PR is open (M42).
    requested: bool = False


@dataclass(frozen=True)
class Entry:
    """One PR in the queue, with its place's reasons."""

    url: str
    #: The workspace's repository it is in, and its number there.
    repo: str
    number: int
    author: str | None
    head_sha: str | None
    draft: bool
    #: When it last became ready for review, or was opened: how long it has waited. None for a draft, which waits on
    #: no review.
    waiting_since: str | None
    #: Each signal's level, higher first: what the queue is sorted by, ownership, then risk, then value.
    ownership: int
    risk: int
    value: int
    #: The facts behind its place, in the order of the signals: "requested of you", "touches billing/", ... Its wait is
    #: `waiting_since`, which a reader shows as it reads it.
    reasons: Sequence[str]
    canopy: Canopy
    #: When the reader last read it.
    observed_at: str


@dataclass(frozen=True)
class Queue:
    """A watch's PRs in rank order, and those left out, counted by why."""

    entries: Sequence[Entry] = ()
    left_out: Mapping[str, int] = field(default_factory=dict[str, int])
    #: The oldest read of a PR in the queue; None when it is empty.
    observed_at: str | None = None

    def as_json(self) -> dict[str, object]:
        """The queue as `canopy review queue --json` prints it.

        Returns:
            One JSON object: its entries in rank order, and the PRs left out by why.
        """
        return {
            "entries": [
                {
                    "rank": n,
                    "url": e.url,
                    "repo": e.repo,
                    "number": e.number,
                    "author": e.author,
                    "head_sha": e.head_sha,
                    "draft": e.draft,
                    "waiting_since": e.waiting_since,
                    "signals": {"ownership": e.ownership, "risk": e.risk, "value": e.value},
                    "reasons": list(e.reasons),
                    "review": {
                        "id": e.canopy.review_id,
                        "status": e.canopy.status,
                        "verdict": e.canopy.verdict,
                        "impact": e.canopy.impact,
                        "requested": e.canopy.requested,
                    },
                    "observed_at": e.observed_at,
                }
                for n, e in enumerate(self.entries, 1)
            ],
            "left_out": dict(self.left_out),
        }


def queue(conn: sqlite3.Connection, config: Config, ws: Workspace) -> Queue | None:
    """The watch's PRs, ranked, as the reader last read them.

    Returns:
        The queue; None when no watch is configured.
    """
    watch = config.review.watch
    if watch is None:
        return None
    own = _loop_prs(conn)
    rows = records.select(records.WatchedPr).order_by("url").all(conn)
    published = _published(conn, [r.url for r in rows])
    found = _canopy(conn, rows)
    entries: list[Entry] = []
    left_out: dict[str, int] = {}
    for row in rows:
        why = _left_out(row, watch, own, published)
        repo = review_requests.repo_of(ws, row.url)
        if why is None and repo is None:
            why = ELSEWHERE
        if why is not None or repo is None:
            left_out[why or ELSEWHERE] = left_out.get(why or ELSEWHERE, 0) + 1
            continue
        entries.append(_entry(row, watch, repo, found.get(row.url, Canopy())))
    # Among equals the longest wait first, and a draft, which waits on no review, after every PR that waits.
    entries.sort(
        key=lambda e: (-e.ownership, -e.risk, -e.value, e.waiting_since is None, e.waiting_since or "", e.url),
    )
    return Queue(
        entries=entries,
        left_out={why: left_out[why] for why in LEFT_OUT if why in left_out},
        observed_at=min((e.observed_at for e in entries), default=None),
    )


def lines(found: Queue, now: datetime | None = None) -> list[str]:
    """The queue as `canopy review queue` prints it: a line per PR, rank first, then the PRs left out.

    Returns:
        The lines.
    """
    now = now or datetime.now(UTC)
    shown: list[str] = []
    for n, e in enumerate(found.entries, 1):
        by = f" by {e.author}" if e.author else ""
        waited = [] if e.waiting_since is None else [f"waiting {_ago(e.waiting_since, now, suffix=False)}"]
        reasons = "; ".join([*e.reasons, *waited])
        shown += [f"{n}. {e.repo}#{e.number}{by}: {reasons}{_review_note(e.canopy)}", f"   {e.url}"]
    if not found.entries:
        shown.append("the queue is empty")
    if found.left_out:
        counted = ", ".join(f"{count} {why}" for why, count in found.left_out.items())
        shown.append(f"left out: {counted}")
    if found.observed_at is not None:
        shown.append(f"read {_ago(found.observed_at, now)}; ask for a review with `canopy start URL --review`")
    return shown


def _loop_prs(conn: sqlite3.Connection) -> AbstractSet[str]:
    """The PRs a ticket's unit opened: the loop's own, which its own review settings cover.

    Returns:
        Their URLs.
    """
    return frozenset(unit.pr_url for units in db.all_units(conn).values() for unit in units if unit.pr_url)


def _published(conn: sqlite3.Connection, urls: Collection[str]) -> AbstractSet[tuple[str, str]]:
    """Each PR and commit the operator published a review of from canopy's draft, which GitHub may not show yet.

    Returns:
        The PRs' URLs, each with the commit.
    """
    drafts = (
        records.select(records.ReviewDraft)
        .where_in("pr_url", sorted(urls))
        .where("status = ?", ReviewDraftStatus.PUBLISHED)
        .all(conn)
    )
    return frozenset((d.pr_url, d.sha) for d in drafts)


def _canopy(conn: sqlite3.Connection, rows: Sequence[records.WatchedPr]) -> dict[str, Canopy]:
    """What canopy has of each watched PR's head: its latest review there, and an open request.

    Returns:
        Each PR's, by URL; a PR with neither is left out.
    """
    urls = sorted(r.url for r in rows)
    heads = {r.url: r.head_sha for r in rows}
    runs = records.select(records.ReviewRun).where_in("pr_url", urls).where("revises IS NULL").order_by("id").all(conn)
    latest: dict[str, records.ReviewRun] = {run.pr_url: run for run in runs if run.sha == heads.get(run.pr_url)}
    requested = {r.pr_url for r in review_requests.open_requests(conn)}
    found: dict[str, Canopy] = {}
    for url in urls:
        run = latest.get(url)
        if run is None and url not in requested:
            continue
        stored = None if run is None or run.status is not ReviewRunStatus.DONE else result.stored(run.result_json)
        found[url] = Canopy(
            review_id=None if run is None else run.id,
            status=None if run is None else run.status,
            verdict=None if stored is None else stored.verdict,
            impact=None if stored is None else stored.impact,
            requested=url in requested,
        )
    return found


def _left_out(
    row: records.WatchedPr,
    watch: Watch,
    own: AbstractSet[str],
    published: AbstractSet[tuple[str, str]],
) -> str | None:
    """Why `row` is not in the queue, or None when it is.

    Returns:
        One of `LEFT_OUT` but `ELSEWHERE`, or None.
    """
    if row.state is not PrState.OPEN:
        return CLOSED
    if row.url in own:
        return OWN
    reviews = _reviews(row)
    accounts = _folded(watch.accounts)
    by_operator = any(str(r.get("author")).casefold() in accounts and r.get("commit") == row.head_sha for r in reviews)
    if row.head_sha is not None and (by_operator or (row.url, row.head_sha) in published):
        return REVIEWED
    if row.review_decision is ReviewDecision.APPROVED:
        return APPROVED
    return None


def _entry(
    row: records.WatchedPr,
    watch: Watch,
    repo: Repo,
    canopy: Canopy,
) -> Entry:
    """Rank one watched PR by the three signals, each with its reasons.

    Returns:
        Its entry.
    """
    paths = [str(p) for p in json.loads(row.paths)]
    ownership, owned = _ownership(row, watch, paths)
    risk, risky = _risk(row, watch, impact.paths_for(repo), paths)
    value, valued = _value(row, watch)
    return Entry(
        url=row.url,
        repo=repo.name,
        number=row.number,
        author=row.author,
        head_sha=row.head_sha,
        draft=row.draft,
        waiting_since=None if row.draft else row.ready_at or row.created_at,
        ownership=ownership,
        risk=risk,
        value=value,
        reasons=[*owned, *risky, *valued],
        canopy=canopy,
        observed_at=row.observed_at,
    )


def _ownership(row: records.WatchedPr, watch: Watch, paths: Sequence[str]) -> tuple[int, list[str]]:
    """Whether the review is the operator's: asked of them or their team (2), or of a path of theirs (1).

    Returns:
        The level, and its reasons.
    """
    requested = _folded(str(who) for who in json.loads(row.requested))
    level, reasons = 0, list[str]()
    mine = [who for who in (*watch.accounts, *watch.teams) if who.casefold() in requested]
    if mine:
        level = 2
        reasons.append("requested of you" if mine[0] in watch.accounts else f"requested of {mine[0]}")
    owned = _touched(watch.paths, paths)
    if owned:
        level = max(level, 1)
        reasons.append(f"touches {_named(owned)}, yours")
    return level, reasons


def _risk(
    row: records.WatchedPr,
    watch: Watch,
    high_impact: Sequence[str],
    paths: Sequence[str],
) -> tuple[int, list[str]]:
    """What a miss would cost: a high-impact or risky path (2), a migration beside code (1), and its size (1).

    Returns:
        The level, the sum of those, and its reasons.
    """
    level, reasons = 0, list[str]()
    risky = _touched((*high_impact, *watch.risky_paths), paths)
    if risky:
        level += 2
        reasons.append(f"touches {_named(risky)}")
    migrations = [p for p in paths if any(covers(entry, p) for entry in watch.migration_paths)]
    if migrations and len(migrations) < len(paths):
        level += 1
        reasons.append("a migration and code")
    changed = row.additions + row.deletions
    if changed >= watch.large_lines or not row.paths_complete:
        level += 1
        reasons.append(f"{changed:,} lines in {row.files} files")
    return level, reasons


def _value(row: records.WatchedPr, watch: Watch) -> tuple[int, list[str]]:
    """What a review now would buy: a named author, no review at its head, and passing checks off a draft, 1 each.

    Returns:
        The level, and its reasons; a draft, or checks failing or running, is named and adds nothing.
    """
    level, reasons = 0, list[str]()
    if row.author is not None and row.author.casefold() in _folded(watch.authors):
        level += 1
        reasons.append(f"by {row.author}, whom you named")
    # GitHub records an author's reply on their own PR as a review, which is no one's reading of it.
    author = (row.author or "").casefold()
    others = [r for r in _reviews(row) if str(r.get("author")).casefold() != author]
    if not any(r.get("commit") == row.head_sha for r in others):
        level += 1
        reasons.append("no review at its head")
    if row.draft:
        reasons.append("a draft")
    elif row.checks_failed:
        reasons.append("checks failing")
    elif row.checks_pending:
        reasons.append("checks running")
    else:
        level += 1
    return level, reasons


def _folded(names: Iterable[str]) -> AbstractSet[str]:
    """`names` case-folded: the host's logins and team slugs name the same account in any case.

    Returns:
        The names.
    """
    return frozenset(name.casefold() for name in names)


def _reviews(row: records.WatchedPr) -> list[dict[str, object]]:
    found: object = json.loads(row.reviews)
    return [r for r in found if isinstance(r, dict)] if isinstance(found, list) else []


def _touched(entries: Sequence[str], paths: Sequence[str]) -> list[str]:
    """The entries that cover one of `paths`, each once, in the order given.

    Returns:
        The entries.
    """
    return [entry for entry in dict.fromkeys(entries) if any(covers(entry, p) for p in paths)]


def _named(entries: Sequence[str]) -> str:
    more = len(entries) - _NAMED
    return ", ".join(entries[:_NAMED]) + (f" and {more} more" if more > 0 else "")


def _review_note(canopy: Canopy) -> str:
    if canopy.status is ReviewRunStatus.RUNNING:
        return " [canopy reviewing]"
    if canopy.verdict is not None:
        return f" [canopy: {canopy.verdict}, {canopy.impact} impact]"
    if canopy.status is not None:
        return f" [canopy's review {canopy.status}{', review asked' if canopy.requested else ''}]"
    return " [review asked]" if canopy.requested else ""


def _ago(at: str, now: datetime, *, suffix: bool = True) -> str:
    """How long before `now` the journal's time `at` was, in its largest whole unit.

    Returns:
        Such as "3 days ago", or "3 days" without `suffix`.
    """
    minutes = max(int((now - db.parse_time(at)).total_seconds() // 60), 0)
    size, unit = next(((s, u) for s, u in ((24 * 60, "day"), (60, "hour")) if minutes >= s), (1, "minute"))
    count = minutes // size
    text = f"{count} {unit}{'s' if count != 1 else ''}"
    return f"{text} ago" if suffix else text
