"""The tick starts the operator's one-off tasks (DESIGN §36): in code, after reconcile and before the overseer.

The operator's submission, or their reply to it, authorized each run, and the overseer never sees one. Guards in code
hold them, whatever any agent asks: one run per task, at most `capacity.max_tasks` task runs at once, and every run
that holds a slot, a worker's, a review's, or a task's, within `capacity.max_workers`. A task the guards hold waits for
a later tick rather than being refused; a dry tick starts none (D036), nor does one with too little free disk (DESIGN
§15). So do the tasks while the runtime does not list the private worker's chosen model, or its list cannot be read
(DESIGN §13): the tick raises the attention item of that name, about the workspace, since the model is config's, and no
task spends a run on it. Each start leases a slot in the task's repository's pool as `canopy:task:<id>`, records the
run, renders its prompt, and spawns the detached `canopy _task` (`task_run.py`). The prompt tells a run in a repository
with a checklist that its push may be held for the list, and the field it answers it in (DESIGN §42); a list canopy
cannot use closes the run `crashed`, never runs it without the list.
"""

from __future__ import annotations

import contextlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final

from canopy.core import agent_models, cards, checklist_answers, checklists, conversation, db, notice, pools, prompts
from canopy.core.pool import CanopyPool
from canopy.core.vocab import Decider, RunStatus, TickStatus
from canopy.infra import lock, logs, procs
from canopy.runs import attachments, check_ins, tasks

if TYPE_CHECKING:
    from collections.abc import Mapping

    from canopy.core import records
    from canopy.core.context import Context

#: Where task runs' logs, prompts, object and answers directories live: `<state_dir>/task-runs/`, the operator's only.
RUNS_DIR: Final = "task-runs"


@dataclass(frozen=True)
class Started:
    """A task's run the tick started: the task, its run, and the pid of its `canopy _task`."""

    task_id: int
    run_id: int
    pid: int


def start_queued(ctx: Context, tick_id: int, log: logs.TickAdapter) -> list[Started]:
    """Start each queued task the guards let start now, the oldest first, under the dispatch lock (DESIGN §36).

    A task whose repository has no clone, or whose pool has no slot free, waits for a later tick, and the tasks after
    it are still tried; once the task runs fill `capacity.max_tasks`, or every run that holds a slot fills
    `capacity.max_workers`, the rest wait. Every task waits while the private worker's model cannot be used, looked up
    once, before the first would start, and the tick records the attention item that says why. The caller starts none
    on a dry tick.

    Returns:
        The runs it started, in the order it started them.
    """
    started: list[Started] = []
    with lock.hold(ctx.dispatch_lock_path, wait=True):
        tick = db.get_tick(ctx.conn, tick_id)
        if tick is None or tick.dry_run or tick.status is not TickStatus.RUNNING:
            return []
        ready = check_ins.due(ctx)
        queue: list[tuple[records.Task, records.TaskCheckIn | None]] = [(t, None) for t in tasks.queued(ctx.conn)]
        queue.extend((task, row) for row in ready if (task := tasks.get(ctx.conn, row.task_id)) is not None)
        model_ok: bool | None = None
        for task, row in queue:
            held = _held(ctx)
            if not held and model_ok is None:
                model_ok = _model_usable(ctx, tick_id, log)
            if held or not model_ok:
                if held:
                    log.info("tasks wait", extra={"task": task.id, "reason": held})
                if row:
                    check_ins.held(ctx.conn, row, "capacity" if held else "model")
                if not ready:
                    break
                continue
            found = _start(ctx, task, tick_id, log, returning=row)
            if found is not None:
                started.append(found)
    return started


def runs_dir(ctx: Context) -> Path:
    """Where task runs' logs, prompts, and object directories live, readable only by the operator (TRUST_MODEL T2).

    Returns:
        `<state_dir>/task-runs`, created if it is missing.
    """
    path = ctx.state_dir / RUNS_DIR
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def prompt_file(log_path: Path) -> Path:
    """Return the file holding a task run's rendered prompt: beside its log at `log_path`, as `<run_id>.prompt`."""
    return log_path.with_suffix(".prompt")


def objects_dir(log_path: Path) -> Path:
    """Return a task run's object directory, beside its log at `log_path`, as a worker run's is (DESIGN §8)."""
    return log_path.with_suffix(".objects")


def answers_dir(log_path: Path) -> Path:
    """Return a task run's answers directory, beside its log at `log_path`: its checklist (§42) and messages (§44)."""
    return cards.task_answers_dir(log_path)


