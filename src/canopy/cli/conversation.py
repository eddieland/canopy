"""The operator's verbs (DESIGN §22, D075): on tickets, chores, and runs, pausing and resuming the loop, and notices.

`pause` and `resume` act on the loop (§6), and `notice` tells every later run about a passing condition (§8). The rest
take a reference whose shape names its kind: a ticket key, `REPO#N` or a PR's URL, `chore:NAME`, `run:ID`,
`review:ID`, or `task:N`. A kind refuses a verb it does not take. `start`, `stop`, `reply`, `forget`, `dismiss`, and
`send` write through `canopy.core.conversation`, which every channel shares, or for a PR's review request (`start URL
--review`, `stop URL`) through `canopy.reviews.review_requests`, for a task (`stop task:N`) through `canopy.runs.tasks`
(`cli/tasks.py`), `grant` through `canopy.runs.policy`, `canopy.reviews.grants` for a PR's reviews, or
`canopy.runs.epic_runs` for an epic's plan runs (`cli/epics.py`), `pause` and `resume` through `canopy.core.pause`, and
`notice` through `canopy.core.notice`; all ten refuse inside canopy's own ticks and runs, `notice` only when it sets or
clears one. On `review:ID`, `reply` notes what a revision of the review's draft should change, and `grant` allows its
draft more revisions, both through `canopy.core.review_drafts_manage` (DESIGN §34), which refuses inside runs too.
"""

from __future__ import annotations

import contextlib
import functools
import json
import sys
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final, assert_never

import click

from canopy.cli import attachments as attachments_cli
from canopy.cli import changes as changes_cli
from canopy.cli import epics as epics_cli
from canopy.cli import explorations as explorations_cli
from canopy.cli import tasks as tasks_cli
from canopy.cli.common import CliError, open_context
from canopy.cli.params import REPO
from canopy.core import (
    cards,
    chore_view,
    conversation,
    db,
    epics,
    hides,
    notice,
    passed_reviews,
    pause,
    personas,
    plan_lengths,
    plan_threads,
    plans,
    prompts,
    reports,
    review_drafts_manage,
    review_revisions,
    review_runs,
    run_changes,
)
from canopy.core.vocab import (
    Decider,
    DismissalReason,
    FollowUpReason,
    PlanItem,
    PlanSetting,
    PlanSplit,
    PlanStatus,
    ReviewRunStatus,
    RunKind,
)
from canopy.infra import lock, logs
from canopy.infra.text import one_line
from canopy.loop import attention, readback
from canopy.loop.render import phase_of
from canopy.reviews import grants, review_requests
from canopy.runs import attachments, drafts, epic_runs, feedback_items, feedback_plans, follow_ups, halt, policy
from canopy.runtime import models as runtime_models

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from canopy.core import records
    from canopy.core.context import Context
    from canopy.core.conversation import Ref

CLI: Final = "cli"
#: `canopy show` lists this many of a ticket's runs and messages.
SHOW_RUNS: Final = 5
SHOW_MESSAGES: Final = 100
#: How much of a commented passage `canopy show --plans` quotes, as a change request does (DESIGN §25).
SHOW_QUOTE: Final = 160

#: How `show` says why a follow-up was filed, by its worker's word; nothing for one filed before canopy asked.
_FILED_AS: Final[Mapping[FollowUpReason | None, str]] = {
    FollowUpReason.PIECE: "as a piece of this ticket ",
    FollowUpReason.FOUND: "as work found outside it ",
}


def _ref(text: str, verb: str) -> Ref:
    try:
        ref = conversation.parse_ref(text)
        conversation.check_verb(ref, verb)
    except conversation.Refused as r:
        raise CliError(f"{verb} refused ({r.guard}): {r.reason}") from None
    return ref


def _operator(verb: str) -> None:
    try:
        conversation.check_operator()
    except conversation.Refused as r:
        raise CliError(f"{verb} refused ({r.guard}): {r.reason}") from None


@click.command("pause")
@click.pass_context
def cmd_pause(click_ctx: click.Context) -> int:
    """Pause the loop: `canopy loop` starts no tick until you resume it. A tick already running finishes.

    Workers already dispatched keep going. `canopy tick` by hand, and t at the loop's terminal, still tick.
    """
    _operator("pause")
    ctx = open_context(click_ctx)
    already = pause.pause(ctx.conn, channel=CLI)
    if already:
        held = pause.paused(ctx.conn)
        since = f" {attention.age(held.since)} ago ({held.channel})" if held is not None else ""
        click.echo(f"The loop was already paused{since}.")
        return 0
    logs.for_tick(None).info("loop paused", extra={"channel": CLI})
    click.echo("Paused: the loop starts no tick until `canopy resume`.")
    return 0


@click.command("resume")
@click.pass_context
def cmd_resume(click_ctx: click.Context) -> int:
    """Resume a paused loop. If its wait has run out, it ticks at once."""
    _operator("resume")
    ctx = open_context(click_ctx)
    if pause.resume(ctx.conn):
        click.echo("The loop was not paused.")
        return 0
    logs.for_tick(None).info("loop resumed", extra={"channel": CLI})
    click.echo("Resumed: the loop ticks when its wait runs out.")
    return 0


@click.command("notice")
@click.argument("text", required=False, metavar="TEXT")
@click.option(
    "--for",
    "duration",
    metavar="DURATION",
    help=f"How long it lasts, such as 90m, 4h, or 2d; {notice.DEFAULT_MINUTES // 60}h without it, at most "
    f"{notice.MAX_MINUTES // (24 * 60)}d.",
)
@click.option("--clear", is_flag=True, help="Lift the notice in force before it lapses.")
@click.pass_context
def cmd_notice(click_ctx: click.Context, text: str | None, duration: str | None, *, clear: bool) -> int:
    """Tell every run from now on about a passing condition, such as a CI outage, until it lapses.

    Workers that build, fix CI, or resume, reviews, and chores hear it in their prompts, and the overseer holds a
    failed check it explains rather than spending a resume attempt on it. A run already running keeps the prompt it
    started with. Setting a notice replaces the one in force. Without TEXT or --clear, prints the one in force. TEXT
    `-` reads the notice from stdin.
    """
    if clear and (text is not None or duration is not None):
        raise click.UsageError("--clear takes no TEXT or --for")
    if text is None and not clear:
        if duration is not None:
            raise click.UsageError("--for needs TEXT")
        ctx = open_context(click_ctx)
        held = notice.current(ctx.conn)
        click.echo("No notice to workers is in force." if held is None else notice.describe(held, datetime.now(UTC)))
        return 0
    _operator("notice")
    ctx = open_context(click_ctx)
    log = logs.for_tick(None)
    if clear:
        ended = notice.clear(ctx.conn, channel=CLI)
        if ended is None:
            click.echo("No notice to workers was in force.")
            return 0
        log.info("notice cleared", extra={"channel": CLI, "notice": ended.id})
        click.echo("Notice cleared: runs dispatched from now on hear none. The loop ticks soon.")
        return 0
    body = sys.stdin.read() if text == "-" else text or ""
    try:
        minutes = notice.parse_duration(duration) if duration is not None else None
        held = notice.set_notice(ctx.conn, body, minutes=minutes, channel=CLI)
    except conversation.Refused as r:
        raise CliError(f"notice refused ({r.guard}): {r.reason}") from None
    log.info("notice set", extra={"channel": CLI, "notice": held.id, "lapses_at": held.lapses_at})
    click.echo(notice.describe(held, datetime.now(UTC)))
    click.echo(f"Runs dispatched from now on hear it until {held.lapses_at}. The loop ticks soon.")
    for path, kinds in prompts.missing_notice(ctx.config):
        click.echo(
            f"Warning: your override {path} has no {{{{NOTICE}}}}: {', '.join(kinds)} runs refuse (bad_prompt) until "
            "it gains the placeholder or the notice ends.",
            err=True,
        )
    return 0


