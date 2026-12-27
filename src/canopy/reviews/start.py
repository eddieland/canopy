"""The `review-run` tool's reviews: guards, a slot, the reviewer's prompt, and the detached `_review` (DESIGN §21).

A review is keyed by its PR and commit, and by its persona or model when the operator chose several for the PR (`due`,
§31, §13).
The guards hold one `done` review per commit, a per-PR limit (the policy's plus the operator's grants, `grants.py`),
which each review counts against, a commit's settle time (`settle.py`), a daily limit, and `max_reviews` within
`max_workers`, whatever the overseer asks for, less what the harness's dispatches to come hold ahead of it (`Reserved`).
A refusal is raised as `Refusal`; the CLI records it as `refused:<guard>`.
"""

from __future__ import annotations

import contextlib
import json
import re
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Final

from canopy.core import (
    agent_models,
    contract,
    db,
    notice,
    outbox,
    personas,
    plans,
    pools,
    prompts,
    readers,
    recorded_runs,
    records,
    review_runs,
    ticket_models,
)
from canopy.core import review_result as result
from canopy.core.vocab import OverrideKind, RecordedKind, ReviewRunStatus
from canopy.infra import lock, logs, procs
from canopy.infra.text import quoted
from canopy.reviews import findings, grants, review_requests, settle

if TYPE_CHECKING:
    import sqlite3

    from canopy.core.config import Config
    from canopy.core.context import Context

REVIEWS_DIR: Final = "reviews"
DISPATCH_ACTION: Final = "dispatch:review"
HOLDER_KEY: Final = "review:"
#: Why a review runs (DESIGN §21): one of the loop's own PRs, named by its ticket, a PR with the operator's open review
#: request, or a `review.query` match.
OWN: Final = "own"
REQUEST: Final = review_requests.PURPOSE
QUERY: Final = "query"
SHA_RE: Final = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
MAX_PR_URL: Final = 300
KEY_RE: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
_DAY: Final = timedelta(hours=24)


class Refusal(Exception):  # noqa: N818  (an outcome the overseer is told about, not an error)
    """A guard refused the review. `guard` names it in the `refused:<guard>` decision.

    `attention` names the attention item the refusal raises, if any: one only the operator can clear.
    """

    def __init__(self, guard: str, reason: str, *, attention: str | None = None) -> None:
        """Name the guard and say why it refused, and the attention item the refusal raises, if any."""
        super().__init__(f"{guard}: {reason}")
        self.guard = guard
        self.reason = reason
        self.attention = attention


@dataclass(frozen=True)
class Request:
    """What the overseer asked to review: a PR at a commit, the ticket of one of the loop's own PRs, its repository."""

    pr: str
    sha: str
    ticket: str | None
    repo: str | None
    #: The persona this review is written in, one the operator chose for the PR (`due`); None for the reviewer's own.
    persona: str | None = None
    #: Every persona the operator chose for the PR, each reviewed on its own: reviews in them run side by side.
    among: AbstractSet[str] = frozenset()
    #: The model this review runs on, one of several the operator chose for the PR's request (`due`); None for the one
    #: `_check_model` chooses.
    model: str | None = None
    #: Every model the operator chose for the PR's request, each reviewed on its own: reviews on them run side by side.
    models: AbstractSet[str] = frozenset()


@dataclass(frozen=True)
class Reserved:
    """What the harness's dispatches to come this tick hold ahead of an overseer's review (DESIGN §37)."""

    #: The workers its runs and reviews ranked above the review hold.
    workers: int = 0
    #: The review runs its reviews ranked above the review hold, of those workers.
    reviews: int = 0


#: Nothing held ahead: a review the harness starts, a revision, or one started outside a tick.
UNRESERVED: Final = Reserved()


@dataclass(frozen=True)
class Started:
    """A review run that was started: its id, the pid of its `canopy _review`, and its slot."""

    run_id: int
    pid: int
    slot: Path


@dataclass(frozen=True)
class Planned:
    """The ticket's approved plan, which a review of the ticket's own PR checks the change against (DESIGN §21, §25)."""

    plan: records.Plan
    #: The plan's text, or None when its file is no longer the text approved: the review then goes without it.
    text: str | None


def reviews_dir(ctx: Context) -> Path:
    """Where review logs and prompts live, and each run's working directory: the operator's only.

    Returns:
        `<state_dir>/reviews/`, created mode 0700 if it was missing.
    """
    path = ctx.state_dir / REVIEWS_DIR
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def run_dir(ctx: Context, run_id: int) -> Path:
    """The reviewer's working directory, `<state_dir>/reviews/<id>/`: outside the checkout, which it links to.

    Returns:
        The directory's path. It is not created here.
    """
    return reviews_dir(ctx) / str(run_id)


def prompt_file(ctx: Context, run_id: int) -> Path:
    """Return the file holding review run `run_id`'s rendered prompt."""
    return reviews_dir(ctx) / f"{run_id}.prompt"


def holder(run_id: int) -> str:
    """The lease holder of a review run's slot: `canopy:review:<id>`.

    Returns:
        The holder the pool records on the lease.
    """
    return pools.holder_for(f"{HOLDER_KEY}{run_id}")


