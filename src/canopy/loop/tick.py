"""One tick of the loop (DESIGN §6): lock, migrate, reconcile, check the overseer's tools, run and check it, publish.

A live tick starts the operator's queued one-off tasks after reconcile, in code, before the overseer (DESIGN §36). The
runs the overseer asks for are recorded, and the tick starts each as it is recorded, or once its run has ended with the
harness's own (`spawns.py`, DESIGN §40); one it did not start is closed unstarted as it closes, or by the next tick if
it died. Its overseer's run is recorded as it starts and as it ends (`core/overseer_runs.py`). With
`loop.overseer_per_subject` on, it runs the overseer once for each subject left to it instead, one at a time in §7's
order, each run given the state block's shared part and that subject alone (`subjects.py`, §40): a run that fails, or
leaves its subject's duty undone, holds up no other, and the tick closes `overseer_failed` naming each such subject. A
tick that closes `ok` notes, on each ticket, what it did about the operator's messages it read (`acknowledge.py`).
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import time
from collections import Counter
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING, Final, Literal, Protocol, assert_never

import canopy_mcp

from canopy.chores import reconcile as chore_reconcile
from canopy.core import (
    agent_env,
    agent_models,
    chore_view,
    commit_hooks,
    connector_runs,
    conversation,
    db,
    definitions,
    effective_config,
    epics,
    hostgit,
    item_numbers,
    notice,
    overseer_runs,
    plan_lengths,
    plans,
    pools,
    progress,
    recorded_runs,
    run_metrics,
    run_models,
    run_offers,
    run_result,
    sandboxing,
    trials,
)
from canopy.core.config import render_command
from canopy.core.items import one_line
from canopy.core.vocab import Decider, TickStatus
from canopy.explorations import round as exploration_round
from canopy.explorations import start as exploration_start
from canopy.infra import lock, logs, metrics, procs, resources, text, tracing
from canopy.loop import (
    acknowledge,
    archive,
    attention,
    carried,
    connectors,
    done_comments,
    duties,
    gc_pass,
    harness,
    harness_cursors,
    harness_dispatches,
    harness_items,
    harness_reviews,
    mcp,
    observations,
    phases,
    red_builds,
    relabel,
    requested_reviews,
    spawns,
    state,
    subjects,
    unit_changes,
    upkeep,
)
from canopy.memory import attention as memory_attention
from canopy.memory import reconcile as memory_reconcile
from canopy.reviews import reconcile as review_reconcile
from canopy.reviews import view as review_view
from canopy.reviews import waiting as review_waiting
from canopy.runs import (
    artifact_authority,
    drafted,
    drafts,
    epic_starts,
    feedback_plans,
    follow_ups,
    policy,
    reconcile,
    remaining_work,
    task_starts,
)
from canopy.runtime import agents, invocation, project_config, report, servers, stdout

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Iterable, Iterator, Mapping, Sequence

    from canopy.core import records
    from canopy.core.context import Context
    from canopy.runs.reconcile import Capacity
    from canopy.runtime.report import AgentOutput, Usage

TICK_ID_ENV: Final = conversation.TICK_ID_ENV
#: A word no model writes by chance, alone on a line of the overseer's final message (DESIGN §6).
DONE_LINE: Final = "CANOPY_TICK_DONE"
#: The overseer acts only through canopy's tools, so a tick starts their server as the runtime would, and asks it to
#: `initialize`, before paying for the overseer (DESIGN §6, §27). When it fails, the tick closes `canopy_unavailable`
#: and raises an item of the same name.
SERVER_CHECK_TIMEOUT_SECONDS: Final = 60
MIB: Final = 1024 * 1024
#: How long a ticket marked done stays in the state block's `recently_done` while the query still finds it, so the
#: overseer leaves it out while a human has yet to close it in the tracker (DESIGN §7). One still open after that is
#: read again and marked done again, which lists it for as long once more.
RECENTLY_DONE_DAYS: Final = 30
#: What the summary of a tick that ran no overseer starts with, after a dry run's prefix (DESIGN §39).
NO_OVERSEER: Final = "no overseer, nothing left to judge"
#: What a guard's refusal is recorded as, which decides nothing about its ticket (`loop.tools`).
REFUSED_PREFIX: Final = "refused:"
#: How a tick ended: the status it closed its row with, or, with no row, `lock_busy` when another tick held the lock and
#: `error` when `canopy loop` caught the tick raising before it had one or after it closed it.
type OutcomeStatus = TickStatus | Literal["lock_busy", "error"]
#: What ended `canopy loop`'s wait before its deadline: the operator's act (a message, a ticket started or stopped, a
#: grant, a task submitted, replied to, or stopped, a review requested, a notice set or cleared, an exploration opened,
#: reopened, or advised), a run ending, a poll of the connectors (DESIGN §39), the operator pressing the loop's tick-now
#: key, or the operator asking from the web UI.
type Woken = Literal[
    "message",
    "starts",
    "grant",
    "task",
    "request",
    "notice",
    "exploration",
    "run",
    "poll",
    "key",
    "web",
]
#: What started a tick the loop ran, recorded on its row (`ticks.woken_by`): the loop starting, a wait that ran its
#: length, one a gate shortened, or what ended one early.
type WokenBy = Woken | Literal["start", "timer", "gate"]


@dataclass(frozen=True)
class Outcome:
    """How a tick ended."""

    tick_id: int | None
    status: OutcomeStatus
    summary: str
    usage: Usage | None = None  # what the overseer cost, when the runtime reported it


class ModelRefused(Exception):  # noqa: N818 a refusal, as `conversation.Refused` is
    """A dry run cannot try its overseer on the model asked for; the message says why."""


def run(ctx: Context, *, dry_run: bool, woken_by: WokenBy | None = None, ui: str | None = None) -> Outcome:
    """Run one tick: take the lock, then everything in DESIGN §6. A busy lock is an outcome, not an error.

    `woken_by` is what started a tick `canopy loop` runs, for the overseer's session title; None for one run by hand.
    `ui` is where notifications' links open the web UI, when the loop running the tick serves it; None links nothing.

    Returns:
        How the tick ended: its id, status, summary, and what the overseer cost. A busy lock is `lock_busy`, with no
        tick id.
    """
    try:
        with lock.hold(ctx.lock_path):
            outcome = _locked(ctx, dry_run=dry_run, woken_by=woken_by)
            # After the tick is closed: the list is the latest `ok` tick's, and this tick may be it.
            published = attention.publish(ctx, logs.for_tick(outcome.tick_id), ui=ui)
            run_metrics.attention(len(published))
    except lock.LockBusyError:
        logs.for_tick(None).info("tick skipped: another tick holds the lock", extra={"lock": str(ctx.lock_path)})
        return Outcome(None, "lock_busy", "another tick holds the lock")
    # Which models served its overseer (DESIGN §13), out of the lock, so the read does not hold up the next tick; a dry
    # run spends no time beyond its overseer.
    if not dry_run and outcome.tick_id is not None:
        run_models.read_ended(ctx, "ticks", outcome.tick_id, logs.for_tick(outcome.tick_id))
    return outcome


def on_model(ctx: Context, model: str) -> Context:
    """Return `ctx` for a dry run that tries the overseer on `model` in place of `runtime.models`' (DESIGN §6).

    The model is looked up in the runtime's list first, so a model mistyped starts no tick and raises no attention
    item. The tick then runs as one whose config chose `model`, and records it as every tick records its model.

    Args:
        ctx: The command's context.
        model: The model, spelled as a `runtime.models` value.

    Returns:
        A context whose config chooses `model` for the overseer, and is otherwise `ctx`'s.

    Raises:
        ModelRefused: `model` is not a model, `runtime.overseer_cmd` runs no overseer of canopy's to give it to, or
            the runtime does not list it.
    """
    runtime = ctx.config.runtime
    try:
        agent_models.check_model(model)
    except ValueError as e:
        raise ModelRefused(str(e)) from e
    if invocation.agent_of(runtime.overseer_cmd) != agents.OVERSEER:
        raise ModelRefused(f"runtime.overseer_cmd runs no {agents.OVERSEER}, so --model has no overseer to choose for")
    try:
        agent_models.check(
            ctx.runner,
            ctx.workspace.root,
            agent_models.parse(model),
            version=runtime.version,
            chosen="by --model",
            conn=ctx.conn,
        )
    except agent_models.ModelError as e:
        raise ModelRefused(f"{e.guard}: {e.reason}") from e
    # Validated above, as config validates a `runtime.models` value: `model_copy` checks nothing.
    models = {**runtime.models, "overseer": model}
    config = ctx.config.model_copy(update={"runtime": runtime.model_copy(update={"models": models})})
    return replace(ctx, config=config)


def state_block(
    ctx: Context,
    *,
    tick_id: int,
    dry_run: bool,
    now: datetime,
    reconciled: reconcile.Reconciled,
) -> str:
    """Read the journal for tick `tick_id` and render the overseer's state block from it (DESIGN §6 step 4).

    `reconciled` is what reconcile left: the capacity, and each repository's leased slots.

    Returns:
        The `## State` section, the overseer's whole message.
    """
    rendered = _render(ctx, tick_id=tick_id, dry_run=dry_run, now=now, reconciled=reconciled)
    return rendered.block


def subject_messages(
    ctx: Context,
    *,
    tick_id: int,
    dry_run: bool,
    now: datetime,
    reconciled: reconcile.Reconciled,
) -> list[tuple[subjects.Subject, str]]:
    """Read the journal for tick `tick_id` and render the message each run of the overseer gets, once per subject (§40).

    `reconciled` is what reconcile left. Each subject is told the capacity left to it before any run records one.

    Returns:
        Each subject and its run's message, the state block's shared part then its own, in the order they run.
    """
    rendered = _render(ctx, tick_id=tick_id, dry_run=dry_run, now=now, reconciled=reconciled)
    shared = state.shared_block(rendered.state)
    return [
        (s, shared + _subject_part(rendered, s, subjects.capacity(ctx, tick_id, reconciled.capacity, s)))
        for s in subjects.listed(ctx, tick_id, rendered.state, rendered.owed)
    ]


def session_title(tick_id: int, woken_by: WokenBy | None, *, tickets: int, running: int, open_items: int) -> str:
    """The overseer's session title: what started tick `tick_id`, then what it faces (DESIGN §13).

    `tickets` counts the open tickets its state block lists, `running` the worker runs still running, and `open_items`
    the attention list's items.

    Returns:
        `tick <id> · <what started it> · <what it faces>`, such as `tick 412 · run ended · 2 tickets, 1 running`.
    """
    faces = [
        f"{tickets} ticket{'' if tickets == 1 else 's'}" if tickets else "",
        f"{running} running" if running else "",
        f"{open_items} need{'s' if open_items == 1 else ''} you" if open_items else "",
    ]
    return f"tick {tick_id} · {_woken_title(woken_by)} · {', '.join(f for f in faces if f) or 'nothing open'}"


def subject_title(subject: subjects.Subject, tick_id: int, woken_by: WokenBy | None) -> str:
    """The session title of tick `tick_id`'s overseer run given `subject` alone (DESIGN §13, §40).

    Returns:
        `<subject> · tick <id> · <what started it>`, such as `PROJ-1 · tick 412 · run ended`: a run's title names its
        ticket first, as a worker's does.
    """
    return f"{subject.label} · tick {tick_id} · {_woken_title(woken_by)}"


def _woken_title(woken_by: WokenBy | None) -> str:
    match woken_by:
        case None:
            return "by hand"
        case "start":
            return "loop start"
        case "timer" | "gate" | "message" | "grant" | "task" | "request" | "notice" | "exploration" | "poll":
            return woken_by
        case "starts":
            return "start or stop"
        case "run":
            return "run ended"
        case "key" | "web":
            return "asked"
        case _:
            assert_never(woken_by)


def _render(
    ctx: Context,
    *,
    tick_id: int,
    dry_run: bool,
    now: datetime,
    reconciled: reconcile.Reconciled,
    woken_by: WokenBy | None = None,
) -> _Rendered:
    """Render the state block, and read what it asks of the overseer from the same journal reads (DESIGN §6 step 5).

    Returns:
        The `## State` section, the overseer's duties this tick and what is left to it, and its session title, which
        `woken_by` starts.
    """
    running = db.running_runs(ctx.conn, "runs")
    last_runs = db.latest_runs(ctx.conn)
    # A stopped ticket waits on the operator alone: listed by key, it gets no decision every tick (DESIGN §22).
    stopped = conversation.stopped(ctx.conn)
    # A ticket the harness decided, or dispatches after the overseer, is named with what it does, and nothing else of
    # it is shown (DESIGN §37).
    by_harness = harness.recorded(ctx.conn, tick_id)
    to_come = harness_dispatches.plan(ctx, tick_id, now)
    decided = frozenset([*(str(d.ticket_key) for d in by_harness), *(r.key for r in to_come.runs)])
    # One whose label was removed, or that never had one, is no one's to decide each tick (DESIGN §7).
    left = decided | phases.let_go(ctx.conn, phases.recorded(ctx.conn, tick_id))
    tickets = [t for t in db.open_tickets(ctx.conn) if t.key not in stopped and t.key not in left]
    private = {t.key: found for t in tickets if (found := conversation.state_section(ctx.conn, t)) is not None}
    # A public ticket's comments on artifacts that are authority are shown with its operator messages (DESIGN §38).
    authors = frozenset(ctx.config.artifacts.authorized_authors)
    operator: dict[str, conversation.OperatorSection] = {}
    for t in tickets:
        authorized = artifact_authority.authorized(ctx.conn, t.key, authors)
        if (found := conversation.operator_section(ctx.conn, t, authorized=authorized)) is not None:
            operator[t.key] = found
    planned = _plans(ctx, tickets)
    # Only those the query still finds open: one a human closed will not come back from it (DESIGN §7).
    found = duties.last_queried(ctx.conn)
    since = db.format_time(now - timedelta(days=RECENTLY_DONE_DAYS))
    recently_done = [t for t in db.recently_done(ctx.conn, since) if str(t.key) in found]
    # A chore with no `when` is the harness's: the block names it only as a dispatch to come (DESIGN §37).
    chores = [
        c for c in chore_view.state_section(chore_view.states(ctx.conn, ctx.config, ctx.workspace), now) if c["when"]
    ]
    shown = [*(int(r.id) for r in running), *(r.id for r in last_runs.values())]
    units = db.all_units(ctx.conn)
    # What each cursor names, so a live read of a stale subject can tell what it passed (DESIGN §35).
    cursors = [
        *(t.comment_cursor for t in tickets),
        *(c for us in units.values() for u in us for c in (u.review_cursor, u.ci_cursor)),
    ]
    observed = observations.section(ctx, tick_id, now, tickets, decided=decided)
    # The PRs the overseer may ask to review: its tickets', and those `review_prs` names (DESIGN §21).
    ours = [u.pr_url for t in tickets for u in units.get(t.key, []) if u.pr_url is not None]
    taken = harness_reviews.taken(ctx.conn, tick_id)
    reviews = review_view.state_section(
        ctx.conn,
        ctx.config,
        now,
        taken=taken,
        acted_on=[*ours, *(p["url"] for p in observed.get("review_prs", []))],
    )
    built = state.build(
        ctx.config,
        ctx.repo_root,
        tick_id=tick_id,
        dry_run=dry_run,
        capacity=reconciled.capacity,
        workspace=ctx.workspace,
        leased=reconciled.leased,
        running=running,
        tickets=tickets,
        stopped=stopped,
        recently_done=recently_done,
        harness=harness.section(by_harness),
        dispatches_to_come=harness_dispatches.section(
            to_come,
            harness_reviews.reviews_to_come(harness_reviews.starts(ctx.conn, tick_id)),
            review_workers=harness_reviews.holds(ctx, tick_id),
        ),
        units=units,
        last_runs=last_runs,
        relabeled=relabel.lifted(ctx.conn, frozenset(ctx.config.tracker.labels), last_runs),
        run_slots=db.all_run_slots(ctx.conn, shown),
        run_reasons=db.run_reasons(ctx.conn, shown),
        attempts=policy.attempts(ctx.conn),
        grants=policy.grants(ctx.conn),
        ci_cooldowns=policy.ci_cooldowns(ctx.conn, ctx.config, now),
        now=now,
        chores=chores,
        reviews=reviews,
        notices=notice.recent(ctx.conn, now),
        outage=policy.outage(ctx.conn, ctx.config, now),
        private=private,
        operator=operator,
        planned=planned,
        feedback_planned=_feedback_plans(ctx, tickets, now),
        attention=attention.for_overseer(ctx.conn, decided=decided),
        operator_sent=drafts.sent_by_pr(ctx.conn),
        observations=observed,
        numbered=item_numbers.named(ctx.conn, [c for c in cursors if c is not None]),
    )
    display = built
    if reviews is not None:
        reserved = harness_dispatches.reserved_for_rank(ctx, tick_id, harness_dispatches.Rank.REVIEW)
        display = state.review_offers(ctx, built, now=now, reserved=reserved, taken=taken)
    owed = duties.owed(
        ctx.conn,
        tick_id,
        tickets=tickets,
        stopped=stopped,
        recently_done=recently_done,
        decided=decided,
        chores=chores,
    )
    title = session_title(
        tick_id,
        woken_by,
        tickets=len(tickets),
        running=len(running),
        open_items=len(attention.current(ctx.conn)),
    )
    left = _left(ctx.conn, tick_id, owed, reviews)
    return _Rendered(state.render(display), built, display, owed, left, title, observations.shown_bodies(observed))


@dataclass(frozen=True)
class _Rendered:
    """The overseer's state block, and what reading it for the same tick found."""

    #: The `## State` section, the overseer's whole message.
    block: str
    #: The block's journal facts, for the harness's subject ordering and carried waits.
    state: state.OverseerState
    #: What the overseer sees, including each review's offer, cut to its subject when it runs per subject (§40).
    display: state.OverseerState
    #: What the overseer owes this tick (DESIGN §6 step 5).
    owed: duties.Duties
    #: What the block leaves the overseer to judge, a phrase each; with none, the tick runs no overseer (DESIGN §39).
    left: Sequence[str]
    #: The overseer's session title.
    title: str
    #: The review items whose text the block shows, each its ticket's key and its journal number: a live tick that
    #: closes `ok` marks those of each ticket the overseer decided, so the next block lists them without their text
    #: (DESIGN §30).
    shown_bodies: Sequence[tuple[str, int]]


