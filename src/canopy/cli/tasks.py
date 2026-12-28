"""`canopy task`: the operator's one-off tasks (DESIGN §36), and how `show`, `reply`, and `stop` treat `task:N`.

A submission writes through `canopy.runs.tasks`, and a reply through `canopy.core.conversation`, each refusing inside
canopy's own ticks and runs (`inside_run`): only the operator hands canopy a task, or its next word. The next tick
starts a run, before the overseer, which never sees it; `canopy _task` (`cli/runs.py`) is its run.
"""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING, Final, assert_never

import click

from canopy.cli import attachments as attachments_cli
from canopy.cli import changes as changes_cli
from canopy.cli import check_ins as check_ins_cli
from canopy.cli.common import CliError, open_context
from canopy.cli.params import REPO
from canopy.core import cards, checklist_answers, conversation, plans, run_changes, run_inbox
from canopy.core.items import age
from canopy.core.vocab import RunStatus
from canopy.infra import logs
from canopy.infra.text import one_line, printable
from canopy.loop.readback import change_lines, checklist_lines
from canopy.loop.render import result_of, spent
from canopy.runs import check_ins, ending, task_run, task_tickets, tasks

if TYPE_CHECKING:
    from canopy.core import records
    from canopy.core.context import Context

CLI: Final = "cli"
#: How much of a task's text `canopy task list` shows on its line.
LIST_TEXT: Final = 80
#: How much of a commit `canopy show task:N` shows.
SHORT_SHA: Final = 12


@click.group("task")
def task_group() -> None:
    """Hand canopy one-off work in your own words, about no ticket, and list what you handed it (DESIGN §36)."""


@task_group.command("submit")
@click.argument("text", metavar="TEXT")
@click.option("--repo", type=REPO, help="The repository it runs in. Required when the workspace has several.")
@click.option(
    "--project",
    metavar="KEY",
    help="The tracker project its tickets may go in. None by default: it files no tickets.",
)
@click.option(
    "--allow-check-in",
    is_flag=True,
    help="Allow up to two timed returns within the original budget. Off by default.",
)
@click.pass_context
def cmd_task_submit(
    click_ctx: click.Context,
    text: str,
    repo: str | None,
    project: str | None,
    *,
    allow_check_in: bool,
) -> int:
    """Submit TEXT as a task, or read it from stdin when TEXT is `-`.

    The next tick starts it, before the overseer, in a slot of its repository, as capacity allows: at most
    capacity.max_tasks at once, within capacity.max_workers. Its worker works on the branch <branch_prefix>task/N,
    which it pushes only if it changes something; it opens a PR, as a draft, only when your text asks for one, and
    writes nothing to any existing ticket. With --project it may file unlabeled tickets in that project, and none
    elsewhere. `canopy show task:N` shows how each run went, its tickets, and its latest report.
    """
    try:
        # Before stdin is read: inside a run, it would wait on whatever the agent left open.
        conversation.check_operator()
    except conversation.Refused as r:
        raise CliError(f"task submit refused ({r.guard}): {r.reason}") from None
    body = sys.stdin.read() if text == "-" else text
    ctx = open_context(click_ctx)
    if allow_check_in and (why := check_ins.unsupported(ctx.config.runtime)):
        raise CliError(f"--allow-check-in requires runtime 2, its default private command and no run cost cap ({why})")
    try:
        task = tasks.submit(
            ctx.conn,
            ctx.workspace,
            body,
            repo=repo,
            project=project,
            channel=CLI,
            allow_check_in=allow_check_in,
        )
    except conversation.Refused as r:
        raise CliError(f"task submit refused ({r.guard}): {r.reason}") from None
    logs.for_tick(None).info("task submitted", extra={"task": task.id, "repo": task.repo, "channel": CLI})
    branch = tasks.branch(ctx.config.trust.branch_prefix, task.id)
    click.echo(f"Submitted task:{task.id}, to run in {task.repo} on {branch}; the next tick starts it.")
    if ctx.config.capacity.max_tasks == 0:
        click.echo("capacity.max_tasks is 0, so no tick starts a task until you raise it.")
    return 0


