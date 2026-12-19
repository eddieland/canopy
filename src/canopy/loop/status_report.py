"""What runs in canopy now, and what ran lately, as one JSON object: `canopy status --json`.

The operator's own agent reads it through the tool of the same name, `status`, which `canopy mcp` serves (DESIGN §27):
the loop's state, its last tick, every run that holds a process now, and the worker runs that ended last. It is what
`canopy status` prints of those, with times, so the operator's agent can answer "what is canopy doing" in one call;
what waits on the operator is `canopy waiting`'s. It writes nothing.

A running run's progress, what its agent says it does and asks, is the operator's alone, as `canopy status` shows it
(DESIGN §41): inside one of canopy's own ticks or runs the report leaves it out. What agents and the tracker wrote, a
tick's summary, a run's note, a ticket's title, is data to whoever reads it, on one line with its control characters
dropped.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Final

from canopy.core import cards, contract, conversation, db, items, pause, reports
from canopy.infra.text import one_line
from canopy.loop import daemon, render
from canopy.runs import tasks

if TYPE_CHECKING:
    from canopy.core import records
    from canopy.core.context import Context

#: The tool's name, the command's with no flag.
TOOL: Final = "status"
#: How many worker runs that ended the report lists, the last to end first: as many as `canopy status` prints.
RECENT_RUNS: Final = 10


class Status(reports.Request):
    """`status`: what runs now and what ran lately; it takes no field."""


def read_status(ctx: Context, request: Status) -> str:  # noqa: ARG001  (a listing takes no field)
    """Report the loop's state, its last tick, what runs now, and the worker runs that ended last.

    Returns:
        One JSON object, as `canopy status --json` prints it.
    """
    now = datetime.now(UTC)
    operator = conversation.is_operator()
    running = [
        *(_worker(ctx, r, now, operator=operator) for r in db.running_runs(ctx.conn, "runs")),
        *(_review(r, now, operator=operator) for r in db.running_runs(ctx.conn, "review_runs")),
        *(_task(r, now, operator=operator) for r in tasks.running(ctx.conn)),
        *(_epic(r, now) for r in db.running_runs(ctx.conn, "epic_runs")),
        *(_chore(r, now) for r in db.running_runs(ctx.conn, "chore_runs")),
    ]
    return reports.report_json(
        {
            "loop": _loop(ctx, now),
            "capacity": {
                "workers": db.busy_workers(ctx.conn),
                "max_workers": ctx.config.capacity.max_workers,
                "chores": len(db.running_runs(ctx.conn, "chore_runs")),
                "max_chores": ctx.config.capacity.max_chores,
            },
            "running": running,
            "recent": [_ended(r, now) for r in db.recent_runs(ctx.conn, RECENT_RUNS)],
        },
    )


def _loop(ctx: Context, now: datetime) -> dict[str, Any]:
    """Whether a loop ticks, whether the operator paused it, and its last tick.

    Returns:
        The report's `loop`.
    """
    state = daemon.state(ctx.state_dir)
    runs_by = "daemon" if state.pid is not None else "foreground" if state.foreground else None
    held = pause.paused(ctx.conn)
    last = db.last_tick(ctx.conn)
    return {
        # Who runs `canopy loop`: the daemon, a loop in a terminal, or nothing, so no tick comes on its own.
        "running": runs_by,
        "daemon_log": str(state.log_path) if state.pid is not None or state.exited else None,
        "paused": {"since": held.since, "age": items.age(held.since, now), "channel": held.channel} if held else None,
        "last_tick": _tick(last, now) if last is not None else None,
    }


def _tick(tick: records.Tick, now: datetime) -> dict[str, Any]:
    return {
        "id": tick.id,
        "status": str(tick.status),
        "dry_run": tick.dry_run,
        "started_at": tick.started_at,
        "age": items.age(tick.started_at, now),
        "ended_at": tick.ended_at,
        "summary": one_line(tick.summary) if tick.summary else None,
        "cost_usd": tick.cost_usd,
        "last_call": _last_call(tick, now) if tick.ended_at is None else None,
    }


def _worker(ctx: Context, run: db.ShownRun, now: datetime, *, operator: bool) -> dict[str, Any]:
    slots = db.all_run_slots(ctx.conn, [run.id])[run.id]
    return {
        "ref": f"{conversation.RUN}:{run.id}",
        "what": render.run_kind(run),
        "ticket": run.ticket_key,
        "title": one_line(run.ticket_title) if run.ticket_title else None,
        **_started(run.started_at, now),
        # A joint run holds a slot in each of its repositories.
        "slots": [{"repo": s.repo, "path": s.slot_path} for s in slots],
        "branch": run.branch,
        "session": run.session_id,
        "cost_usd": run.cost_usd,
        "persona": run.persona,
        "model": run.model,
        "last_call": _last_call(run, now),
        **_progress(run, f"{conversation.RUN}:{run.id}", now, operator=operator),
        "log": run.log_path,
    }


def _review(run: records.ReviewRun, now: datetime, *, operator: bool) -> dict[str, Any]:
    return {
        "ref": f"{conversation.REVIEW}:{run.id}",
        "what": "review",
        "pr": run.pr_url,
        "ticket": run.ticket_key,
        **_started(run.started_at, now),
        "slots": [{"repo": run.repo, "path": run.slot_path}] if run.slot_path else [],
        "session": run.session_id,
        "persona": run.persona,
        **_progress(run, f"{conversation.REVIEW}:{run.id}", now, operator=operator),
        "log": run.log_path,
    }


def _task(run: records.TaskRun, now: datetime, *, operator: bool) -> dict[str, Any]:
    return {
        "ref": f"{conversation.TASK}:{run.task_id}",
        "what": "task",
        "run": run.id,
        **_started(run.started_at, now),
        "slots": [{"repo": run.repo, "path": run.slot_path}],
        "branch": run.branch,
        "session": run.session_id,
        **_progress(run, f"{conversation.TASK}:{run.task_id}", now, operator=operator),
        "log": run.log_path,
    }


def _epic(run: records.EpicRun, now: datetime) -> dict[str, Any]:
    return {
        "ref": f"{conversation.EPIC}:{run.epic_id}",
        "what": "epic",
        "run": run.id,
        **_started(run.started_at, now),
        "session": run.session_id,
        "log": run.log_path,
    }


def _chore(run: records.ChoreRun, now: datetime) -> dict[str, Any]:
    return {
        "ref": f"{conversation.CHORE}:{run.chore}",
        "what": "chore",
        "run": run.id,
        **_started(run.started_at, now),
        "session": run.session_id,
        "log": run.log_path,
    }


def _ended(run: db.ShownRun, now: datetime) -> dict[str, Any]:
    result = render.result_of(run)
    note = one_line(contract.stored_note(result))
    return {
        "ref": f"{conversation.RUN}:{run.id}",
        "what": render.run_kind(run),
        "ticket": run.ticket_key,
        "title": one_line(run.ticket_title) if run.ticket_title else None,
        "status": str(run.status),
        "ended_at": run.ended_at,
        "age": items.age(str(run.ended_at), now),
        "prs": render.prs_of(result),
        "note": note or None,
        "cost_usd": run.cost_usd,
    }


def _started(started_at: str, now: datetime) -> dict[str, str]:
    return {"started_at": started_at, "age": items.age(started_at, now)}


def _last_call(row: records.Run | records.Tick, now: datetime) -> dict[str, Any] | None:
    """A running run's or tick's latest tool call, what it did, and how long ago.

    Returns:
        The call, or None before its first.
    """
    if row.activity_tool is None or row.activity_at is None:
        return None
    did = one_line(row.activity) if row.activity else None
    return {"tool": row.activity_tool, "did": did, "age": items.age(str(row.activity_at), now)}


def _progress(
    run: db.ShownRun | records.ReviewRun | records.TaskRun,
    ref: str,
    now: datetime,
    *,
    operator: bool,
) -> dict[str, str | None]:
    """What a running run's progress says it does now, and what it asks the operator, as `canopy status` prints them.

    Returns:
        `doing` and `asks`, each None when its line would print nothing; neither inside one of canopy's ticks or runs.
    """
    if not operator:
        return {}
    standing = cards.of(run)
    return {"doing": cards.doing(standing, run.started_at, now), "asks": cards.asking(standing, ref, now)}