def _left(
    conn: sqlite3.Connection,
    tick_id: int,
    owed: duties.Duties,
    reviews: review_view.ReviewsSection | None,
) -> list[str]:
    """What the state block leaves the overseer to judge, after the harness's decisions (DESIGN §37, §39).

    Each duty it owes, which before it runs is each one there is: a ticket listed or the query found, and a due chore
    with a `when`. And the reviews it starts: the review query's, the operator's requests the harness does not answer,
    and the revisions their notes ask for.

    Returns:
        A phrase for each; none when the harness has left it nothing.
    """
    left = duties.undone(conn, tick_id, owed)
    if reviews is not None and (reviews["query"] or reviews["requests"] or reviews.get("revisions")):
        left.append("reviews to start or wait on")
    return left


def _plans(ctx: Context, tickets: Iterable[records.Ticket]) -> dict[str, plans.PlanState]:
    """Return each ticket's plan for the state block, by key: only the tickets plans touch (DESIGN §25)."""
    done = policy.ticket_attempts(ctx.conn, policy.PLAN)
    granted = policy.ticket_grants(ctx.conn, policy.PLAN)
    base = policy.limits(ctx.config)[policy.PLAN]
    found: dict[str, plans.PlanState] = {}
    for t in tickets:
        limit = base + granted.get(t.key, 0)
        # A trivial member of an epic follows the epic's plan, approved, and needs none of its own (DESIGN §43).
        trivial = epics.trivial(ctx.conn, ctx.state_dir, t.key, ctx.config.policy.planner_may_approve) is not None
        section = plans.state_section(
            ctx.conn,
            ctx.config.policy,
            t,
            attempts=done.get(t.key, 0),
            limit=limit,
            trivial=trivial,
        )
        if section is not None:
            found[t.key] = section
    return found