def due(ctx: Context, request: Request, *, journal: ReviewJournal | None = None) -> list[Request]:
    """Return the reviews `request` starts now: one in each persona, or on each model, chosen for the PR still owed one.

    The operator chooses several personas for one of the loop's own PRs in `[personas] reviewers`, and for another PR
    on its review request (DESIGN §31), or several models on that request (§13); any other PR gets one review, in its
    reviewer's persona (`_persona`). A persona or model is owed a review until it has a `done` one of this commit, or,
    on a request, one since the request was made. One whose review is running comes last, so the reviews it does not
    block start first.

    Returns:
        The reviews, each naming its persona or model and every one chosen for the PR, in the order the operator chose
        them; `request` alone when none is chosen.

    Raises:
        Refusal: (`reviewed`) personas or models were chosen, and each has had its review.
    """
    since: str | None = None
    models: list[str] = []
    if request.ticket is not None:
        chosen = (
            personas.reviewers_of(ctx.conn, ctx.config, request.ticket)
            if journal is None
            else []
            if request.ticket in journal.overrides
            else list(ctx.config.personas.reviewers)
        )
    else:
        found = (
            review_requests.open_request(ctx.conn, request.pr) if journal is None else journal.requests.get(request.pr)
        )
        chosen: list[str] = review_requests.personas_of(ctx.conn, found.id) if found is not None else []
        models = review_requests.models_of(ctx.conn, found.id) if found is not None else []
        since = found.created_at if found is not None else None
    if not chosen and not models:
        return [request]
    runs = review_runs.review_runs_of(ctx.conn, request.pr) if journal is None else journal.runs.get(request.pr, ())
    if models:
        return _due_on_models(runs, request, chosen, models, since=since)
    owed = owed_by(runs, request.sha, chosen, since=since)
    if not owed:
        since_request = " or has since the request" if since is not None else ""
        raise Refusal(
            "reviewed",
            f"each persona chosen for this PR ({', '.join(chosen)}) has reviewed {request.sha[:12]}{since_request}; "
            "one review per commit per persona",
        )
    running = {r.persona for r in runs if r.status is ReviewRunStatus.RUNNING}
    owed.sort(key=lambda name: name in running)
    return [replace(request, persona=name, among=frozenset(chosen)) for name in owed]


def _due_on_models(
    runs: Sequence[records.ReviewRun],
    request: Request,
    chosen: Sequence[str],
    models: Sequence[str],
    *,
    since: str | None,
) -> list[Request]:
    """The reviews a request with several models starts now: one on each still owed one, in its one persona if chosen.

    Returns:
        The reviews, each naming its model and every model chosen, those whose review is running last.

    Raises:
        Refusal: (`reviewed`) each model has had its review.
    """
    owed = models_owed_by(runs, request.sha, models, since=since)
    if not owed:
        raise Refusal(
            "reviewed",
            f"each model chosen for this PR ({', '.join(models)}) has reviewed {request.sha[:12]} or has since the "
            "request; one review per commit per model",
        )
    running = {r.model for r in runs if r.status is ReviewRunStatus.RUNNING}
    owed.sort(key=lambda name: name in running)
    persona = chosen[0] if chosen else None
    among = frozenset(chosen)
    return [replace(request, persona=persona, among=among, model=m, models=frozenset(models)) for m in owed]


def reviewed_at(runs: Iterable[records.ReviewRun], sha: str, chosen: Collection[str]) -> bool:
    """Return whether commit `sha` has had its review, given the PR's review runs `runs` (DESIGN §21, §31).

    That is a `done` review of it in each persona of `chosen`, or in any when `chosen` is empty: no review is owed
    until a new head.

    Returns:
        True when no review of `sha` is owed.
    """
    if chosen:
        return not owed_by(runs, sha, chosen)
    return any(r.sha == sha and r.status is ReviewRunStatus.DONE for r in runs)


def owed_by(
    runs: Iterable[records.ReviewRun],
    sha: str,
    chosen: Iterable[str],
    *,
    since: str | None = None,
) -> list[str]:
    """Return the personas of `chosen` still owed a review of commit `sha`, given the PR's review runs `runs`.

    Returns:
        Each persona, in `chosen`'s order, with no `done` review of `sha` among `runs`, nor one started since `since`.
    """
    done = [r for r in runs if r.status is ReviewRunStatus.DONE]
    return [
        name
        for name in chosen
        if not any(r.persona == name and (r.sha == sha or (since is not None and r.started_at >= since)) for r in done)
    ]


def models_owed_by(
    runs: Iterable[records.ReviewRun],
    sha: str,
    models: Iterable[str],
    *,
    since: str | None = None,
) -> list[str]:
    """Return the models of `models` still owed a review of commit `sha`, given the PR's review runs `runs`.

    Returns:
        Each model, in `models`' order, with no `done` review on it of `sha` among `runs`, nor one started since
        `since`.
    """
    done = [r for r in runs if r.status is ReviewRunStatus.DONE]
    return [
        model
        for model in models
        if not any(r.model == model and (r.sha == sha or (since is not None and r.started_at >= since)) for r in done)
    ]


def check(ctx: Context, *, tick_id: int, request: Request, reserved: Reserved = UNRESERVED) -> str:
    """Check the guards for a dry run, counting what this dry run already started as running (D036).

    `reserved` is what the harness's dispatches to come hold ahead of the review, which it must leave free.

    Returns:
        The repository the review would lease in.

    Raises:
        Refusal: a guard refused.
    """
    planned = db.decisions_for_tick(ctx.conn, tick_id)
    with lock.hold(ctx.dispatch_lock_path, wait=True):
        repo = _guard(ctx, request, planned=planned, dry_run=True, reserved=reserved)
        _persona(ctx, request)
        _check_model(ctx, request)
        return repo


@dataclass(frozen=True)
class ReviewJournal:
    """The journal facts shared by the first review ask for each observed PR in an overseer message."""

    now: datetime
    enabled: bool
    runs: Mapping[str, Sequence[records.ReviewRun]]
    grants: Mapping[str, int]
    heads: Mapping[tuple[str, str], records.ReviewHead]
    requests: Mapping[str, records.ReviewRequest]
    overrides: AbstractSet[str]
    units: AbstractSet[tuple[str, str, str]]
    held: Sequence[records.RecordedRun]
    running: Sequence[records.Run]
    reviewing: Sequence[records.ReviewRun]
    started_today: int
    slot_runs: int


