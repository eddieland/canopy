"""The tick starts epics' runs (DESIGN §43): in code, after reconcile and before the overseer.

The overseer never sees one. The operator's submission, or their reply, authorized each plan run, and their request each
close-out review, which starts once their request is open, its epic not stopped, and no run of it works. Guards in code
hold them, whatever any agent asks: one plan run per epic, at most `policy.max_plan_attempts` of them, never reset
(D030), and every run that holds a slot within `capacity.max_workers`. An epic the guards hold waits for a later tick
rather than being refused, and a dry tick starts none (D036). Each start leases a slot in the pool of every repository
the epic names, as `canopy:epic:<id>`, all or none, records the run, renders its prompt, and spawns the detached
`canopy _epic` (`epic_run.py`). A close-out review leases a slot of each repository its members' merged PRs are in,
and runs as the reviewer, with `runtime.review_cmd`.
"""

from __future__ import annotations

import contextlib
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from canopy.core import agent_models, conversation, db, epic_reviews, epics, plans, pools, prompts
from canopy.core.vocab import EpicRunKind, RunStatus
from canopy.infra import lock, logs, procs
from canopy.runs import attachments, dispatch, epic_review_run, epic_runs

if TYPE_CHECKING:
    from collections.abc import Sequence

    from canopy.core import records
    from canopy.core.context import Context


@dataclass(frozen=True)
class Started:
    """An epic's run the tick started: the epic, its run, the pid of its `canopy _epic`, and what it does."""

    epic_id: int
    run_id: int
    pid: int
    kind: EpicRunKind = EpicRunKind.PLAN


def start_due(ctx: Context, tick_id: int, log: logs.TickAdapter) -> list[Started]:
    """Start the epics' plan runs and close-out reviews that are due and that the guards let start now (DESIGN §43).

    Plan runs first, the oldest epic first, then each close-out review the operator asked for, the oldest ask first.

    Held under the dispatch lock, as every start is. An epic whose repositories are not all cloned, or whose
    pools have no slot free, waits for a later tick, and those after it are still tried; once the runs that hold a slot
    fill `capacity.max_workers`, the rest wait. The caller starts none on a dry tick.

    Returns:
        The runs it started, in the order it started them.
    """
    started: list[Started] = []
    with lock.hold(ctx.dispatch_lock_path, wait=True):
        for epic in epic_runs.due(ctx.conn, ctx.config.policy.max_plan_attempts):
            busy = db.busy_workers(ctx.conn)
            if busy >= ctx.config.capacity.max_workers:
                log.info("epic plans wait", extra={"epic": epic.id, "busy": busy})
                break
            found = _start(ctx, epic, tick_id, log, names=epics.repos_of(ctx.conn, epic.id))
            if found is not None:
                started.append(found)
        planning = {s.epic_id for s in started}
        for request in epic_reviews.due(ctx.conn):
            busy = db.busy_workers(ctx.conn)
            if busy >= ctx.config.capacity.max_workers:
                log.info("epic reviews wait", extra={"epic": request.epic_id, "busy": busy})
                break
            if request.epic_id in planning:
                continue
            found = _start_review(ctx, request, tick_id, log)
            if found is not None:
                started.append(found)
    return started


def prompt_file(log_path: Path) -> Path:
    """Return the file holding a plan run's rendered prompt: beside its log at `log_path`, as `<run_id>.prompt`."""
    return log_path.with_suffix(".prompt")


def _start_review(
    ctx: Context,
    request: records.EpicReviewRequest,
    tick_id: int,
    log: logs.TickAdapter,
) -> Started | None:
    """Start the close-out review `request` asks for, in a slot of each repository its members' merged PRs are in.

    Returns:
        The run, or None when it waits: a member's work is no longer all merged, or a slot is not to be had.
    """
    fields = {"epic": request.epic_id, "request": request.id}
    epic = epics.get(ctx.conn, request.epic_id)
    if epic is None:
        return None
    merged = epic_reviews.merged_prs(ctx.conn, epic.id)
    if merged.unmerged or not merged.prs:
        # A member added since the ask: the request waits until its work merges, or the operator removes it.
        log.info("epic review waits: a member's work has not all merged", extra=fields)
        return None
    names = list(dict.fromkeys(pr.repo for pr in merged.prs))
    return _start(ctx, epic, tick_id, log, names=names, review=request)