def _feedback_plans(
    ctx: Context,
    tickets: Iterable[records.Ticket],
    now: datetime,
) -> dict[str, feedback_plans.FeedbackPlanState]:
    """Return each ticket's feedback plan for the state block, by key: only the tickets feedback plans touch (§32).

    After the tick's connectors read, so whether a waiting plan is stale is as of what they observed.
    """
    done = policy.feedback_plan_attempts(ctx.conn)
    granted = policy.grants(ctx.conn)
    units = db.all_units(ctx.conn)
    found: dict[str, feedback_plans.FeedbackPlanState] = {}
    for t in tickets:
        repos = [str(u.repo) for u in units.get(t.key, [])]
        attempts = {r: done.get(policy.unit(t.key, r), 0) for r in repos}
        limits = {r: policy.feedback_plan_limit(ctx.config, granted.get(policy.unit(t.key, r), {})) for r in repos}
        section = feedback_plans.state_section(
            ctx.conn,
            ctx.config,
            ctx.workspace,
            t,
            attempts=attempts,
            limits=limits,
            now=now,
        )
        if section is not None:
            found[t.key] = section
    return found


def _locked(ctx: Context, *, dry_run: bool, woken_by: WokenBy | None) -> Outcome:
    applied = db.migrate(ctx.conn, resources.migrations_dir())
    abandoned = db.abandon_unfinished_ticks(ctx.conn)
    overseer_runs.close_abandoned(ctx.conn)
    # A run a dead tick started before it could record the decision is recorded now; one it recorded and did not start
    # is never started: this tick decides again (DESIGN §40).
    spawns.settle(ctx)
    # After it, so the decisions it recorded are counted.
    run_metrics.abandoned(ctx.conn, abandoned)
    unstarted = recorded_runs.close_unstarted(ctx.conn)
    # The settings and the tick that names them are kept together: a tick that fails to start keeps neither.
    with db.transaction(ctx.conn):
        tick_id = db.start_tick(ctx.conn, dry_run=dry_run, config_digest=effective_config.record(ctx.conn, ctx.config))
    began = time.monotonic()
    log = logs.for_tick(tick_id)
    log.info("tick started", extra={"dry_run": dry_run, "repo": ctx.repo, "migrations_applied": applied})
    if abandoned:
        log.warning("closed ticks left running by a dead tick process", extra={"abandoned_ticks": abandoned})
    if unstarted:
        log.warning("closed runs a dead tick recorded and never started", extra={"unstarted": unstarted})

    def finish(status: TickStatus, summary: str, usage: Usage | None = None) -> Outcome:
        _record_overseer(ctx, tick_id, log)
        # Whatever the tick did not start, because it ended early, belongs to it alone.
        recorded_runs.close_unstarted(ctx.conn, tick_id=tick_id)
        # An overseer run still running when its tick closes, because the tick raised, failed with it.
        overseer_runs.close_running(ctx.conn, tick_id, summary)
        db.finish_tick(ctx.conn, tick_id, status, summary)
        _meter(ctx, tick_id, status, dry_run=dry_run, seconds=time.monotonic() - began)
        spent = usage.spent() if usage is not None else {}
        log.info("tick finished", extra={"status": status, "summary": summary, **spent})
        traced.set(
            status=status,
            cost_usd=usage.cost_usd if usage is not None else None,
            new_tokens=usage.new_tokens if usage is not None else None,
        )
        # A tick that did not end `ok` failed, though it raised nothing, or caught what it raised (D132).
        if status is not TickStatus.OK:
            traced.fail(status)
        return Outcome(tick_id, status, summary, usage)

    with tracing.span("tick", new_trace=True, tick_id=tick_id, dry_run=dry_run) as traced:
        try:
            return _steps(ctx, tick_id, log, finish, dry_run=dry_run, woken_by=woken_by)
        # Closed with what it raised, so the journal keeps why it failed when the logs do not. Should closing it raise
        # too, the next tick closes it `abandoned`.
        except Exception as e:
            log.exception("tick raised", extra={"error": str(e)})
            return finish(TickStatus.ERROR, f"{type(e).__name__}: {e}")


def _meter(ctx: Context, tick_id: int, status: TickStatus, *, dry_run: bool, seconds: float) -> None:
    """Record tick `tick_id`'s metrics as it closes: it, its decisions and overseer's runs, and what the loop holds now.

    What it holds is the runs at work against their capacity, the open tickets by phase, and the disk; the attention
    list's length is set once the tick publishes it (D132).
    """
    metrics.count("canopy.ticks", status=status, dry_run=dry_run)
    metrics.record("canopy.tick.duration", seconds, unit="s", status=status)
    run_metrics.decisions(ctx.conn, tick_id, dry_run=dry_run)
    run_metrics.overseer_ended(ctx.conn, tick_id)
    run_metrics.tick_closed(ctx.conn, tick_id)
    run_metrics.active(ctx.conn, ctx.config.capacity)
    run_metrics.tickets(ctx.conn)
    run_metrics.disk(ctx.state_dir)


class _Finish(Protocol):
    """Closes the tick with its status and summary, and what the overseer cost, and returns its outcome."""

    def __call__(self, status: TickStatus, summary: str, usage: Usage | None = None) -> Outcome: ...