@click.command("start")
@click.argument("ref", metavar="REF")
@click.option("--review", is_flag=True, help="REF is a PR's URL: review it once, at its head.")
@click.option("--notes", metavar="TEXT", help="With --review: what the reviewer should know or look at closely.")
@click.option(
    "--persona",
    "chosen",
    metavar="NAME",
    multiple=True,
    help="The persona of the run this starts, alone: its first worker's, its planner's with --plan, or its review's. "
    "With --review, give it again for a review in each, side by side.",
)
@click.option(
    "--model",
    "models",
    metavar="MODEL",
    multiple=True,
    help="With --review: the model its reviews run on, provider/model[@variant]. Default: the reviewer's. "
    "Give it again for a review on each, side by side.",
)
@click.option("--plan", is_flag=True, help="Plan it first: its implement waits on a plan you approve.")
@click.option(
    "--pieces",
    is_flag=True,
    help="Start every piece of REF's split not yet started, in the order filed, each as a ticket is started.",
)
@click.pass_context
def cmd_start(
    click_ctx: click.Context,
    ref: str,
    *,
    review: bool,
    notes: str | None,
    chosen: tuple[str, ...],
    models: tuple[str, ...],
    plan: bool,
    pieces: bool,
) -> int:
    """Work a ticket privately, or with --review have canopy review someone else's PR.

    A ticket started here has no queue label, and nothing canopy writes reaches it. Its conversation, the workers'
    reports and questions and your replies, stays in canopy's journal: read it with `canopy show`, answer with
    `canopy reply`. It stays private whatever labels it carries, and `canopy stop` does not change that: a ticket to be
    worked publicly is labeled, never started. To give its first run a file, `canopy attach` it first.

    With --plan, a planner writes down how the work will be done first, and nothing is implemented until you approve
    it with `canopy plan KEY --approve`, whatever `policy.plan` says.

    With --pieces, REF is a ticket whose split was filed as follow-ups (ROADMAP M74): every piece not yet labeled,
    started, worked, or closed is started, in the order filed, each privately as a ticket is. Work its workers found
    outside it is never started so. It takes no other option.

    --persona NAME, one `canopy personas` lists, is the persona of the ticket's next worker run alone, or its planner's
    with --plan, as `canopy persona KEY NAME --next` sets it; the runs after it take the ticket's override or
    [personas] again.

    With --review, REF is a PR the loop does not own, by its URL. canopy reviews it once, at its head, in whichever of
    the workspace's repositories it is in; the review goes in the journal and nothing is posted on the PR. --notes
    hands its reviewer what you want it to know, such as what the author asked for or the part that worries you; on a
    PR already requested, they replace the request's notes. --persona NAME, one `canopy personas` lists, is the voice
    its review is written in; given more than once, canopy reviews the PR once in each, side by side, and each review
    keeps its own draft. On a PR already requested, they replace the request's personas. --model MODEL, one
    `canopy models` lists, is the model every review the request makes runs on, in place of the reviewer's in
    [runtime.models] or the ticket's override; given more than once, canopy reviews the PR's head once on each, side
    by side, each review keeping its own draft and counting against the PR's reviews. Several models go with one
    persona at most. On a PR already requested, they replace the request's models.
    """
    _operator("start")
    subject = _ref(ref, "start")
    if notes is not None and not review:
        raise click.UsageError("--notes is for a PR's review, with --review")
    if models and not review:
        raise click.UsageError("--model is for a PR's review, with --review; a ticket's is `canopy model KEY MODEL`")
    if pieces:
        if review or plan or chosen:
            raise click.UsageError("--pieces takes no other option: each piece is started as a ticket is")
        return _start_pieces(click_ctx, subject)
    if review:
        if plan:
            raise click.UsageError("--plan is for a ticket; a PR's review has no plan")
        return _start_review(click_ctx, subject, notes, chosen, models)
    if len(chosen) > 1:
        raise click.UsageError("a ticket's run takes one --persona; several are for a PR's reviews, with --review")
    return _start_ticket(click_ctx, subject, chosen[0] if chosen else None, plan=plan)


def _start_ticket(click_ctx: click.Context, subject: Ref, persona: str | None, *, plan: bool) -> int:
    ctx = open_context(click_ctx)
    agent: personas.NextAgent = "planner" if plan else "worker"
    try:
        if persona is not None:
            # Checked first, so a persona no run could use starts nothing.
            personas.check(ctx.config, persona)
        # The dispatch lock is held as the other plan verbs hold it, so a dispatch reads the setting before the start
        # or after it.
        held = lock.hold(ctx.dispatch_lock_path, wait=True) if plan else contextlib.nullcontext()
        with held, db.transaction(ctx.conn):
            started = conversation.start(ctx.conn, ctx.config, subject, repo=ctx.repo, channel=CLI)
            if plan:
                plans.start_setting(ctx.conn, subject.id, PlanSetting.PLAN)
        if persona is not None:
            personas.choose_next(ctx.conn, ctx.config, subject.id, agent, persona, channel=CLI)
    except conversation.Refused as r:
        raise CliError(f"start refused ({r.guard}): {r.reason}") from None
    logs.for_tick(None).info(
        "ticket started",
        extra={"ticket": subject.id, "already": started.already, "persona": persona},
    )
    state = "was already started" if started.already else "is started"
    click.echo(f"{subject} {state}, privately: workers read it and write nothing to it; their reports stay in canopy.")
    if plan:
        click.echo(
            "It is planned first: nothing is implemented until you approve its plan with "
            f"`canopy plan {subject} --approve`.",
        )
    if persona is not None:
        click.echo(f"Its next {agent} run alone writes in {persona}.")
    if started.running is not None:
        run = started.running
        kind = "private" if run.private else "public, dispatched before this start, so it may write to the ticket"
        click.echo(f"Run {run.id} ({run.kind}, {kind}) is still working it.")
    else:
        click.echo("The next tick picks it up. Follow it with `canopy show`; answer questions with `canopy reply`.")
    return 0


def _start_pieces(click_ctx: click.Context, subject: Ref) -> int:
    ctx = open_context(click_ctx)
    if subject.kind != conversation.TICKET:
        raise CliError(
            f"start refused (unsupported): --pieces is for a ticket's split, and {subject} is a {subject.kind}",
        )
    try:
        started = follow_ups.start_pieces(ctx.conn, ctx.config, subject.id, repo=ctx.repo, channel=CLI)
    except conversation.Refused as r:
        raise CliError(f"start refused ({r.guard}): {r.reason}") from None
    logs.for_tick(None).info("pieces started", extra={"ticket": subject.id, "pieces": started})
    count = f"{len(started)} {'piece' if len(started) == 1 else 'pieces'}"
    click.echo(f"Started {count} of {subject}'s split, in the order filed: {' then '.join(started)}.")
    click.echo("Each is worked privately, as any ticket you start: workers read it and write nothing to it.")
    click.echo(
        "Each is blocked by the one before it in the tracker, and waits while the tracker last read that one open.",
    )
    click.echo("The next tick picks them up. Follow each with `canopy show`; answer questions with `canopy reply`.")
    return 0


def _start_review(
    click_ctx: click.Context,
    subject: Ref,
    notes: str | None,
    chosen: tuple[str, ...],
    models: tuple[str, ...],
) -> int:
    ctx = open_context(click_ctx)
    try:
        requested = review_requests.request(
            ctx.conn,
            ctx.config,
            subject,
            channel=CLI,
            notes=notes,
            chosen=chosen,
            models=models,
            listing=lambda variants: runtime_models.listed(
                ctx.runner,
                version=ctx.config.runtime.version,
                cwd=ctx.workspace.root,
                variants=variants,
            ),
        )
    except conversation.Refused as r:
        raise CliError(f"start refused ({r.guard}): {r.reason}") from None
    noted = requested.request.notes is not None
    logs.for_tick(None).info(
        "review requested",
        extra={
            "pr": subject.id,
            "already": requested.already,
            "notes": noted,
            "personas": chosen,
            "models": models,
            "channel": CLI,
        },
    )
    names = review_requests.personas_of(ctx.conn, requested.request.id)
    written = (
        f"Its review is written in {names[0]}."
        if len(names) == 1
        else f"It is reviewed once in each of {', '.join(names)}, side by side."
    )
    on = (
        f"Its reviews run on {models[0]}."
        if len(set(models)) == 1
        else f"It is reviewed once on each of {', '.join(dict.fromkeys(models))}, side by side."
    )
    if requested.already:
        replaced = " Its notes are replaced." if (notes or "").strip() else ""
        replaced += f" {written}" if chosen else ""
        replaced += f" {on}" if models else ""
        click.echo(f"{subject} was already requested for review.{replaced}")
        return 0
    click.echo(f"{subject} is requested for review. The next tick reviews its head, once. Nothing is posted on the PR.")
    if chosen:
        click.echo(written)
    if models:
        click.echo(on)
    return 0


