"""`canopy _task <run_id>`: one run of a one-off task, in the slot the tick leased for it (DESIGN §36).

Checks out the task's branch at a detached HEAD, or the base before one is pushed, runs `runtime.private_worker_cmd`
with the task's prompt, reads the result its worker reported, verifies the push of the task's branch as a worker's run
does, never with force whatever `trust.rebase` says (`unpushed` when it cannot), records the head the branch is at on
origin and what the run changed (`changes`, DESIGN §45), and tidies and returns the slot. The slot is returned on every
exit path this process can see; a run whose `_task` died is closed by reconcile, and one the operator stops with `--now`
by `canopy stop` (`end`), each keeping nothing of what it changed.

What the run leaves besides its branch: its report, `.canopy-task-report.md` at the slot's root, which git there
ignores, is kept in the state directory before the slot is returned, and the next run starts with a copy of the
latest; and the tickets its result's `created` names are checked on their text and recorded against the task
(`task_tickets`). The run writes nothing about any ticket: its row, its log, and its result name the task alone.

A run in a repository with a checklist is given it as a worker's run is (DESIGN §42): written to the run's answers
directory, beside its log, where canopy's `pre-push` reads it to hold the worker's push, and its result's `checklist`
held to it, a row recorded for every item however the run ended, `unanswered` for one its result left out.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Final, Literal, TextIO

from pydantic import BaseModel, ConfigDict, Field, StrictStr

from canopy.core import (
    agent_env,
    agent_models,
    ask_again,
    cards,
    checklist_answers,
    checklists,
    commit_hooks,
    contract,
    conversation,
    db,
    dead_runs,
    definitions,
    hostgit,
    plans,
    pools,
    progress,
    run_changes,
    run_inbox,
    run_models,
    run_result,
    sandboxing,
)
from canopy.core.config import render_command
from canopy.core.vocab import PoolKind, RunStatus
from canopy.infra import lock, logs, procs, stopping
from canopy.runs import (
    attachments,
    changes,
    check_in_result,
    check_ins,
    checklist_pushes,
    checkpoint,
    ending,
    follow_ups,
    task_sessions,
    task_tickets,
    tasks,
    tidy,
)
from canopy.runs import task_starts as starts
from canopy.runs.checkpoint import SetupError
from canopy.runtime import project_config, servers, stdout
from canopy.runtime.watch import Watch

if TYPE_CHECKING:
    from collections.abc import Sequence

    from canopy.core import records
    from canopy.core.context import Context

#: The most a task's summary or question holds, as a worker's does.
MAX_TEXT: Final = 2000
#: The most PRs a task's result may name: its prompt asks for one at most.
MAX_PRS: Final = 10
#: The run's id as its agent's environment names it, so the operator's commands refuse inside it (DESIGN §22).
RUN_ID_PREFIX: Final = "task-"
#: How a run the operator stopped with `canopy stop task:N --now` ends.
STOP_NOTE: Final = "the operator stopped the task with `canopy stop --now`"

Text = Annotated[StrictStr, contract.bounded(MAX_TEXT)]


class TaskRunError(Exception):
    """`_task` cannot start this run at all: it does not exist or is not waiting to start."""


class TaskResult(BaseModel):
    """A task's result contract (DESIGN §36): the last line of its worker's stdout. Untrusted, so bounded."""

    model_config = ConfigDict(extra="ignore", frozen=True, defer_build=True)

    status: Literal["done", "blocked", "failed"]
    summary: Text = ""
    question: Text | None = None
    #: The branch it pushed, as it says; canopy checks the branch it named itself.
    branch: Text | None = None
    #: The PR it opened, at most one by its prompt; shown when it is a plain URL.
    prs: Annotated[list[Text], Field(max_length=MAX_PRS)] = []
    # `created` is read apart, by `follow_ups.parse`, so a list of any shape refuses its entries, never the result.


class Report(BaseModel):
    """What a task's worker reports with its `result` call (DESIGN §36): the task's result, described.

    The call's input, and so stricter than `TaskResult`, which reads what it reported.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, defer_build=True)

    status: Literal["done", "blocked", "failed"] = Field(
        description=f"How the task ended: `done` when you did what it asked; {run_result.ENDED}",
    )
    summary: StrictStr = Field(
        default="",
        description="A short account for the operator: what you found or did, the PR's link if you opened one, the "
        "tickets you filed, and what they should look at first; the detail goes in your report. "
        f"{run_result.markdown(MAX_TEXT)}",
    )
    question: StrictStr | None = Field(
        default=None,
        description="Only when `blocked`: what you need the operator to answer, which their reply to the task "
        f"answers. {run_result.markdown(MAX_TEXT)}",
    )
    branch: StrictStr | None = Field(
        default=None,
        description="The branch your message names, only when you pushed it.",
    )
    prs: list[StrictStr] = Field(
        default_factory=list,
        description=f"The URL of the PR you opened, when you opened one: at most {MAX_PRS}.",
    )


