"""`canopy loop` and `canopy tick`, and what the operator reads back: `canopy status` and `canopy decisions`."""

from __future__ import annotations

import sys
from collections import Counter
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final

import click
from rich.console import Console

from canopy.chores import drift
from canopy.cli import check_ins
from canopy.cli.common import CliError, open_context
from canopy.cli.params import TICKET_KEY
from canopy.core import (
    cards,
    chore_result,
    chore_view,
    connector_runs,
    contract,
    conversation,
    db,
    exploration_items,
    hides,
    memory,
    notice,
    pause,
    records,
    reports,
    review_runs,
    run_models,
)
from canopy.core.vocab import ReplyMode, TickStatus
from canopy.infra import exports, hangup, keys, lock, metrics, tracing
from canopy.infra.text import one_line, printable
from canopy.loop import attention, readback, repeat, reread, status_report, tick
from canopy.loop.render import (
    chore_line,
    model_of,
    named,
    persona_of,
    phase_of,
    prs_of,
    result_of,
    run_kind,
    spent,
)
from canopy.notify import deliver
from canopy.reviews import evals, review_requests
from canopy.runs import attachments, drafted, epic_runs, tasks
from canopy.runtime.implementation import deprecation

if TYPE_CHECKING:
    from canopy.core.context import Context

#: `canopy status` lists this many runs that ended, as many as its `--json` does.
RECENT_RUNS: Final = status_report.RECENT_RUNS


@click.command("loop")
@click.option("--dry-run", is_flag=True, help="Every tick is a dry run: the overseer plans, nothing is dispatched.")
@click.option(
    "--every",
    type=click.IntRange(min=1),
    metavar="MINUTES",
    help=(
        "Minutes to wait after each tick ends, kept on a reload; loop.min_gap_minutes still holds between tick starts."
        " Default: loop.interval_minutes."
    ),
)
@click.option("--ticks", "max_ticks", type=click.IntRange(min=1), metavar="N", help="Stop after N ticks.")
@click.option(
    "--defer",
    type=click.IntRange(min=1),
    metavar="MINUTES",
    help="Wait MINUTES before the first tick. Press t during the wait to tick sooner.",
)
@click.option("--no-serve", is_flag=True, help="Do not serve the web UI, whatever serve.enabled says.")
@click.pass_context
def cmd_loop(
    click_ctx: click.Context,
    *,
    dry_run: bool,
    every: int | None,
    max_ticks: int | None,
    defer: int | None,
    no_serve: bool,
) -> int:
    """Run ticks in the foreground, waiting between them, until stopped. Serves the web UI unless told not to.

    SIGHUP reads the config again, once the running tick ends.
    """
    ctx = open_context(click_ctx, migrate=False)  # the loop migrates under its own lock
    # To stderr, so the daemon's log keeps it too.
    deprecated = deprecation(ctx.config.runtime.version)
    if deprecated is not None:
        click.echo(f"Warning: {deprecated}", err=True)
    stop = repeat.Stop()
    reload = reread.Reload()
    # Drawn only to a terminal, whatever FORCE_COLOR or TTY_COMPATIBLE say: the daemon's output is a file, read as a
    # log, where a spinner's redraws would be noise. Unset, rich decides as it always does.
    console = Console(highlight=False, force_terminal=None if sys.stdout.isatty() else False)
    # Keys only when the countdown is drawn: with output to a file, there is no one at the terminal to tell about them.
    with (
        hangup.watch() as hung_up,
        repeat.signals(stop, reload, hung_up=hung_up),
        keys.listen(sys.stdin if console.is_terminal else None) as pressed,
    ):
        try:
            repeat.run(
                ctx,
                dry_run=dry_run,
                interval_minutes=every,
                max_ticks=max_ticks,
                console=console,
                stop=stop,
                reload=reload,
                serve=ctx.config.serve.enabled and not no_serve,
                keys=pressed,
                defer_minutes=defer,
            )
        except lock.LockBusyError:
            raise CliError(f"another canopy loop is running on {ctx.state_dir}; stop it first") from None
    return 0


