"""Reviews as the overseer sees them: the state block's `reviews` (DESIGN §21), and the revisions asked for (§34)."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Final, NotRequired, TypedDict

from canopy.core import db, personas, records, review_revisions, review_runs
from canopy.core import review_result as result
from canopy.core.vocab import ReviewRunStatus
from canopy.reviews import grants, review_requests, settle
from canopy.reviews import start as review_start

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Collection, Sequence
    from collections.abc import Set as AbstractSet

    from canopy.core.config import Config

#: PRs reviewed this recently are in the state block, newest first, at most this many, besides those acted on.
RECENT: Final = timedelta(days=14)
MAX_PRS: Final = 50


class Limits(TypedDict):
    """The review limits in force, and how many reviews started in the last day."""

    max_reviews: int
    max_reviews_per_day: int
    max_reviews_per_pr: int
    settle_minutes: int
    started_last_24h: int


class RunningReview(TypedDict):
    """A review run still running."""

    run_id: int
    pr: str
    sha: str
    ticket: str | None
    started_at: str


class LatestReview(TypedDict):
    """A PR's latest review run. `findings` are the titles of those neither dismissed nor held for the operator.

    Of one of the loop's own PRs reviewed in each persona of `[personas] reviewers` (DESIGN §31), a `done` one stands
    for every persona's latest `done` review of its commit together: their kept findings, the gravest impact, and the
    number the last of them took. When it started and ended no decision reads, so neither is here.
    """

    run_id: int
    sha: str
    status: str
    verdict: str | None
    impact: str | None
    findings: list[str]
    dismissed_findings: int
    #: The findings canopy holds for the operator, rebuttals of a worker's decline and late ones, which no `resume`
    #: addresses.
    held_findings: int
    #: The journal number the last of them took when it ended, which the `review` cursor names (DESIGN §35); None
    #: while it runs.
    number: int | None


class SettlingHead(TypedDict):
    """A PR's head commit the overseer asked to review, still settling, and when a review of it may start."""

    pr: str
    sha: str
    seen_at: str
    settles_at: str


class ReviewedPR(TypedDict):
    """A PR canopy has reviewed. Only one the operator granted more reviews has `granted`."""

    url: str
    ticket: str | None
    review_runs: int
    granted: NotRequired[int]
    latest: LatestReview
    #: Only one of the loop's own PRs under `[personas] reviewers` has it: the personas with no `done` review of
    #: the observed head yet, which the commit waits on.
    owed: NotRequired[list[str]]
    #: The head as last observed. The state block's PR observation already carries it.
    head: NotRequired[str]
    #: Only a PR observed has it: whether its head, as last observed, has had its review (`start.reviewed_at`). True,
    #: no review is owed until a new head.
    head_reviewed: NotRequired[bool]
    #: When the overseer's last live ask for this head was refused `reviewed`, before checking for newer input.
    refused_at: NotRequired[str]


class RequestedPR(TypedDict):
    """A PR with the operator's open review request: reviewed once at its head, then the request ends."""

    url: str
    requested_at: str
    review_runs: int
    granted: NotRequired[int]
    latest: LatestReview | None


class LatestRevision(TypedDict):
    """A draft's latest revision: how it ended, or that it runs."""

    run_id: int
    status: str
    started_at: str
    ended_at: str | None


class WantedRevision(TypedDict):
    """A review's draft the operator's note asks a revision of (DESIGN §34): never the note's or the draft's text."""

    #: The review whose draft it is, which the `review-revise` tool's `run` names.
    review_run: int
    pr: str
    #: The commit the review read, which the revision reads too.
    sha: str
    repo: str | None
    #: When the newest note was written.
    noted_at: str
    #: The draft's revisions so far, however they ended, and how many it may have.
    revisions: int
    limit: int
    latest: LatestRevision | None


class ReviewsSection(TypedDict):
    """The state block's `reviews` (DESIGN §21)."""

    agent_prs: bool
    query: str | None
    low_impact: bool
    limits: Limits
    running: list[RunningReview]
    settling: list[SettlingHead]
    prs: list[ReviewedPR]
    requests: list[RequestedPR]
    #: Only when a note asks for one: the drafts to revise.
    revisions: NotRequired[list[WantedRevision]]