#: What a task's worker reports.
CONTRACT: Final = run_result.Contract(
    "task",
    f"Report how the task ended, and what your message from canopy asked you to report with it. {run_result.REPORTING}",
    Report,
    {
        follow_ups.GROUP: follow_ups.TaskGroup,
        checklist_answers.GROUP: checklist_answers.Group,
        check_in_result.GROUP: check_in_result.Group,
    },
    check=check_in_result.check,
)


@dataclass(frozen=True)
class Outcome:
    """How a task's run ended: its status, its validated result, the harness's note, and the head it left on origin."""

    status: RunStatus
    result: TaskResult | None
    note: str = ""
    head: str | None = None
    #: Its result's `created`, checked: the keys its close records against the task, and the entries refused.
    tickets: task_tickets.Checked = field(default_factory=task_tickets.Checked)
    #: What the worker answered of each item of its repository's list, checked (DESIGN §42); None when it got none.
    checklist: checklist_answers.Checked | None = None
    #: What the run changed in its slot, read as it ended (DESIGN §45); none for a run that read no slot.
    changes: Sequence[run_changes.Change] = ()

    def result_json(self) -> str:
        """Return what `task_runs.result_json` stores: the validated result, the harness's note, and the refusals.

        Returns:
            The JSON, never the worker's output.
        """
        data: dict[str, object] = self.result.model_dump(mode="json") if self.result is not None else {}
        if self.note:
            data["harness"] = self.note
        data.update(self.tickets.stored())
        return json.dumps(data)


def execute(ctx: Context, run_id: int, *, out: TextIO) -> Outcome:
    """Do task run `run_id`, from claiming it to returning its slot and closing its row. Output goes to `out`.

    Returns:
        How the run ended, as its row was closed with. A setup failure, a signal, or an unexpected error is `crashed`,
        with why in its note.

    Raises:
        TaskRunError: the run does not exist or is not waiting to start, for example because another `_task` has it.
    """
    run = tasks.get_run(ctx.conn, run_id)
    if run is None:
        raise TaskRunError(f"no task run {run_id}")
    if not db.claim_run(ctx.conn, "task_runs", run_id, os.getpid()):
        raise TaskRunError(f"task run {run_id} is not waiting to start: it is {run.status} or another process has it")
    slot = Path(run.slot_path)
    # Before any git step: reconcile checks it for a `_task` that dies before putting a changed link back.
    link = hostgit.read_link(slot)
    tasks.set_git_link(ctx.conn, run_id, link)
    log = logs.for_tick(run.tick_id)
    fields = {"task_run_id": run_id, "task": run.task_id, "slot": run.slot_path}
    log.info("task run started", extra={**fields, "branch": run.branch})
    outcome = Outcome(RunStatus.CRASHED, None, "the task's run stopped before its worker finished")
    turn: check_ins.Turn | None = None
    with stopping.StopOnSignal() as stop:
        try:
            tidy.make_objects(starts.objects_dir(Path(run.log_path)))
            turn = check_ins.turn(ctx, run)
            outcome = _work(ctx, run, link, out, log, turn=turn)
        except stopping.Stopped as e:
            outcome = Outcome(RunStatus.CRASHED, None, str(e))
        except SetupError as e:
            outcome = Outcome(RunStatus.CRASHED, None, str(e))
            log.error("task run setup failed", extra={**fields, "error": str(e)})  # noqa: TRY400  (no traceback)
        except Exception as e:
            outcome = Outcome(RunStatus.CRASHED, None, f"{type(e).__name__}: {e}")
            log.exception("task run failed", extra=fields)
        finally:
            # From here on a signal is ignored: returning the slot and closing the row must not be interrupted.
            stop.armed = False
            outcome, stored = _release(ctx, run, outcome, log, link=link, turn=turn)
            closed = tasks.close_run(
                ctx.conn,
                ctx.config,
                run_id,
                outcome.status,
                stored,
                head=outcome.head,
                tickets=outcome.tickets.recorded,
                checklist=outcome.checklist,
                changes=outcome.changes,
                turn=turn,
            )
            if not closed:
                log.warning("task run was already closed; its outcome is not recorded", extra=fields)
            elif turn and turn.final and turn.final is not outcome.status:
                outcome = replace(outcome, status=turn.final, result=None, note=turn.failure or turn.final.value)
            procs.drop_lifelock(Path(run.log_path))
            log.info("task run finished", extra={**fields, "status": outcome.status, "head": outcome.head})
            run_models.read_ended(ctx, "task_runs", run_id, log)
    return outcome


def end(ctx: Context, run: records.TaskRun, status: RunStatus, note: str, log: logs.TickAdapter) -> set[str]:
    """Close a task run whose `_task` is gone, or was killed, as `status`: stop its worker, tidy and return its slot.

    Reconcile closes a crashed run this way, and `canopy stop task:N --now` a stopped one.

    Returns:
        The lease ids it dealt with, returned or kept, which reconcile then leaves alone; none when the run's own
        `_task` closed it first.
    """
    return set() if _close(ctx, run, status, note, log) is None else {run.lease_id}