def _start(
    ctx: Context,
    epic: records.Epic,
    tick_id: int,
    log: logs.TickAdapter,
    *,
    names: Sequence[str],
    review: records.EpicReviewRequest | None = None,
) -> Started | None:
    """Lease a slot in each repository of `names`, record the epic's run, and spawn its `canopy _epic`.

    A plan run unless `review` is the operator's request for a close-out review it answers.

    Returns:
        The run, or None when the epic waits, a repository with no clone here or its pool with no slot, or was stopped.
    """
    fields = {"epic": epic.id}
    for name in names:
        repo = ctx.workspace.repo(name)
        if repo is None or not repo.cloned:
            # The tick raises `repo_missing` for a repository in the map with no clone; one gone from the map stays so.
            log.warning("epic plan waits: a repository has no clone here", extra={**fields, "repo": name})
            return None
    leases = _lease_all(ctx, epic.id, names, log)
    if leases is None:
        return None
    template = ctx.config.runtime.plan_cmd if review is None else ctx.config.runtime.review_cmd
    model = agent_models.of_template(ctx.config.runtime.models, template)
    run_id = epic_runs.insert_run(
        ctx.conn,
        epic_id=epic.id,
        tick_id=tick_id,
        desk=dispatch.desk_path(ctx, epic_runs.desk_key(epic.id)),
        leases=leases,
        pool=ctx.config.pools.backend,
        logs_dir=epic_runs.runs_dir(ctx),
        model=model.name if model is not None else None,
        review=review.id if review is not None else None,
    )
    if run_id is None:
        # The operator stopped it, or withdrew the request, since the tick read it due.
        log.info("epic run not started: the epic is stopped or the request withdrawn", extra=fields)
        _give_back(ctx, leases, log)
        return None
    try:
        pid = _spawn(ctx, epic, run_id, names, review=review)
    except _NotStarted as e:
        log.error("epic run not started", extra={**fields, "run": run_id, "error": str(e)})  # noqa: TRY400
        _give_back(ctx, leases, log)
        return None
    kind = EpicRunKind.PLAN if review is None else EpicRunKind.REVIEW
    log.info("epic run started", extra={**fields, "run": run_id, "pid": pid, "kind": kind})
    return Started(epic.id, run_id, pid, kind)


def _lease_all(
    ctx: Context,
    epic_id: int,
    names: Sequence[str],
    log: logs.TickAdapter,
) -> list[tuple[str, pools.Lease]] | None:
    """Lease a slot in each repository's pool, or none: a slot leased before one that fails goes back.

    Returns:
        Each repository with its lease, or None when one has no slot free.
    """
    leases: list[tuple[str, pools.Lease]] = []
    for name in names:
        try:
            leases.append((name, ctx.pool(name).lease(f"{epic_runs.HOLDER_KEY}{epic_id}")))
        except pools.PoolError as e:
            log.warning(
                "epic plan waits: no slot",
                extra={"epic": epic_id, "repo": name, "error": str(e)},
            )
            _give_back(ctx, leases, log)
            return None
    return leases


class _NotStarted(Exception):  # noqa: N818  (an outcome the run is closed with, not an error of the tick's)
    """The run's prompt could not be rendered, or its process started; the run is closed `crashed`, saying why."""


