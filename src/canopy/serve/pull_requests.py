"""The PRs the journal knows, as the web UI's pull requests pages show them (DESIGN §22).

A PR is the subject here: the loop's own, by their tickets' units, every one canopy reviewed, and every one the operator
asked canopy to review. Its page gathers what the journal holds about it from elsewhere: the operator's review request,
the runs that pushed to it, each with its range in the PR's repository (§45), canopy's reviews of it, which open the
reviews pages (reviews.py), the decisions naming it, and the gates at its head, the checks its repository calls `human`
or `merge` (§30), which CI's state leaves out. Reads only; a rationale, a run's summary, and a gate's description are
untrusted text.
"""

from __future__ import annotations

import math
from collections.abc import Collection, Mapping, Sequence
from typing import TYPE_CHECKING, Final, cast

from canopy.core import contract, conversation, db, observe, records, review_drafts, review_runs
from canopy.core.vocab import CheckStatus, RunStatus
from canopy.core.workspace import CheckRole
from canopy.reviews import review_requests
from canopy.serve import change_views, pr_list, threads
from canopy.serve.reviews import summaries
from canopy.serve.schema import CostTotal
from canopy.serve.schema.review import (
    Gate,
    GateRoleName,
    GateStateName,
    PullRequest,
    PullRequestDetail,
    PullRequestDraft,
    ReviewDraftStatusName,
    ReviewRequest,
)
from canopy.serve.views import decision, limit, run, runs_served

if TYPE_CHECKING:
    import sqlite3

    from canopy.core.context import Context
    from canopy.serve.backend import Backend

#: The PRs list, by most recent activity, and how many runs and decisions a PR's page carries.
PULL_REQUESTS: Final = 100
PR_RUNS: Final = 20
PR_DECISIONS: Final = 20
#: The roles of the checks a PR's page shows as its gates (DESIGN §30), each as the API names it.
GATE_ROLES: Final[Mapping[CheckRole, GateRoleName]] = {CheckRole.HUMAN: "human", CheckRole.MERGE: "merge"}


def pull_requests(ctx: Context) -> list[PullRequest]:
    """The PRs the journal knows, most recent activity first.

    Returns:
        At most `PULL_REQUESTS`: the loop's own, by their units, reviewed or not, and every one canopy reviewed.
    """
    rows = pr_list.pull_requests(ctx.conn, PULL_REQUESTS)
    reviews = review_runs.review_runs_of_prs(ctx.conn, [r.url for r in rows])
    return [_pull_request(ctx.conn, r, reviews.get(r.url, [])) for r in rows]


def pull_request(backend: Backend, ctx: Context, url: str) -> PullRequestDetail | None:
    """One PR: the runs that pushed to it, its review runs and limit, and the decisions naming it.

    Each run names its range in the PR's repository, the commits it went from and to and its size, the commits in it,
    and the kick canopy pushed after it, so its runs list reads as the branch's history (DESIGN §23, §45).

    Returns:
        The PR's page, or None when no unit, review run, or decision names it. One that only decisions name, such as
        a `review.query` match no review has run on yet, has a page with its decisions alone.
    """
    rows = pr_list.pull_requests(ctx.conn, 1, url=url)
    decisions = db.decisions_about_pr(ctx.conn, url, PR_DECISIONS)
    reviews = review_runs.review_runs_of(ctx.conn, url)
    if rows:
        found = _pull_request(ctx.conn, rows[0], reviews)
    elif decisions:
        found = PullRequest(url=url, active_at=db.parse_time(decisions[0].created_at))
    else:
        return None
    runs: list[db.ShownRun] = _runs(ctx.conn, found.ticket_key, url) if found.ticket_key is not None else []
    shown = runs[:PR_RUNS]
    # The branch's history in the PR's repository: each run's commits, and the kick canopy pushed after it (§45).
    ranges = change_views.ranges_of(ctx.conn, [int(r.id) for r in shown], history_in=found.repo)
    reviewed = backend.review_limit(ctx, url)
    return PullRequestDetail(
        pull_request=found,
        review_limit=limit(reviewed, repo=found.repo) if reviewed is not None else None,
        runs=[
            run(
                r,
                ctx.workspace.root,
                models=m,
                # A joint run's other repositories are their own PRs': this page names the range in its own.
                ranges=[g for g in ranges.get(int(r.id), ()) if found.repo is None or g.repo == found.repo],
                timeout_minutes=ctx.config.runtime.worker_timeout_minutes,
            )
            for r, m in zip(shown, runs_served(ctx.conn, shown), strict=True)
        ],
        reviews=summaries(ctx.conn, reviews),
        decisions=[decision(d) for d in decisions],
        cost=_cost(runs, reviews),
        threads=threads.known(ctx.conn, url),
        gates=_gates(ctx, found.repo, url),
    )