@task_group.command("list")
@click.pass_context
def cmd_task_list(click_ctx: click.Context) -> int:
    """List your tasks, the newest first, each with where it stands: queued, its latest run's status, or stopped."""
    ctx = open_context(click_ctx)
    found = tasks.every(ctx.conn)
    latest = tasks.latest_runs(ctx.conn)
    waiting = {t.id for t in tasks.queued(ctx.conn)}
    pending = {r.task_id: r for r in check_ins.pending(ctx.conn)}
    for task in found:
        text = one_line(task.text)
        cut = f"{text[:LIST_TEXT]}..." if len(text) > LIST_TEXT else text
        said = tasks.standing(task, latest.get(task.id), queued=task.id in waiting)
        said = check_ins_cli.standing(pending.get(task.id), said)
        click.echo(f"task:{task.id}  {said}  {task.repo}  {age(task.submitted_at)}  {cut}")
    if not found:
        click.echo("No tasks yet: `canopy task submit TEXT` hands canopy one.")
    return 0


def show(ctx: Context, task_id: int) -> None:
    """Print task `task_id`: where it stands, its text, each run, its tickets, its conversation, and its report.

    Each run is shown with its branch, the head it left on origin, its answers to its repository's checklist (§42), and
    the replies sent to it while it ran, with when its agent fetched each (§44); what it changed (§45); the newest
    report as its file stands (§36).

    Raises:
        CliError: canopy has no such task.
    """
    task = tasks.get(ctx.conn, task_id)
    if task is None:
        raise CliError(f"canopy has no task:{task_id}")
    runs = tasks.runs_of(ctx.conn, task_id)
    waiting = any(t.id == task_id for t in tasks.queued(ctx.conn))
    said = tasks.standing(task, runs[-1] if runs else None, queued=waiting)
    row = check_ins.get(ctx.conn, task.id)
    said = check_ins_cli.standing(row, said)
    click.echo(f"task:{task.id}: {said}, in {task.repo}, submitted {age(task.submitted_at)} ago via {task.channel}")
    if task.stopped_at is not None:
        click.echo(f"  stopped {age(task.stopped_at)} ago")
    click.echo(f"  project {task.project}" if task.project else "  no project: it files no tickets")
    click.echo(f"  branch {tasks.branch(ctx.config.trust.branch_prefix, task.id)}")
    check_ins_cli.show(ctx, row)
    click.echo("\nText:")
    for line in printable(task.text).splitlines():
        click.echo(f"    {line}")
    click.echo(f"\nRuns ({len(runs)}):")
    for run in runs:
        _show_run(ctx, run)
    if not runs:
        click.echo("  none yet: the next tick starts it" if task.stopped_at is None else "  none")
    _show_tickets(ctx, task)
    attachments_cli.listed(ctx, conversation.Ref(conversation.TASK, str(task_id)))
    messages = tasks.messages_of(ctx.conn, task_id)
    if messages:
        click.echo(f"\nConversation ({len(messages)}):")
    for message in messages:
        _show_message(message)
    reported = [r for r in runs if r.report_sha256 is not None]
    if reported:
        _show_report(ctx, reported[-1])
    question = conversation.task_question(ctx.conn, task_id)
    if question is not None and task.stopped_at is None:
        click.echo(f"\nMessage {question.id} waits on your answer: `canopy reply task:{task_id} TEXT`.")