@click.command("tick")
@click.option("--dry-run", is_flag=True, help="Run the overseer, but dispatch nothing.")
@click.option(
    "--model",
    metavar="MODEL",
    help="With --dry-run, run the overseer on this model, provider/model. Default: runtime.models'.",
)
@click.pass_context
def cmd_tick(click_ctx: click.Context, *, dry_run: bool, model: str | None) -> int:
    """Run one tick of the loop.

    A dry run on another model shows what that model would decide, in `canopy decisions`, at no risk to the loop: it
    dispatches nothing, and the next live tick runs on the model your config chooses.
    """
    if model is not None and not dry_run:
        raise click.UsageError("--model needs --dry-run: a live tick's overseer runs on the model in runtime.models")
    ctx = open_context(click_ctx, migrate=False)
    if model is not None:
        # Looked up here, before a tick exists, and again by the tick's own check, as any tick's model is.
        try:
            ctx = tick.on_model(ctx, model)
        except tick.ModelRefused as e:
            raise CliError(f"tick refused: {e}") from None
    outcome = tick.run(ctx, dry_run=dry_run)
    label = f"tick {outcome.tick_id}" if outcome.tick_id is not None else "tick"
    cost = f" (cost {outcome.usage.describe()})" if outcome.usage is not None else ""
    click.echo(f"{label}: {outcome.status}: {outcome.summary}{cost}")
    return 0 if outcome.status in ("ok", "lock_busy") else 1


@click.command("status")
@click.option("--all", "every", is_flag=True, help="List every started ticket, the done ones too.")
@click.option(
    "--json",
    "as_json",
    is_flag=True,
    help="Print the loop's state, its last tick, what runs now, and the runs that ended last, as one JSON object.",
)
@click.pass_context
def cmd_status(click_ctx: click.Context, *, every: bool, as_json: bool) -> int:
    """Print the attention list, started tickets, running workers, and recent runs.

    A started ticket that is done is counted, not listed, unless --all. With --json, print what runs now and what ran
    lately, as the operator's agent reads it through `canopy mcp`; `canopy waiting` is what waits on you.
    """
    if as_json:
        return _print_status_json(click_ctx, every=every)
    ctx = open_context(click_ctx)
    last = db.last_tick(ctx.conn)
    if last is None:
        click.echo("No ticks yet.")
    else:
        dry = " (dry run)" if last.dry_run else ""
        started = f"started {attention.age(last.started_at)} ago"
        click.echo(f"Last tick: {last.id} {last.status}{dry}, {started}{spent(last)}")
        if last.summary:
            click.echo(f"  {last.summary}")
        # What its overseer is doing, while it runs (DESIGN §8): nothing until its first tool call.
        doing = _doing(last) if last.status is TickStatus.RUNNING else ""
        if doing:
            click.echo(f"  overseer{doing}")
    deprecated = deprecation(ctx.config.runtime.version)
    if deprecated is not None:
        click.echo(f"Warning: {deprecated}")
    held = pause.paused(ctx.conn)
    if held is not None:
        click.echo(f"Loop paused {attention.age(held.since)} ago ({held.channel}): no tick until `canopy resume`.")
    told = notice.current(ctx.conn)
    if told is not None:
        click.echo(notice.describe(told, datetime.now(UTC)))
    readout = memory.readout(ctx.config.memory)
    if readout is not None:
        click.echo(f"{readout} ({memory.tiers(ctx.config.memory)})")
    unscored = evals.unscored(ctx)
    if unscored is not None:
        click.echo(unscored)
    check_ins.status(ctx)
    _print_replies(ctx)

    _print_attention(attention.listed(ctx))
    _print_hidden(ctx)
    _print_started(ctx, every=every)
    _print_unseen(ctx)
    _print_explorations(ctx)
    _print_review_requests(ctx)
    _print_workers(ctx)
    _print_recent_runs(ctx)
    _print_chores(ctx)
    _print_connectors(ctx)
    _print_sinks(ctx)
    _print_telemetry(ctx)
    return 0