def stop_now(ctx: Context, run: records.TaskRun, log: logs.TickAdapter) -> ending.Ending:
    """Kill task run `run`'s processes and close it `stopped`, its slot returned: `canopy stop task:N --now`.

    That it was asked is recorded first, so a stop that dies after the kill leaves reconcile to close it `stopped`.

    Returns:
        How it ended: `GONE` if it had already ended, and nothing changed; `KEPT` if its slot could not be returned.
    """
    # Read again first: a run that ended since the stop read it signals nothing, so no pid it held, since reused, is.
    current = tasks.get_run(ctx.conn, run.id)
    if current is None or current.status is not RunStatus.RUNNING or not db.ask_stop(ctx.conn, "task_runs", run.id):
        return ending.Ending.GONE
    _kill(current.pid)
    # Its `_task` first, so it starts no agent after this; then the agent the row names now, which may be one `_task`
    # started since the read above, such as a run asked again for its result (DESIGN §13).
    now = tasks.get_run(ctx.conn, run.id)
    _kill((now if now is not None else current).agent_pid)
    returned = _close(ctx, current, RunStatus.STOPPED, STOP_NOTE, log)
    if returned is None:
        return ending.Ending.GONE
    return ending.Ending.ENDED if returned else ending.Ending.KEPT


def _release(
    ctx: Context,
    run: records.TaskRun,
    outcome: Outcome,
    log: logs.TickAdapter,
    *,
    link: bytes | None,
    turn: check_ins.Turn | None,
) -> tuple[Outcome, str]:
    if outcome.status is RunStatus.CRASHED and not outcome.changes:
        # No git ran in its slot, or none past a step that failed: the journal says it kept nothing (§45).
        outcome = replace(outcome, changes=run_changes.crashed([run.repo]))
    # Before the slot goes back, which removes the report from it (DESIGN §36).
    kept = keep_report(ctx, run, log, turn=turn)
    if kept:
        outcome = replace(outcome, note="; ".join(n for n in (outcome.note, kept) if n))
    released = release(ctx, run, link, log)
    stored = outcome.result_json()
    if turn is not None and turn.request is not None:
        if not released or kept:
            turn.failure = "release_failed" if not released else "report_failed"
        if turn.failure and outcome.status is RunStatus.DONE:
            outcome = replace(outcome, status=RunStatus.FAILED, note=turn.failure)
        state = "waiting" if outcome.status is RunStatus.DONE else outcome.status.value
        stored = json.dumps({"status": state, "harness": outcome.note})
    return outcome, stored


def _kill(pid: int | None) -> None:
    """Kill process group `pid`, if any, but never this process's own, as a `_task` run in-process by tests has."""
    if pid is not None and pid not in (os.getpid(), os.getpgid(0)):
        procs.kill_group(pid)


def keep_report(
    ctx: Context,
    run: records.TaskRun,
    log: logs.TickAdapter,
    *,
    turn: check_ins.Turn | None = None,
) -> str:
    """Keep the report the run's worker left at its slot's root, `<state_dir>/tasks/<task>/<run>.md` (DESIGN §36).

    The report is read bounded and never through a link, as a plan is (§25), and its hash recorded on the run. It is
    kept as the worker left it, also when that is the copy it started with. Never raises: the slot is returned after.

    Returns:
        A harness note when there was a file that could not be kept, else "": none was left, or it was kept.
    """
    reading = plans.read(Path(run.slot_path) / tasks.REPORT)
    fields = {"task_run_id": run.id, "task": run.task_id}
    if reading.problem in {"missing", "empty"}:
        return ""
    if reading.text is None:
        log.warning("task's report not kept", extra={**fields, "problem": reading.problem})
        return f"its {tasks.REPORT} is {reading.problem}, so it was not kept"
    try:
        written = tasks.keep_report(ctx.state_dir, run.task_id, run.id, reading.text)
    except (plans.PlanFileError, OSError) as e:
        log.error("task's report not kept", extra={**fields, "error": str(e)})  # noqa: TRY400  (no traceback)
        return f"its {tasks.REPORT} was not kept: {e}"
    if turn is not None:
        turn.report = written.sha256
    else:
        tasks.set_report(ctx.conn, run.id, written.sha256)
    log.info("task's report kept", extra={**fields, "size": written.size})
    return ""


def release(ctx: Context, run: records.TaskRun, link: bytes | None, log: logs.TickAdapter) -> bool:
    """Remove the report from the run's slot, tidy it as a worker run's is (DESIGN §8), and return it.

    The run's answers directory, which holds its checklist (§42), is removed first, and its object directory last. A
    slot that could not be tidied is not returned, and the object directory is kept, so its objects can be read.

    Returns:
        Whether the slot went back to its pool.
    """
    fields = {"task_run_id": run.id, "slot": run.slot_path, "lease_id": run.lease_id, "repo": run.repo}
    slot = Path(run.slot_path)
    drop_report(run, log)
    cards.remove_answers(starts.answers_dir(Path(run.log_path)))
    objects = starts.objects_dir(Path(run.log_path))
    if not tidy.tidy(ctx.runner, slot, link=link, base=run.base_branch, objects=objects, log=log, fields=fields):
        return False
    tidy.remove_objects(objects, log)
    try:
        outcome = ctx.pool_of(run.pool, run.repo).return_slot(
            slot,
            lease_id=run.lease_id,
            lease_holder=run.lease_holder,
        )
    except pools.PoolError as e:
        # The next tick's reconcile returns a canopy lease no running run holds.
        log.error("task's slot not returned", extra={**fields, "error": str(e)})  # noqa: TRY400
        return False
    if outcome is pools.ReturnOutcome.RETURNED:
        log.info("task's slot returned", extra=fields)
        return True
    log.warning("task's slot not returned", extra={**fields, "outcome": outcome.value})
    return False


