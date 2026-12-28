"""Operator controls and local readback for a task's timed returns (DESIGN §50)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import click

from canopy.cli.common import CliError, open_context
from canopy.core import conversation, db, records
from canopy.core.vocab import CheckInStatus
from canopy.infra.text import printable
from canopy.runs import check_in_words, check_ins

if TYPE_CHECKING:
    from canopy.core.context import Context


@click.group("check-in", short_help="Manage a task submitted with --allow-check-in.")
def group() -> None:
    """Wake, postpone or cancel a pending task check-in. Only a live tick may start it."""


@group.command()
@click.argument("task", metavar="task:N")
@click.pass_context
def wake(ctx: click.Context, task: str) -> None:
    """Make the check-in due now, subject to the usual start guards."""
    _edit(ctx, task, "wake")


@group.command()
@click.argument("task", metavar="task:N")
@click.argument("when", metavar="WHEN")
@click.pass_context
def postpone(ctx: click.Context, task: str, when: str) -> None:
    """Choose a later RFC 3339 time with offset, 3 minutes to 24 hours from now."""
    _edit(ctx, task, "postpone", when)


@group.command()
@click.argument("task", metavar="task:N")
@click.pass_context
def cancel(ctx: click.Context, task: str) -> None:
    """Retire the return. You may still reply to the task."""
    _edit(ctx, task, "cancel")


def _edit(ctx: click.Context, task: str, action: str, when: str | None = None) -> None:
    try:
        ref = conversation.parse_ref(task)
        if ref.kind != conversation.TASK:
            raise CliError("name a task as task:N")
        opened = open_context(ctx)
        check_ins.edit(opened.conn, int(ref.id), action, when)
    except conversation.Refused as e:
        raise CliError(f"check-in refused ({e.guard}): {e.reason}") from None
    state = {"wake": "due", "postpone": "postponed", "cancel": "cancelled"}[action]
    click.echo(f"{ref} check-in {state}.")


def standings(ctx: Context) -> dict[int, records.TaskCheckIn]:
    """Return the check-ins that override the latest run's standing, at most one per task."""
    rows = records.select(records.TaskCheckIn).where("status IN (?, ?)", CheckInStatus.PENDING, CheckInStatus.REFUSED)
    return {row.task_id: row for row in rows.all(ctx.conn)}


def standing(row: records.TaskCheckIn | None, default: str) -> str:
    """Return the task's check-in state while it waits, otherwise its ordinary standing."""
    if row and row.status is CheckInStatus.REFUSED:
        return "check-in refused"
    if not row or row.status is not CheckInStatus.PENDING or not row.due_at:
        return default
    if row.due_at > db.now():
        return "waiting"
    return "held" if row.blocker else "due"


def status(ctx: Context) -> None:
    """Show pending returns with the operator's local offset, only to the operator."""
    if not conversation.is_operator():
        return
    for row in check_ins.pending(ctx.conn):
        _schedule(row)
    for row in records.select(records.TaskCheckIn).where("status = ?", CheckInStatus.CLAIMED).all(ctx.conn):
        click.echo(
            f"task:{row.task_id}  {_which(row)} running  run {row.child_id}  canopy stop task:{row.task_id} --now",
        )


def show(ctx: Context, row: records.TaskCheckIn | None) -> None:
    """Print the check-in history without showing a worker's words to other agents."""
    if not row or not conversation.is_operator():
        return
    history = records.select(records.TaskCheckIn).where("task_id = ?", row.task_id).order_by("number")
    for entry in history.all(ctx.conn):
        _schedule(entry)
        links = f"run {entry.parent_id}" if entry.parent_id else "awaiting first run"
        if entry.child_id:
            links += f" -> run {entry.child_id}"
        click.echo(f"    {links}")
        if check_ins.instant(entry.due_at):
            click.echo(f"    by {entry.due_at}")
        if note := check_in_words.launch(entry):
            click.echo(f"    {note}")
        edits = records.select(records.TaskCheckInEdit).where("check_in_id = ?", entry.id).order_by("id")
        for edit in edits.all(ctx.conn):
            click.echo(f"    {edit.at}  {edit.channel}  {edit.action}  previously {edit.previous}")


def _which(row: records.TaskCheckIn) -> str:
    return "First return" if row.number == 1 else "Second return"


def _span(seconds: int) -> str:
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    minutes, rest = divmod(rest, 60)
    parts = ((days, "d"), (hours, "h"), (minutes, "m"), (rest, "s"))
    return "".join(f"{n}{suffix}" for n, suffix in parts if n) or "0s"


def _schedule(row: records.TaskCheckIn) -> None:
    ref = f"task:{row.task_id}"
    state = standing(row, row.status.value).removeprefix("check-in ")
    # The explanation names the refused request. Its number can differ from the leg that made it.
    label = "" if row.status is CheckInStatus.REFUSED else f"  {_which(row)}"
    click.echo(f"{ref} check-in {state}{label}")
    due = check_ins.instant(row.due_at)
    if row.status is CheckInStatus.PENDING and due:
        seconds = int((due - db.parse_time(db.now())).total_seconds())
        how_long = f"in {_span(seconds)}" if seconds > 0 else f"{_span(-seconds)} late" if seconds < 0 else "due now"
        click.echo(f"    {due.astimezone().isoformat(timespec='seconds')}  {how_long}")
    if row.reason:
        click.echo(f"    Waiting for  {printable(row.reason)}")
        click.echo(f"    Next  {printable(row.intent or '')}")
    expiry = check_ins.instant(row.expires_at)
    if expiry and row.active_seconds is not None and row.setup_seconds is not None:
        budget = f"{_span(row.active_seconds)} active and {_span(row.setup_seconds)} setup left"
        expires = expiry.astimezone().isoformat(timespec="seconds")
        click.echo(f"    {budget}, expires {expires}")
    if why := check_in_words.problem(row):
        click.echo(f"    {why}")
    if row.status is CheckInStatus.REFUSED:
        click.echo(f"    Reply to continue with `canopy reply {ref} TEXT`.")