@click.command("stop")
@click.argument("ref", metavar="REF")
@click.option("--now", is_flag=True, help="Also end the run working it now, instead of letting it finish.")
@click.option(
    "--wrap-up",
    is_flag=True,
    help="Also ask a ticket's run to keep its work and end soon, instead of finishing all of it.",
)
@click.pass_context
def cmd_stop(click_ctx: click.Context, ref: str, *, now: bool, wrap_up: bool) -> int:
    """Stop working a started ticket or a task (`task:N`), stop planning an epic (`epic:N`), or stop reviewing a PR.

    A ticket is not dispatched again until `canopy start`, and a task is not started again; one still queued is
    dropped. An epic gets no plan run again, and its members are left as they are. A running run finishes, unless
    --now ends it: its processes are killed, its slots returned, and it ends `stopped`. With --wrap-up, a ticket's
    running run is told on its next tool call to keep its work (commit and push it), report its result, and start
    nothing new; it ends on its own, or at its timeout if it goes on. A PR's review request ends; a review of it
    already running finishes. An exploration (`exploration:N`) starts no round again, and a round of it that is
    running is ended as it is.
    """
    _operator("stop")
    subject = _ref(ref, "stop")
    if now and wrap_up:
        raise click.UsageError("--now ends the run at once and --wrap-up asks it to end soon: give one")
    if wrap_up and subject.kind != conversation.TICKET:
        raise click.UsageError("--wrap-up is for a ticket's run")
    if subject.kind == conversation.TASK:
        return tasks_cli.stop(open_context(click_ctx), int(subject.id), now=now)
    if subject.kind == conversation.EPIC:
        return epics_cli.stop(open_context(click_ctx), int(subject.id), now=now)
    if subject.kind == conversation.EXPLORATION:
        return explorations_cli.stop(open_context(click_ctx), int(subject.id), now=now)
    if subject.kind == conversation.PR:
        if now:
            raise click.UsageError("--now is for a ticket's run; a PR's running review finishes")
        return _stop_review(click_ctx, subject)
    ctx = open_context(click_ctx)
    try:
        stopped = conversation.stop(ctx.conn, subject, channel=CLI)
    except conversation.Refused as r:
        raise CliError(f"stop refused ({r.guard}): {r.reason}") from None
    log = logs.for_tick(None)
    log.info("ticket stopped", extra={"ticket": subject.id, "now": now, "wrap_up": wrap_up})
    click.echo(f"{subject} {'was already stopped' if stopped.already else 'is stopped'}; nothing dispatches it now.")
    if stopped.running is not None:
        _stop_run(ctx, stopped.running, log, now=now, wrap_up=wrap_up)
    return 0


def _stop_run(ctx: Context, run: records.Run, log: logs.TickAdapter, *, now: bool, wrap_up: bool) -> None:
    """Say what becomes of the run working a ticket just stopped: it finishes, is asked to wrap up, or is ended now."""
    if wrap_up:
        if halt.wrap_up(ctx, run, log):
            click.echo(
                f"Run {run.id} ({run.kind}) is asked to wrap up: it hears it on its next tool call, keeps its work,"
                " and ends. --now ends it at once.",
            )
        else:
            click.echo(f"Run {run.id} ({run.kind}) had already ended.")
    elif not now:
        click.echo(f"Run {run.id} ({run.kind}) is still working it and will finish; --now ends it.")
    elif halt.end(ctx, run, log):
        click.echo(f"Run {run.id} ({run.kind}) was ended and its slots returned.")
    else:
        click.echo(f"Run {run.id} ({run.kind}) had already ended.")


def _stop_review(click_ctx: click.Context, subject: Ref) -> int:
    ctx = open_context(click_ctx)
    try:
        stopped = review_requests.stop(ctx.conn, subject)
    except conversation.Refused as r:
        raise CliError(f"stop refused ({r.guard}): {r.reason}") from None
    logs.for_tick(None).info("review request stopped", extra={"pr": subject.id, "channel": CLI})
    click.echo(f"{subject}'s review request is stopped; nothing reviews it now.")
    if stopped.running is not None:
        click.echo(f"Review run {stopped.running.id} of it is still running and will finish.")
    return 0


@click.command("reply")
@click.argument("ref", metavar="REF")
@click.argument("text", required=False)
@click.option(
    "--question-id",
    type=click.IntRange(min=1),
    metavar="ID",
    help="Answer the exploration question shown with this id.",
)
@click.pass_context
def cmd_reply(click_ctx: click.Context, ref: str, text: str | None, question_id: int | None) -> int:
    """Answer a ticket, a task, or a running agent, note to a chore, or revise a review's draft, with TEXT or stdin.

    Without TEXT, or with TEXT `-`, the reply is read from stdin.

    On a ticket the next tick reads it and a waiting loop wakes. On a public ticket it is your word to the loop, read as
    an authorized reply is, and how you say what to do about an untrusted reviewer's comments (`untrusted_review`). It
    never reaches the ticket. On `task:N` it is your next instruction to the task, answering its run's question if one
    asked: the next tick starts its next run, on its branch, with the conversation so far, and a waiting loop wakes.
    On `chore:NAME` it is a note the chore's next runs read, such as a finding to leave out until a date; the loop does
    not wake for it. On `review:ID` it says what to change in that review's draft: the next tick revises it with an
    agent, which reads the PR and the draft and makes a new version, posting nothing, unless you change the draft first.
    On `exploration:N` your advice makes the next round due without waiting for the interval. That round takes the
    oldest 20 messages and counts against the budget. Advice reopens stuck or done work if the budget allows.
    To answer a waiting question, include the --question-id given with it by `canopy show exploration:N`.
    Your answer makes one round due. If it cannot finish in that round, the exploration waits again.

    On a running run, `run:ID` for a worker or a planner and `review:ID` for a review, a lone letter is one of the
    options its question offers: the agent hears it on its next tool call, and has worked around the question
    until then. A later letter replaces it. Once a review has ended, a lone letter is refused rather than noted on its
    draft, if it asked a question.

    On `run:ID`, any other TEXT is a message to the running worker or planner, in your own words, such as that its
    ticket's scope changed: its agent hears on its next tool call that a message waits, and reads it through canopy's
    tool. One it reads and then reports on is answered; one it never reads, or reads and then fails, waits for the
    ticket's next run, as a reply to the ticket does. A reply to `task:N` while its run runs reaches that run so too.
    A run that has ended takes no message: reply to its ticket instead.
    """
    _operator("reply")
    subject = _ref(ref, "reply")
    if question_id is not None and subject.kind != conversation.EXPLORATION:
        raise CliError("--question-id is for an exploration")
    body = sys.stdin.read() if text in {None, "-"} else text
    ctx = open_context(click_ctx)
    if subject.kind == conversation.RUN and not _letter(body):
        return _message_run(ctx, subject, body)
    if subject.kind == conversation.RUN or (subject.kind == conversation.REVIEW and _running_review(ctx, subject)):
        return _answer(ctx, subject, body)
    if subject.kind == conversation.REVIEW:
        _refuse_late_answer(ctx, subject, body)
        return _note_review(ctx, subject, body)
    try:
        chores = chore_view.defined(ctx.config, ctx.workspace)
        replied = conversation.reply(ctx.conn, subject, body, channel=CLI, chores=chores, question_id=question_id)
    except conversation.Refused as r:
        raise CliError(f"reply refused ({r.guard}): {r.reason}") from None
    logs.for_tick(None).info("operator replied", extra={"subject": str(subject), "message_id": replied.message_id})
    answered = f", answering message {replied.answers}" if replied.answers is not None else ""
    if replied.new:
        click.echo(f"Recorded message {replied.message_id} on {subject}{answered}.")
    else:
        click.echo(f"Message {replied.message_id} on {subject} already says this{answered}; nothing new recorded.")
    if subject.kind == conversation.TASK:
        tasks_cli.replied(ctx, int(subject.id), told=replied.told)
    if subject.kind == conversation.EPIC:
        epics_cli.replied(ctx, int(subject.id))
    if subject.kind == conversation.EXPLORATION:
        explorations_cli.replied(ctx, int(subject.id))
    return 0