def state_section(
    conn: sqlite3.Connection,
    config: Config,
    now: datetime,
    *,
    taken: AbstractSet[str] = frozenset(),
    acted_on: Collection[str] = (),
) -> ReviewsSection | None:
    """Return the state block's `reviews`, or None when reviews are off: then the block has no such key.

    A revision the operator's note asks for keeps the key, with reviews otherwise off (DESIGN §34). `taken` are the
    PRs whose requests the harness answers this tick, which `requests` leaves out (DESIGN §37). `acted_on` are the PRs
    the overseer may ask to review, which `prs` holds however long ago canopy reviewed them.
    """
    if not review_requests.reviews_on(conn, config) and not review_revisions.on(conn, config):
        return None
    runs = review_runs.review_runs_since(conn, db.format_time(now - RECENT))
    by_pr: dict[str, list[records.ReviewRun]] = {}
    for run in runs:
        by_pr.setdefault(run.pr_url, []).append(run)
    urls = list(by_pr)[:MAX_PRS]
    # A head may wait weeks on a person, and the guard refuses it another review all that time. The block says for as
    # long that it had one, or the overseer has reason to ask (#2681).
    older = review_runs.review_runs_of_prs(conn, [url for url in acted_on if url not in urls])
    urls.extend(sorted(older, key=lambda url: older[url][0].id, reverse=True))
    prs = [_pr_summary(conn, config, url) for url in urls]
    # The daily limit counts revisions too: each is a review run.
    started_today = len(review_runs.review_runs_since(conn, db.format_time(now - timedelta(hours=24)), revisions=True))
    revisions = [_wanted(w) for w in review_revisions.wanted(conn, config)]
    return {
        "agent_prs": config.review.agent_prs,
        "query": config.review.query.strip() or None,
        "low_impact": bool(config.review.low_impact.strip()),
        "limits": {
            "max_reviews": config.capacity.max_reviews,
            "max_reviews_per_day": config.capacity.max_reviews_per_day,
            "max_reviews_per_pr": config.policy.max_reviews_per_pr,
            "settle_minutes": config.review.settle_minutes,
            "started_last_24h": started_today,
        },
        "running": [
            {
                "run_id": r.id,
                "pr": r.pr_url,
                "sha": r.sha,
                "ticket": r.ticket_key,
                "started_at": r.started_at,
            }
            for r in db.running_runs(conn, "review_runs")
        ],
        # Empty with settling off: no head is recorded then (DESIGN §21, Settling).
        "settling": [
            {
                "pr": h.pr,
                "sha": h.sha,
                "seen_at": db.format_time(h.seen_at),
                "settles_at": db.format_time(h.settles_at),
            }
            for h in settle.settling(conn, config, now)
        ],
        "prs": prs,
        "requests": [_requested(conn, r) for r in review_requests.open_requests(conn) if r.pr_url not in taken],
        **({"revisions": revisions} if revisions else {}),
    }


def scoped(
    section: ReviewsSection,
    *,
    tickets: AbstractSet[str],
    prs: AbstractSet[str],
    found: AbstractSet[str],
) -> ReviewsSection:
    """Cut the state block's `reviews.prs` to the PRs the overseer may act on: no decision rests on another's review.

    Those are the PRs of the `tickets` it is listed, and their units' `prs`, those with the operator's open request,
    and those the review query `found` (DESIGN §21). A PR a ticket done, stopped, or decided by the harness holds, an
    old request's, or one the query no longer finds, is left out.

    Returns:
        `section` with those PRs alone, in its order.
    """
    requested = {r["url"] for r in section["requests"]}
    kept = [
        pr
        for pr in section["prs"]
        if pr["ticket"] in tickets or pr["url"] in prs or pr["url"] in requested or pr["url"] in found
    ]
    return {**section, "prs": kept}


def _wanted(wanted: review_revisions.Wanted) -> WantedRevision:
    latest = wanted.revisions[0] if wanted.revisions else None
    return {
        "review_run": wanted.review.id,
        "pr": wanted.review.pr_url,
        "sha": wanted.review.sha,
        "repo": wanted.review.repo,
        "noted_at": wanted.notes[-1].created_at if wanted.notes else wanted.draft.created_at,
        "revisions": len(wanted.revisions),
        "limit": wanted.limit,
        "latest": (
            {
                "run_id": latest.id,
                "status": latest.status,
                "started_at": latest.started_at,
                "ended_at": latest.ended_at,
            }
            if latest is not None
            else None
        ),
    }