def _steps(
    ctx: Context,
    tick_id: int,
    log: logs.TickAdapter,
    finish: _Finish,
    *,
    dry_run: bool,
    woken_by: WokenBy | None,
) -> Outcome:
    """Run tick `tick_id` from reconcile to closing it, through `finish` (DESIGN §6 steps 2 to 5).

    Returns:
        How the tick ended.
    """
    if not dry_run:
        # First, so a tick whose reconcile fails, as one on a full disk may, still frees what retention lets go.
        with _step(Step.GC):
            gc_pass.run(ctx, tick_id, log)
            _measure(ctx, log)
    with _step(Step.RECONCILE):
        try:
            # Reviews first: a review whose `_review` is gone returns its slot, and then frees worker capacity.
            review_reconcile.run(ctx, log)
            reconciled = reconcile.run(ctx, log)
        except pools.PoolError as e:
            log.exception("reconcile failed", extra={"error": str(e)})
            return finish(TickStatus.RECONCILE_FAILED, str(e))
        chore_reconcile.run(ctx, log)
        memory_reconcile.run(ctx, log)
    # The operator's tasks, and epics' plans below, start in code, before the overseer, which never sees one: it plans
    # around the slots their runs hold (DESIGN §36, §43).
    reconciled = _start_tasks(ctx, tick_id, reconciled, log, dry_run=dry_run)
    # A round of an exploration is settled and started in code too (DESIGN §47).
    _explore(ctx, tick_id, log, dry_run=dry_run)
    archive_unpushed = archive.run(ctx, log, dry_run=dry_run)
    _observe(ctx, tick_id, log, dry_run=dry_run)
    # After the sources, which read the tracker epic a plan run is given (DESIGN §43).
    reconciled = _start_epic_plans(ctx, tick_id, reconciled, log, dry_run=dry_run)
    _decide_in_code(ctx, tick_id, archive_unpushed, reconciled.kept, log, dry_run=dry_run)

    now = datetime.now(UTC)
    with _step(Step.STATE) as traced:
        _query(ctx, tick_id, now, log)
        rendered = _render(ctx, tick_id=tick_id, dry_run=dry_run, now=now, reconciled=reconciled, woken_by=woken_by)
        block = _digested(ctx, tick_id, rendered, log) if rendered.left and not dry_run else None
        if block is not None and _carried(ctx, tick_id, block, now, log, woken_by=woken_by):
            # Without the tickets the harness has now decided, which the block names as its own (DESIGN §37).
            rendered = _render(ctx, tick_id=tick_id, dry_run=dry_run, now=now, reconciled=reconciled, woken_by=woken_by)
        # Run once per subject, the overseer is given each subject left to it alone (DESIGN §40).
        listed = (
            subjects.listed(ctx, tick_id, rendered.state, rendered.owed)
            if ctx.config.loop.overseer_per_subject
            else None
        )
        traced.set(left=len(rendered.left))
    # With nothing left to judge, the overseer would be handed an empty block: the tick runs none, and owes nothing.
    # The disk check still holds the harness's dispatches, which fill a disk as the overseer's do (DESIGN §39).
    overseer = bool(rendered.left if listed is None else listed)
    halted = _halt(ctx, tick_id, log, overseer=overseer)
    # Run once per subject, the tick counts its runs as each starts.
    db.set_tick_overseer(
        ctx.conn,
        tick_id,
        runs=int(overseer and halted is None and listed is None),
        left=len(rendered.left),
    )
    if halted is not None:
        return finish(*halted)
    # Each run the overseer asks for starts as it is recorded, from this process, while its runs go on (DESIGN §40).
    with _step(Step.OVERSEER) as traced, spawns.as_asked(ctx, tick_id, log, dry_run=dry_run):
        failure, usage = _overseers(
            ctx,
            tick_id,
            rendered,
            listed,
            reconciled,
            dry_run=dry_run,
            log=log,
            woken_by=woken_by,
        )
        traced.set(
            failed=failure is not None,
            cost_usd=usage.cost_usd if usage is not None else None,
            new_tokens=usage.new_tokens if usage is not None else None,
        )
    # After the overseer, whatever its run ended as, every run it recorded that is not started yet, and the harness's
    # own; a tick halted before it starts none (DESIGN §37, §40).
    _after_overseer(ctx, tick_id, log, dry_run=dry_run)
    if failure is not None:
        return finish(TickStatus.OVERSEER_FAILED, failure, usage)

    prefix = ("dry run; " if dry_run else "") + ("" if overseer else f"{NO_OVERSEER}; ")
    # A duty left undone fails the tick as a missing done line does: closing it `ok` would resolve the items of every
    # ticket it left out (DESIGN §6 step 5). Run once per subject, each run's was checked as it ended (DESIGN §40).
    undone: list[str] = [] if listed is not None else duties.undone(ctx.conn, tick_id, rendered.owed)
    if undone:
        log.error("overseer left duties undone", extra={"undone": undone, "dry_run": dry_run})
        failure = f"overseer left duties undone: {'; '.join(undone)}"
        overseer_runs.left_undone(ctx.conn, tick_id, failure)
        return finish(TickStatus.OVERSEER_FAILED, f"{prefix}{failure}", usage)
    # Closing `ok` acknowledges the operator's messages the tick read, so each ticket's conversation says what the tick
    # did about them, in the same transaction: a tick that dies between the two leaves neither (DESIGN §22, Messages).
    # The review items whose text the block showed are marked so with them (DESIGN §30).
    with db.transaction(ctx.conn):
        _record_connector_failed(ctx, tick_id, dry_run=dry_run)
        actions = Counter(d.action for d in db.decisions_for_tick(ctx.conn, tick_id))
        counts = ", ".join(f"{action}={n}" for action, n in sorted(actions.items())) or "none"
        if not dry_run:
            _note(ctx, tick_id, rendered, block, overseer=overseer)
        return finish(TickStatus.OK, f"{prefix}{actions.total()} decisions: {counts}", usage)


# What the block showed of each ticket, to keep of those the overseer waits on (`carried`). A failure is logged, and the
# tick goes on: it keeps nothing.
def _digested(ctx: Context, tick_id: int, rendered: _Rendered, log: logs.TickAdapter) -> carried.Shown | None:
    try:
        return carried.shown(ctx, tick_id, rendered.state)
    except Exception as e:
        log.exception("state block not digested", extra={"error": str(e)})
        return None


# The overseer's waits the harness repeats on a tick a change woke, so its overseer is listed only what changed
# (`carried`). A failure is logged, and every ticket is listed.
def _carried(
    ctx: Context,
    tick_id: int,
    block: carried.Shown,
    now: datetime,
    log: logs.TickAdapter,
    *,
    woken_by: WokenBy | None,
) -> bool:
    try:
        keys = carried.decide(ctx, tick_id, block, woken_by=woken_by, now=now)
    except Exception as e:
        log.exception("no wait carried", extra={"error": str(e)})
        return False
    if keys:
        log.info("waits carried", extra={"tickets": keys})
    return bool(keys)


# What a live tick keeps as it closes `ok`: what it did about the operator's messages, and what its overseer was shown.
def _note(ctx: Context, tick_id: int, rendered: _Rendered, block: carried.Shown | None, *, overseer: bool) -> None:
    acknowledge.note(ctx.conn, tick_id)
    if overseer:
        _mark_shown(ctx, tick_id, rendered.shown_bodies)
    if block is not None:
        carried.remember(ctx, tick_id, block)


class Step(StrEnum):
    """A step of a tick, the name of its span and the `step` label of `canopy.tick.step.duration` (D132)."""

    GC = "gc"
    RECONCILE = "reconcile"
    TASKS = "tasks"
    EXPLORATIONS = "explorations"
    EPICS = "epics"
    CONNECTORS = "connectors"
    DERIVE = "derive"
    STATE = "state"
    OVERSEER = "overseer"
    SPAWN = "spawn"
    UPKEEP = "upkeep"


@contextlib.contextmanager
def _step(step: Step) -> Iterator[tracing.Span]:
    """Trace the `with` block as a span named for `step`, and record how long it took, whether or not it raised.

    Yields:
        The step's span.
    """
    began = time.monotonic()
    try:
        with tracing.span(step) as traced:
            yield traced
    finally:
        run_metrics.timed("canopy.tick.step.duration", time.monotonic() - began, step=step)


# What the journal measures a few a tick, each from what it already holds: the plans, and the branches of the PRs that
# ended.
def _measure(ctx: Context, log: logs.TickAdapter) -> None:
    _measure_plans(ctx, log)
    _count_ended_branches(ctx, log)


# The plans the journal has no current measurements of, a few a tick (`plan_lengths`). A failure is logged, and the
# tick goes on: the Plans report measures what is missing itself.
def _measure_plans(ctx: Context, log: logs.TickAdapter) -> None:
    try:
        measured = plan_lengths.fill(ctx.conn, ctx.state_dir)
    except Exception as e:
        log.exception("plans not measured", extra={"error": str(e)})
        return
    if measured:
        log.info("plans measured", extra={"plans": measured})


# What the branch of each PR that ended changed, a few a tick (`unit_changes`), from what the last tick observed. A
# failure is logged, and the tick goes on.
def _count_ended_branches(ctx: Context, log: logs.TickAdapter) -> None:
    try:
        counted = unit_changes.fill(ctx)
    except Exception as e:
        log.exception("ended branches not counted", extra={"error": str(e)})
        return
    if counted:
        log.info("ended branches counted", extra={"units": counted})


def _start_tasks(
    ctx: Context,
    tick_id: int,
    reconciled: reconcile.Reconciled,
    log: logs.TickAdapter,
    *,
    dry_run: bool,
) -> reconcile.Reconciled:
    """Start the operator's queued tasks, each taking a slot from the capacity the overseer is shown; none when dry.

    A dry tick starts none (D036), nor does one with too little free disk, which `_halt` closes `disk_low` if still so.

    Returns:
        What reconcile left, less the capacity the tasks started now hold.
    """
    if dry_run or _check_disk(ctx, log) is not None:
        return reconciled
    with _step(Step.TASKS) as traced:
        started = task_starts.start_queued(ctx, tick_id, log)
        traced.set(started=len(started))
    if not started:
        return reconciled
    running = reconciled.capacity.running + len(started)
    return replace(reconciled, capacity=replace(reconciled.capacity, running=running))


def _explore(ctx: Context, tick_id: int, log: logs.TickAdapter, *, dry_run: bool) -> None:
    """Settle the rounds whose process is gone, and on a live tick start the rounds that are due (DESIGN §47).

    A round is started in code and never reaches the overseer; with too little free disk none starts, as no run does,
    since each copies its sources first. A failure here is logged, and the tick goes on: an
    exploration waits for the next tick, and nothing else waits on one.
    """
    with _step(Step.EXPLORATIONS) as traced:
        try:
            exploration_round.settle_dead(ctx, log)
            held = dry_run or _check_disk(ctx, log) is not None
            started = 0 if held else len(exploration_start.start_due(ctx, tick_id, log))
        except Exception as e:
            log.exception("explorations not run", extra={"error": str(e)})
            return
        traced.set(started=started)


def _start_epic_plans(
    ctx: Context,
    tick_id: int,
    reconciled: reconcile.Reconciled,
    log: logs.TickAdapter,
    *,
    dry_run: bool,
) -> reconcile.Reconciled:
    """Start the plan runs epics are due, each taking a slot from the capacity the overseer is shown (§43).

    A dry tick starts none (D036), nor does one with too little free disk, which `_halt` closes `disk_low` if still so.

    Returns:
        What reconcile left, less the capacity the plan runs started now hold.
    """
    if dry_run or _check_disk(ctx, log) is not None:
        return reconciled
    with _step(Step.EPICS) as traced:
        started = epic_starts.start_due(ctx, tick_id, log)
        traced.set(started=len(started))
    if not started:
        return reconciled
    running = reconciled.capacity.running + len(started)
    return replace(reconciled, capacity=replace(reconciled.capacity, running=running))