def drop_report(run: records.TaskRun, log: logs.TickAdapter) -> None:
    """Remove the report from run `run`'s slot, once it is kept, so no later run finds it there."""
    try:
        # Never followed: a link in its place is removed, not what it names.
        (Path(run.slot_path) / tasks.REPORT).unlink(missing_ok=True)
    except OSError as e:
        # A directory a worker made in its place: it is no report canopy wrote, and the next copy refuses it.
        fields = {"task_run_id": run.id, "slot": run.slot_path, "error": str(e)}
        log.warning("task's report not removed from its slot", extra=fields)


def _close(ctx: Context, run: records.TaskRun, status: RunStatus, note: str, log: logs.TickAdapter) -> bool | None:
    """Close task run `run` without its `_task`, as `end` says, and return its slot.

    Returns:
        Whether its slot went back to its pool; None when its own `_task` closed it first, and returned it.
    """
    fields = {"task_run_id": run.id, "task": run.task_id, "pid": run.pid, "slot": run.slot_path}
    # `_task` is gone, but a worker it started may not be. Stop it before its slot goes back to its pool.
    if run.agent_pid is not None and procs.kill_group(run.agent_pid):
        log.warning("killed the agent a gone process left behind", extra={**fields, "agent_pid": run.agent_pid})
    # A tick returns an ended run's slots, and leases them to others, under the same lock, so none of them changes hands
    # between the close and the last return. One its own process had returned already may be another run's now.
    with lock.hold(ctx.dispatch_lock_path, wait=True):
        dead_runs.kill_started_since(ctx.conn, "task_runs", run, log, fields)
        if not tasks.close_run(ctx.conn, ctx.config, run.id, status, json.dumps({"harness": note}), head=None):
            # Its own `_task` closed it first, and returned its slot.
            return None
        # Again: a `_task` that started while this waited for the lock recorded its slot's `.git` file since.
        run = tasks.get_run(ctx.conn, run.id) or run
        if pools.held_by_another(ctx.pool_of(run.pool, run.repo), Path(run.slot_path), run.lease_id):
            # `_task` returned its slot, and died before it closed the run, or the operator did.
            cards.remove_answers(starts.answers_dir(Path(run.log_path)))
            tidy.restore_git_file(Path(run.slot_path), run.git_link, log, fields)
            objects = starts.objects_dir(Path(run.log_path))
            if not tidy.keep_objects(objects, log, fields):
                tidy.remove_objects(objects, log)
            returned = True
        else:
            # A report the worker wrote is kept however its run ended; why one was not is in the log alone.
            keep_report(ctx, run, log)
            returned = release(ctx, run, run.git_link, log)
    # Last, so reconcile finds a run whose close was cut short here.
    procs.drop_lifelock(Path(run.log_path))
    log.warning("task run closed without its `_task`", extra={**fields, "status": status, "note": note})
    return returned


def _prepare(
    ctx: Context,
    run: records.TaskRun,
    git: checkpoint.Git,
    log: logs.TickAdapter,
    *,
    link: bytes | None,
    turn: check_ins.Turn | None,
) -> checkpoint.Start:
    slot = git.slot
    if turn and not check_ins.links_intact(slot, link):
        raise SetupError("the task checkout links changed")
    # A check-in fetched on the new lease to verify the base before claiming it.
    fetched = run.pool is PoolKind.CANOPY or (turn is not None and turn.returning)
    start = checkpoint.check_out(git, run.base_branch, run.branch, fetched=fetched)
    if turn is not None:
        turn.saved = check_ins.evidence(git, run)
    parent_id = turn.row.parent_id if turn and turn.returning else None
    _place_report(ctx, git, run, log, parent_id=parent_id)
    if turn and turn.returning:
        check_ins.authorize(ctx, turn, run, git, start)
        if turn.parent and plans.read(slot / tasks.REPORT).sha256 != turn.parent.report_sha256:
            turn.failure = "report_changed"
            raise SetupError("the saved task report changed")
    _place_attachments(ctx, git, run, log)
    return start


