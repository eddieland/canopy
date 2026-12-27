"""Operator controls and local readback for a task's one timed return (DESIGN §50)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import click

from canopy.cli.common import CliError, open_context
from canopy.core import conversation, db, records
from canopy.core.vocab import CheckInStatus
from canopy.infra.text import printable
from canopy.runs import check_ins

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


def standing(row: records.TaskCheckIn | None, default: str) -> str:
    """Return the task's check-in state while it waits, otherwise its ordinary standing."""
    if not row or row.status is not CheckInStatus.PENDING or not row.due_at:
        return default
    if row.due_at > db.now():
        return "waiting"
    return f"held ({row.blocker})" if row.blocker else "due"


def status(ctx: Context) -> None:
    """Show pending returns with the operator's local offset, only to the operator."""
    if not conversation.is_operator():
        return
    for row in check_ins.pending(ctx.conn):
        due = db.parse_time(row.due_at or "")
        local = due.astimezone().isoformat(timespec="seconds")
        seconds = int((db.parse_time(db.now()) - due).total_seconds())
        late = f" ({seconds}s late)" if seconds > 0 else ""
        click.echo(f"task:{row.task_id} check-in {standing(row, '')}  {local}{late}  {printable(row.reason or '')}")


def show(ctx: Context, row: records.TaskCheckIn | None) -> None:
    """Print the check-in's journal history without showing a worker's words to other agents."""
    if not row or not conversation.is_operator():
        return
    click.echo(f"  check-in {row.status.value}" + (f" ({row.blocker})" if row.blocker else ""))
    if row.parent_id:
        links = f"run {row.parent_id}" + (f" -> run {row.child_id}" if row.child_id else "")
        click.echo(
            f"    {links}, {row.active_seconds}s active and {row.setup_seconds}s setup left, expires {row.expires_at}",
        )
    if row.due_at:
        click.echo(f"    by {row.due_at}  {printable(row.reason or '')}")
        click.echo(f"    next  {printable(row.intent or '')}")
    if row.session_note:
        click.echo(f"    session  {row.session_note}")
    for edit in records.select(records.TaskCheckInEdit).where("task_id = ?", row.task_id).order_by("id").all(ctx.conn):
        click.echo(f"    {edit.at}  {edit.action}  previously {edit.previous}")