def _observe(ctx: Context, tick_id: int, log: logs.TickAdapter, *, dry_run: bool) -> None:
    """Run the sources: after the reconcile, and before the harness's items, as a failing source raises one (§30).

    A source a poll read moments ago is not run again: the tick takes that poll's read (`connectors.run`, DESIGN §6).
    """
    with _step(Step.CONNECTORS) as traced:
        ran = connectors.run(ctx, tick_id, log, dry_run=dry_run)
        traced.set(reused=len(ran.reused))
        drafted.reconcile(ctx, ran.read, log)
        # What moved on a waiting feedback plan's PRs, first seen now: its quiet period runs from the newest (§32).
        feedback_plans.note_moves(ctx.conn, ctx.config, ctx.workspace)


def _decide_in_code(
    ctx: Context,
    tick_id: int,
    archive_unpushed: str | None,
    kept: Mapping[str, Sequence[pools.Slot]],
    log: logs.TickAdapter,
    *,
    dry_run: bool,
) -> None:
    """Derive what the journal says, record the harness's own items, and decide what it decides in code (DESIGN §37)."""
    with _step(Step.DERIVE):
        # Before the derivation and the block, so both read each cursor past what needs no handling (DESIGN §37).
        _harness_cursors(ctx, tick_id, log, dry_run=dry_run)
        derived = _derive(ctx, tick_id, log)
        _derive_requests(ctx, tick_id, log)
        _derive_builds(ctx, tick_id, derived, log)
        # Before anything reads a message or a run: the harness items and the state block see at least every message,
        # and every run that started or ended, up to here. Idle pacing reads the time (DESIGN §6).
        db.set_tick_read(ctx.conn, tick_id)
        _record_harness_items(ctx, tick_id, archive_unpushed, kept)
        _record_from_causes(ctx, tick_id, derived, log)
        # Before the overseer, which is then shown only the tickets left to it (DESIGN §37).
        _harness_decides(ctx, tick_id, derived or [], log)
        _harness_answers_requests(ctx, tick_id, log, dry_run=dry_run)


def _overseers(
    ctx: Context,
    tick_id: int,
    rendered: _Rendered,
    listed: Sequence[subjects.Subject] | None,
    reconciled: reconcile.Reconciled,
    *,
    dry_run: bool,
    log: logs.TickAdapter,
    woken_by: WokenBy | None,
) -> tuple[str | None, Usage | None]:
    """Run the overseer once on the whole state block `rendered`, or, with `listed`, once for each of them (§40).

    Returns:
        Why it failed, or None, and what it cost if the runtime reported it.
    """
    if listed is None:
        return _overseer(ctx, tick_id, rendered, dry_run=dry_run, log=log)
    return _per_subject(
        ctx,
        tick_id,
        rendered,
        listed,
        reconciled.capacity,
        dry_run=dry_run,
        log=log,
        woken_by=woken_by,
    )


def _overseer(
    ctx: Context,
    tick_id: int,
    rendered: _Rendered,
    *,
    dry_run: bool,
    log: logs.TickAdapter,
) -> tuple[str | None, Usage | None]:
    """Run the overseer on the state block `rendered`, unless it leaves the overseer nothing to judge (DESIGN §39).

    The run is recorded as it starts, given the whole block, and closed as it ends (DESIGN §40).

    Returns:
        Why it failed, or None, and what it cost if the runtime reported it; None and None when it did not run.
    """
    if not rendered.left:
        log.info("overseer not run: the harness left it nothing to judge", extra={"dry_run": dry_run})
        return None, None
    run_id = overseer_runs.start(ctx.conn, tick_id)
    # The state block is the whole message: the prompt is in the overseer's definition, cached across ticks (DESIGN §6).
    ran = _run_overseer(ctx, tick_id, run_id, rendered.block, rendered.title, dry_run=dry_run, log=log)
    if ran.output is not None:
        output = ran.output
        db.set_tick_report(
            ctx.conn,
            tick_id,
            output.session_id,
            output.usage,
            digest=ran.digest,
            tools=output.tools,
            calls=output.calls,
        )
    overseer_runs.end(ctx.conn, run_id, ran.failure)
    return ran.failure, ran.usage


def _per_subject(
    ctx: Context,
    tick_id: int,
    rendered: _Rendered,
    listed: Sequence[subjects.Subject],
    base: Capacity,
    *,
    dry_run: bool,
    log: logs.TickAdapter,
    woken_by: WokenBy | None,
) -> tuple[str | None, Usage | None]:
    """Run the overseer once for each of `listed`, one at a time, in their order (DESIGN §40).

    Each run's message is the state block's shared part, rendered once, then its subject's part, with the capacity
    left to it of `base`. A subject of new work alone gets the harness's `wait` and no run once none is left. A run is
    recorded with its subject as it starts and as it ends, and owes its done line and its subject's duty: one that
    fails, or leaves its duty undone, leaves its subject undecided, what it recorded standing, and the next goes on. The
    tick keeps what its runs cost together, and the last one's session.

    Returns:
        Each failed subject and why, as the tick's summary, or None when every run ended well; and what the runs cost
        together, if the runtime reported it.
    """
    shared = state.shared_block(rendered.state)
    kept = shared
    failed: list[str] = []
    outputs: list[AgentOutput] = []
    digest: str | None = None
    ran = 0
    for subject in listed:
        left = subjects.capacity(ctx, tick_id, base, subject)
        if subjects.waits(subject, left):
            subjects.wait(ctx, tick_id, subject, left)
            log.info("overseer not run: no capacity for new work", extra={"subject": subject.name})
            continue
        part = _subject_part(rendered, subject, left)
        ran += 1
        # The tick's prompt file holds the shared part once, then each subject's, as its runs were given them.
        kept += part
        db.set_tick_overseer(ctx.conn, tick_id, runs=ran, left=len(rendered.left))
        run_id = overseer_runs.start(ctx.conn, tick_id, subject=subject.name)
        title = subject_title(subject, tick_id, woken_by)
        done = _run_overseer(
            ctx,
            tick_id,
            run_id,
            shared + part,
            title,
            prompt=kept,
            append=ran > 1,
            dry_run=dry_run,
            log=log,
        )
        failure, undone = done.failure, False
        if done.output is not None:
            outputs.append(done.output)
            digest = done.digest
        if failure is None:
            owed = duties.of_subject(rendered.owed, ticket=subject.ticket, chores=subject.chores)
            if left_undone := duties.undone(ctx.conn, tick_id, owed):
                failure, undone = f"overseer left duties undone: {'; '.join(left_undone)}", True
                log.error("overseer left duties undone", extra={"subject": subject.name, "undone": left_undone})
        overseer_runs.end(ctx.conn, run_id, failure, undone=undone)
        if failure is not None:
            failed.append(f"{subject.name}: {failure}")
    usage = report.together([o.usage for o in outputs if o.usage is not None])
    if outputs:
        session = next((o.session_id for o in reversed(outputs) if o.session_id is not None), None)
        tools = report.tools_together(o.tools for o in outputs)
        # Each run's calls in the order they ended, the runs in the order they ran, within the bound one run keeps.
        calls = [c for o in outputs for c in o.calls][: report.MAX_ORDERED_CALLS]
        db.set_tick_report(ctx.conn, tick_id, session, usage, digest=digest, tools=tools, calls=calls)
    if not failed:
        return None, usage
    return f"overseer failed on {len(failed)} of {ran} subjects: {'; '.join(failed)}", usage


def _harness_cursors(ctx: Context, tick_id: int, log: logs.TickAdapter, *, dry_run: bool) -> None:
    """Move the cursors past what needs no handling, a worker's comment and a reply the operator sent (DESIGN §37).

    A dry run moves none (D036). What it raises is logged, never the tick's outcome: what it recorded is undone with it,
    so every cursor is where the overseer left it.
    """
    if dry_run:
        return
    try:
        moved = harness_cursors.record(ctx.conn, tick_id, harness_cursors.moves(ctx, datetime.now(UTC)))
    except Exception as e:
        log.exception("the harness's cursor moves raised", extra={"error": str(e)})
        return
    if moved:
        log.info("harness moved cursors", extra={"cursors": [m.rationale() for m in moved]})


def _derive(ctx: Context, tick_id: int, log: logs.TickAdapter) -> list[phases.Derived] | None:
    """Derive §7's table from what the connectors observed, and record it beside the decisions (DESIGN §30).

    What it raises is logged, never the tick's outcome: the harness then decides nothing, every ticket is the
    overseer's, and every item the harness holds on an observation is kept.

    Returns:
        What it derived; None when it raised.
    """
    try:
        derived = phases.derive(ctx, datetime.now(UTC))
        phases.record(ctx.conn, tick_id, derived)
    except Exception as e:
        log.exception("deriving the phases raised", extra={"error": str(e)})
        return None
    stale = sum(d.stale is not None for d in derived)
    log.info("phases derived", extra={"subjects": len(derived), "stale": stale})
    return derived