def _work(
    ctx: Context,
    run: records.TaskRun,
    link: bytes | None,
    out: TextIO,
    log: logs.TickAdapter,
    *,
    turn: check_ins.Turn | None,
) -> Outcome:
    """Check the branch out, run the task's worker, and check what it pushed.

    Returns:
        The worker's status; `timeout`, `unknown` for a missing or invalid result, `unpushed` for work not on
        origin, `crashed` for a worker that rewrote its slot's git, or `stopped` for a task stopped before it started.

    Raises:
        SetupError: a git step failed, the runtime's config where it runs shadows canopy's definitions, or the
            repository's checklist can no longer be used or written.
    """
    task = tasks.get(ctx.conn, run.task_id)
    if task is None or task.stopped_at is not None:
        note = "the operator stopped the task before its worker started"
        log.info("task run not started", extra={"task_run_id": run.id, "reason": note})
        return Outcome(RunStatus.STOPPED, None, note)
    _write_checklist(ctx, run)
    slot = Path(run.slot_path)
    git = checkpoint.Git(ctx.runner, slot, run.repo)
    start = _prepare(ctx, run, git, log, link=link, turn=turn)
    marks = _marks(ctx)
    done, text = _run_agent(ctx, run, task, out, log, marks=marks, turn=turn)
    reported = _reported(ctx, run, task, done, text, waiting=turn is not None and turn.request is not None)
    status, parsed, note = reported.status, reported.result, reported.note
    tickets, listed = reported.tickets, reported.checklist
    rewritten = _rewritten(slot, link, strict=turn is not None)
    if rewritten is not None:
        # The slot's git directory may be one the worker made: canopy runs no git in it.
        crashed = f"the worker rewrote {rewritten}; nothing was checked or pushed"
        noted = "; ".join(n for n in (crashed, tickets.note()) if n)
        return Outcome(RunStatus.CRASHED, parsed, noted, tickets=tickets, checklist=listed)
    objects = starts.objects_dir(Path(run.log_path))
    if tidy.used(objects):
        # A sandboxed worker's commits are only in the run's object directory (DESIGN §8).
        try:
            git = checkpoint.Git(ctx.runner, slot, run.repo, tidy.reading(ctx.runner, slot, objects))
        except tidy.GitError as e:
            raise SetupError(str(e)) from e
    if turn and turn.saved and check_ins.origin(git) != turn.saved.origin:
        turn.failure = "origin_changed"
        raise SetupError("the task remote changed before checkpoint")
    # Never with force: a task's branch has no base to keep up with, and a ticket may cite its commits (DESIGN §36).
    pushed = checkpoint.ensure_pushed(git, run.branch, start, log, rebase=False)
    if pushed.unpushed:
        status, note = RunStatus.UNPUSHED, pushed.unpushed
    changed = changes.keep(
        git,
        repo=run.repo,
        base=run.base_branch,
        branch=run.branch,
        start=start,
        pushed=pushed,
        marks=marks,
        generated_paths=ctx.workspace.generated_paths(run.repo),
        log_path=run.log_path,
        log=log,
    )
    listed = _keep_checklist_pushes(git, run, listed, log)
    head = checkpoint.remote_head(git, run.branch) or None
    forced = _forced(git, run.branch, start, head)
    if forced:
        # Under `trust.rebase` the private worker's definition allows a push with a lease; a task's prompt forbids it.
        log.warning("task's branch rewritten on origin", extra={"task_run_id": run.id, "before": start.pushed})
        note = "; ".join(n for n in (note, forced) if n)
    note = "; ".join(n for n in (note, *checkpoint.unmarked(git, run.branch, start, run.base_branch, marks)) if n)
    if listed is not None:
        note = "; ".join(n for n in (note, listed.note()) if n)
    if turn is not None and turn.request is not None:
        turn.verify(git, run, head, changed=bool(forced) or pushed.head != (head or ""))
    return Outcome(status, parsed, note, head=head, tickets=tickets, checklist=listed, changes=(changed,))


def _reported(
    ctx: Context,
    run: records.TaskRun,
    task: records.Task,
    done: procs.Result,
    text: str,
    *,
    waiting: bool,
) -> Outcome:
    timeout_minutes = ctx.config.runtime.worker_timeout_minutes
    parsed = contract.last_line(TaskResult, text)
    # Read only from a valid result, and recorded however the run ends: an item it was given and did not answer is
    # counted unanswered (DESIGN §42).
    listed = _check_checklist(run, text if parsed is not None or waiting else "")
    if done.timed_out:
        stall_minutes = ctx.config.runtime.stall_minutes
        status = RunStatus.TIMEOUT
        note = run_result.killed("the worker", done, minutes=timeout_minutes, stall_minutes=stall_minutes)
    elif waiting:
        # The launch ended. Only the separate, guarded close may leave the job pending.
        status, note = RunStatus.DONE, ""
    elif parsed is None:
        status, note = RunStatus.UNKNOWN, f"the worker {run_result.MISSING}"
    else:
        status, note = RunStatus(parsed.status), ""
    # Each entry checked alone, on its text (D003), whatever the rest of the result says.
    tickets = task_tickets.check(
        follow_ups.parse(text).created,
        project=task.project,
        limit=ctx.config.policy.max_follow_ups,
    )
    note = "; ".join(n for n in (note, tickets.note()) if n)
    return Outcome(status, parsed, note, tickets=tickets, checklist=listed)


def _write_checklist(ctx: Context, run: records.TaskRun) -> None:
    """Make the run's answers directory, and write its repository's list, if it has one, there for canopy's hook (§42).

    The directory is where the operator's messages to the run reach its agent (§44), those sent before it was made among
    them. A run in a repository without a list is never held.

    Raises:
        SetupError: the directory cannot be made, or the list used or written: the tick read it to render the prompt,
            so it changed since, and the run never runs without it.
    """
    answers = starts.answers_dir(Path(run.log_path))
    try:
        cards.make_answers(answers)
        lists = checklists.for_repos(ctx.config, [run.repo])
        if lists:
            checklists.write(answers, lists)
    except (checklists.ChecklistError, OSError) as e:
        raise SetupError(str(e)) from e
    run_inbox.deliver(ctx.conn, "task_runs", run.id, answers)