def review_journal(
    ctx: Context,
    urls: Sequence[str],
    *,
    now: datetime,
    asking_tick: int | None,
) -> ReviewJournal:
    """Read the review guards' journal facts in bulk, without recording a decision or starting a settle clock.

    Returns:
        A read-only view of the journal facts the review guards share.
    """
    conn = ctx.conn
    requests = {r.pr_url: r for r in review_requests.open_requests(conn)}
    granted: dict[str, int] = {}
    for g in records.select(records.ReviewGrant).where_in("pr_url", urls).all(conn):
        granted[g.pr_url] = granted.get(g.pr_url, 0) + g.runs
    heads = records.select(records.ReviewHead).where_in("pr_url", urls).all(conn) if settle.on(ctx.config) else []
    overrides = records.select(records.TicketOverride).where("agent = ? AND kind = ?", "reviewer", OverrideKind.PERSONA)
    units = records.select(records.TicketUnit).where_in("pr_url", urls).all(conn)
    return ReviewJournal(
        now=now,
        enabled=review_requests.reviews_on(conn, ctx.config),
        runs=review_runs.review_runs_of_prs(conn, urls),
        grants=granted,
        heads={(h.pr_url, h.sha): h for h in heads},
        requests=requests,
        overrides=frozenset(r.ticket_key for r in overrides.all(conn)),
        units=frozenset((u.ticket_key, u.repo, u.pr_url) for u in units if u.repo is not None and u.pr_url is not None),
        held=recorded_runs.holding(conn, asking_tick=asking_tick),
        running=db.running_runs(conn, "runs", held_tick=asking_tick),
        reviewing=db.running_runs(conn, "review_runs", held_tick=asking_tick),
        started_today=_started_today(conn, now),
        slot_runs=_slot_runs(conn),
    )


def offer(
    ctx: Context,
    request: Request,
    journal: ReviewJournal,
    *,
    reserved: Reserved,
    planned: Collection[records.Decision] = (),
) -> str:
    """Return the first review ask's journal guard, or `owed` if it passes those guards.

    The tool still checks the model and repeats the guards against the then-current journal.

    Returns:
        The review disposition shown to the overseer.
    """
    try:
        first = due(ctx, request, journal=journal)[0]
        _guard(ctx, first, planned=planned, dry_run=True, reserved=reserved, journal=journal)
        _persona(ctx, first)
    except Refusal as refusal:
        return refusal.guard
    return "owed"


def room_for(ctx: Context, prs: Iterable[Iterable[Request]], *, planned: Collection[records.Decision] = ()) -> int:
    """How many reviews the guards would let start now, of those due on each of `prs`, counted one after another.

    A PR's stop at its first refusal, as when they start (`harness_reviews.make_review`). One refused for `capacity`
    counts: it is next for a worker, and while none is free, it keeps none from a ticket.

    A look, not a promise: nothing is recorded or locked, and each is checked again as it starts. The model is left to
    that check, since looking one up runs the runtime. `planned` is a dry run's decisions this tick (`_guard`).

    Returns:
        The number.
    """
    starting = 0
    for due in prs:
        for request in due:
            try:
                ahead = Reserved(workers=starting, reviews=starting)
                _guard(ctx, request, planned=planned, dry_run=True, reserved=ahead)
                _persona(ctx, request)
            except Refusal as r:
                if r.guard != "capacity":
                    break
            starting += 1
    return starting


def start(
    ctx: Context,
    *,
    tick_id: int,
    request: Request,
    context: str | None,
    spawning: int | None = None,
) -> Started:
    """Check the guards, lease a slot, record the review run, render its prompt, and spawn `canopy _review`.

    `spawning` is the recorded review this spawns, which the guards then do not count as running, and which names the
    run from before its process is spawned; the caller closes it with the review's decision (DESIGN §40).

    Returns:
        The new review run's id, the pid of its `canopy _review`, and the slot it leased.

    Raises:
        Refusal: a guard refused, or the slot could not be leased, the prompt rendered, or the run started. Nothing is
            left running and no slot is left leased.
    """
    with lock.hold(ctx.dispatch_lock_path, wait=True):
        repo = _guard(ctx, request, spawning=spawning)
        # Fixed before the run is recorded, so a persona or model that cannot be used costs the PR none of its reviews.
        persona = _persona(ctx, request)
        model = _check_model(ctx, request)
        attempt = len(review_runs.review_runs_of(ctx.conn, request.pr)) + 1
        run_id = review_runs.insert_review_run(
            ctx.conn,
            tick_id=tick_id,
            pr_url=request.pr,
            sha=request.sha,
            ticket=request.ticket,
            repo=repo,
            purpose=_purpose(ctx.conn, request),
            logs_dir=reviews_dir(ctx),
            persona=persona.name,
            persona_digest=persona.digest,
            persona_text=persona.text,
            model=model,
        )
        lease = lease_slot(ctx, run_id, repo, base=_base(ctx.conn, request.pr))
        with returned_on_refusal(ctx, repo, lease):
            prompt = _prompt(ctx, run_id, request, lease, attempt=attempt, context=context, persona=persona)
            recorded_runs.starting(ctx.conn, spawning, run_id)
            return spawn(ctx, run_id, lease, prompt)