def _derive_requests(ctx: Context, tick_id: int, log: logs.TickAdapter) -> None:
    """Derive what the harness does with each of the operator's open review requests, and record it (DESIGN §30).

    The harness acts on those it takes (`loop.harness_reviews`); the rest are the overseer's, with this in shadow.
    What it raises is logged, never the tick's outcome.
    """
    try:
        derived = requested_reviews.derive(ctx, datetime.now(UTC))
        requested_reviews.record(ctx.conn, tick_id, derived)
    except Exception as e:
        log.exception("deriving the review requests raised", extra={"error": str(e)})
        return
    if derived:
        log.info("review requests derived", extra={"requests": [f"{d.pr_url}: {d.action}" for d in derived]})


def _derive_builds(
    ctx: Context,
    tick_id: int,
    derived: Iterable[phases.Derived] | None,
    log: logs.TickAdapter,
) -> None:
    """Derive in shadow what the harness would do about each red build, and record it (`loop.red_builds`, DESIGN §37).

    Nothing acts on it. What it raises is logged, never the tick's outcome.
    """
    try:
        moves = red_builds.derive(ctx, tick_id, derived or (), datetime.now(UTC))
        red_builds.record(ctx.conn, tick_id, moves)
    except Exception as e:
        log.exception("deriving the red builds raised", extra={"error": str(e)})
        return
    if moves:
        log.info("red builds derived", extra={"moves": [f"{m.ticket_key}: {m.action}" for m in moves]})


def _harness_decides(ctx: Context, tick_id: int, derived: Iterable[phases.Derived], log: logs.TickAdapter) -> None:
    """Record the decisions the harness makes in code from the derivation, before the overseer runs (DESIGN §37).

    What it raises is logged, never the tick's outcome: what it recorded is undone with it, so every ticket is the
    overseer's.
    """
    try:
        decided = harness.decide(ctx, derived)
        harness.record(ctx, tick_id, decided)
    except Exception as e:
        log.exception("the harness's decisions raised", extra={"error": str(e)})
        return
    if decided:
        log.info("harness decided", extra={"tickets": [d.key for d in decided]})


def _harness_answers_requests(ctx: Context, tick_id: int, log: logs.TickAdapter, *, dry_run: bool) -> None:
    """Record the harness's waits on the operator's review requests it takes, and end those that end (DESIGN §37).

    Before the overseer, which is not shown them. What it raises is logged, never the tick's outcome.
    """
    try:
        harness_reviews.decide(ctx, tick_id, dry_run=dry_run, log=log)
    except Exception as e:
        log.exception("the harness's answers to review requests raised", extra={"error": str(e)})


def _spawn(ctx: Context, tick_id: int, log: logs.TickAdapter) -> None:
    """Start the runs the overseer recorded and are left, and the harness's, after it, in §7's order (§37, §40).

    Each is checked against every guard again. What it raises is logged, never the tick's outcome: what it started
    stands, and what it did not is closed unstarted with the tick, and waits for a later tick to decide again.
    """
    try:
        spawns.make(ctx, tick_id, log)
    except Exception as e:
        log.exception("starting the runs after the overseer raised", extra={"error": str(e)})


def _after_overseer(ctx: Context, tick_id: int, log: logs.TickAdapter, *, dry_run: bool) -> None:
    """Start the runs the tick recorded, then, on a live tick, run the pools' upkeep and post the done comments.

    The comments are those of each ticket this tick marked done, and any an earlier tick's post left to try again (§46).
    """
    with _step(Step.SPAWN):
        _spawn(ctx, tick_id, log)
    _upkeep(ctx, tick_id, log, dry_run=dry_run)
    if not dry_run:
        _post_done_comments(ctx, log)


def _post_done_comments(ctx: Context, log: logs.TickAdapter) -> None:
    """Post the done comments that wait (§46). What it raises is logged, never the tick's outcome.

    The tick's runs have started by now, and a comment whose post was cut short stays claimed, which the next tick
    records as unknown and never posts again.
    """
    try:
        done_comments.post(ctx, log)
    except Exception as e:
        log.exception("posting the done comments raised", extra={"error": str(e)})


def _upkeep(ctx: Context, tick_id: int, log: logs.TickAdapter, *, dry_run: bool) -> None:
    """Run the pools' upkeep on a live tick, after the spawn, so each slot this tick dispatched to is leased (§26)."""
    if dry_run:
        return
    with _step(Step.UPKEEP):
        upkeep.run(ctx, tick_id, log)


def _mark_shown(ctx: Context, tick_id: int, shown: Iterable[tuple[str, int]]) -> None:
    """Mark the review items whose text the block showed of each ticket the overseer decided, as tick `tick_id` closes.

    `shown` is each such item, its ticket's key and its journal number. Only a tick that closes `ok` marks: what the
    overseer kept of a failed tick, an attention item it recorded, is not held (DESIGN §14), so its items are shown
    again. A ticket whose only decision is a guard's refusal is decided again next tick, with its text. A dry run marks
    nothing (D036).
    """
    decisions = db.decisions_for_tick(ctx.conn, tick_id)
    decided = {
        d.ticket_key
        for d in decisions
        if d.ticket_key is not None and d.decider is not Decider.HARNESS and not d.action.startswith(REFUSED_PREFIX)
    }
    item_numbers.mark_shown(ctx.conn, tick_id, [number for key, number in shown if key in decided])


def _record_overseer(ctx: Context, tick_id: int, log: logs.TickAdapter) -> None:
    """Record the phases the overseer left each derived subject at, as the tick closes (DESIGN §30)."""
    try:
        phases.record_overseer(ctx.conn, tick_id)
    except Exception as e:
        log.exception("recording the overseer's phases raised", extra={"error": str(e)})


def _query(ctx: Context, tick_id: int, now: datetime, log: logs.TickAdapter) -> None:
    """Record whether tick `tick_id` runs the tracker query, and, when it does, the query the `tracker` source read.

    The harness records a query the state block shows `fresh` at `now`, before the overseer runs, so what it records
    is what the overseer reads (DESIGN §6 step 5). The overseer reads no tracker (§39): a query no source read fresh
    does not run this tick, and a ticket it would find waits for the read that finds it, the next tick's query due
    again.
    """
    found = observations.fresh_query(ctx, now) if _query_due(ctx, now) else None
    db.set_tick_query(ctx.conn, tick_id, due=found is not None)
    if found is not None:
        named = duties.record_queried(ctx.conn, tick_id, ctx.repo, found)
        log.info("recorded the query a source read", extra={"tickets": named})


def _query_due(ctx: Context, now: datetime) -> bool:
    """Whether this tick runs the tracker query (DESIGN §7, Spacing the query).

    Every tick does with `tracker.query_every_minutes` at 0. Otherwise one does once that long has passed since the
    newest live `ok` tick that ran it started, or when none has.

    Returns:
        True if the query is due this tick.
    """
    every = ctx.config.tracker.query_every_minutes
    if every == 0:
        return True
    last = db.last_query_at(ctx.conn)
    return last is None or now - db.parse_time(last) >= timedelta(minutes=every)


def _record_harness_items(
    ctx: Context,
    tick_id: int,
    archive_unpushed: str | None,
    kept: Mapping[str, Sequence[pools.Slot]],
) -> None:
    """Record the attention items the harness raises itself, every tick their cause holds (DESIGN §14).

    `archive_unpushed` is what this tick's archive pass found not pushed, if anything (DESIGN §25), and `kept` the slots
    its reconcile could not tidy or return, by repository (§8 step 6).
    """
    for item in attention.from_runs(ctx.conn, labels=frozenset(ctx.config.tracker.labels)):
        _harness_item(ctx, tick_id, item.ticket_key, item.reason, item.detail)
    # A private ticket's question reaches the operator here: it is on no tracker (DESIGN §22). So does a planner's on a
    # public ticket, since the planner writes nothing to the ticket (DESIGN §25).
    for waiting in [*conversation.awaiting(ctx.conn), *plans.awaiting(ctx.conn)]:
        _harness_item(ctx, tick_id, waiting.key, attention.AWAITING_REPLY, attention.awaiting_detail(waiting))
    # The tickets runs reported that the journal could not record (§18). Those it recorded the sinks heard of once.
    # And the tickets whose run said work remains, held open until the operator answers (§8).
    for item in [*follow_ups.unrecorded(ctx.conn), *remaining_work.outstanding(ctx.conn)]:
        _harness_item(ctx, tick_id, item.ticket_key, item.reason, item.detail)
    for remembered in memory_attention.items(ctx.conn, ctx.config):
        _harness_item(ctx, tick_id, remembered.ticket_key, remembered.reason, remembered.detail)
    # A comment on an artifact by an author the operator does not list waits for them to send it on (DESIGN §38).
    for untrusted in artifact_authority.untrusted(ctx.conn, frozenset(ctx.config.artifacts.authorized_authors)):
        _harness_item(ctx, tick_id, untrusted.ticket_key, artifact_authority.REASON, untrusted.detail)
    _record_drafts(ctx, tick_id)
    for failed in chore_view.failed_items(ctx.conn, ctx.config, ctx.workspace):
        _harness_item(ctx, tick_id, None, chore_view.FAILED_REASON, failed.detail, chore=failed.chore)
    if archive_unpushed is not None:
        _harness_item(ctx, tick_id, None, archive.REASON, archive_unpushed)
    _record_git_items(ctx, tick_id)
    _record_pool_items(ctx, tick_id, kept)
    _record_runtime_items(ctx, tick_id)