def _keep_checklist_pushes(
    git: checkpoint.Git,
    run: records.TaskRun,
    listed: checklist_answers.Checked | None,
    log: logs.TickAdapter,
) -> checklist_answers.Checked | None:
    """Keep what the worker pushed after canopy's `pre-push` showed it the repository's list (§42).

    Returns:
        `listed`, with the pushes whose diffs were kept, and each item no push asked recorded `unasked`; None for a run
        given no list.
    """
    if listed is None:
        return None
    run_id = f"{RUN_ID_PREFIX}{run.id}"
    kept = checklist_pushes.keep(git, repo=run.repo, branch=run.branch, run_id=run_id, log_path=run.log_path, log=log)
    return listed.pushing(kept.pushes).asking({(run.repo, item) for item in kept.unasked})


def _check_checklist(run: records.TaskRun, text: str) -> checklist_answers.Checked | None:
    """Check what the worker answered of the list it was given, read back from the run's answers directory (§42).

    `text` is its output, or "" when it reported no valid result, whose fields are not read.

    Returns:
        An answer for every item of the list; None for a run given none.
    """
    lists = checklists.given(starts.answers_dir(Path(run.log_path)), [run.repo])
    if not lists:
        return None
    return checklist_answers.check(lists, checklist_answers.parse(text) if text else None)


def _marks(ctx: Context) -> commit_hooks.Marks:
    # As the prompt names them: the private worker's chosen model, which canopy writes into its definition, and no
    # ticket's key, since a task has none (§36).
    model = agent_models.of_template(ctx.config.runtime.models, ctx.config.runtime.private_worker_cmd)
    return commit_hooks.marks(ctx.config, key=None, model=model.name if model is not None else None)


def _place_report(
    ctx: Context,
    git: checkpoint.Git,
    run: records.TaskRun,
    log: logs.TickAdapter,
    *,
    parent_id: int | None,
) -> None:
    """Have git ignore the slot's report, and put a copy of the task's latest report there, if it has one (§36).

    Raises:
        SetupError: the exclude file or the copy could not be written.
    """
    checkpoint.ignore(git, tasks.REPORT)
    # A wait without a report also binds that absence. An older report would contradict its handoff.
    latest = tasks.latest_report(ctx.conn, ctx.state_dir, run.task_id, from_run=parent_id)
    if latest is None:
        return
    earlier, text = latest
    try:
        logs.write_private(Path(run.slot_path) / tasks.REPORT, text)
    except OSError as e:
        raise SetupError(f"{git.where}could not write the copy of the task's report: {e}") from e
    log.info("task's latest report copied in", extra={"task_run_id": run.id, "from_run": earlier.id})


def _place_attachments(ctx: Context, git: checkpoint.Git, run: records.TaskRun, log: logs.TickAdapter) -> None:
    """Copy the attachments the run's prompt names, and the task still holds, into the slot, which git ignores (§22).

    Raises:
        SetupError: an attachment's file is gone or changed since it was attached, so the worker gets none of them; or
            the exclude file or a copy could not be written.
    """
    ref = conversation.Ref(conversation.TASK, str(run.task_id))
    try:
        found = attachments.copies(ctx.conn, ctx.state_dir, ref, run.started_at)
    except attachments.AttachmentFileError as e:
        raise SetupError(f"{e}; the worker did not start") from e
    if not found:
        return
    checkpoint.ignore(git, attachments.RUN_DIR)
    try:
        attachments.place(Path(run.slot_path) / attachments.RUN_DIR, found)
    except OSError as e:
        raise SetupError(f"{git.where}could not write the attachments' copies: {e}") from e
    log.info("task's attachments copied in", extra={"task_run_id": run.id, "attachments": len(found)})


def _forced(git: checkpoint.Git, branch: str, start: checkpoint.Start, head: str | None) -> str:
    """Return a harness note when the commit the branch held before the run is no longer on it: it was forced.

    Returns:
        The note, or "" when the branch was not on origin before the run, or still holds what it held then.
    """
    if not start.pushed or head == start.pushed:
        return ""
    if head is not None:
        # --refmap=: no remote-tracking ref moves, only the slot's own FETCH_HEAD, which tidying drops.
        git.result("fetch", "--quiet", "--refmap=", "origin", f"refs/heads/{branch}")
        if git.ok("merge-base", "--is-ancestor", start.pushed, head):
            return ""
    return f"{branch} no longer holds {start.pushed[:12]}, its head when the run started: pushed with force, or deleted"