def _held(ctx: Context) -> str | None:
    """Why no task may start now: the task runs fill `max_tasks`, or the runs holding slots fill `max_workers`.

    Returns:
        The reason, or None when one may start.
    """
    capacity = ctx.config.capacity
    running = len(db.running_runs(ctx.conn, "task_runs"))
    if running >= capacity.max_tasks:
        return f"{running} of {capacity.max_tasks} task runs are running"
    busy = db.busy_workers(ctx.conn)
    if busy >= capacity.max_workers:
        return f"{busy} of {capacity.max_workers} workers, reviews, and tasks are running"
    return None


def _model_usable(ctx: Context, tick_id: int, log: logs.TickAdapter) -> bool:
    """Look the private worker's chosen model up in the runtime's list, as a worker's dispatch does (DESIGN §13).

    A task's run is the private worker's, on the model `runtime.models.worker` chooses; no ticket's override reaches
    it. One that cannot be used is never fallen back from: the tick records the item of its guard's name about the
    workspace, marked as the harness's, and every task waits, its slot unleased, until the model is back.

    Returns:
        True when no model is chosen, or the runtime lists it.
    """
    model = agent_models.of_template(ctx.config.runtime.models, ctx.config.runtime.private_worker_cmd)
    if model is None:
        return True
    try:
        agent_models.check(ctx.runner, ctx.workspace.root, model, version=ctx.config.runtime.version, conn=ctx.conn)
    except agent_models.ModelError as e:
        detail = f"queued tasks wait: {e.reason}"
        # An attention item's action, as `loop.attention` reads it; that layer is above this one.
        action = f"attention:{e.guard}"
        db.record_decision(ctx.conn, tick_id, None, action, detail, decider=Decider.HARNESS)
        log.warning("tasks wait: their model cannot be used", extra={"guard": e.guard, "reason": e.reason})
        return False
    return True


def _start(
    ctx: Context,
    task: records.Task,
    tick_id: int,
    log: logs.TickAdapter,
    *,
    returning: records.TaskCheckIn | None,
) -> Started | None:
    """Lease a slot for `task`, record its run, and spawn its `canopy _task`.

    Returns:
        The run, or None when the task waits: its repository has no clone, its pool no slot, or a stop came first.
    """
    fields = {"task": task.id, "repo": task.repo}
    repo = ctx.workspace.repo(task.repo)
    if repo is None or not repo.cloned:
        # The tick raises `repo_missing` for a repository in the map with no clone; one gone from the map stays so.
        if returning:
            check_ins.held(ctx.conn, returning, "repo_missing")
        log.warning("task waits: its repository has no clone here", extra=fields)
        return None
    pool = ctx.pool(repo.name)
    try:
        key = f"{tasks.HOLDER_KEY}{task.id}"
        if returning and isinstance(pool, CanopyPool):
            previous = tasks.get_run(ctx.conn, returning.parent_id or 0)
            lease = pool.lease(key, prefer=previous.slot_path if previous else None)
        else:
            lease = pool.lease(key)
    except pools.PoolError as e:
        if returning:
            check_ins.held(ctx.conn, returning, "no_slot")
        log.warning("task waits: no slot", extra={**fields, "error": str(e)})
        return None
    # The private worker's chosen model, as `_model_usable` found it listed; no ticket's override reaches a task.
    model = agent_models.of_template(ctx.config.runtime.models, ctx.config.runtime.private_worker_cmd)
    run_id = tasks.insert_run(
        ctx.conn,
        task=task,
        tick_id=tick_id,
        branch_name=tasks.branch(ctx.config.trust.branch_prefix, task.id),
        lease=lease,
        pool=ctx.config.pools.backend,
        logs_dir=runs_dir(ctx),
        model=model.name if model is not None else None,
        runtime=ctx.config.runtime,
        returning=returning,
        checkpoint_json=check_ins.at_claim(ctx, returning, lease) if returning else None,
    )
    if run_id is None:
        _give_back(pool, lease, log, fields)
        return None
    if returning and (current := tasks.get(ctx.conn, task.id)) and current.stopped_at:
        tasks.close_run(ctx.conn, ctx.config, run_id, RunStatus.STOPPED, "{}", head=None)
        _give_back(pool, lease, log, fields)
        return None
    try:
        pid = _spawn(ctx, task, run_id, lease)
    except _NotStarted as e:
        _give_back(pool, lease, log, fields)
        log.error("task run not started", extra={**fields, "task_run_id": run_id, "error": str(e)})  # noqa: TRY400
        return None
    log.info("task run started", extra={**fields, "task_run_id": run_id, "pid": pid, "slot": str(lease.path)})
    return Started(task.id, run_id, pid)