def _letter(body: str) -> bool:
    """Whether a reply to a run is a lone letter, which answers its question, rather than words, a message to it."""
    said = body.strip()
    return len(said) == 1 and said.isascii() and said.isalpha()


def _message_run(ctx: Context, subject: Ref, body: str) -> int:
    try:
        replied = conversation.reply(ctx.conn, subject, body, channel=CLI, state_dir=ctx.state_dir)
    except conversation.Refused as r:
        raise CliError(f"reply refused ({r.guard}): {r.reason}") from None
    logs.for_tick(None).info(
        "run messaged",
        extra={"subject": str(subject), "message_id": replied.message_id, "new": replied.new, "told": replied.told},
    )
    if replied.new:
        click.echo(f"Recorded message {replied.message_id} to {subject}.")
    else:
        click.echo(f"Message {replied.message_id} to {subject} already says this; nothing new recorded.")
    if replied.told:
        click.echo("Its agent hears that it waits on its next tool call, and reads it through canopy's tool.")
    elif replied.new:
        # Recorded either way: what its agent never fetched reaches the ticket's next run as any reply does (§44).
        click.echo(
            "Its agent was not told of it, its run ending or its answers directory not written (the log says which): "
            "the ticket's next run reads it.",
        )
    return 0


def _running_review(ctx: Context, subject: Ref) -> bool:
    run = review_runs.get_review_run(ctx.conn, int(subject.id))
    return run is not None and run.status is ReviewRunStatus.RUNNING


def _refuse_late_answer(ctx: Context, subject: Ref, body: str) -> None:
    """Refuse a lone letter on an ended review that asked a question: it was meant as an answer, not a note."""
    run = review_runs.get_review_run(ctx.conn, int(subject.id))
    standing = cards.of(run) if run is not None else None
    asked = standing is not None and standing.card is not None and standing.card.question is not None
    if run is not None and asked and body.strip().upper() in cards.LETTERS:
        raise CliError(
            f"reply refused (ended): {subject} has ended ({run.status}); its agent can no longer hear an answer. A "
            "note on its draft says more than a letter.",
        )


def _answer(ctx: Context, subject: Ref, body: str) -> int:
    try:
        answered = conversation.answer(ctx.conn, subject, body, state_dir=ctx.state_dir)
    except conversation.Refused as r:
        raise CliError(f"reply refused ({r.guard}): {r.reason}") from None
    logs.for_tick(None).info(
        "question answered",
        extra={"subject": str(subject), "answer": answered.letter, "already": answered.already, "channel": CLI},
    )
    said = f"{subject}'s question: {one_line(answered.question.ask)}"
    if answered.already:
        click.echo(f"{said}\nIt was already answered {answered.letter}: {answered.option}. Nothing new recorded.")
    else:
        click.echo(f"{said}\nAnswered {answered.letter}: {answered.option}.")
    if answered.heard:
        click.echo("Its agent hears it on its next tool call.")
    else:
        click.echo("Its agent had already ended, and will not hear it.")
    return 0


def _note_review(ctx: Context, subject: Ref, body: str) -> int:
    run_id = int(subject.id)
    try:
        noted = review_drafts_manage.note(ctx.conn, ctx.config, run_id, body, channel=CLI)
    except conversation.Refused as r:
        raise CliError(f"reply refused ({r.guard}): {r.reason}") from None
    logs.for_tick(None).info("review draft noted", extra={"review_run_id": run_id, "note": noted.id})
    click.echo(
        f"Recorded note {noted.id} on review run {run_id}'s draft, at version {noted.after_version}. The next tick "
        "revises it, unless you change the draft first; `canopy review draft` shows the version it makes.",
    )
    return 0


@click.command("forget")
@click.argument("ref", metavar="REF")
@click.pass_context
def cmd_forget(click_ctx: click.Context, ref: str) -> int:
    """Forget a ticket's branch and PRs, so its next implement starts over on a new branch.

    Its runs and conversation stay in the journal for `canopy show`, and its runs still count toward the attempt limits.
    A persona override from `canopy persona` stays too, as does a model override from `canopy model`; `--clear` on
    either removes it. Close its PRs and delete its branch yourself: canopy never does.

    A ticket no source ever observed, with no run, start, message, or branch, such as a key the overseer named that
    no tracker holds, is removed whole, its decisions kept, so no tracker read asks for it again.
    """
    _operator("forget")
    subject = _ref(ref, "forget")
    ctx = open_context(click_ctx)
    try:
        forgot = conversation.forget(ctx.conn, subject, channel=CLI, dispatch_lock=ctx.dispatch_lock_path)
    except conversation.Refused as r:
        raise CliError(f"forget refused ({r.guard}): {r.reason}") from None
    logs.for_tick(None).info(
        "ticket forgotten",
        extra={"ticket": subject.id, "branch": forgot.branch, "prs": forgot.prs, "removed": forgot.removed},
    )
    if forgot.removed:
        click.echo(
            f"{subject} is forgotten whole: no source ever observed it, and canopy held nothing of it but decisions, "
            "which stay in the journal. No tracker read asks for it again.",
        )
        return 0
    click.echo(f"{subject} is forgotten: its next implement starts over on a new branch.")
    if forgot.branch is not None or forgot.prs:
        untracked = [*([f"branch {forgot.branch}"] if forgot.branch is not None else []), *forgot.prs]
        click.echo(f"canopy no longer tracks {', '.join(untracked)}.")
        click.echo(
            "Close its PRs and delete its branch on origin yourself: until you do, the overseer still finds them and "
            "the ticket cannot start over.",
        )
    granted = policy.grants(ctx.conn)
    for (key, repo), counts in sorted(policy.attempts(ctx.conn).items(), key=str):
        limit = policy.unit_limits(ctx.config, granted.get((key, repo), {}))[RunKind.IMPLEMENT]
        if key == subject.id and counts[RunKind.IMPLEMENT] >= limit:
            where, flag = ("", "") if repo is None else (f" in {repo}", f" --repo {repo}")
            click.echo(
                f"It has had {counts['implement']} implement runs{where}, and its limit is {limit}: grant it "
                f"another with `canopy grant {subject} implement{flag}`.",
            )
    return 0


@click.command("grant")
@click.argument("ref", metavar="REF")
# `fix-ci` is taken only to be refused naming `resume`, whose limit its runs now count toward (DESIGN §8).
@click.argument(
    "kind",
    type=click.Choice(
        [
            *(str(k) for k in (*policy.UNIT_GRANT_KINDS, *policy.TICKET_GRANT_KINDS)),
            grants.KIND,
            review_revisions.KIND,
            str(policy.RETIRED),
        ],
    ),
)
@click.option("--repo", type=REPO, help="The repository of the ticket's unit. Needed when it has had runs in several.")
@click.option("--runs", type=click.IntRange(min=1), default=1, show_default=True, help="How many more runs to allow.")
@click.pass_context
def cmd_grant(click_ctx: click.Context, ref: str, kind: str, repo: str | None, runs: int) -> int:
    """Allow a ticket more runs of KIND than `policy.max_<kind>_attempts`, in one repository, or a PR more reviews.

    For a ticket at its attempt limit that you want the loop to keep working, or, with REF a PR's URL and KIND
    `review`, a PR past `policy.max_reviews_per_pr` that you want reviewed again, or with REF `review:ID` and KIND
    `revision`, a review's draft past `policy.max_revisions_per_draft` that you want revised again, or with REF
    `epic:N` and KIND `plan`, an epic past `policy.max_plan_attempts` that you want planned again. A `plan` is the
    ticket's or the epic's, in no one repository, so it takes no --repo. Every run still counts toward the limit; this
    raises that unit's, ticket's, PR's, draft's, or epic's limit, and only from your shell. The next tick decides
    whether to use it, but an epic's plan run starts only for a reply no run has read, or its submission.
    """
    subject = _ref(ref, "grant")
    if subject.kind == conversation.EPIC:
        if kind != epic_runs.GRANT_KIND:
            raise CliError(f"grant refused (bad_kind): {subject} is an epic, which takes only `{epic_runs.GRANT_KIND}`")
        if repo is not None:
            raise CliError("grant refused (bad_repo): an epic's plan limit is its own; leave out --repo")
        epics_cli.grant(open_context(click_ctx), int(subject.id), runs=runs)
        return 0
    if (subject.kind == conversation.REVIEW) != (kind == review_revisions.KIND):
        raise CliError(f"grant refused (bad_kind): {_revision_mismatch(subject, kind)}")
    if subject.kind != conversation.REVIEW and (subject.kind == conversation.PR) != (kind == grants.KIND):
        raise CliError(f"grant refused (bad_kind): {_grant_mismatch(subject, kind)}")
    ctx = open_context(click_ctx)
    if kind == review_revisions.KIND:
        return _grant_revisions(ctx, subject, repo=repo, runs=runs)
    if kind == grants.KIND:
        return _grant_reviews(ctx, subject, repo=repo, runs=runs)
    if kind in policy.TICKET_GRANT_KINDS:
        return _grant_ticket(ctx, subject, kind, repo=repo, runs=runs)
    try:
        granted = policy.grant(ctx.conn, ctx.config, subject.id, kind, repo=repo, runs=runs)
    except conversation.Refused as r:
        raise CliError(f"grant refused ({r.guard}): {r.reason}") from None
    logs.for_tick(None).info(
        "attempts granted",
        extra={"ticket": subject.id, "repo": granted.repo, "kind": kind, "runs": runs},
    )
    click.echo(
        f"{subject} in {granted.repo} has had {granted.runs} {kind} runs, and may now have {granted.limit}. "
        "The next tick decides whether to dispatch it.",
    )
    return 0