def record(
    ctx: Context,
    *,
    tick_id: int,
    request: Request,
    context: str | None,
    reserved: Reserved = UNRESERVED,
) -> int:
    """Check the guards `start` does before it leases, and record the review the overseer asked for (DESIGN §40).

    Nothing is leased or spawned: the recorded review counts as running, a review of its PR and a worker of capacity,
    until the tick spawns it once the overseer's run has ended, under the guards again. It must leave free what
    `reserved` says the harness's dispatches to come hold ahead of it, which start before it (DESIGN §37).

    Returns:
        The recorded review's id.

    Raises:
        Refusal: a guard refused.
    """
    with lock.hold(ctx.dispatch_lock_path, wait=True):
        repo = _guard(ctx, request, reserved=reserved, asking_tick=recorded_runs.asking_tick(ctx.conn, tick_id))
        persona = _persona(ctx, request)
        _check_model(ctx, request)
        asked = {
            "pr": request.pr,
            "sha": request.sha,
            "ticket": request.ticket,
            "repo": repo,
            "persona": request.persona,
            "among": sorted(request.among),
            "model": request.model,
            "models": sorted(request.models),
            "context": context,
        }
        return recorded_runs.record(
            ctx.conn,
            tick_id=tick_id,
            kind=RecordedKind.REVIEW,
            request=asked,
            ticket_key=request.ticket,
            pr_url=request.pr,
            persona=persona.name,
        )


def recorded_request(recorded: records.RecordedRun) -> tuple[Request, str | None]:
    """The review a recorded one asked for, as `record` kept it, and the context the overseer gave it.

    Returns:
        The request, and its context.
    """
    asked = recorded_runs.request_of(recorded)
    request = Request(
        pr=str(asked["pr"]),
        sha=str(asked["sha"]),
        ticket=_text(asked.get("ticket")),
        repo=_text(asked.get("repo")),
        persona=_text(asked.get("persona")),
        among=frozenset(str(name) for name in _listed(asked.get("among"))),
        model=_text(asked.get("model")),
        models=frozenset(str(name) for name in _listed(asked.get("models"))),
    )
    return request, _text(asked.get("context"))


def _text(value: object) -> str | None:
    return None if value is None else str(value)


def _listed(value: object) -> list[object]:
    return list(value) if isinstance(value, list) else []


def lease_slot(ctx: Context, run_id: int, repo: str, *, base: str | None) -> pools.Lease:
    """Lease a slot in `repo`'s pool for review run `run_id`, which may be a revision, and record it on the run.

    `base` is the branch the PR merges into, recorded as the run's base; the pool's, the lease's, when None.

    Returns:
        The lease.

    Raises:
        Refusal: (`no_slot`) the pool has none to lease; the run, which never started, is forgotten.
    """
    try:
        lease = ctx.pool(repo).lease(f"{HOLDER_KEY}{run_id}")
    except pools.PoolError as e:
        review_runs.delete_review_run(ctx.conn, run_id)
        raise Refusal("no_slot", str(e)) from e
    review_runs.set_review_slot(
        ctx.conn,
        run_id,
        slot=lease.path,
        lease_id=lease.lease_id,
        lease_holder=lease.lease_holder,
        base_branch=base or lease.base_branch,
        pool=ctx.config.pools.backend,
    )
    return lease


@contextlib.contextmanager
def returned_on_refusal(ctx: Context, repo: str, lease: pools.Lease) -> Iterator[None]:
    """Return `lease`'s slot to `repo`'s pool if the block refuses: nothing started holds it.

    Anything else raised, a Ctrl-C or a failing journal, may come after the spawn, when the slot is the live run's. The
    run is still `running` then, so reconcile returns the slot once its process is gone.

    Raises:
        Refusal: the block's.
    """
    try:
        yield
    except Refusal:
        with contextlib.suppress(pools.PoolError):
            ctx.pool(repo).return_slot(lease.path, lease_id=lease.lease_id, lease_holder=lease.lease_holder)
        raise


def _base(conn: sqlite3.Connection, pr: str) -> str | None:
    """The branch the PR merges into, as the vcs source last read it, or None when it has not read the PR.

    A PR stacked on another branch, or one into a release branch, leaves that branch, not the pool's (DESIGN §21).

    Returns:
        The PR's base branch, or None.
    """
    found = records.select(records.ObservedPr).where("url = ?", pr).one(conn)
    return found.base_ref if found is not None else None


def _persona(ctx: Context, request: Request) -> personas.Persona:
    """Return the reviewer's persona, read now: the one `due` named, the ticket's override, or `[personas]`'s.

    A review request is on a PR the loop does not own, so it has no ticket (DESIGN §31). It is never fallen back from.

    Returns:
        The persona.

    Raises:
        Refusal: `persona_missing` or `bad_persona`, with its attention item, as a worker's dispatch refuses.
    """
    try:
        if request.persona is not None and request.ticket is None:
            return review_requests.load_persona(ctx.config, request.pr, request.persona)
        if request.persona is not None:
            return _reviewers_persona(ctx, request.persona)
        return personas.for_run(ctx.conn, ctx.config, "reviewer", request.ticket)
    except personas.PersonaError as e:
        raise Refusal(e.guard, e.reason, attention=e.guard) from e


def _check_model(ctx: Context, request: Request) -> str | None:
    """Return the model a review's reviewer asks for, refused unless the runtime lists it, looked up now (DESIGN §13).

    The model is the one `due` named of several the request chose, or the one the PR's open review request chose
    (`canopy start URL --review --model`), else the review's
    ticket's override for the reviewer, else the one `runtime.models` chooses for the agent `runtime.review_cmd` runs;
    a PR with neither takes config's. The run records it and renders what it recorded. It is never fallen back from,
    as a worker's dispatch is not.

    Returns:
        The model as the run records it, `provider/model` or `provider/model@variant`, or None when none is chosen.

    Raises:
        Refusal: `model_missing` or `model_list_failed`, with its attention item, as a worker's dispatch refuses.
    """
    key = request.ticket
    models = ctx.config.runtime.models
    if key is not None:
        models = ticket_models.models_for(ctx.conn, ctx.config, key, "reviewer")
    asked = review_requests.open_request(ctx.conn, request.pr)
    on = request.model or (asked.model if asked is not None else None)
    if on is not None:
        models = {**models, "reviewer": on}
    model = agent_models.of_template(models, ctx.config.runtime.review_cmd)
    if model is None:
        return None
    chosen = "in runtime.models"
    if on is not None:
        chosen = f"for {request.pr}'s review request (`canopy start {request.pr} --review --model`)"
    elif key is not None and ticket_models.override(ctx.conn, key, "reviewer") == model.name:
        chosen = f"for {key}'s reviewer runs (`canopy model {key} --agent reviewer`)"
    try:
        agent_models.check(
            ctx.runner,
            ctx.workspace.root,
            model,
            version=ctx.config.runtime.version,
            chosen=chosen,
            conn=ctx.conn,
        )
    except agent_models.ModelError as e:
        raise Refusal(e.guard, e.reason, attention=e.guard) from e
    return model.name