def _print_status_json(click_ctx: click.Context, *, every: bool) -> int:
    """Print what runs now and what ran lately, as one JSON object: `canopy mcp`'s `status` (DESIGN §27).

    Returns:
        0.

    Raises:
        click.UsageError: With --all, which lists started tickets, which the JSON leaves out.
    """
    if every:
        raise click.UsageError("--all lists started tickets, which --json leaves out")
    click.echo(status_report.read_status(open_context(click_ctx), status_report.Status()))
    return 0


def _print_connectors(ctx: Context) -> None:
    """A line per source that reads (DESIGN §30): how its last run ended, and how old its oldest observation is."""
    sources = connector_runs.statuses(ctx.conn, ctx.config, datetime.now(UTC))
    click.echo(f"\nConnectors ({len(sources)}):")
    for s in sources:
        if s.latest is None:
            click.echo(f"  {s.name}  {s.kind}  never ran")
            continue
        how = f"{s.latest.status}: {s.latest.missed}" if s.latest.missed else str(s.latest.status)
        if s.latest.reused_by is not None:
            how += f", read for tick {s.latest.reused_by}"
        ages = [f"oldest observation {attention.age(s.oldest)} old"] if s.oldest is not None else []
        if s.through is not None:
            # An artifact store's feed is read past a cursor, never whole: its one observation is how far.
            read = f"read to its end {attention.age(s.oldest)} ago" if s.oldest is not None else "never read to its end"
            ages = [f"feed through change {s.through}, {read}"]
        elif s.never:
            ages.append(f"{s.never} never observed")
        stale = ", stale" if s.stale else ""
        seen = f"; {', '.join(ages)}{stale}" if ages else ""
        click.echo(f"  {s.name}  {s.kind}  last ran {attention.age(s.latest.ended_at)} ago, {how}{seen}")


def _print_sinks(ctx: Context) -> None:
    """A line per notification sink: its last delivery, failures in a row and the last error, events waiting."""
    sinks = deliver.status(ctx)
    if not sinks:
        return
    click.echo(f"\nNotification sinks ({len(sinks)}):")
    for s in sinks:
        last = f"last delivered {attention.age(s.last_delivery_at)} ago" if s.last_delivery_at else "never delivered"
        failing = f"; {s.failures} failed in a row: {s.last_error}" if s.failures else ""
        click.echo(f"  {s.name}  {last}; {s.waiting} events waiting{failing}")


def _print_telemetry(ctx: Context) -> None:
    """A line per signal, while either is on: where it goes, and whether its exports are taken (DESIGN §12)."""
    telemetry = ctx.config.telemetry
    destinations = {
        exports.Signal.TRACES: tracing.destination(
            ctx.state_dir,
            telemetry.traces,
            telemetry.endpoint,
            url=telemetry.traces_endpoint,
        ),
        exports.Signal.METRICS: metrics.destination(
            ctx.state_dir,
            telemetry.metrics,
            telemetry.endpoint,
            url=telemetry.metrics_endpoint,
        ),
    }
    if not any(destinations.values()):
        return
    kept = exports.read(ctx.state_dir)
    click.echo("\nTelemetry:")
    for signal, to in destinations.items():
        if to is None:
            click.echo(f"  {signal}  off")
            continue
        record = kept.get(signal)
        # A record of where the signal went before the operator changed it says nothing of where it goes now.
        how = _exported(record if record is not None and record.to == to else None, endpoint=to.startswith("http"))
        click.echo(f"  {signal}  to {to}, {how}")