def _spawn(
    ctx: Context,
    epic: records.Epic,
    run_id: int,
    names: Sequence[str],
    *,
    review: records.EpicReviewRequest | None = None,
) -> int:
    """Render run `run_id`'s prompt, write it beside its log, and spawn its detached `canopy _epic`.

    Returns:
        The pid of `canopy _epic`, which claims the run.

    Raises:
        _NotStarted: the prompt could not be rendered or written, or the process started. The run is closed `crashed`
            with why; the next one waits for the operator's reply, as after any run that failed (DESIGN §43).
        RuntimeError: the run's row is gone, which nothing but a broken journal does.
    """
    run = epic_runs.get_run(ctx.conn, run_id)
    if run is None:
        raise RuntimeError(f"epic plan run {run_id} vanished")
    log_path = Path(run.log_path)
    try:
        prompt = (
            _plan_prompt(ctx, epic, run, names) if review is None else _review_prompt(ctx, epic, run, names, review)
        )
        logs.write_private(prompt_file(log_path), prompt)
        # `python -m canopy`, not `canopy` from PATH: the child is this same installation.
        argv = [sys.executable, "-m", "canopy", "_epic", str(run_id)]
        pid = ctx.runner.spawn(argv, cwd=ctx.repo_root, log_path=log_path)
    except (OSError, prompts.PromptError, procs.ProcError) as e:
        who = "planner" if review is None else "close-out reviewer"
        note = json.dumps({"harness": f"could not start the epic's {who}: {e}"})
        epic_runs.close_run(ctx.conn, run_id, RunStatus.CRASHED, note)
        raise _NotStarted(str(e)) from e
    db.claim_run(ctx.conn, "epic_runs", run_id, pid)
    return pid


def _review_prompt(
    ctx: Context,
    epic: records.Epic,
    run: records.EpicRun,
    names: Sequence[str],
    review: records.EpicReviewRequest,
) -> str:
    """Render a close-out review's prompt: the members' merged PRs, the repositories, and the operator's notes.

    Returns:
        The prompt.
    """
    values = {
        "EPIC_ID": str(epic.id),
        "DESK": run.desk_path,
        "PRS": epic_review_run.prs_note(epic_reviews.merged_prs(ctx.conn, epic.id).prs),
        "REPOSITORIES": "\n".join(f"- `{name}`: `{Path(run.desk_path) / name}`" for name in names),
        "PLAN_COPY": epic_review_run.PLAN_COPY,
        "NOTES": review.notes,
        "TIMEOUT_MINUTES": str(ctx.config.runtime.review_timeout_minutes),
    }
    return prompts.render_epic_review(ctx.config, values)


def _plan_prompt(ctx: Context, epic: records.Epic, run: records.EpicRun, names: Sequence[str]) -> str:
    """Render a plan run's prompt: the goal, the repositories, the members, and the operator's messages.

    Returns:
        The prompt.
    """
    members = [m.ticket_key for m in epics.members_of(ctx.conn, epic.id)]
    values = {
        "EPIC_ID": str(epic.id),
        "GOAL": epic.text,
        "DESK": run.desk_path,
        "REPOSITORIES": "\n".join(f"- `{name}`: `{Path(run.desk_path) / name}`" for name in names),
        # None leaves the section out: an epic may be planned before any ticket of it exists.
        "MEMBERS": "\n".join(f"- {key}" for key in members) or None,
        "MAP": dispatch.map_note(ctx),
        # The operator's replies, each an instruction, the oldest first: what the next plan changes (DESIGN §43).
        "OPERATOR_MESSAGES": "\n\n".join(
            f"Message {m.id}, {m.at}:\n\n{m.body}" for m in epics.messages_of(ctx.conn, epic.id)
        )
        or None,
        # `_epic` copies them into its desk, as a ticket's run gets its own (DESIGN §22).
        "ATTACHMENTS": prompts.attachments_note(
            Path(run.desk_path) / attachments.RUN_DIR,
            attachments.sizes(attachments.held_at(ctx.conn, _ref(epic), run.started_at)),
        ),
        "PLAN_OUT": plans.WRITTEN,
        "PLAN_FILE": plans.REPLACED,
        "MAX_PLAN_CHARS": str(plans.MAX_CHARS),
        "TIMEOUT_MINUTES": str(ctx.config.runtime.worker_timeout_minutes),
    }
    return prompts.render_epic_plan(ctx.config, values)


def _ref(epic: records.Epic) -> conversation.Ref:
    return conversation.Ref(conversation.EPIC, str(epic.id))


def _give_back(ctx: Context, leases: Sequence[tuple[str, pools.Lease]], log: logs.TickAdapter) -> None:
    """Return slots a start leased and cannot use. A return that fails is left to the next tick's reconcile."""
    for name, lease in leases:
        with contextlib.suppress(pools.PoolError):
            outcome = ctx.pool(name).return_slot(lease.path, lease_id=lease.lease_id, lease_holder=lease.lease_holder)
            log.info("epic plan's slot returned unused", extra={"repo": name, "outcome": outcome.value})