def _reviewers_persona(ctx: Context, name: str) -> personas.Persona:
    """Return persona `name`, one of `[personas] reviewers`, read now.

    Returns:
        The persona.

    Raises:
        PersonaError: (`MISSING`) the name has no file, or (`BAD`) its file is one canopy would not put in a prompt.
    """
    try:
        return personas.load(ctx.config, name)
    except personas.PersonaError as e:
        raise personas.PersonaError(e.guard, f"[personas] reviewers: {e.reason}") from e


def _purpose(conn: sqlite3.Connection, request: Request) -> str:
    """Why the review runs: `own` with a ticket, checked by `_check_ours`; `request` for a PR the operator asked for.

    Returns:
        `own`, `request`, or `query`, a PR the loop does not own and the operator has no open request on.
    """
    if request.ticket is not None:
        return OWN
    return REQUEST if review_requests.open_request(conn, request.pr) is not None else QUERY


def _prompt(
    ctx: Context,
    run_id: int,
    request: Request,
    lease: pools.Lease,
    *,
    attempt: int,
    context: str | None,
    persona: personas.Persona,
) -> str:
    """Render the reviewer's prompt for review run `run_id`.

    Returns:
        The prompt.

    Raises:
        Refusal: (`bad_prompt`) it does not render; the run, which never started, is forgotten.
        RuntimeError: The run is not in the journal, which its caller just recorded.
    """
    cfg = ctx.config
    run = review_runs.get_review_run(ctx.conn, run_id)
    if run is None:
        raise RuntimeError(f"review run {run_id} vanished")
    values = prompt_values(
        cfg,
        pr=request.pr,
        sha=request.sha,
        checkout=run_dir(ctx, run_id) / readers.CHECKOUT_LINK,
        base=run.base_branch or lease.base_branch,
        run=str(run_id),
        ticket=request.ticket,
        attempt=attempt,
        limit=grants.limit(ctx.conn, cfg, request.pr),
        context=context,
    )
    try:
        prompt = prompts.render_reviewer(
            cfg,
            values,
            notice=notice.for_prompt(ctx.conn),
            notes=_notes(ctx.conn, run),
            previous=findings.for_reviewer(ctx.conn, request.pr, before=run_id),
            persona=persona,
            plan=_plan_note(ctx, run),
        )
    except (OSError, prompts.PromptError) as e:
        # Nothing started, so it costs the PR none of its reviews; the caller returns the slot.
        review_runs.delete_review_run(ctx.conn, run_id)
        raise Refusal("bad_prompt", str(e)) from e
    return prompt


def prompt_values(
    cfg: Config,
    *,
    pr: str,
    sha: str,
    checkout: Path,
    base: str,
    run: str,
    ticket: str | None,
    attempt: int,
    limit: int,
    context: str | None,
) -> dict[str, str | None]:
    """The values of the reviewer's prompt's placeholders, but those `prompts.render_reviewer` fills itself.

    Returns:
        Each placeholder's value by its name; None for a section the review leaves out.
    """
    return {
        "PR_URL": pr,
        "SHA": sha,
        "CHECKOUT": str(checkout),
        "BASE": base,
        "RUN_ID": run,
        "TICKET": ticket or "none: this PR is not one of the loop's own",
        "TRACKER_PROVIDER": cfg.tracker.provider,
        "LOW_IMPACT": cfg.review.low_impact.strip() or "None: never report `low`.",
        "ATTEMPT": str(attempt),
        "MAX_ATTEMPTS": str(limit),
        # The PR's last review before a person's, which weighs the approach over more line-level findings.
        "LAST_ROUND": "yes" if attempt >= limit else None,
        # The overseer's, which ticket and PR text can steer: quoted, so no line of it passes for the prompt's own.
        "CONTEXT": quoted(context) if context else None,
        "TIMEOUT_MINUTES": str(cfg.runtime.review_timeout_minutes),
    }


def planned(ctx: Context, run: records.ReviewRun) -> Planned | None:
    """Return the approved plan review run `run` is given, read now and checked against its approval (DESIGN §21).

    A review of the ticket's own PR is given the ticket's approved plan, the one its worker follows. A revision and a
    review of a PR with no ticket are given none, and nor is a review of a ticket whose plan waits on the operator or
    was superseded, or was approved, or approved again, since the review started: its prompt names no such plan.

    Returns:
        The plan and its text, or its row alone when its file is no longer the text approved; None when it has none.
    """
    if run.ticket_key is None or run.revises is not None:
        return None
    plan = plans.approved_of(ctx.conn, run.ticket_key)
    if plan is None or str(plan.approved_at) > run.started_at:
        return None
    return Planned(plan, plans.approved_text(ctx.state_dir, plan))