def _exported(record: exports.Record | None, *, endpoint: bool) -> str:
    """How a signal's exports went, taken by an `endpoint` or written to a file, as `_print_telemetry` says it.

    Returns:
        The words.
    """
    if record is None:
        return "no export yet"
    verb = "taken" if endpoint else "written"
    last = f"last {verb} {attention.age(record.sent_at)} ago" if record.sent_at else f"never {verb}"
    failed = ""
    if record.failed_at is not None:
        why = f" ({record.error})" if record.error else ""
        failed = f"failed {attention.age(record.failed_at)} ago{why}"
    if record.failing:
        said = f"not being {verb}: the last export {failed}; {last}"
    else:
        said = f"{verb}, {last}" + (f"; one last {failed}" if failed else "")
    if record.dropped_at is not None:
        said += f"; spans last dropped {attention.age(record.dropped_at)} ago, the queue to send them full"
    return said


def _print_replies(ctx: Context) -> None:
    """Say how workers' comments reach GitHub while they draft them, or while drafts wait (DESIGN §29)."""
    waiting = drafted.waiting(ctx.conn)
    mode = ctx.config.trust.review_replies
    if mode is ReplyMode.POST and not waiting:
        return
    said = "workers draft their comments for you" if mode is ReplyMode.APPROVE else "workers post their comments"
    count = sum(w.count for w in waiting)
    tail = f"; {count} draft{'s' if count != 1 else ''} wait on you: `canopy draft list`" if waiting else ""
    click.echo(f"Review replies: {mode}, {said}{tail}")


def _print_attention(items: Sequence[attention.Item]) -> None:
    click.echo(f"\nAttention ({len(items)}):")
    for group in attention.grouped(items):
        click.echo(f"  {group.about}{' findings' if group.finding else ''}")
        for item in group.items:
            click.echo(f"    {attention.named(item)}  {attention.age(item.since)}  {_flat(item.detail)}")
    if not items:
        click.echo("  nothing needs you")


def _print_hidden(ctx: Context) -> None:
    """A line per ticket hidden from the list, with how many items its hide holds back; nothing with none (§14)."""
    held = hides.hidden(ctx.conn)
    if not held:
        return
    items = Counter(i.ticket_key for i in attention.withheld(ctx))
    click.echo(f"  hidden by you ({len(held)}): `canopy hide KEY --undo` lists one again")
    for h in held:
        count = items[h.ticket_key]
        until = f"until {h.until}" if h.until is not None else "until you take it back"
        click.echo(f"    {h.ticket_key}  {count} item{'s' if count != 1 else ''}  {until}")


def _flat(text: str) -> str:
    # A detail may break its lines (an agent's, or a question it quotes); the list keeps each item to one line.
    return " ".join(printable(text).split())


def _print_unseen(ctx: Context) -> None:
    """A line per ticket no tick has seen that holds attachments for its first run, so a mistyped key is found (§22)."""
    unseen = attachments.unseen(ctx.conn)
    if not unseen:
        return
    click.echo(f"\nAttached, not seen yet ({len(unseen)}):")
    for key, held in unseen.items():
        names = ", ".join(a.name for a in held)
        click.echo(f"  {key}  {names}; its first run gets them, or `canopy detach {key} NAME`")


def _print_started(ctx: Context, *, every: bool) -> None:
    """A line per ticket the operator started (DESIGN §22): its state, its phase, and whether it waits on a reply.

    A done ticket is only counted, at the end, unless `every`: it has nothing left for the operator to follow, and the
    started tickets of a workspace in use are mostly done. The heading counts the tickets listed.
    """
    started = [
        (r, db.get_ticket(ctx.conn, r.subject_id)) for r in db.starts(ctx.conn) if r.subject_kind == conversation.TICKET
    ]
    if not started:
        return
    listed = [(r, ticket) for r, ticket in started if every or ticket is None or not ticket.done]
    click.echo(f"\nStarted ({len(listed)}):")
    for r, ticket in listed:
        key = r.subject_id
        phase = phase_of(ctx.conn, ticket) if ticket is not None else "not seen by a tick yet"
        done = ", done" if ticket is not None and ticket.done else ""
        waiting = conversation.latest_question(ctx.conn, key) if conversation.is_started(r) else None
        note = f"  awaiting your reply to message {waiting.id}" if waiting is not None else ""
        title = ticket.title if ticket is not None else None
        since = attention.age(r.stopped_at or r.started_at)
        click.echo(f"  {named(key, title)}  {r.status} {since} ago  phase {phase}{done}{note}")
    if hidden := len(started) - len(listed):
        click.echo(f"  ({hidden} done; `canopy status --all` lists them)")