def _timed_launch(
    ctx: Context,
    run: records.TaskRun,
    turn: check_ins.Turn,
    *,
    prompt: str,
    message: str,
    snapshot: Path,
    env: dict[str, str],
) -> tuple[int, str, list[str]]:
    changed_checkout = turn.base_moved and turn.parent is not None and not turn.parent.head
    turn.launch = task_sessions.prepare(
        ctx,
        run,
        prompt=prompt,
        snapshot=snapshot,
        env=env,
        parent=turn.parent,
        previous=turn.saved.session if turn.saved and not changed_checkout else None,
        reason="base moved" if changed_checkout else turn.row.session_note,
    )
    if turn.returning:
        check_ins.verify_launch(turn, run, checkpoint.Git(ctx.runner, Path(run.slot_path), run.repo))
    seconds = turn.before_agent(ctx.config.runtime)
    options = turn.launch.options(env)
    if turn.returning:
        if options:
            message = f"Continue task:{run.task_id} in {run.slot_path}, on {run.branch} against {run.base_branch}."
        message += check_ins.handoff(turn)
    if turn.can_wait:
        env[check_in_result.SLOT] = run.slot_path
        env[check_in_result.WARNING] = str(int(db.parse_time(db.now()).timestamp() + turn.warning))
        remaining = turn.row.max_returns - (turn.row.number if turn.returning else 0)
        message += f"\n\nIt is {db.now()}. Timed check-ins left within this budget: {remaining}. Ask for one at a time."
    turn.launch.message = message
    return seconds, message, options


def _run_agent(
    ctx: Context,
    run: records.TaskRun,
    task: records.Task,
    out: TextIO,
    log: logs.TickAdapter,
    *,
    marks: commit_hooks.Marks,
    turn: check_ins.Turn | None,
) -> tuple[procs.Result, str]:
    """Run the private worker's command in the slot with the task's prompt, for the worker's timeout.

    The private worker's definition is the one that writes nothing to a ticket (DESIGN §22), so the slot's config must
    name none of the tracker server's tools either. The session, cost, and tool calls the runtime reported are recorded
    at once. canopy's git hooks put `marks` on every commit the worker makes (`commit_hooks`), and hold its push for
    its repository's checklist, when the run has one (DESIGN §42).

    Returns:
        The agent's process and the result it reported, as one line of JSON; "" when it reported none.

    Raises:
        SetupError: the runtime's config in the slot shadows canopy's definitions or names a tracker tool.
    """
    slot = Path(run.slot_path)
    tools = ctx.config.tracker.tools()
    refused = project_config.refusal(
        [slot],
        version=ctx.config.runtime.version,
        tracker_server=tools.server if tools is not None else None,
    )
    if refused is not None:
        raise SetupError(refused)
    prompt = starts.prompt_file(Path(run.log_path)).read_text(encoding="utf-8")
    runtime = ctx.config.runtime
    # The prompt's fixed instructions are its agent's body, in a snapshot every task's run shares (DESIGN §13).
    bodies, message = definitions.run_prompt(prompt, runtime.private_worker_cmd)
    snapshot = definitions.ensure(ctx.state_dir, ctx.config, bodies=bodies)
    template, title = runtime.worker_template(runtime.private_worker_cmd), f"task:{task.id}"
    timeout_minutes = runtime.worker_timeout_minutes
    objects = starts.objects_dir(Path(run.log_path))
    # It runs without a prompt or the operator's editor and terminal, as every agent does (TRUST_MODEL T4).
    env = {**agent_env.ENV, conversation.RUN_ID_ENV: f"{RUN_ID_PREFIX}{run.id}", tidy.OBJECTS_ENV: str(objects)}
    reports = _tools(ctx, run, task, env, marks=marks, snapshot=snapshot, turn=turn)
    # One for both starts, so what it has spent is counted from the first.
    on_line = progress.Progress(
        ctx.conn,
        "task_runs",
        run.id,
        out,
        log,
        agent="task",
        fields={"task_run_id": run.id},
        version=ctx.config.runtime.version,
        max_cost_usd=ctx.config.runtime.max_run_cost_usd,
    )

    seconds = timeout_minutes * 60
    options: list[str] = []
    if turn is not None:
        seconds, message, options = _timed_launch(
            ctx,
            run,
            turn,
            prompt=prompt,
            message=message,
            snapshot=snapshot,
            env=env,
        )
    command = render_command(template, message, snapshot, title)
    argv = sandboxing.wrap(runtime, [run.repo], "worker", [*command.argv, *options], snapshot)

    log.info(
        "running the task's worker",
        extra={"task_run_id": run.id, "cmd": argv[0], "cwd": str(slot), "timeout_minutes": timeout_minutes},
    )
    out.write("--- worker stdout ---\n")
    out.flush()

    def started(pid: int) -> None:
        db.set_agent_pid(ctx.conn, "task_runs", run.id, pid)
        if turn is not None:
            # Before stdin is sent. A stop racing the claim cannot be lost between the two pids.
            current = tasks.get(ctx.conn, task.id)
            if current is None or current.stopped_at:
                raise SetupError("the operator stopped the task")

    def start(again: ask_again.Again | None) -> procs.Result:
        words, stdin = argv, command.stdin
        if again is not None:
            out.write("--- worker asked again for its result ---\n")
            resent = again.render(template, snapshot, title)
            words, stdin = sandboxing.wrap(runtime, [run.repo], "worker", resent.argv, snapshot), resent.stdin
        ran = ctx.runner.run(
            words,
            cwd=slot,
            env=env,
            stdin=stdin,
            timeout=again.seconds if again is not None else seconds,
            idle_timeout=runtime.stall_seconds,
            unset=agent_env.unset(os.environ),
            on_start=started,
            on_line=on_line,
        )
        if turn is not None and not ran.ok:
            turn.failure = "process_failed"
        out.write(f"\n--- worker stderr ---\n{ran.stderr}\n")
        out.write(run_result.exit_lines("worker", ran))
        out.flush()
        return ran

    # A run that ends with no result is asked once more for it, in its session (DESIGN §13).
    try:
        done, reported = ask_again.run(
            start,
            reports,
            server=cards.SERVER,
            version=runtime.version,
            seconds=seconds,
            retry_if=lambda text: not _over_limit(ctx, turn, text),
        )
    finally:
        if turn is not None:
            turn.ended()
    _record(ctx, run, done, turn, reports=reports, reported=reported, snapshot=snapshot)
    return done, reported