def spawn(ctx: Context, run_id: int, lease: pools.Lease, prompt: str) -> Started:
    """Write review run `run_id`'s prompt and start its detached `canopy _review`, which may do a revision.

    Returns:
        The run's id, the pid of its `canopy _review`, and its slot.

    Raises:
        Refusal: (`spawn_failed`) it could not start; the run is closed `crashed`, and the caller returns the slot.
        RuntimeError: The run is not in the journal, which its caller just recorded.
    """
    run = review_runs.get_review_run(ctx.conn, run_id)
    if run is None:
        raise RuntimeError(f"review run {run_id} vanished")
    try:
        logs.write_private(prompt_file(ctx, run_id), prompt)
        argv = [*procs.CANOPY, "_review", str(run_id)]
        pid = ctx.runner.spawn(argv, cwd=ctx.repo_root, log_path=Path(run.log_path))
    except (OSError, procs.ProcError) as e:
        note = json.dumps({"harness": f"could not start the reviewer: {e}"})
        db.finish_run(
            ctx.conn,
            "review_runs",
            run_id,
            ReviewRunStatus.CRASHED,
            note,
            event=outbox.review_ended(
                ctx.config,
                run,
                ReviewRunStatus.CRASHED,
                note,
                repo=ctx.workspace.run_repo(run.repo),
            ),
        )
        raise Refusal("spawn_failed", str(e)) from e
    db.claim_run(ctx.conn, "review_runs", run_id, pid)
    return Started(run_id, pid, lease.path)


def _plan_note(ctx: Context, run: records.ReviewRun) -> str | None:
    """The reviewer's `{{PLAN}}`: where `_review` writes its copy of the ticket's approved plan, and its outline.

    Returns:
        The note, one saying the plan is left out when its file is no longer the text approved, or None for no plan.
    """
    found = planned(ctx, run)
    if found is None:
        return None
    copy = run_dir(ctx, run.id) / plans.COPY
    outline = plans.outline(found.text) if found.text is not None else None
    return prompts.review_plan_note(copy, outline, by_planner=found.plan.approved_channel == plans.PLANNER)


def _notes(conn: sqlite3.Connection, run: records.ReviewRun) -> str | None:
    """The operator's notes on the open request a `request` review answers; None for any other review, or none.

    Returns:
        The notes, or None.
    """
    if run.purpose != REQUEST:
        return None
    found = review_requests.open_request(conn, run.pr_url)
    return found.notes if found is not None else None


def _guard(
    ctx: Context,
    request: Request,
    *,
    planned: Collection[records.Decision] | None = None,
    dry_run: bool = False,
    spawning: int | None = None,
    reserved: Reserved = UNRESERVED,
    asking_tick: int | None = None,
    journal: ReviewJournal | None = None,
) -> str:
    """Refuse unless a review of `request` may start now. Returns the repository it leases in.

    `planned` is a dry run's decisions this tick: its reviews and worker dispatches count as running, as the runs
    recorded for the tick to spawn do, but `spawning`, the one being spawned (DESIGN §40). A dry run records no head
    as seen (D036). `reserved` is what the harness's dispatches to come hold ahead of it (DESIGN §37).

    Returns:
        The name of the repository the review leases in.

    Raises:
        Refusal: reviews are off, or one of the shape, repository, ownership, running, limit, and settle checks
            refused.
    """
    enabled = review_requests.reviews_on(ctx.conn, ctx.config) if journal is None else journal.enabled
    if not enabled:
        raise Refusal(
            "reviews_off",
            "reviews are off: no [review] agent_prs or query and no open review request, or capacity.max_reviews is 0",
        )
    _check_shape(request)
    repo = check_repo(ctx, request.repo)
    _check_ours(ctx, request, repo, journal=journal)
    planned_reviews, planned_runs = split_planned(planned or [])
    held = recorded_runs.holding(ctx.conn, but=spawning, asking_tick=asking_tick) if journal is None else journal.held
    _check_running(ctx, request, planned_reviews, planned_runs, held, asking_tick=asking_tick, journal=journal)
    _check_limits(
        ctx,
        request,
        planned_reviews,
        planned_runs,
        held,
        record=not dry_run,
        reserved=reserved,
        asking_tick=asking_tick,
        journal=journal,
    )
    return repo


def split_planned(
    planned: Iterable[records.Decision],
) -> tuple[list[records.Decision], list[records.Decision]]:
    """A dry run's dispatches this tick: its reviews and revisions, and its worker runs, each counted as running.

    Returns:
        The reviews and revisions, then the worker runs.
    """
    decided = list(planned)
    reviews = [d for d in decided if d.action == DISPATCH_ACTION]
    runs = [d for d in decided if d.action.startswith("dispatch:") and d.action != DISPATCH_ACTION]
    return reviews, runs


def _check_ours(ctx: Context, request: Request, repo: str, *, journal: ReviewJournal | None) -> None:
    """`not_ours`: a review names a ticket only for the PR that ticket's unit in `repo` opened.

    The overseer's `ticket` is a claim; the unit's PR is the journal's record of what the loop opened, from the worker
    that opened it. Checked here, a review's purpose is settled once, as it starts.

    Raises:
        Refusal: (`not_ours`) `ticket` names a ticket whose unit in `repo` has not opened the PR.
    """
    if request.ticket is None:
        return
    ours = (
        review_runs.is_unit_pr(ctx.conn, request.ticket, request.pr, repo=repo)
        if journal is None
        else (request.ticket, repo, request.pr) in journal.units
    )
    if not ours:
        raise Refusal(
            "not_ours",
            f"{request.ticket}'s unit in {repo} did not open {request.pr}; ticket is only for the loop's own PR",
        )