def diff(ctx: Context, task_id: int) -> None:
    """Print the kept diff of what the newest run of task `task_id` that kept one changed (DESIGN §45).

    A newer run that kept none, as one that crashed, is passed over for an older one that did; when none did, the
    newest that recorded anything says why.

    Raises:
        CliError: canopy has no such task, or none of its runs kept a diff of what it changed.
    """
    if tasks.get(ctx.conn, task_id) is None:
        raise CliError(f"canopy has no task:{task_id}")
    newest: tuple[records.TaskRun, list[records.RunChange]] | None = None
    for run in reversed(tasks.runs_of(ctx.conn, task_id)):
        found = run_changes.of_run(ctx.conn, run.id, table="task_runs")
        if found and changes_cli.kept(found, log_path=run.log_path):
            changes_cli.echo(found, log_path=run.log_path, ref=f"task:{task_id}'s run {run.id}")
            return
        if found and newest is None:
            newest = run, found
    if newest is None:
        raise CliError(f"no run of task:{task_id} recorded what it changed")
    run, found = newest
    changes_cli.echo(found, log_path=run.log_path, ref=f"task:{task_id}'s run {run.id}")


def replied(ctx: Context, task_id: int, *, told: bool) -> None:
    """Say what a reply to task `task_id` starts: its next run, at the next tick or once its running run ends.

    A reply its running run was `told` of starts none if that run reads it and then reports on it (DESIGN §44).
    """
    running = next((r for r in tasks.runs_of(ctx.conn, task_id) if r.status is RunStatus.RUNNING), None)
    if running is not None and told:
        click.echo(
            f"Its run {running.id} is still working, and its agent hears that the reply waits on its next tool call. "
            "If it reads it and then reports, that run has answered it; if not, the first tick after it ends starts "
            "the next run.",
        )
    elif running is not None:
        click.echo(f"Its run {running.id} is still working; the first tick after it ends starts the next run.")
    else:
        click.echo("The next tick starts its next run, on its branch.")


def stop(ctx: Context, task_id: int, *, now: bool) -> int:
    """Stop task `task_id`: no tick starts it again, a queued one is dropped, and `now` ends its running run.

    Returns:
        0, once it has said what it did.

    Raises:
        CliError: the stop was refused.
    """
    try:
        stopped = tasks.stop(ctx.conn, task_id)
    except conversation.Refused as r:
        raise CliError(f"stop refused ({r.guard}): {r.reason}") from None
    log = logs.for_tick(None)
    log.info("task stopped", extra={"task": task_id, "now": now})
    if stopped.already:
        click.echo(f"task:{task_id} was already stopped.")
    elif stopped.dropped:
        click.echo(f"task:{task_id} is stopped; it had not started, and nothing starts it now.")
    else:
        click.echo(f"task:{task_id} is stopped; nothing starts it again.")
    run = stopped.running
    if run is None:
        return 0
    if not now:
        click.echo(f"Its run {run.id} is still working and will finish; --now ends it.")
        return 0
    match task_run.stop_now(ctx, run, log):
        case ending.Ending.ENDED:
            click.echo(f"Its run {run.id} was ended and its slot returned.")
        case ending.Ending.KEPT:
            click.echo(f"Its run {run.id} was ended, but its slot was not returned; {ending.KEPT_NOTE}")
        case ending.Ending.GONE:
            click.echo(f"Its run {run.id} had already ended.")
        case _ as unreachable:
            assert_never(unreachable)
    return 0