def _grant_mismatch(subject: Ref, kind: str) -> str:
    if kind == grants.KIND:
        return f"{subject} is a ticket; `review` takes the PR's URL: `canopy grant <URL> review`"
    return f"{subject} is a PR, which takes only `review`; {kind} takes a ticket key"


def _revision_mismatch(subject: Ref, kind: str) -> str:
    if kind == review_revisions.KIND:
        return f"{subject} is not a review; `revision` takes one: `canopy grant review:ID revision`"
    return f"{subject} is a review, which takes only `revision`"


def _grant_revisions(ctx: Context, subject: Ref, *, repo: str | None, runs: int) -> int:
    if repo is not None:
        raise CliError("grant refused (bad_repo): a draft's revision limit is its own; leave out --repo")
    try:
        granted = review_drafts_manage.grant_revisions(ctx.conn, ctx.config, int(subject.id), runs=runs)
    except conversation.Refused as r:
        raise CliError(f"grant refused ({r.guard}): {r.reason}") from None
    logs.for_tick(None).info("revisions granted", extra={"review_run_id": int(subject.id), "runs": runs})
    click.echo(
        f"{subject}'s draft has had {granted.runs} revisions, and may now have {granted.limit}. "
        "A note on it asks the next tick for one.",
    )
    return 0


def _grant_ticket(ctx: Context, subject: Ref, kind: str, *, repo: str | None, runs: int) -> int:
    if repo is not None:
        raise CliError(f"grant refused (bad_repo): a {kind}'s limit is the ticket's own; leave out --repo")
    try:
        granted = policy.grant_ticket(ctx.conn, ctx.config, subject.id, kind, runs=runs)
    except conversation.Refused as r:
        raise CliError(f"grant refused ({r.guard}): {r.reason}") from None
    logs.for_tick(None).info("attempts granted", extra={"ticket": subject.id, "kind": kind, "runs": runs})
    click.echo(
        f"{subject} has had {granted.runs} {kind} runs, and may now have {granted.limit}. "
        "The next tick decides whether to dispatch it.",
    )
    return 0


def _grant_reviews(ctx: Context, subject: Ref, *, repo: str | None, runs: int) -> int:
    if repo is not None:
        raise CliError("grant refused (bad_repo): a PR's review limit is the PR's own; leave out --repo")
    try:
        granted = grants.grant(ctx.conn, ctx.config, subject, runs=runs)
    except conversation.Refused as r:
        raise CliError(f"grant refused ({r.guard}): {r.reason}") from None
    logs.for_tick(None).info("reviews granted", extra={"pr": subject.id, "runs": runs})
    click.echo(
        f"{subject} has had {granted.runs} review runs, and may now have {granted.limit}. "
        "The next tick decides whether to review it.",
    )
    return 0


@click.command("hide")
@click.argument("keys", nargs=-1, required=True, metavar="KEY...")
@click.option(
    "--for",
    "duration",
    metavar="DURATION",
    help="How long the hide lasts, such as 90m, 4h, or 2d; without it, until you take it back.",
)
@click.option("--undo", is_flag=True, help="Take the hides back: the tickets' items are listed again.")
@click.pass_context
def cmd_hide(click_ctx: click.Context, keys: tuple[str, ...], duration: str | None, *, undo: bool) -> int:
    """Hide tickets from the attention list, for a while or until you take it back.

    None of a hidden ticket's items is listed or notified, whatever raises them, new ones included. The loop works the
    ticket as before; only the list changes. When a hide lapses or is taken back, the items still open are listed
    again, and your sinks hear of them as new. Hiding a hidden ticket replaces its hide. `canopy status` names the
    tickets hidden.
    """
    _operator("hide")
    if undo and duration is not None:
        raise click.UsageError("--undo takes no --for")
    refs = [_ref(key, "hide") for key in dict.fromkeys(keys)]
    ctx = open_context(click_ctx)
    log = logs.for_tick(None)
    try:
        minutes = notice.parse_duration(duration) if duration is not None else None
        for ref in refs:
            if undo:
                held = hides.unhide(ctx.conn, ref)
                log.info("ticket unhidden", extra={"subject": str(ref), "held": held, "channel": CLI})
                click.echo(f"{ref} is listed again." if held else f"{ref} was not hidden.")
                continue
            found = hides.hide(ctx.conn, ref, minutes=minutes, channel=CLI)
            log.info("ticket hidden", extra={"subject": str(ref), "until": found.until, "channel": CLI})
            until = f"until {found.until}" if found.until is not None else f"until `canopy hide {ref} --undo`"
            click.echo(f"{ref} is hidden from the attention list {until}. The loop works it as before.")
    except conversation.Refused as r:
        raise CliError(f"hide refused ({r.guard}): {r.reason}") from None
    attention.write(ctx, log)
    return 0


@click.command("dismiss")
@click.argument("ref", metavar="REF")
@click.argument("findings", metavar="FINDING...", nargs=-1, required=True)
@click.option("--undo", is_flag=True, help="Take the dismissals back.")
@click.option(
    "--reason",
    type=click.Choice([str(r) for r in DismissalReason]),
    help="Why a review's findings are dismissed: required for a review, refused for a chore and with --undo.",
)
@click.pass_context
def cmd_dismiss(
    click_ctx: click.Context,
    ref: str,
    findings: tuple[str, ...],
    *,
    undo: bool,
    reason: str | None,
) -> int:
    """Dismiss a chore's open FINDINGs (`chore:NAME`, by their ids) or a review's (`review:ID`, by their numbers).

    A chore's finding is off the attention list until the chore stops reporting it: `canopy show chore:NAME` still
    lists it, marked dismissed, and if it comes back after a run leaves it out, it is listed again. To have the chore
    stop reporting it, write the chore a note with `canopy reply chore:NAME`.

    A review's finding stays in `canopy review show ID`, marked with its reason, and is left out of what a resume hands
    a worker and of what the overseer reads. It is one run's finding: a new commit's review starts fresh. Say why with
    --reason: `wrong`, it does not hold; `intentional`, it holds but the change means it; `not_worth_it`, it holds and
    is not worth the fix; `out_of_scope`, it holds and is worth fixing, but in another PR. `canopy review noise` counts
    them.

    The findings are dismissed together or not at all: one refused leaves every other as it was.
    """
    _operator("dismiss")
    subject = _ref(ref, "dismiss")
    ctx = open_context(click_ctx)
    try:
        conversation.dismiss(
            ctx.conn,
            subject,
            findings,
            channel=CLI,
            chores=chore_view.defined(ctx.config, ctx.workspace),
            undo=undo,
            reason=DismissalReason(reason) if reason is not None else None,
        )
    except conversation.Refused as r:
        raise CliError(f"dismiss refused ({r.guard}): {r.reason}") from None
    named = list(dict.fromkeys(findings))
    log = logs.for_tick(None)
    for finding in named:
        log.info(
            "finding dismissal taken back" if undo else "finding dismissed",
            extra={"subject": str(subject), "finding": finding, "channel": CLI, "reason": reason},
        )
    listed = ", ".join(named)
    # One finding reads as before; several take the plural.
    is_, they, it = ("are", "they", "them") if len(named) > 1 else ("is", "it", "it")
    if subject.kind == conversation.REVIEW:
        noun = f"{subject} finding{'s' if len(named) > 1 else ''} {listed}"
        if undo:
            click.echo(f"{noun} {is_} no longer dismissed: a resume hands {it} to the worker again.")
        else:
            click.echo(f"{noun} {is_} dismissed as {reason}: no worker or tick acts on {it}.")
        return 0
    attention.write(ctx, log)
    if undo:
        click.echo(f"{subject} {listed} {is_} listed again while the chore reports {it}.")
    else:
        click.echo(
            f"{subject} {listed} {is_} dismissed: "
            f"{they} {is_} off the attention list until the chore stops reporting {it}.",
        )
    return 0