def _requested(conn: sqlite3.Connection, request: records.ReviewRequest) -> RequestedPR:
    url = request.pr_url
    runs = review_runs.review_runs_of(conn, url)
    granted = grants.granted(conn, url)
    return {
        "url": url,
        "requested_at": request.created_at,
        "review_runs": len(runs),
        **({"granted": granted} if granted else {}),
        "latest": _latest(conn, runs[0]) if runs else None,
    }


def _pr_summary(conn: sqlite3.Connection, config: Config, url: str) -> ReviewedPR:
    runs = review_runs.review_runs_of(conn, url)
    granted = grants.granted(conn, url)
    ticket = next((r.ticket_key for r in runs if r.ticket_key), None)
    latest = runs[0]
    chosen: list[str] = personas.reviewers_of(conn, config, ticket) if ticket is not None else []
    # Each persona's latest `done` review of the latest's commit, which a `done` latest stands for together (§31).
    newest = {r.persona: r for r in reversed(runs) if r.sha == latest.sha and r.status is ReviewRunStatus.DONE}
    together = [newest[p] for p in dict.fromkeys([latest.persona, *chosen]) if p in newest] if chosen else []
    observed = records.select(records.ObservedPr).where("url = ?", url).one(conn)
    head = observed.head_sha if observed is not None else None
    complete = head is not None and review_start.reviewed_at(runs, head, chosen)
    refused = (
        records.select(records.Decision)
        .where("pr = ? AND review_head = ?", url, head)
        .order_by("id DESC")
        .limit(1)
        .one(conn)
        if complete
        else None
    )
    return {
        "url": url,
        "ticket": ticket,
        "review_runs": len(runs),
        # Only a PR the operator granted more reviews has the key: its limit is the policy's plus this.
        **({"granted": granted} if granted else {}),
        "latest": _latest(conn, latest, together),
        **({"owed": review_start.owed_by(runs, head or latest.sha, chosen)} if chosen else {}),
        **({"head": head, "head_reviewed": complete} if head is not None else {}),
        **(
            {"refused_at": refused.created_at}
            if refused is not None and observed is not None and (observed.head_observed_at or "") <= refused.created_at
            else {}
        ),
    }


#: How grave each impact is, for the gravest of reviews read together.
_IMPACTS: Final = ("low", "normal", "high")


def _latest(
    conn: sqlite3.Connection,
    latest: records.ReviewRun,
    together: Sequence[records.ReviewRun] = (),
) -> LatestReview:
    reviews = together if latest.status is ReviewRunStatus.DONE and together else [latest]
    kept: list[str] = []
    dismissed_count = held_count = 0
    verdicts: list[str] = []
    impacts: list[str] = []
    for run in reviews:
        stored = result.stored(run.result_json)
        # The operator's dismissals hold a finding back from workers and from the overseer alike, and so does canopy's
        # hold on a rebuttal or a late finding, until the operator sends it (DESIGN §21).
        dismissed = review_runs.review_dismissals(conn, run.id)
        withheld = review_runs.withheld(conn, run.id)
        findings: list[result.Finding] = stored.findings if stored is not None else []
        kept.extend(f.title for i, f in enumerate(findings, 1) if i not in withheld)
        dismissed_count += len(dismissed)
        held_count += len(withheld) - len(dismissed)
        if stored is not None and stored.verdict is not None:
            verdicts.append(stored.verdict)
        if stored is not None and stored.impact is not None:
            impacts.append(stored.impact)
    numbers = [r.number for r in reviews if r.number is not None]
    return {
        "run_id": latest.id,
        "sha": latest.sha,
        "status": latest.status,
        "verdict": ("findings" if "findings" in verdicts else verdicts[0]) if verdicts else None,
        "impact": max(impacts, key=_IMPACTS.index) if impacts else None,
        "findings": kept,
        "dismissed_findings": dismissed_count,
        "held_findings": held_count,
        "number": max(numbers, default=None),
    }