def _print_explorations(ctx: Context) -> None:
    """A line for the explorations the operator has not stopped (DESIGN §47): how many stand where. None for none."""
    found = exploration_items.standing(ctx.conn)
    if not found.any:
        return
    ended = f"{found.ended} ended" + (f" ({found.unread} unread)" if found.unread else "")
    click.echo(f"\nExplorations: {found.open} open, {found.stuck} stuck, {ended}: `canopy exploration list`")


def _print_review_requests(ctx: Context) -> None:
    """A line per PR the operator asked canopy to review (DESIGN §21): when, and its latest review."""
    requests = review_requests.open_requests(ctx.conn)
    if not requests:
        return
    click.echo(f"\nReview requests ({len(requests)}):")
    for r in requests:
        runs = review_runs.review_runs_of(ctx.conn, r.pr_url)
        latest = f"latest review:{runs[0].id} {runs[0].status}" if runs else "not reviewed yet"
        click.echo(f"  {r.pr_url}  {attention.age(r.created_at)} ago  {latest}")


def _print_workers(ctx: Context) -> None:
    running = db.running_runs(ctx.conn, "runs")
    slots = db.all_run_slots(ctx.conn, [int(r.id) for r in running])
    busy = db.busy_workers(ctx.conn)
    click.echo(f"\nRunning workers ({busy}/{ctx.config.capacity.max_workers}):")
    for r in running:
        # A joint run holds a slot in each of its repositories.
        where = ", ".join(f"{s.repo} {s.slot_path}" for s in slots[int(r.id)])
        click.echo(
            f"  {named(r.ticket_key, r.ticket_title)}  {run_kind(r)}  {attention.age(r.started_at)}  {where}"
            f"{persona_of(r)}{model_of(r)}",
        )
        # What its worker reported so far (DESIGN §8): nothing until its first event, or ever without `--format json`.
        if r.session_id:
            click.echo(f"    session {r.session_id}{spent(r)}{_doing(r)}")
        _print_card(r, f"run:{r.id}")
    # A review holds a slot and counts toward max_workers (DESIGN §21).
    for r in db.running_runs(ctx.conn, "review_runs"):
        where = f"  {r.slot_path}" if r.slot_path else ""
        click.echo(f"  review  {r.pr_url}  {attention.age(r.started_at)}{where}{persona_of(r)}")
        _print_card(r, f"review:{r.id}")
    # So does a task's run (DESIGN §36).
    for t in tasks.running(ctx.conn):
        click.echo(f"  task:{t.task_id}  run {t.id}  {attention.age(t.started_at)}  {t.slot_path}")
        _print_card(t, f"task:{t.task_id}")
    # And an epic's run, a slot in each repository it names (DESIGN §43).
    for e in epic_runs.running(ctx.conn):
        where = ", ".join(f"{s.repo} {s.slot_path}" for s in epic_runs.slots_of(ctx.conn, e.id))
        click.echo(f"  epic:{e.epic_id}  {e.kind} run {e.id}  {attention.age(e.started_at)}  {where}")
    if not busy:
        click.echo("  none")