def _check_running(
    ctx: Context,
    request: Request,
    planned_reviews: Iterable[records.Decision],
    planned_runs: Iterable[records.Decision],
    held: Iterable[records.RecordedRun],
    *,
    asking_tick: int | None,
    journal: ReviewJournal | None,
) -> None:
    """`running`: a review of this PR, or a worker on its ticket, is running, or recorded to start (DESIGN §40).

    Raises:
        Refusal: (`running`) a review of the PR is running, recorded, or planned, or a worker on its ticket is.
    """
    # Reviews in the personas, or on the models, chosen for the PR run side by side, each blocking only another in its
    # own persona or on its own model.
    reviewing = (
        db.running_runs(ctx.conn, "review_runs", held_tick=asking_tick) if journal is None else journal.reviewing
    )
    running = next(
        (r for r in reviewing if r.pr_url == request.pr and _blocks(request, r.persona, r.model)),
        None,
    )
    if running is not None:
        raise Refusal("running", f"review run {running.id} of this PR is running")
    held = list(held)
    waiting = next(
        (
            r
            for r in held
            if r.kind in recorded_runs.HOLDS_REVIEW
            and r.pr_url == request.pr
            and _blocks(request, r.persona, _recorded_model(r))
        ),
        None,
    )
    if waiting is not None:
        raise Refusal("running", f"recorded review {waiting.id} of this PR starts once the overseer's run ends")
    if not request.among and not request.models and any(d.pr == request.pr for d in planned_reviews):
        raise Refusal("running", "this dry run already reviewed this PR")
    if request.ticket is None:
        return
    workers = db.running_runs(ctx.conn, "runs", held_tick=asking_tick) if journal is None else journal.running
    recorded = any(r.kind is RecordedKind.DISPATCH and r.ticket_key == request.ticket for r in held)
    if (
        recorded
        or any(r.ticket_key == request.ticket for r in workers)
        or any(d.ticket_key == request.ticket for d in planned_runs)
    ):
        # A review must not race the push it is meant to judge.
        raise Refusal("running", f"a worker run for {request.ticket} is running; review its PR once it ends")


def _blocks(request: Request, persona: str | None, model: str | None) -> bool:
    """Whether a review of the PR in `persona` on `model`, running or recorded, blocks `request` from starting.

    Returns:
        True unless it is in another persona, or on another model, of those chosen for the PR.
    """
    in_lane = persona == request.persona or persona not in request.among
    on_lane = model == request.model or model not in request.models
    return in_lane and on_lane


def _recorded_model(recorded: records.RecordedRun) -> str | None:
    """The model a recorded review was asked to run on, one of several chosen for its PR.

    Returns:
        The model, or None for a review on none of several, or a recorded run that is no review.
    """
    if recorded.kind is not RecordedKind.REVIEW:
        return None
    return recorded_request(recorded)[0].model


def _check_limits(
    ctx: Context,
    request: Request,
    planned_reviews: Collection[records.Decision],
    planned_runs: Collection[records.Decision],
    held: Collection[records.RecordedRun],
    *,
    record: bool,
    reserved: Reserved,
    asking_tick: int | None,
    journal: ReviewJournal | None,
) -> None:
    """`reviewed`, `review_limit`, and `settling`, then `check_room`'s, in that order.

    `record` records the head as seen, if it is new, before checking that it has settled.

    Raises:
        Refusal: the commit already has a `done` review, the PR has used its reviews, the commit has not been seen for
            its settle time, the day's reviews are used, the review runs or the workers and reviews together fill
            their capacity, or the review would take what `reserved` holds.
    """
    cfg = ctx.config
    runs = review_runs.review_runs_of(ctx.conn, request.pr) if journal is None else journal.runs.get(request.pr, ())
    done = next(
        (
            r
            for r in runs
            if r.sha == request.sha
            and r.status is ReviewRunStatus.DONE
            and (request.persona is None or r.persona == request.persona)
            and (request.model is None or r.model == request.model)
        ),
        None,
    )
    if done is not None:
        # The PR may be out of the state block's window by now, so the refusal says what the review found.
        stored = result.stored(done.result_json)
        found = f" ({stored.verdict}, impact {stored.impact})" if stored is not None else ""
        raise Refusal(
            "reviewed",
            f"review run {done.id} already reviewed {request.sha[:12]}{found}; one review per commit"
            + (f" per persona, and it was in {request.persona}" if request.persona is not None else "")
            + (f" per model, and it was on {request.model}" if request.model is not None else ""),
        )
    limit = (
        grants.limit(ctx.conn, cfg, request.pr)
        if journal is None
        else (cfg.policy.max_reviews_per_pr + journal.grants.get(request.pr, 0))
    )
    # A recorded review of the PR counts against its limit, as one that started does.
    reviewed = len(runs) + sum(r.kind is RecordedKind.REVIEW and r.pr_url == request.pr for r in held)
    if reviewed >= limit:
        raise Refusal("review_limit", f"this PR has had {reviewed} review runs and the limit is {limit}")
    _check_settled(ctx, request, record=record, journal=journal)
    check_room(ctx, planned_reviews, planned_runs, held, reserved=reserved, asking_tick=asking_tick, journal=journal)


def _check_settled(ctx: Context, request: Request, *, record: bool, journal: ReviewJournal | None) -> None:
    """`settling`: the commit must have been the PR's head, as the overseer saw it, for `review.settle_minutes`.

    A PR the operator asked to have reviewed (`canopy start URL --review`) does not wait: the ask is for a review now.

    Raises:
        Refusal: (`settling`) the commit was first seen less than the settle time ago, or is first seen now.
    """
    if journal is None:
        if _purpose(ctx.conn, request) == REQUEST:
            return
        now = datetime.now(UTC)
        head = settle.see(ctx.conn, ctx.config, request.pr, request.sha, record=record, now=now)
    else:
        if not settle.on(ctx.config) or (request.ticket is None and request.pr in journal.requests):
            return
        now = journal.now
        seen = journal.heads.get((request.pr, request.sha))
        head = settle.head_at(ctx.config, request.pr, request.sha, db.parse_time(seen.seen_at) if seen else now)
    if head is None or head.settles_at <= now:
        return
    seen_at = db.format_time(head.seen_at)
    seen = "now" if seen_at == db.format_time(now) else f"at {seen_at}"
    raise Refusal(
        "settling",
        f"{request.sha[:12]} was first seen {seen} and settles at {db.format_time(head.settles_at)} "
        f"(review.settle_minutes = {ctx.config.review.settle_minutes}); a newer push starts over",
    )


