"""One-off tasks as the API sends them (DESIGN §36): the tasks list, a task's page, one run with its session and report.

Reads only. A task's text is the operator's, and what its runs wrote is an agent's: control characters are dropped from
both, line breaks kept, and the UI renders them as text. A report is read from its file every time, bounded and never
through a link, as `canopy show task:N` reads it.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final

from canopy.core import contract, conversation, db, plans, records, run_models
from canopy.core.vocab import CheckInStatus, RunStatus
from canopy.runs import check_in_words, task_tickets, tasks
from canopy.serve import change_views, checklist_views, views
from canopy.serve.schema.task import (
    TaskCheckIn,
    TaskDetail,
    TaskReport,
    TaskRun,
    TaskRunDetail,
    TaskSummary,
    TaskTicket,
)
from canopy.serve.transcript_views import removed_after, session_transcript
from canopy.serve.views import lines, message, models_served, new_tokens, run_state, said, shown_path

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Mapping, Sequence
    from collections.abc import Set as AbstractSet

    from canopy.core.context import Context
    from canopy.serve.schema import ReviewDiff
    from canopy.serve.schema.task import TaskStanding
    from canopy.serve.schema.transcript import Transcript

#: A task's latest run's status as where the task stands, every status the same word.
RUN_STANDINGS: Final[Mapping[RunStatus, TaskStanding]] = {
    RunStatus.RUNNING: "running",
    RunStatus.DONE: "done",
    RunStatus.BLOCKED: "blocked",
    RunStatus.FAILED: "failed",
    RunStatus.UNKNOWN: "unknown",
    RunStatus.UNPUSHED: "unpushed",
    RunStatus.CRASHED: "crashed",
    RunStatus.TIMEOUT: "timeout",
    RunStatus.STOPPED: "stopped",
}


def tasks_list(ctx: Context) -> list[TaskSummary]:
    """Every task, the newest first, as `canopy task list` lists them: none is ever deleted (DESIGN §36).

    Returns:
        Each task's summary, with where it stands and its newest run.
    """
    latest = tasks.latest_runs(ctx.conn)
    waiting = {t.id for t in tasks.queued(ctx.conn)}
    asked = {a.task_id: a.message_id for a in tasks.awaiting(ctx.conn)}
    counts = _run_counts(ctx.conn)
    history = _check_ins(ctx.conn)
    served = run_models.served_by(ctx.conn, "task_runs", [r.id for r in latest.values()])
    return [
        _summary(
            ctx,
            t,
            latest.get(t.id),
            waiting=waiting,
            asked=asked,
            runs=counts.get(t.id, 0),
            served=served,
            history=history,
        )
        for t in tasks.every(ctx.conn)
    ]


def task_detail(ctx: Context, task_id: int) -> TaskDetail | None:
    """Task `task_id`, as `canopy show task:N` prints it, or None if canopy has no such task.

    Returns:
        The task's summary, every run, its conversation, and the tickets its runs filed.
    """
    task = tasks.get(ctx.conn, task_id)
    if task is None:
        return None
    runs = tasks.runs_of(ctx.conn, task_id)
    waiting = {t.id for t in tasks.queued(ctx.conn)}
    asked = {a.task_id: a.message_id for a in tasks.awaiting(ctx.conn)}
    root = ctx.workspace.root
    served = run_models.served_by(ctx.conn, "task_runs", [r.id for r in runs])
    latest = runs[-1] if runs else None
    return TaskDetail(
        task=_summary(
            ctx,
            task,
            latest,
            waiting=waiting,
            asked=asked,
            runs=len(runs),
            served=served,
            history=_check_ins(ctx.conn, task_id),
        ),
        runs=[task_run(r, root, served[r.id], timeout_minutes=_timeout(ctx)) for r in runs],
        messages=[message(m) for m in tasks.messages_of(ctx.conn, task_id)],
        tickets=[_ticket(t) for t in task_tickets.of_task(ctx.conn, task_id)],
        attachments=views.attachments_of(ctx, conversation.Ref(conversation.TASK, str(task_id))),
    )


def task_run(
    row: records.TaskRun,
    root: Path,
    served: Sequence[str] = (),
    *,
    timeout_minutes: int | None = None,
) -> TaskRun:
    """One task run's row, its log's path from the workspace `root`, `served` the models its session named.

    `timeout_minutes`, the run's time limit, says when a working step of its progress is stuck; with None, none is.

    Returns:
        The run as the API sends it.
    """
    return TaskRun(
        id=row.id,
        status=row.status,
        state=run_state(row.status),
        started_at=db.parse_time(row.started_at),
        ended_at=db.parse_time(row.ended_at) if row.ended_at else None,
        branch=row.branch,
        head=row.head,
        summary=said(row),
        prs=tasks.prs(contract.stored_object(row.result_json)),
        reported=row.report_sha256 is not None,
        session_id=row.session_id or None,
        cost_usd=row.cost_usd,
        new_tokens=new_tokens(row),
        peak_context=row.tokens_peak_context,
        log_path=shown_path(row.log_path, root),
        served=list(served),
        card=views.card(row, running=row.status is RunStatus.RUNNING, timeout_minutes=timeout_minutes),
    )


def task_run_detail(ctx: Context, task_id: int, run_id: int) -> TaskRunDetail | None:
    """Run `run_id` of task `task_id`, or None if the task has no such run.

    Returns:
        The run, its whole summary and question, the harness's note, the tickets recorded from it, its models, and
        what it answered of its repository's checklist (DESIGN §42), with what it pushed after being shown it, and
        what it changed, with the files it touched (§45).
    """
    row = _run_of(ctx.conn, task_id, run_id)
    if row is None:
        return None
    stored = contract.stored_object(row.result_json)
    prs = tasks.prs(stored)
    question = lines(str(stored.get("question") or "")) if row.status is RunStatus.BLOCKED else ""
    stretches, left_out = checklist_views.run_stretches(
        ctx.conn,
        run_id,
        log_path=row.log_path,
        ended_at=row.ended_at,
        table="task_runs",
    )
    return TaskRunDetail(
        task_id=task_id,
        run=task_run(
            row,
            ctx.workspace.root,
            run_models.served_by(ctx.conn, "task_runs", [row.id])[row.id],
            timeout_minutes=_timeout(ctx),
        ),
        summary=lines(str(stored.get("summary") or "")) or None,
        question=question or None,
        note=lines(str(stored.get("harness") or "")) or None,
        tickets=[_ticket(t) for t in task_tickets.of_task(ctx.conn, task_id) if t.task_run_id == run_id],
        models=models_served(
            ctx.conn,
            "task_runs",
            run_id,
            ended=row.ended_at is not None,
            session_id=row.session_id or None,
        ),
        model=row.model,
        checklist=checklist_views.run_answers(ctx.conn, run_id, table="task_runs"),
        checklist_stretches=stretches,
        checklist_stretches_left_out=left_out,
        changes=change_views.run_changes_of(
            ctx.conn,
            run_id,
            log_path=row.log_path,
            ended_at=row.ended_at,
            # A task works in one repository, so a PR of its run's is that one's.
            prs={row.repo: prs[0]} if len(prs) == 1 else None,
            table="task_runs",
        ),
        records_changes=row.ended_at is not None,
    )


def task_run_transcript(ctx: Context, task_id: int, run_id: int) -> Transcript | None:
    """A task run's session in its log, or None if task `task_id` has no such run.

    Returns:
        The transcript, its status saying whether the run recorded a session and whether its log could be read.
    """
    row = _run_of(ctx.conn, task_id, run_id)
    if row is None:
        return None
    log = Path(row.log_path)
    removed = removed_after(ctx.conn, log, row.ended_at, "run_files_days")
    return session_transcript(
        log,
        row.session_id,
        removed,
        run_models.replies_of(ctx.conn, "task_runs", run_id),
        version=ctx.config.runtime.version,
    )


def task_report(ctx: Context, task_id: int, run_id: int) -> TaskReport | None:
    """The report run `run_id` of task `task_id` left, as its file stands, or None if the run left none.

    The path is built from the ids, never read from a row, and the file read as a plan's is: bounded, never through a
    link.

    Returns:
        The report's text, or why its file is no longer one, its hash, and whether it was edited since the run.
    """
    row = _run_of(ctx.conn, task_id, run_id)
    if row is None or row.report_sha256 is None:
        return None
    path = tasks.report_path(ctx.state_dir, task_id, run_id)
    reading = plans.read(path)
    return TaskReport(
        task_id=task_id,
        run_id=run_id,
        path=shown_path(str(path), ctx.workspace.root),
        text=conversation.printable(reading.text) if reading.text is not None else None,
        problem=reading.problem,
        sha256=reading.sha256,
        edited=reading.sha256 != row.report_sha256,
    )


def _summary(
    ctx: Context,
    task: records.Task,
    latest: records.TaskRun | None,
    *,
    waiting: AbstractSet[int],
    asked: Mapping[int, int],
    runs: int,
    served: Mapping[int, Sequence[str]],
    history: Mapping[int, list[TaskCheckIn]],
) -> TaskSummary:
    found = tasks.standing(task, latest, queued=task.id in waiting, awaiting=task.id in asked)
    entries = history.get(task.id, [])
    standing = _standing(found)
    if entries and entries[-1].status is CheckInStatus.PENDING:
        standing = "waiting"
    elif entries and entries[-1].status is CheckInStatus.REFUSED:
        standing = "refused"
    return TaskSummary(
        check_ins=entries,
        id=task.id,
        text=lines(task.text),
        repo=task.repo,
        project=task.project,
        branch=tasks.branch(ctx.config.trust.branch_prefix, task.id),
        channel=task.channel,
        submitted_at=db.parse_time(task.submitted_at),
        stopped_at=db.parse_time(task.stopped_at) if task.stopped_at else None,
        standing=standing,
        question_id=asked.get(task.id),
        latest=task_run(latest, ctx.workspace.root, served.get(latest.id, ()), timeout_minutes=_timeout(ctx))
        if latest is not None
        else None,
        runs=runs,
    )


def _check_ins(conn: sqlite3.Connection, task_id: int | None = None) -> dict[int, list[TaskCheckIn]]:
    query = records.select(records.TaskCheckIn)
    if task_id is not None:
        query = query.where("task_id = ?", task_id)
    history: dict[int, list[TaskCheckIn]] = {}
    for row in query.order_by("number").all(conn):
        history.setdefault(row.task_id, []).append(
            TaskCheckIn(
                id=row.id,
                revision=row.revision,
                number=row.number,
                status=row.status,
                parent_id=row.parent_id,
                child_id=row.child_id,
                due_at=db.parse_time(row.due_at) if row.due_at else None,
                expires_at=db.parse_time(row.expires_at) if row.expires_at else None,
                active_seconds=row.active_seconds,
                setup_seconds=row.setup_seconds,
                reason=lines(row.reason) if row.reason else None,
                intent=lines(row.intent) if row.intent else None,
                problem=check_in_words.problem(row),
                launch=check_in_words.launch(row),
            ),
        )
    return history


def _standing(found: tasks.Standing) -> TaskStanding:
    """Where a task stands, as the API's vocabulary spells it: the same word.

    Returns:
        The word.
    """
    return RUN_STANDINGS[found] if isinstance(found, RunStatus) else found


def _run_counts(conn: sqlite3.Connection) -> dict[int, int]:
    """How many runs each task has had, by the task's id; a task never run is not listed.

    Returns:
        The counts.
    """
    counted = records.view(_Runs, "task_id, count(*) AS runs").from_("task_runs").group_by("task_id")
    return {task.task_id: task.runs for task in counted.all(conn)}


@dataclass(frozen=True)
class _Runs(records.View):
    """How many runs a task has had."""

    task_id: int
    runs: int


def _ticket(row: records.TaskTicket) -> TaskTicket:
    return TaskTicket(key=row.key, run_id=row.task_run_id, at=db.parse_time(row.at))


def task_run_change_diff(ctx: Context, task_id: int, run_id: int, repo: str) -> ReviewDiff | None:
    """The diff of what run `run_id` of task `task_id` changed in `repo`, kept beside its log (DESIGN §45).

    Returns:
        The diff, within a review's diff's bounds; None if the task has no such run, or it kept no diff of `repo` that
        is still there to read.
    """
    row = _run_of(ctx.conn, task_id, run_id)
    if row is None:
        return None
    return change_views.run_diff(ctx.conn, run_id, repo, log_path=row.log_path, table="task_runs")


def _run_of(conn: sqlite3.Connection, task_id: int, run_id: int) -> records.TaskRun | None:
    row = tasks.get_run(conn, run_id)
    return row if row is not None and row.task_id == task_id else None


def _timeout(ctx: Context) -> int:
    """A task run's time limit, the worker's, which says when a working step of its progress is stuck.

    Returns:
        `runtime.worker_timeout_minutes`.
    """
    return ctx.config.runtime.worker_timeout_minutes