def _record_runtime_items(ctx: Context, tick_id: int) -> None:
    """Record the items about the workspace's agent runtime: an outage, and a model trial that has ended."""
    # About the workspace, not a ticket: the dispatches it refuses raise none of their own (DESIGN §15).
    # It stands between two holds too, until a run gets to work: an item that comes back is notified again (§14).
    outage = policy.failing(ctx.conn, ctx.config, datetime.now(UTC))
    if outage is not None:
        _harness_item(ctx, tick_id, None, policy.RUNTIME_FAILING, outage.detail)
    # A trial past its last day draws no more tickets, and waits on the operator to read its report (DESIGN §13).
    if (ended := trials.ended(ctx.config)) is not None:
        _harness_item(ctx, tick_id, None, attention.TRIAL_ENDED, ended)


def _record_pool_items(ctx: Context, tick_id: int, kept: Mapping[str, Sequence[pools.Slot]]) -> None:
    """Record the items the pools raise: upkeep that failed (§26), and `kept`, the slots not returned (§8 step 6)."""
    for failed in upkeep.failed_items(ctx):
        _harness_item(ctx, tick_id, None, upkeep.REASON, failed.detail, repo=failed.repo)
    for repo, slots in kept.items():
        _harness_item(ctx, tick_id, None, attention.SLOT_KEPT, _kept_detail(repo, slots), repo=repo)


def _kept_detail(repo: str, slots: Sequence[pools.Slot]) -> str:
    """What a `slot_kept` item says of `repo`'s slots: which they are, and the command that frees one or says how.

    Returns:
        The detail, the same each tick while the same slots are kept, so it is notified once.
    """
    named = ", ".join(sorted(f"{s.name} ({s.path})" for s in slots))
    return (
        f"canopy could not tidy or return {len(slots)} of the pool's slots after their runs, so they stay leased and "
        f"no run can use them: {named}. canopy.log says why. Put that right and the next tick returns them, or run "
        f"`canopy workspace release {repo} {min(s.name for s in slots)}`, which says how to give one up"
    )


def _record_from_causes(
    ctx: Context,
    tick_id: int,
    derived: Sequence[phases.Derived] | None,
    log: logs.TickAdapter,
) -> None:
    """Record the items the harness raises from their causes, from the tick's derivation `derived` (DESIGN §37).

    What it raises is logged, never the tick's outcome: every such item open is then recorded again as it was listed,
    so a fault of the harness's drops none.
    """
    try:
        found = harness_items.raised(ctx, derived, datetime.now(UTC))
    except Exception as e:
        log.exception("the harness's items from their causes raised", extra={"error": str(e)})
        found = harness_items.kept(ctx.conn)
    for item in found:
        _harness_item(ctx, tick_id, item.ticket_key, item.reason, item.detail, repo=item.repo, pr=item.pr)


def _record_git_items(ctx: Context, tick_id: int) -> None:
    """Record the items git raises: a clone missing or left to prune slots (§18), and a git too old for the hooks."""
    for repo in ctx.workspace.repos:
        # A tick never clones: a repository in the map with no clone waits for the operator (DESIGN §18).
        if not repo.cloned:
            detail = f"{repo.path} has no clone; run `canopy workspace sync` in {ctx.repo_root}"
            _harness_item(ctx, tick_id, None, "repo_missing", detail, repo=repo.name)
        elif keys := hostgit.maintenance_left_on(ctx.runner, repo.path):
            detail = (
                f"git's automatic maintenance is on in {repo.path} ({', '.join(keys)} not set), and can prune what "
                f"running slots use; run `canopy workspace sync` in {ctx.repo_root}"
            )
            _harness_item(ctx, tick_id, None, attention.MAINTENANCE_ON, detail, repo=repo.name)
    if (old := commit_hooks.git_too_old(ctx.config, ctx.runner)) is not None:
        _harness_item(ctx, tick_id, None, attention.GIT_TOO_OLD, old)


def _record_drafts(ctx: Context, tick_id: int) -> None:
    """Record the items of the drafts that wait on the operator: a run's replies (§29), and a review's (§34)."""
    for draft in drafted.waiting(ctx.conn):
        _harness_item(ctx, tick_id, draft.ticket_key, drafted.WAITING_REASON, draft.detail, repo=draft.repo)
    # A review the operator asked for, and a draft staged or of unknown outcome, are about a PR no ticket owns; a held
    # finding is about its ticket's own PR (§21).
    for review in review_waiting.items(ctx.conn):
        _harness_item(ctx, tick_id, review.ticket, review.reason, review.detail, pr=review.pr)


def _harness_item(
    ctx: Context,
    tick_id: int,
    key: str | None,
    reason: str,
    detail: str,
    *,
    repo: str | None = None,
    chore: str | None = None,
    pr: str | None = None,
    item: int | None = None,
) -> None:
    """Record an attention item the harness raises, marked as its own (DESIGN §37, TRUST_MODEL T5)."""
    action = f"{attention.ACTION_PREFIX}{reason}"
    db.record_decision(
        ctx.conn,
        tick_id,
        key,
        action,
        detail,
        repo=repo,
        chore=chore,
        pr=pr,
        item=item,
        decider=Decider.HARNESS,
    )


def _record_connector_failed(ctx: Context, tick_id: int, *, dry_run: bool) -> None:
    """Record connector failures as the tick closes successfully, including any unreported rate limit."""
    sources = connector_runs.failures(ctx.conn, tick_id)
    if sources:
        _harness_item(ctx, tick_id, None, connector_runs.FAILED_REASON, "; ".join(s.detail for s in sources))
    if dry_run:
        return
    for failed in connector_runs.take_rate_limits(ctx.conn):
        _harness_item(ctx, tick_id, None, connector_runs.FAILED_REASON, failed.detail, item=failed.episode)


def _halt(ctx: Context, tick_id: int, log: logs.TickAdapter, *, overseer: bool) -> tuple[TickStatus, str] | None:
    """Check what the overseer needs before paying for it: free disk, its tools' server, its model (DESIGN §6 step 5).

    The server and model checks are the overseer's, made only with `overseer`, for a tick that runs it (DESIGN §39).
    A check that fails records the attention item named for the status the tick closes with.

    Returns:
        That status and the tick's summary, or None when every check passes.
    """
    low = _check_disk(ctx, log)
    if low is not None:
        status, summary, then = TickStatus.DISK_LOW, low, "Free space there, and the next tick runs it"
    elif not overseer:
        return None
    elif (unavailable := _check_server(ctx, tick_id, log)) is not None:
        status, summary = TickStatus.CANOPY_UNAVAILABLE, unavailable
        then = "Make `canopy _mcp` start where the loop runs"
    elif (refused := _check_model(ctx, log)) is not None:
        status, summary, said = refused
        then = "The next tick looks it up again"
        if said:
            # Last, so a notification that cuts the detail keeps canopy's own words first; quoted, since the
            # runtime's stderr is not canopy's words (TRUST_MODEL T1).
            then += f". {invocation.NAME} printed on stderr, ending:\n{text.quoted(said)}"
    else:
        return None
    _harness_item(ctx, tick_id, None, status, f"{summary}; the overseer did not run. {then}")
    return status, summary


def _check_disk(ctx: Context, log: logs.TickAdapter) -> str | None:
    """Check the free space where the overseer and every run write: the state directory, and the workspace (DESIGN §6).

    The pools are in the workspace (§18), so a run's build fills its disk. Each filesystem is checked once.

    Returns:
        Which has less than `loop.min_free_disk_mib` free, and how much, or None when each has enough or it is off.
    """
    least = ctx.config.loop.min_free_disk_mib
    if least == 0:
        return None
    seen: set[int] = set()
    for path in (ctx.state_dir, ctx.repo_root):
        device = path.stat().st_dev
        if device in seen:
            continue
        seen.add(device)
        free = shutil.disk_usage(path).free // MIB
        if free < least:
            failure = f"{free} MiB free on {path}, under loop.min_free_disk_mib ({least})"
            log.error("too little free disk to start a run", extra={"reason": failure})
            return failure
    return None


def _check_server(ctx: Context, tick_id: int, log: logs.TickAdapter) -> str | None:
    """Start `canopy _mcp` as the runtime would for the overseer, in its cwd, and ask it to `initialize` (DESIGN §6).

    An interpreter that is gone (an uninstall, a cleared cache) fails to start as a missing one does. The server exits
    once its stdin closes, after answering.

    Returns:
        Why the overseer would have no tools, or None when the server answers.
    """
    hello: dict[str, object] = {
        "jsonrpc": "2.0",
        "id": 0,
        "method": "initialize",
        "params": {
            "protocolVersion": canopy_mcp.PROTOCOL_VERSIONS[0],
            "capabilities": {},
            "clientInfo": {"name": "canopy-tick", "version": db.CANOPY_VERSION},
        },
    }
    try:
        result = ctx.runner.run(
            mcp.COMMAND,
            cwd=ctx.repo_root,
            env={TICK_ID_ENV: str(tick_id)},
            stdin=json.dumps(hello) + "\n",
            timeout=SERVER_CHECK_TIMEOUT_SECONDS,
        )
    except procs.ProcError as e:
        failure = f"`canopy _mcp` does not start for the overseer: {e}"
    else:
        if result.timed_out:
            failure = f"`canopy _mcp` did not answer initialize in {SERVER_CHECK_TIMEOUT_SECONDS} seconds"
        elif result.returncode != 0:
            said = one_line(result.stderr or result.stdout)[-300:]
            failure = f"`canopy _mcp` exited {result.returncode}" + (f": {said}" if said else "")
        elif not _initialized(result.stdout):
            said = one_line(result.stdout)[:300]
            failure = "`canopy _mcp` did not answer initialize" + (f": {said}" if said else "")
        else:
            return None
    log.error("overseer not started", extra={"reason": failure})
    return failure