def check_room(
    ctx: Context,
    planned_reviews: Collection[records.Decision],
    planned_runs: Collection[records.Decision],
    held: Collection[records.RecordedRun] = (),
    *,
    reserved: Reserved = UNRESERVED,
    asking_tick: int | None = None,
    journal: ReviewJournal | None = None,
) -> None:
    """`daily_limit`, `review_capacity`, `capacity`, and `reserved`, in that order: what holds a review and a revision.

    `held` are the runs recorded for the tick to spawn, each counted as one that started (DESIGN §40). `reserved` is
    what the harness's dispatches to come hold ahead of this one, which start before it after the overseer (§37).

    Raises:
        Refusal: the day's review runs, revisions among them, are used, the review runs or the workers and reviews
            together fill their capacity, or this one would leave fewer of either free than `reserved` holds.
    """
    cfg = ctx.config
    held_reviews = sum(r.kind in recorded_runs.HOLDS_REVIEW for r in held)
    started = _started_today(ctx.conn, datetime.now(UTC)) if journal is None else journal.started_today
    today = started + len(planned_reviews) + held_reviews
    if today >= cfg.capacity.max_reviews_per_day:
        per_day = cfg.capacity.max_reviews_per_day
        raise Refusal("daily_limit", f"{today} review runs started in the last 24 hours; the limit is {per_day}")
    reviewing = (
        db.running_runs(ctx.conn, "review_runs", held_tick=asking_tick) if journal is None else journal.reviewing
    )
    busy_reviews = len(reviewing) + len(planned_reviews) + held_reviews
    if busy_reviews >= cfg.capacity.max_reviews:
        raise Refusal("review_capacity", f"{busy_reviews} of {cfg.capacity.max_reviews} review runs are running")
    # A task's run holds a slot too (DESIGN §36), and an epic's plan run one per repository it names (§43).
    slot_runs = _slot_runs(ctx.conn) if journal is None else journal.slot_runs
    workers = db.running_runs(ctx.conn, "runs", held_tick=asking_tick) if journal is None else journal.running
    held_runs = sum(r.kind is RecordedKind.DISPATCH for r in held)
    busy = len(workers) + busy_reviews + slot_runs + len(planned_runs) + held_runs
    if busy >= cfg.capacity.max_workers:
        raise Refusal("capacity", f"{busy} of {cfg.capacity.max_workers} workers, reviews, and tasks are running")
    _check_reserved(busy_reviews, cfg.capacity.max_reviews, reserved.reviews, "review runs")
    _check_reserved(busy, cfg.capacity.max_workers, reserved.workers, "workers")


def _started_today(conn: sqlite3.Connection, now: datetime) -> int:
    since = db.format_time(now - _DAY)
    return len(review_runs.review_runs_since(conn, since, revisions=True))


def _slot_runs(conn: sqlite3.Connection) -> int:
    return len(db.running_runs(conn, "task_runs")) + len(db.running_runs(conn, "epic_runs"))


def _check_reserved(busy: int, most: int, reserved: int, what: str) -> None:
    """`reserved`: a review must leave free what the harness's dispatches to come ranked above it hold (DESIGN §37).

    Raises:
        Refusal: (`reserved`) `busy` and `reserved` together take `most` or more of `what`.
    """
    if reserved and busy + reserved >= most:
        raise Refusal(
            "reserved",
            f"{most - busy} of {most} {what} are free, and the harness's dispatches to come this tick that rank above "
            f"this one hold {reserved} (the state block's `dispatches_to_come`)",
        )


def _check_shape(request: Request) -> None:
    """`bad_pr`: the URL, commit, and ticket key reach the prompt, the journal, and git's argv.

    Raises:
        Refusal: (`bad_pr`) the URL is not a plain https:// URL, the commit is not a full sha, or the key is invalid.
    """
    if not contract.plain_url(request.pr, MAX_PR_URL):
        raise Refusal("bad_pr", f"pr must be the PR's plain https:// URL, at most {MAX_PR_URL} characters")
    if SHA_RE.fullmatch(request.sha) is None:
        raise Refusal("bad_pr", "sha must be the full head commit: 40 or 64 lowercase hex characters")
    if request.ticket is not None and KEY_RE.fullmatch(request.ticket) is None:
        raise Refusal("bad_pr", f"ticket must match {KEY_RE.pattern}")


def check_repo(ctx: Context, repo: str | None) -> str:
    """`unknown_repo`: the PR's repository must be named, in the map, and cloned.

    Returns:
        The repository's name as the map spells it.

    Raises:
        Refusal: (`unknown_repo`) `repo` is None, not in the map, or not cloned.
    """
    ws = ctx.workspace
    names = ", ".join(r.name for r in ws.repos) or "none yet"
    if repo is None:
        raise Refusal("unknown_repo", f"repo is required: name the PR's repository ({names})")
    found = ws.repo(repo)
    if found is None:
        raise Refusal("unknown_repo", f"{repo!r} is not a repository in this workspace ({names})")
    if not found.cloned:
        raise Refusal("unknown_repo", f"{repo} has no clone at {found.path}; the operator runs `canopy workspace sync`")
    return found.name