@click.command("send")
@click.argument("ref", metavar="review:ID|KEY")
@click.argument("findings", metavar="N...", nargs=-1, required=True, type=int)
@click.pass_context
def cmd_send(click_ctx: click.Context, ref: str, findings: tuple[int, ...]) -> int:
    """Send findings N... of a review run (`review:ID`), or feedback N... a ticket left with no worker (KEY), to one.

    It replies on the ticket for you, as you would with `canopy reply KEY`: the next tick reads it as your go-ahead and
    resumes a worker. For a review run, the reply names its findings by number and the ones it leaves alone, and the
    worker gets the review's findings, whether or not `trust.trusted_reviewers` lists `canopy:review`; a review of a PR
    with no ticket refuses, as does a dismissed finding. For a ticket, N... are the numbers `canopy show KEY` lists
    under "Feedback left with no worker", and the reply names those items, whoever wrote them.
    """
    _operator("send")
    subject = _ref(ref, "send")
    ctx = open_context(click_ctx)
    if subject.kind == conversation.TICKET:
        return _send_left(ctx, subject.id, findings)
    try:
        sent = conversation.send(ctx.conn, subject, findings, channel=CLI)
    except conversation.Refused as r:
        raise CliError(f"send refused ({r.guard}): {r.reason}") from None
    logs.for_tick(None).info(
        "findings sent",
        extra={
            "subject": str(subject),
            "findings": sorted(set(findings)),
            "ticket": sent.ticket,
            "message_id": sent.replied.message_id,
            "channel": CLI,
        },
    )
    numbers = ", ".join(str(n) for n in sorted(set(findings)))
    if sent.replied.new:
        click.echo(
            f"{subject} findings {numbers} went to {sent.ticket} as message {sent.replied.message_id}: "
            "the next tick reads it as your go-ahead.",
        )
    else:
        click.echo(f"{subject} findings {numbers} already went to {sent.ticket} as message {sent.replied.message_id}.")
    return 0


def _send_left(ctx: Context, key: str, numbers: tuple[int, ...]) -> int:
    """Send feedback ticket `key` left with no worker, by its numbers, to one."""
    try:
        sent_by = functools.partial(drafts.sent_by_pr, ctx.conn)
        sent = passed_reviews.send(ctx.conn, ctx.config.trust, sent_by, key, numbers, channel=CLI)
    except conversation.Refused as r:
        raise CliError(f"send refused ({r.guard}): {r.reason}") from None
    named = ", ".join(str(n) for n in sorted(set(numbers)))
    logs.for_tick(None).info(
        "left feedback sent",
        extra={"ticket": key, "numbers": sorted(set(numbers)), "message_id": sent.replied.message_id, "channel": CLI},
    )
    if sent.replied.new:
        click.echo(
            f"{key} feedback {named} went to it as message {sent.replied.message_id}: the next tick reads it "
            "as your go-ahead.",
        )
    else:
        click.echo(f"{key} feedback {named} already went to it as message {sent.replied.message_id}.")
    return 0


@click.command("show")
@click.argument("ref", metavar="REF")
@click.option(
    "--plans",
    "every_plan",
    is_flag=True,
    help="For a ticket, every plan it has had, and your open comments.",
)
@click.option(
    "--diff",
    "the_diff",
    is_flag=True,
    help="For a run or a task, the diff of what the run changed, as canopy kept it, for a pager.",
)
@click.pass_context
def cmd_show(click_ctx: click.Context, ref: str, *, every_plan: bool, the_diff: bool) -> int:
    """Show a ticket's phase, PRs, plan, recent runs, and conversation, a run, a chore, a task, an epic, or a PR.

    A ticket's newest plan is printed as its file stands, with its status; --plans prints every plan, oldest first, and
    the open comments on the newest. A run, `run:ID`, shows each repository's range of commits and where its diffs are
    kept; --diff prints the diff of its own change instead. A chore is `chore:NAME`. A task, `task:N`, shows its text
    and each run, with its branch, the head it left on origin, and its range; --diff prints its newest run's change.
    An epic, `epic:N`, shows its text and its members. An exploration, `exploration:N`, shows its question, its
    sources, its budget, each round, and your advice with each answer. A PR, by its URL, shows your review request on
    it, if you made one, and canopy's reviews of it.
    """
    subject = _ref(ref, "show")
    if every_plan and subject.kind != conversation.TICKET:
        raise click.UsageError("--plans is for a ticket")
    if the_diff and subject.kind not in (conversation.RUN, conversation.TASK):
        raise click.UsageError("--diff is for a run or a task")
    ctx = open_context(click_ctx)
    if the_diff:
        _show_diff(ctx, subject)
    elif subject.kind == conversation.RUN:
        _show_run(ctx, int(subject.id))
    elif subject.kind == conversation.TASK:
        tasks_cli.show(ctx, int(subject.id))
    elif subject.kind == conversation.EPIC:
        epics_cli.show(ctx, int(subject.id))
    elif subject.kind == conversation.EXPLORATION:
        explorations_cli.show(ctx, int(subject.id))
    elif subject.kind == conversation.CHORE:
        _show_chore(ctx, subject.id)
    elif subject.kind == conversation.PR:
        _show_pr(ctx, subject.id)
    else:
        _show_ticket(ctx, subject.id, every_plan=every_plan)
    return 0


def _show_diff(ctx: Context, subject: Ref) -> None:
    """Print the diff of what a run changed, as canopy kept it: run `subject`'s, or that of task `subject`'s newest."""
    if subject.kind == conversation.RUN:
        _show_run_diff(ctx, int(subject.id))
    else:
        tasks_cli.diff(ctx, int(subject.id))


def _show_pr(ctx: Context, url: str) -> None:
    request = review_requests.latest_request(ctx.conn, url)
    runs = review_runs.review_runs_of(ctx.conn, url)
    if request is None and not runs:
        raise CliError(f"canopy has no review request or review of {url}")
    click.echo(url)
    if request is None:
        click.echo("  no review request: reviewed as one of the loop's own PRs or a review.query match")
    else:
        _show_request(ctx, request)
    # Reviews on several models of one head tell apart by their model alone.
    several = request is not None and bool(review_requests.models_of(ctx.conn, request.id))
    click.echo(f"\nReviews ({len(runs)}):")
    for r in runs:
        when = f"started {attention.age(r.started_at)} ago"
        if r.ended_at:
            when = f"ended {attention.age(r.ended_at)} ago"
        on = f"  on {r.model}" if several and r.model else ""
        click.echo(f"  review:{r.id}  {r.sha[:12]}  {r.status}  {when}{f'  in {r.persona}' if r.persona else ''}{on}")
    if not runs:
        click.echo("  none yet")
    else:
        click.echo(f"\nRead one with `canopy review show {runs[0].id}`.")