def _tools(
    ctx: Context,
    run: records.TaskRun,
    task: records.Task,
    env: dict[str, str],
    *,
    marks: commit_hooks.Marks,
    snapshot: Path,
    turn: check_ins.Turn | None,
) -> run_result.Asked:
    slot = Path(run.slot_path)
    # It says where its work stands through canopy's `status` tool, which writes nothing, and asks no question there:
    # its question is its final line's, which a reply to the task answers (DESIGN §36, §41).
    served = {cards.SERVER: cards.SERVER_COMMAND}
    env |= servers.env(
        served,
        version=ctx.config.runtime.version,
        cwd=ctx.workspace.root.absolute(),
        disabled=ctx.config.runtime.mcp_servers.disabled_for("worker"),
        cache_ttl=ctx.config.runtime.cache_ttl,
    )
    answers = starts.answers_dir(Path(run.log_path))
    listed = checklists.file_of(answers, run.repo)
    held = {slot: listed} if listed.is_file() else {}
    # What it reports with canopy's `result` tool: the tickets it may file, and its answers to a list it was given.
    files = task.project is not None and ctx.config.policy.max_follow_ups > 0
    groups = [*([follow_ups.GROUP] if files else []), *([checklist_answers.GROUP] if held else [])]
    if turn is not None and turn.can_wait:
        groups.append(check_in_result.GROUP)
    reports = CONTRACT.asked(groups)
    env |= reports.env()
    # Where canopy's `pre-push` reads the list, and canopy's plugin and `messages` tool the operator's messages, which
    # a sandboxed run may read and not write (DESIGN §24, §42, §44).
    env[cards.ANSWERS_ENV] = str(answers)
    env |= commit_hooks.env(snapshot, marks, os.environ, held, slots=[slot])
    return reports


def _over_limit(ctx: Context, turn: check_ins.Turn | None, text: str) -> bool:
    # A rejected wait on the last leg is a refusal, not a missing result to ask the model for again.
    if turn is None or turn.can_wait:
        return False
    watch = Watch(version=ctx.config.runtime.version)
    for line in text.splitlines(keepends=True):
        change = watch.read(line)
        call = change.called if change else None
        if call and call.tool == run_result.tool_name(cards.SERVER) and call.input.get("status") == "waiting":
            return True
    return False


def _record(
    ctx: Context,
    run: records.TaskRun,
    done: procs.Result,
    turn: check_ins.Turn | None,
    *,
    reports: run_result.Asked,
    reported: str,
    snapshot: Path,
) -> None:
    # Also after a timeout: whatever it printed before the kill names its session and what it had spent.
    output = stdout.read(done.stdout, version=ctx.config.runtime.version)
    if turn is not None:
        turn.output, turn.digest = output, snapshot.name
        if turn.launch:
            turn.launch.settle(ctx, run, output, done.stdout)
        if output.errors:
            turn.failure = "runtime_error"
        if reported:
            validated = reports.input().model_validate_json(reported)
            if isinstance(validated, check_in_result.Group) and validated.check_in is not None:
                turn.request = validated.check_in
                turn.reason = validated.model_dump()["summary"]
        elif _over_limit(ctx, turn, done.stdout):
            turn.excess_wait = True
            turn.failure = turn.failure or "return_limit"
    elif output.session_id is not None or output.usage is not None:
        db.set_run_report(
            ctx.conn,
            "task_runs",
            run.id,
            output.session_id,
            output.usage,
            digest=snapshot.name,
            tools=output.tools,
            calls=output.calls,
        )


def _rewritten(slot: Path, link: bytes | None, *, strict: bool = False) -> Path | None:
    """Return the file that says where the slot's git is, if the worker changed it: `.git`, or `commondir`.

    Returns:
        The `.git` file if it no longer holds `link`, else `commondir` if it no longer names the common directory,
        else None. Always None when `.git` was not a file at the start.
    """
    if strict and not check_ins.links_intact(slot, link):
        return slot / hostgit.LINK
    if link is None:
        return None
    if hostgit.read_link(slot) != link:
        return slot / hostgit.LINK
    if hostgit.commondir_moved(slot, link):
        own = hostgit.own_git_dir(slot, link)
        return (own or slot) / hostgit.COMMONDIR
    return None