def _print_card(run: db.ShownRun | records.ReviewRun | records.TaskRun, ref: str) -> None:
    """What a running run's progress says it does now, and when it last updated it (DESIGN §41), and what it asks you.

    A run's progress is the operator's alone: nothing inside one of canopy's ticks or runs. Nothing before its update is
    stale, unless it asks a question still waiting on you, which `ref`, the run's reference, answers.
    """
    if not conversation.is_operator():
        return
    standing = cards.of(run)
    for line in (cards.doing(standing, run.started_at), cards.asking(standing, ref)):
        if line is not None:
            click.echo(f"    {line}")


def _doing(run: records.Run | records.Tick) -> str:
    """A running run's or tick's latest tool call, as `  last bash: make check 12s ago`, or empty before its first.

    Returns:
        The tool, what it did, and how long ago, fit for the end of a line; empty when no call is recorded.
    """
    tool, what, at = run.activity_tool, run.activity, run.activity_at
    if tool is None or at is None:
        return ""
    did = f"{tool}: {what}" if what else str(tool)
    return f"  last {one_line(did)} {attention.age(str(at))} ago"


def _print_recent_runs(ctx: Context) -> None:
    """Three lines per run that ended, the last to end first: what it was and its PRs, what it said, where to look.

    The third names its session, cost, persona, the model canopy asked for, and the models its session says served it.
    """
    runs = db.recent_runs(ctx.conn, RECENT_RUNS)
    served = run_models.of_runs(ctx.conn, "runs", [int(r.id) for r in runs])
    click.echo(f"\nRecent runs ({len(runs)}):")
    for r in runs:
        result = result_of(r)
        ended = f"{attention.age(str(r.ended_at))} ago"
        prs = "".join(f"  {pr}" for pr in prs_of(result))
        click.echo(f"  {named(r.ticket_key, r.ticket_title)}  {run_kind(r)}  {r.status}  {ended}{prs}")
        said = one_line(contract.stored_note(result))
        if said:
            click.echo(f"    {said}")
        session = f"session {r.session_id}" if r.session_id else "no session reported"
        models = f"{model_of(r)}{run_models.served_of(served[int(r.id)])}"
        click.echo(f"    {session}{spent(r)}{persona_of(r)}{models}  log {r.log_path}")
    if not runs:
        click.echo("  none")


def _print_chores(ctx: Context) -> None:
    """A line per configured chore, with how many findings are dismissed or not listed; nothing without chores (§19).

    An installed example chore canopy now ships otherwise says so, with the command that shows how.
    """
    states = chore_view.states(ctx.conn, ctx.config, ctx.workspace)
    if not states:
        return
    chores = len(db.running_runs(ctx.conn, "chore_runs"))
    click.echo(f"\nChores ({chores}/{ctx.config.capacity.max_chores} running):")
    now = datetime.now(UTC)
    for state in states:
        dismissed = sum(f.dismissed for f in state.findings())
        note = f"; {dismissed} finding{'s' if dismissed != 1 else ''} dismissed" if dismissed else ""
        more = state.more_findings()
        note += f"; {chore_result.more_text(more)}" if more else ""
        moved = drift.moved(ctx.workspace, state.name)
        said = drift.moved_text(moved.standing, state.name) if moved is not None else None
        note += f"; {said}" if said else ""
        click.echo(f"  {state.name}  {chore_line(state, now)}{note}")


@click.command("decisions")
@click.argument("tick_id", required=False, type=click.IntRange(min=1))
@click.option("--ticket", "ticket_key", type=TICKET_KEY, help="Show decisions for this ticket key only.")
@click.pass_context
def cmd_decisions(click_ctx: click.Context, tick_id: int | None, ticket_key: str | None) -> int:
    """Print a tick's decisions, optionally filtered by ticket. Default: the latest tick."""
    ctx = open_context(click_ctx)
    try:
        click.echo(readback.read_decisions(ctx, readback.Decisions(tick=tick_id, ticket=ticket_key)))
    except reports.Refused as e:
        raise CliError(str(e)) from None
    return 0