def _show_request(ctx: Context, request: records.ReviewRequest) -> None:
    made = f"made {attention.age(request.created_at)} ago via {request.channel}"
    if request.ended_at is None:
        click.echo(f"  review request: {made}, open")
    else:
        click.echo(f"  review request: {made}, ended {attention.age(request.ended_at)} ago ({request.end_reason})")
    chosen = review_requests.personas_of(ctx.conn, request.id)
    if chosen:
        click.echo(f"  {'persona' if len(chosen) == 1 else 'personas'}: {', '.join(chosen)}")
    if request.model is not None:
        click.echo(f"  model: {request.model}")
    several = review_requests.models_of(ctx.conn, request.id)
    if several:
        click.echo(f"  models: {', '.join(several)}")
    if request.notes is not None:
        click.echo("  notes:")
        for line in conversation.printable(request.notes).splitlines():
            click.echo(f"    {line}")


def _show_ticket(ctx: Context, key: str, *, every_plan: bool) -> None:
    ticket = db.get_ticket(ctx.conn, key)
    record = conversation.start_of(ctx.conn, key)
    if ticket is None and record is None:
        held = conversation.Ref(conversation.TICKET, key)
        if not attachments.of(ctx.conn, held):
            raise CliError(f"canopy has no record of {key}")
        # Attached before any tick saw it (DESIGN §22): a mistyped key shows here, and `canopy detach` takes it back.
        click.echo(
            f"{key}: not seen yet; its first run gets these, once its queue label or `canopy start` brings it in",
        )
        attachments_cli.listed(ctx, held)
        return
    if record is None:
        how = "public: its queue label authorizes it; its conversation is on the ticket, and copied here"
    else:
        how = f"private, {record.status} {attention.age(record.stopped_at or record.started_at)} ago"
        # The channel is the latest start's or stop's; `label` is a first dispatch under `tracker.private` (§22).
        how += " by its first dispatch, on its queue label" if record.channel == conversation.LABEL else ""
    click.echo(f"{key}: {how}")
    if ticket is not None and ticket.title:
        click.echo(f"  title {one_line(ticket.title)}")
    member = epics.membership(ctx.conn, key)
    if member is not None:
        click.echo(f"  member of epic:{member.epic_id}")
    if ticket is not None:
        done = ", done" if ticket.done else ""
        click.echo(f"  phase {phase_of(ctx.conn, ticket)}{done}; branch {ticket.branch or 'none yet'}")
        for forget in db.forgets_of(ctx.conn, key):
            click.echo(f"  {_forget_line(forget)}")
        if ticket.forgotten_at:
            click.echo("  the runs and messages before the latest forget are history: the loop reads only later ones")
        for unit in db.units(ctx.conn, key):
            click.echo(f"  {unit.repo}  PR {unit.pr_url or 'none recorded'}  phase {unit.phase or 'unknown'}")
        _show_passed(ctx, key)
        _show_plans(ctx, ticket, every=every_plan)
        _show_feedback_plan(ctx, key)
        _show_follow_ups(ctx, key)
    _show_runs(ctx, key)
    attachments_cli.listed(ctx, conversation.Ref(conversation.TICKET, key))
    _show_conversation(ctx, key, record)


def _show_passed(ctx: Context, key: str) -> None:
    """Print the feedback on the ticket's PRs its `review` cursors passed with no worker, still left, and why."""
    sent_by = functools.partial(drafts.sent_by_pr, ctx.conn)
    left = passed_reviews.left(ctx.conn, ctx.config.trust, sent_by, [key]).get(key, [])
    if not left:
        return
    click.echo(f"\nFeedback left with no worker ({len(left)}): unanswered, on threads not resolved")
    for p in left:
        where = f" at {p.path}:{p.line}" if p.path is not None and p.line is not None else ""
        who = "the overseer" if p.decider is Decider.OVERSEER else "the harness"
        repo = f"{p.repo}  " if p.repo is not None else ""
        click.echo(
            f"  {repo}{p.item.value} {p.id} (number {p.number}) by {p.author or 'unknown'}{where}: {p.reason.value}, "
            f"by {who} in tick {p.tick_id}",
        )
        click.echo(f"    {p.url or p.pr_url}")


def _show_follow_ups(ctx: Context, key: str) -> None:
    """Print what became of each follow-up the ticket's runs filed, as the tracker source last read it (§18)."""
    found = follow_ups.fates(ctx.conn, key)
    if not found:
        return
    click.echo(f"\nFollow-ups ({len(found)}): each is worked only once labeled or started")
    for f in found:
        repo = f" ({f.repo})" if f.repo is not None else ""
        click.echo(f"  {f.key}{repo}  {'; '.join(_fate_said(f))}")
    pieces = [f for f in found if f.reason is FollowUpReason.PIECE]
    if pieces:
        click.echo(_pieces_line(pieces))


def _fate_said(f: follow_ups.Fate) -> list[str]:
    """What `show` says became of one follow-up: who filed it and why, how it was started, and where it stands."""
    said = [f"filed {_FILED_AS.get(f.reason, '')}{attention.age(f.at)} ago by run:{f.run_id}"]
    if f.labeled_at is not None:
        said.append(f"labeled {attention.age(f.labeled_at)} ago")
    if f.started_at is not None:
        said.append(f"started privately {attention.age(f.started_at)} ago")
    if f.first_run_id is not None and f.first_run_at is not None:
        said.append(f"first run run:{f.first_run_id} {attention.age(f.first_run_at)} ago")
    if not f.started:
        said.append("not labeled or started")
    if f.closed_at is not None:
        how = f" as {f.closed_as}" if f.closed_as is not None else ""
        said.append(f"closed{how} {attention.age(f.closed_at)} ago")
    elif f.misses >= follow_ups.MAX_MISSES:
        said.append(f"the tracker source could not read it {f.misses} times in a row, so it is no longer asked for")
    elif f.read_at is None:
        said.append("not read yet")
    else:
        said.append(f"open when read {attention.age(f.read_at)} ago")
    return said


def _pieces_line(pieces: Sequence[follow_ups.Fate]) -> str:
    """How many pieces the ticket's split has, and those not started, in the order filed, which is theirs to work."""
    left = [p.key for p in pieces if p.left]
    head = f"Pieces of its split ({len(pieces)})"
    if not left:
        return f"{head}: every one started or closed"
    return f"{head}: {len(left)} not started, {' then '.join(left)}"


def _forget_line(forget: records.Forget) -> str:
    """One forget as `show` prints it: when, from where, and the branch and PRs it dropped."""
    line = f"forgotten {attention.age(forget.at)} ago"
    if forget.channel is None or forget.prs is None:
        return f"{line}, before canopy recorded what a forget dropped"
    dropped = [*([f"branch {forget.branch}"] if forget.branch is not None else []), *json.loads(forget.prs)]
    return f"{line} via {forget.channel}, dropping {', '.join(dropped) if dropped else 'no branch or PR'}"


def _show_plans(ctx: Context, ticket: records.Ticket, *, every: bool) -> None:
    """Print the ticket's newest plan as its file stands, or with `every` each of its plans and its open comments.

    Nothing is printed for a ticket plans do not touch, as the state block carries nothing for one (DESIGN §25).
    """
    key = ticket.key
    found = plans.history(ctx.conn, key)
    policy_plan = ctx.config.policy.plan
    trivial = epics.trivial(ctx.conn, ctx.state_dir, key, ctx.config.policy.planner_may_approve)
    needed = plans.needed(policy_plan, ticket.plan_setting, trivial=trivial is not None)
    if not found and not needed and trivial is None:
        return
    if ticket.plan_setting is not None:
        why = f"your word, `{ticket.plan_setting}`"
    elif trivial is not None and policy_plan == "approve":
        why = f"its epic's approved plan, which marks it trivial ({conversation.printable(one_line(trivial))})"
    else:
        why = f"policy.plan {policy_plan}"
    click.echo(f"\nPlan: {'needed' if needed else 'not needed'}, by {why}")
    if not found:
        click.echo("  none yet: the next tick dispatches a planner")
    for plan in found if every else found[-1:]:
        _show_plan(ctx, plan)
    if not every and len(found) > 1:
        click.echo(f"\n{len(found) - 1} earlier plans: canopy show {key} --plans")
    if every:
        _show_plan_threads(ctx, key)
    newest = found[-1] if found else None
    if newest is not None and newest.status is PlanStatus.PROPOSED:
        click.echo(f"\nApprove it with `canopy plan {key} --approve`, or ask for changes with `canopy reply {key}`.")
        if newest.split is PlanSplit.RECOMMENDED:
            click.echo(f"Its planner recommends a split: `canopy plan {key} --approve --split` approves that instead.")