def _check_model(ctx: Context, log: logs.TickAdapter) -> tuple[TickStatus, str, str] | None:
    """Look the overseer's chosen model up in the runtime's list, as a worker's dispatch does (DESIGN §13).

    The model is the one `runtime.models` chooses for the agent `runtime.overseer_cmd` runs; the overseer works on no
    one ticket, so no override reaches it. It is never fallen back from: an overseer on a model nobody chose would
    decide for the loop unseen. A list that could not be read is asked for again first, as `agent_models.check` does.

    Returns:
        The status the tick closes with, `model_missing` or `model_list_failed`, why, and the end of what the runtime
        last printed on stderr, empty for none; or None when no model is chosen or the runtime lists it.
    """
    model = agent_models.of_template(ctx.config.runtime.models, ctx.config.runtime.overseer_cmd)
    if model is None:
        return None
    try:
        agent_models.check(ctx.runner, ctx.workspace.root, model, version=ctx.config.runtime.version, conn=ctx.conn)
    except agent_models.ModelError as e:
        refused = e
    else:
        return None
    said = {"stderr": refused.stderr} if refused.stderr else {}
    log.error("overseer not started", extra={"reason": refused.reason, **said})
    missing = refused.guard == agent_models.MISSING
    return TickStatus.MODEL_MISSING if missing else TickStatus.MODEL_LIST_FAILED, refused.reason, refused.stderr


def _initialized(out: str) -> bool:
    """Whether `out`, what `canopy _mcp` printed, opens with its answer to `initialize`, as canopy's server.

    Returns:
        True when its first line is a JSON-RPC result for request 0 from a server named canopy.
    """
    first = out.partition("\n")[0]
    try:
        answer = json.loads(first)
    except json.JSONDecodeError:
        return False
    result = answer.get("result") if isinstance(answer, dict) and answer.get("id") == 0 else None
    info = result.get("serverInfo") if isinstance(result, dict) else None
    return isinstance(info, dict) and info.get("name") == mcp.SERVER


@dataclass(frozen=True)
class _Ran:
    """How one run of the overseer ended, and what the runtime reported of it."""

    #: Why it failed, with the errors the runtime reported unless it timed out; None when it ended well.
    failure: str | None
    #: What it printed, read; None when it did not start.
    output: AgentOutput | None = None
    #: The definitions snapshot it loaded, by its directory's name; None when it did not start.
    digest: str | None = None

    @property
    def usage(self) -> Usage | None:
        """What it cost, if the runtime reported it."""
        return self.output.usage if self.output is not None else None


def _subject_part(rendered: _Rendered, subject: subjects.Subject, left: state.CapacityState) -> str:
    """The part of the state block `rendered` about `subject`, with the capacity `left` to it (DESIGN §40).

    Returns:
        Its `## Subject` section.
    """
    return state.subject_block(
        rendered.display,
        name=subject.name,
        ticket=subject.ticket,
        prs=subject.prs,
        chores=subject.chores,
        capacity=left,
    )


def _run_overseer(
    ctx: Context,
    tick_id: int,
    run_id: int,
    message: str,
    title: str,
    *,
    prompt: str | None = None,
    append: bool = False,
    dry_run: bool,
    log: logs.TickAdapter,
) -> _Ran:
    """Run `overseer_cmd` as run `run_id`, with `message` as its prompt, and `title` as its `{title}`.

    Output goes to `<state_dir>/ticks/<id>.log` as the overseer prints it, its stderr after it once it ends, and
    `prompt`, `message` if None, to `<id>.prompt` beside it first, for the transcript's first model call (DESIGN §22).
    With `append`, the output goes after what an earlier run of the tick wrote there, as each run of a tick that runs
    the overseer once per subject does after its first (§40), whose `prompt` holds every message the tick gave so far.
    What its events report so far is recorded on the tick as they come, so a running tick shows its session and spend;
    its session and cost are recorded on the run when it ends, failed or not, and the caller records them on the tick.

    Returns:
        How it ended: why it failed, with the errors the runtime reported unless it timed out, or None on success, and
        what it printed.
    """
    # The runtime reads the repository's config too: it must not define an agent of canopy's (D044).
    failure = project_config.refusal([ctx.repo_root], version=ctx.config.runtime.version)
    if failure is not None:
        log.error("overseer not started", extra={"reason": failure, "dry_run": dry_run})
        return _Ran(failure)
    try:
        definitions_dir = definitions.ensure(ctx.state_dir, ctx.config)
    except definitions.DefinitionsError as e:
        log.error("overseer not started", extra={"reason": str(e), "dry_run": dry_run})  # noqa: TRY400
        return _Ran(str(e))
    command = render_command(ctx.config.runtime.overseer_cmd, message, definitions_dir, title)
    # What the definitions just rendered hold for it, as `_check_model` found it listed.
    model = agent_models.of_template(ctx.config.runtime.models, ctx.config.runtime.overseer_cmd)
    db.set_tick_model(ctx.conn, tick_id, model.name if model is not None else None)
    overseer_runs.set_model(ctx.conn, run_id, model.name if model is not None else None)
    # In the wrapper, by `runtime.sandbox`, whose overseer role writes of the state only the journal's files (D118).
    argv = sandboxing.wrap(ctx.config.runtime, (), "overseer", command.argv, definitions_dir)
    timeout_minutes = ctx.config.runtime.overseer_timeout_minutes
    # Its tools, in its process's environment alone (DESIGN §27). A call may take as long as the overseer may: a
    # dispatch can wait on a lease, and one the runtime gave up on would still be served, holding up each call after.
    served = servers.env(
        {mcp.SERVER: mcp.COMMAND},
        version=ctx.config.runtime.version,
        cwd=ctx.repo_root,
        disabled=ctx.config.runtime.mcp_servers.disabled_for("overseer"),
        cache_ttl=ctx.config.runtime.cache_ttl,
        timeout_seconds=timeout_minutes * 60,
    )
    log.info("running overseer", extra={"cmd": argv[0], "timeout_minutes": timeout_minutes})
    out_dir = ctx.state_dir / "ticks"
    out_dir.mkdir(parents=True, exist_ok=True)
    logs.write_private(out_dir / f"{tick_id}.prompt", message if prompt is None else prompt)
    out_path = out_dir / f"{tick_id}.log"
    with logs.open_private(out_path, append=append) as out:
        watch = progress.Progress(
            ctx.conn,
            "ticks",
            tick_id,
            out,
            log,
            agent="overseer",
            fields={},
            version=ctx.config.runtime.version,
        )
        # It runs without a prompt or the operator's editor and terminal, as every agent does (TRUST_MODEL T4).
        env = {**agent_env.ENV, TICK_ID_ENV: str(tick_id), **served}
        try:
            with run_offers.probing(
                ctx.conn,
                "ticks",
                tick_id,
                ctx.runner,
                argv,
                version=ctx.config.runtime.version,
                cwd=ctx.repo_root,
                env=env,
                log=log,
            ):
                result = ctx.runner.run(
                    argv,
                    cwd=ctx.repo_root,
                    env=env,
                    stdin=command.stdin,
                    timeout=timeout_minutes * 60,
                    idle_timeout=ctx.config.runtime.stall_seconds,
                    unset=agent_env.unset(os.environ),
                    on_line=watch,
                )
        except procs.ProcError as e:
            # It printed nothing, so it keeps no output, as a tick whose overseer never ran keeps none; an earlier run's
            # stays.
            if not append:
                out_path.unlink(missing_ok=True)
            log.exception("overseer could not start", extra={"error": str(e)})
            return _Ran(str(e))
        out.write(f"\n--- stderr ---\n{result.stderr}")

    output = stdout.read(result.stdout, version=ctx.config.runtime.version)
    overseer_runs.report(ctx.conn, run_id, output.session_id, output.usage)
    if result.timed_out:
        stall_minutes = ctx.config.runtime.stall_minutes
        failure = run_result.killed("overseer", result, minutes=timeout_minutes, stall_minutes=stall_minutes)
    elif result.returncode != 0:
        failure = f"overseer exited {result.returncode}"
    elif not _done(output.last):
        failure = f"overseer's final message has no {DONE_LINE} line"
    else:
        return _Ran(None, output, definitions_dir.name)
    # What the runtime said is why it ended; after a timeout, canopy ended it.
    if output.errors and not result.timed_out:
        failure = f"{failure}; {run_result.runtime_reported(output.errors)}"
    log.error("overseer failed", extra={"reason": failure, "output": str(out_path), "dry_run": dry_run})
    return _Ran(failure, output, definitions_dir.name)


def _done(message: str) -> bool:
    """Whether `message`, the overseer's final message, has the done line.

    Text around that line is allowed: models summarize what they did. Only the final message is passed, so a run cut
    off after an earlier message that named the token still fails.

    Returns:
        True if a line, trimmed of whitespace and backticks, is `DONE_LINE` and nothing else.
    """
    return any(line.strip().strip("`").strip() == DONE_LINE for line in message.splitlines())