def _show_run(ctx: Context, run: records.TaskRun) -> None:
    when = f"started {age(run.started_at)} ago"
    if run.ended_at:
        when = f"ended {age(run.ended_at)} ago"
    head = f"  head {run.head[:SHORT_SHA]}" if run.head else "  nothing pushed"
    click.echo(f"  run {run.id}  {run.status}  {when}  {run.branch}{head}{spent(run)}")
    result = result_of(run)
    # Its summary and question are messages, in the conversation below.
    for pr in tasks.prs(result):
        click.echo(f"    PR {pr}")
    note = one_line(str(result.get("harness") or ""))
    if note:
        click.echo(f"    harness: {note}")
    if run.report_sha256 is not None:
        path = tasks.report_path(ctx.state_dir, run.task_id, run.id)
        click.echo(f"    report {path}{_report_state(run, plans.read(path))}")
    session = f"session {run.session_id}" if run.session_id else "no session reported"
    click.echo(f"    {session}, log {run.log_path}")
    answered = checklist_lines(
        checklist_answers.of_run(ctx.conn, run.id, table="task_runs"),
        checklist_answers.pushes_of(ctx.conn, run.id, table="task_runs"),
        log_path=run.log_path,
    )
    changed = change_lines(
        run_changes.of_run(ctx.conn, run.id, table="task_runs"),
        log_path=run.log_path,
        # A worker's text, which no agent is given (DESIGN §45).
        commits=run_changes.commits_of(ctx.conn, run.id, table="task_runs") if conversation.is_operator() else None,
    )
    for heading, lines in (("checklist", answered), ("changed", changed)):
        if lines:
            click.echo(f"    {heading}:")
        for line in lines:
            click.echo(f"      {line}")
    # Its worker's progress, while it runs and its last once it ends: the operator's alone, never shown inside one of
    # canopy's ticks or runs (DESIGN §41). A task's asks no question, so `ref` names no run to answer.
    running = run.status is RunStatus.RUNNING
    standing = cards.of(run)
    if conversation.is_operator() and (standing.card is not None or running):
        found = cards.lines(
            standing,
            started_at=run.started_at,
            running=running,
            timeout_minutes=ctx.config.runtime.worker_timeout_minutes,
            ref=f"task:{run.task_id}",
        )
        for line in found:
            click.echo(f"  {line}")
    _show_sent(ctx, run)


def _show_sent(ctx: Context, run: records.TaskRun) -> None:
    # The replies sent to it while it ran, and when its agent fetched each (DESIGN §44): the operator's alone.
    sent = run_inbox.sent_to(ctx.conn, "task_runs", run.id) if conversation.is_operator() else []
    if sent:
        click.echo(f"    your messages to it ({len(sent)}):")
    for line in run_inbox.show_lines(sent, running=run.status is RunStatus.RUNNING):
        click.echo(f"    {line}")


def _show_tickets(ctx: Context, task: records.Task) -> None:
    # A task with no project files none, as its header says; what a run reported anyway is in its note.
    filed = task_tickets.of_task(ctx.conn, task.id)
    if task.project is None and not filed:
        return
    click.echo(f"\nTickets ({len(filed)}), unlabeled, each worked only once you label or start it:")
    for ticket in filed:
        click.echo(f"  {ticket.key}  reported by run {ticket.task_run_id}")
    if not filed:
        click.echo("  none")


def _show_report(ctx: Context, run: records.TaskRun) -> None:
    path = tasks.report_path(ctx.state_dir, run.task_id, run.id)
    reading = plans.read(path)
    click.echo(f"\nReport, as run {run.id} left it: {path}{_report_state(run, reading)}")
    if reading.text is not None:
        click.echo("")
        for line in printable(reading.text).splitlines():
            click.echo(f"    {line}")


def _report_state(run: records.TaskRun, reading: plans.Reading) -> str:
    # How a kept report's file stands: as its run left it, edited since, or no longer a report, and why.
    if reading.problem is not None:
        return f": its file is {reading.problem}"
    if reading.sha256 != run.report_sha256:
        return ": edited since its run left it"
    return ""


def _show_message(message: records.Message) -> None:
    if message.source == "operator":
        what = "your reply" + (f" to message {message.answers}" if message.answers else "") + f" via {message.channel}"
    else:
        what = f"run {message.task_run_id}'s {message.kind}" if message.task_run_id else message.kind
    click.echo(f"  message {message.id}, {what}, {age(message.at)} ago:")
    for line in printable(message.body).splitlines() or [""]:
        click.echo(f"    {line}")