def _show_plan(ctx: Context, plan: records.Plan) -> None:
    path = plans.path_for(ctx.state_dir, plan.ticket_key, plan.run_id)
    reading = plans.read(path)
    click.echo(f"\n  plan:{plan.id}  {plan.status}, written {attention.age(plan.created_at)} ago by run:{plan.run_id}")
    if plan.effort is not None:
        click.echo(f"  effort: {plan.effort}, as its planner judged")
    if plan.split is not None:
        reason = f": {conversation.printable(plan.split_reason)}" if plan.split_reason else ""
        click.echo(f"  split: {plan.split}, as its planner judged{reason}")
    measured = plan_lengths.read(ctx.conn, ctx.state_dir, [plan]).get(plan.id)
    if measured is not None and measured.large():
        click.echo(f"  large: {measured.steps} steps")
    if plan.approved_at is not None and plan.approved_channel == plans.PLANNER:
        reason = conversation.printable(plan.approved_reason or "")
        click.echo(f"  approved {attention.age(plan.approved_at)} ago by the planner: {reason}")
    elif plan.approved_at is not None:
        split = ", its split: its implement does the first piece and files the rest" if plan.approved_split else ""
        click.echo(f"  approved {attention.age(plan.approved_at)} ago via {plan.approved_channel}{split}")
    state = f"its file is {reading.problem}" if reading.problem is not None else ""
    if not state and reading.sha256 != plan.sha256:
        state = "edited since the planner wrote it"
    if plan.status is PlanStatus.APPROVED and reading.sha256 != plan.approved_sha256:
        state = f"{state}; " if state else ""
        state += "changed since it was approved: approve it again before its implement"
    click.echo(f"  {path}" + (f": {state}" if state else ""))
    if reading.text is not None:
        click.echo("")
        for line in conversation.printable(reading.text).splitlines():
            click.echo(f"    {line}")


def _show_feedback_plan(ctx: Context, key: str) -> None:
    """Print the ticket's current feedback plan, if it has one: its status, its file, and its items by number (§32).

    The numbers are what `canopy plan KEY --approve --item N` and `--leave N` take; the ids, what its file's
    `### Item <id>` headings carry.
    """
    plan = feedback_plans.current(ctx.conn, key)
    if plan is None:
        return
    status = f"spent by run:{plan.spent_run_id}" if plan.spent_run_id is not None else str(plan.status)
    written = f"written {attention.age(plan.created_at)} ago by run:{plan.run_id}"
    click.echo(f"\nFeedback plan: feedback-plan:{plan.id}  {status}, {written}")
    if plan.approved_at is not None and plan.approved_channel == plans.PLANNER:
        reason = conversation.printable(plan.approved_reason or "")
        click.echo(f"  approved {attention.age(plan.approved_at)} ago by the planner: {reason}")
    elif plan.approved_at is not None:
        message = f", message {plan.approved_message_id}" if plan.approved_message_id is not None else ""
        click.echo(f"  approved {attention.age(plan.approved_at)} ago via {plan.approved_channel}{message}")
    click.echo(f"  {plans.path_for(ctx.state_dir, key, plan.run_id)}")
    covered = feedback_plans.items(ctx.conn, plan.id)
    who = feedback_plans.authors(ctx.conn, plan.id)
    checks = feedback_items.check_names(ctx.conn, plan.id)
    blockers = feedback_items.blockers(ctx.conn, plan.id)
    several = len({i.pr_url for i in covered}) > 1
    for i in covered:
        line = f"  {i.number}. id {i.item_id}, {_item_what(i, who, checks, blockers)}, {i.proposal}"
        line += f", on {i.pr_url}" if several else ""
        click.echo(line + (", left out" if i.left_out else ""))
    if not covered:
        click.echo("  it covers no item")
    if plan.spent_run_id is None:
        click.echo(
            f"\nApprove it with `canopy plan {key} --approve`, by item with `--item N` or all but some with "
            f"`--leave N`; ask for changes with `canopy reply {key}`.",
        )


def _item_what(
    item: records.FeedbackPlanItem,
    who: Mapping[feedback_items.Key, str | None],
    checks: Mapping[tuple[str, int], str],
    blockers: Mapping[tuple[str, int], str],
) -> str:
    """What a feedback plan's item is, for `canopy show`: an author, a check's name, a conflict, or a merged blocker.

    Returns:
        The words, the author's and the check's name each on one line.
    """
    match item.item:
        case PlanItem.REVIEW | PlanItem.COMMENT | PlanItem.PR_COMMENT:
            author = who.get((item.pr_url, item.item, item.item_id))
            return one_line(author) if author else "no author recorded"
        case PlanItem.CHECK:
            name = checks.get((item.pr_url, item.item_id))
            return f"failed check {one_line(name)}" if name else "a failed check"
        case PlanItem.CONFLICT:
            return "conflict with its base"
        case PlanItem.BLOCKER:
            merged = blockers.get((item.pr_url, item.item_id))
            return f"merged blocker {merged}" if merged else "a merged blocker"
        case _:
            assert_never(item.item)


def _show_plan_threads(ctx: Context, key: str) -> None:
    open_threads = [t for t in plan_threads.threads(ctx.conn, key) if t.thread.resolved_at is None]
    click.echo(f"\nYour open comments ({len(open_threads)}):")
    for t in open_threads:
        quote = one_line(t.thread.quote)
        cut = quote if len(quote) <= SHOW_QUOTE else f"{quote[: SHOW_QUOTE - 3]}..."
        click.echo(f'  comment {t.thread.id}, {attention.age(t.thread.created_at)} ago, on "{cut}":')
        click.echo(f"    {one_line(t.thread.body)}")
        for r in t.replies:
            click.echo(f"    reply: {one_line(r.body)}")
    if not open_threads:
        click.echo("  none")


def _show_runs(ctx: Context, key: str) -> None:
    runs = db.runs_of(ctx.conn, key, SHOW_RUNS)
    click.echo(f"\nRecent runs ({len(runs)}):")
    for r in runs:
        when = f"started {attention.age(str(r.started_at))} ago"
        if r.ended_at:
            when = f"ended {attention.age(str(r.ended_at))} ago"
        click.echo(f"  run:{r.id}  {r.kind}  {r.status}  {when}")
    if not runs:
        click.echo("  none")


def _show_conversation(ctx: Context, key: str, record: records.Start | None) -> None:
    messages = db.messages_of(ctx.conn, conversation.TICKET, key, SHOW_MESSAGES)
    click.echo(f"\nConversation ({len(messages)}):")
    for m in messages:
        _echo_message(m)
    if not messages:
        click.echo("  none")
    # A public ticket's questions are on the tracker, but for a planner's, which canopy holds (DESIGN §25).
    waiting = plans.question(ctx.conn, key) if record is None else conversation.latest_question(ctx.conn, key)
    if waiting is not None and (record is None or conversation.is_started(record)):
        click.echo(f"\nMessage {waiting.id} waits on your answer: canopy reply {key} 'your answer'")


def _echo_message(m: records.Message) -> None:
    for line in readback.message_lines(m):
        click.echo(line)


def _show_run(ctx: Context, run_id: int) -> None:
    try:
        # A run's progress is the operator's alone (DESIGN §41): not printed inside one of canopy's ticks or runs.
        click.echo(readback.read_run(ctx, readback.ShowRun(run=run_id), operator=conversation.is_operator()))
    except reports.Refused as e:
        raise CliError(str(e)) from None


def _show_run_diff(ctx: Context, run_id: int) -> None:
    run = db.get_run(ctx.conn, run_id)
    if run is None:
        raise CliError(f"no run {run_id}")
    changes_cli.echo(run_changes.of_run(ctx.conn, run_id), log_path=str(run.log_path), ref=f"run:{run_id}")


def _show_chore(ctx: Context, name: str) -> None:
    try:
        click.echo(readback.read_chore(ctx, readback.ShowChore(name=name)))
    except reports.Refused as e:
        raise CliError(str(e)) from None