class _NotStarted(Exception):  # noqa: N818  (an outcome the run is closed with, not an error of the tick's)
    """The run's prompt could not be rendered, or its process started; the run is closed `crashed`, saying why."""


def _spawn(ctx: Context, task: records.Task, run_id: int, lease: pools.Lease) -> int:
    """Render run `run_id`'s prompt, write it beside its log, and spawn its detached `canopy _task`.

    Returns:
        The pid of `canopy _task`, which claims the run.

    Raises:
        _NotStarted: the prompt could not be rendered or written, its repository's checklist cannot be used (§42), or
            the process started. The run is closed `crashed` with why, so the task does not start again: a task never
            retries on its own (DESIGN §36).
        RuntimeError: the run's row is gone, which nothing but a broken journal does.
    """
    run = tasks.get_run(ctx.conn, run_id)
    if run is None:
        raise RuntimeError(f"task run {run_id} vanished")
    values = {
        "TASK_ID": str(task.id),
        "TASK": task.text,
        "REPO": task.repo,
        "SLOT": str(lease.path),
        "BRANCH": run.branch,
        "BASE": lease.base_branch,
        "TIMEOUT_MINUTES": str(ctx.config.runtime.worker_timeout_minutes),
        # Earlier runs' reports and questions, data, and the operator's replies, instructions, up to the newest message
        # when the run started (DESIGN §36). None on a task's first run, which leaves the section out.
        "CONVERSATION": conversation.prompt_task_conversation(ctx.conn, task.id, run.message_id),
        "REPORT": tasks.REPORT,
        "TICKETS": _tickets(ctx, task),
        # Those the task held when its run started, which `_task` copies into the slot (DESIGN §22).
        "ATTACHMENTS": prompts.attachments_note(
            lease.path / attachments.RUN_DIR,
            attachments.sizes(attachments.held_at(ctx.conn, _ref(task), run.started_at)),
        ),
    }
    log_path = Path(run.log_path)
    try:
        # Read now to tell the worker its push may be held, and to refuse a list canopy cannot use: `_task` reads it
        # again as it starts, into the run's answers directory, and never runs without it (DESIGN §42).
        lists = checklists.for_repos(ctx.config, [task.repo])
        values[checklist_answers.CHECKLIST] = checklist_answers.contract_text(lists)
        # The model the run recorded, which canopy writes into its definition, for the commit trailer to name.
        prompt = prompts.render_task(ctx.config, values, notice=notice.for_prompt(ctx.conn), model=run.model)
        logs.write_private(prompt_file(log_path), prompt)
        argv = [*procs.CANOPY, "_task", str(run_id)]
        pid = ctx.runner.spawn(argv, cwd=ctx.repo_root, log_path=log_path)
    except (OSError, prompts.PromptError, procs.ProcError, checklists.ChecklistError) as e:
        note = json.dumps({"harness": f"could not start the task's worker: {e}"})
        tasks.close_run(ctx.conn, ctx.config, run_id, RunStatus.CRASHED, note, head=None)
        raise _NotStarted(str(e)) from e
    db.claim_run(ctx.conn, "task_runs", run_id, pid)
    return pid


def _ref(task: records.Task) -> conversation.Ref:
    return conversation.Ref(conversation.TASK, str(task.id))


def _tickets(ctx: Context, task: records.Task) -> str:
    """Return a task prompt's `{{TICKETS}}`: whether its worker may file tickets, only in its project, and how (§36).

    Returns:
        The instructions and the bound; or why it files none.
    """
    limit = ctx.config.policy.max_follow_ups
    if task.project is None:
        return prompts.no_task_tickets("the operator submitted this task with no tracker project for its tickets")
    if limit == 0:
        return prompts.no_task_tickets("the operator set policy.max_follow_ups to 0")
    return prompts.task_tickets(
        task.project,
        limit,
        needs_human=ctx.config.tracker.needs_human_label,
        labels=ctx.config.tracker.labels,
    )


def _give_back(pool: pools.Pool, lease: pools.Lease, log: logs.TickAdapter, fields: Mapping[str, object]) -> None:
    """Return a slot a start leased and cannot use. A return that fails is left to the next tick's reconcile."""
    with contextlib.suppress(pools.PoolError):
        outcome = pool.return_slot(lease.path, lease_id=lease.lease_id, lease_holder=lease.lease_holder)
        log.info("task's slot returned unused", extra={**fields, "slot": str(lease.path), "outcome": outcome.value})