def review_request(conn: sqlite3.Connection, row: records.ReviewRequest) -> ReviewRequest:
    """A review request as the API shows it.

    Returns:
        The request: when and where it was made, its notes, personas, and model, and when and why it ended.
    """
    return ReviewRequest.model_validate(
        {
            "created_at": db.parse_time(row.created_at),
            "channel": row.channel,
            "ended_at": db.parse_time(row.ended_at) if row.ended_at else None,
            "end_reason": row.end_reason,
            "notes": row.notes,
            "personas": review_requests.personas_of(conn, row.id),
            "model": row.model,
        },
    )


def _pull_request(conn: sqlite3.Connection, row: pr_list.KnownPr, reviews: Sequence[records.ReviewRun]) -> PullRequest:
    # A PR no unit records takes its ticket and repository from its reviews: an agent PR's ticket may be forgotten.
    request = review_requests.latest_request(conn, row.url)
    key = row.ticket_key or next((r.ticket_key for r in reviews if r.ticket_key), None)
    repo = row.repo or next((r.repo for r in reviews if r.repo), None)
    running = db.running_run_of(conn, key) if key else None
    return PullRequest(
        url=row.url,
        ticket_key=key or None,
        loop_pr=row.ticket_key is not None,
        ticket_title=_one_line(row.title),
        title=_one_line(row.pr_title),
        repo=repo or None,
        branch=row.branch or None,
        phase=row.phase.value if row.phase else None,
        active_at=db.parse_time(row.active_at),
        running_run=running.id if running is not None else None,
        reviews=len(reviews),
        latest_review=summaries(conn, reviews[:1])[0] if reviews else None,
        review_request=review_request(conn, request) if request is not None else None,
        draft=_draft(conn, reviews),
    )


def _gates(ctx: Context, repo: str | None, url: str) -> list[Gate]:
    """The checks at the head of the PR at `url` that its repository's map calls `human` or `merge` (DESIGN §30).

    Its repository is `repo`, a unit's or a review's, or else the one whose clone URL names the PR's, for a PR only a
    decision or a request names.

    Returns:
        Each, by name, with where it stands and what it says of itself; none while no source has read the PR's head.
    """
    # The head and its checks from one snapshot, so a connector's new head between the two reads hides no gate.
    with db.read_snapshot(ctx.conn):
        pr = records.select(records.ObservedPr).where("url = ?", url).one(ctx.conn)
        if pr is None or pr.head_sha is None:
            return []
        query = records.select(records.ObservedCheck).where("pr_url = ? AND head_sha = ?", url, pr.head_sha)
        found = query.order_by("name").all(ctx.conn)
    if repo is None:
        named = review_requests.repo_of(ctx.workspace, url)
        repo = named.name if named is not None else None
    roles = ctx.workspace.check_roles(repo)
    return [
        Gate(
            name=c.name,
            role=role,
            state=_gate_state(c),
            conclusion=c.conclusion.value if c.conclusion is not None else None,
            description=_one_line(c.description),
            url=c.url,
        )
        for c in found
        if (role := GATE_ROLES.get(roles.role(c.name))) is not None
    ]


def _gate_state(check: records.ObservedCheck) -> GateStateName:
    # As CI's checks are read (`observations._count_ci`): what passes or fails one would pass or fail a gate.
    if check.status is not CheckStatus.COMPLETED:
        return "pending"
    if check.conclusion in observe.PASSED:
        return "passed"
    if check.conclusion in observe.FAILED:
        return "failed"
    return "ended"


def _draft(conn: sqlite3.Connection, reviews: Sequence[records.ReviewRun]) -> PullRequestDraft | None:
    # Reviews come newest first, so the first with a draft holds the operator's review as it stands now.
    drafts = review_drafts.of_reviews(conn, [r.id for r in reviews])
    found = next((drafts[r.id] for r in reviews if r.id in drafts), None)
    if found is None:
        return None
    return PullRequestDraft(review_id=found.review_run_id, status=cast("ReviewDraftStatusName", found.status.value))


def _one_line(text: object) -> str | None:
    found = " ".join(conversation.printable(str(text)).split()) if text else ""
    return found or None


def _runs(conn: sqlite3.Connection, key: str, url: str) -> list[db.ShownRun]:
    # A run names the PRs it pushed to in its result; one still running has no result yet, so it is kept as well.
    # Every run of the ticket is read, not only the page's 20, so the PR's cost counts them all.
    return [
        r
        for r in db.runs_of(conn, key, None)
        if r.status is RunStatus.RUNNING or url in contract.stored_prs(contract.stored_object(r.result_json))
    ]


def _cost(runs: Collection[records.Run], reviews: Collection[records.ReviewRun]) -> CostTotal:
    # A run that pushed to two PRs, one per repository, counts on each one's page, and once on its ticket's.
    costs = [float(r.cost_usd) for r in runs if r.cost_usd is not None]
    costs += [r.cost_usd for r in reviews if r.cost_usd is not None]
    return CostTotal(
        runs=len(runs),
        reviews=len(reviews),
        priced=len(costs),
        cost_usd=math.fsum(costs) if costs else None,
    )
