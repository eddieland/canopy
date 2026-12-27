"""The operator's verbs as one MCP tool, `act`, which `canopy mcp` serves the operator's own agent session (DESIGN §27).

A call is one verb, `pause`, `resume`, `start`, `stop`, `reply`, or `explore`, as in the shell,
written through the functions every channel shares (`canopy.core.conversation`, `canopy.core.pause`, and the stops of
`canopy.runs` and `canopy.reviews`), under the same guards, and answered with what it did, in words. Its arguments are
one object, as a tool's input must be: `verb`, and the fields that verb takes, each refused for a verb that takes
none of it. It refuses inside canopy's own ticks and runs, as those commands do.

A verb that would hang the session or spend on its own, `loop` and `tick`, and the setup and config commands, are not
offered: the operator runs those.
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING, Annotated, Final, Literal, Self, assert_never

from pydantic import Field, StrictBool, StrictStr, model_validator

from canopy.core import (
    cards,
    chore_view,
    conversation,
    db,
    epics,
    explorations,
    pause,
    plans,
    reports,
    review_drafts_manage,
    review_runs,
)
from canopy.core.items import age
from canopy.core.vocab import PlanSetting, ReviewRunStatus, RunStatus
from canopy.explorations import round as exploration_round
from canopy.infra import lock, logs
from canopy.infra.text import one_line
from canopy.loop import exploration_tools
from canopy.reviews import review_requests
from canopy.runs import ending, epic_runs, halt, task_run, tasks

if TYPE_CHECKING:
    from collections.abc import Mapping
    from collections.abc import Set as AbstractSet

    from canopy.core.context import Context
    from canopy.core.conversation import Ref

#: The tool's name.
TOOL: Final = "act"
#: The channel the journal records the operator's acts through. It holds `cli` or `web`, and this server is the
#: operator's own process, acting as their shell's commands do; its log lines say `via` it.
CHANNEL: Final = "cli"
#: What the log says an act came through.
VIA: Final = "mcp"
#: The verbs the tool takes.
type Verb = Literal["pause", "resume", "start", "stop", "reply", "explore"]
#: Each verb's fields besides `verb`, and those it cannot do without.
_TAKES: Final[Mapping[str, AbstractSet[str]]] = {
    "explore": frozenset({"exploration"}),
    "pause": frozenset(),
    "resume": frozenset(),
    "start": frozenset({"ref", "plan"}),
    "stop": frozenset({"ref", "now", "wrap_up"}),
    "reply": frozenset({"ref", "text"}),
}
_NEEDS: Final[Mapping[str, AbstractSet[str]]] = {
    "explore": frozenset({"exploration"}),
    "pause": frozenset(),
    "resume": frozenset(),
    "start": frozenset({"ref"}),
    "stop": frozenset({"ref"}),
    "reply": frozenset({"ref", "text"}),
}


class Act(reports.Request):
    """`act`: one of the operator's verbs, with the fields it takes."""

    verb: Verb = Field(
        description="pause or resume the loop; start a ticket privately; stop a ticket, task, epic, exploration, or "
        "PR's review request; reply to a ticket, task, epic, exploration, chore, running run, or review; "
        "or explore under the operator's instructions.",
    )
    exploration: exploration_tools.Change | None = Field(
        None,
        description="explore only. One exploration action. Only the signed-in UI accepts drafts or decides on sources.",
    )
    ref: Annotated[StrictStr, Field(min_length=1, max_length=300)] | None = Field(
        default=None,
        description="What start, stop, and reply act on: a ticket's key, such as PROJ-1; task:N, epic:N, or "
        "exploration:N (stop, reply); a PR's URL (stop: its review request); run:ID (reply: a message to a running "
        "worker or planner, or a lone letter answering its question); review:ID (reply: a lone letter answering a "
        "running review's question, or a note on its draft); or chore:NAME (reply: a note its next runs read).",
    )
    text: Annotated[StrictStr, Field(min_length=1, max_length=conversation.MAX_OPERATOR)] | None = Field(
        default=None,
        description="reply's words, the operator's own, as they said them.",
    )
    plan: StrictBool | None = Field(
        default=None,
        description="start: plan it first; nothing is implemented until the operator approves the plan.",
    )
    now: StrictBool | None = Field(
        default=None,
        description="stop: also end the run working it now, killing its processes, rather than letting it finish.",
    )
    wrap_up: StrictBool | None = Field(
        default=None,
        description="stop, of a ticket: also ask its running run to keep its work, report, and end soon.",
    )

    @model_validator(mode="after")
    def _fits_its_verb(self) -> Self:
        given = {
            name for name in ("ref", "text", "plan", "now", "wrap_up", "exploration") if getattr(self, name) is not None
        }
        if extra := sorted(given - _TAKES[self.verb]):
            raise ValueError(f"{self.verb} takes no {', '.join(extra)}")
        if missing := sorted(_NEEDS[self.verb] - given):
            raise ValueError(f"{self.verb} needs {', '.join(missing)}")
        if self.now and self.wrap_up:
            raise ValueError("now ends the run at once and wrap_up asks it to end soon: give one")
        return self


def act(ctx: Context, request: Act) -> str:
    """Do the operator's verb `request` names, as its command does.

    Returns:
        What it did, in words.

    Raises:
        reports.Refused: A guard refused it, or it runs inside one of canopy's own ticks or runs.
    """
    try:
        conversation.check_operator()
        match request.verb:
            case "explore":
                return _explore(ctx, request.exploration)
            case "pause":
                return _pause(ctx)
            case "resume":
                return _resume(ctx)
            case "start":
                return _start(ctx, str(request.ref), plan=bool(request.plan))
            case "stop":
                return _stop(ctx, str(request.ref), now=bool(request.now), wrap_up=bool(request.wrap_up))
            case "reply":
                return _reply(ctx, str(request.ref), str(request.text))
            case _ as unreachable:
                assert_never(unreachable)
    except conversation.Refused as r:
        raise reports.Refused(f"{request.verb} refused ({r.guard}): {r.reason}") from None


def _explore(ctx: Context, change: exploration_tools.Change | None) -> str:
    if change is None:
        raise conversation.Refused("missing", "explore needs an exploration action")
    said = exploration_tools.perform(ctx, change)
    _log("exploration act", action=change.action)
    return said


def _pause(ctx: Context) -> str:
    if pause.pause(ctx.conn, channel=CHANNEL):
        held = pause.paused(ctx.conn)
        since = f" {age(held.since)} ago ({held.channel})" if held is not None else ""
        return f"The loop was already paused{since}."
    _log("loop paused")
    return (
        "Paused: the loop starts no tick until it is resumed. A tick already running finishes, and workers already "
        "dispatched keep going."
    )


def _resume(ctx: Context) -> str:
    if pause.resume(ctx.conn):
        return "The loop was not paused."
    _log("loop resumed")
    return "Resumed: the loop ticks when its wait runs out."


def _start(ctx: Context, ref: str, *, plan: bool) -> str:
    subject = _ref(ref, "start")
    if subject.kind != conversation.TICKET:
        raise conversation.Refused(
            "unsupported",
            f"start here takes a ticket's key; {subject} is a {subject.kind}. A PR's review is the operator's "
            "`canopy start URL --review`.",
        )
    # The dispatch lock is held as `canopy start --plan` holds it, so a dispatch reads the setting before or after.
    held = lock.hold(ctx.dispatch_lock_path, wait=True) if plan else contextlib.nullcontext()
    with held, db.transaction(ctx.conn):
        started = conversation.start(ctx.conn, ctx.config, subject, repo=ctx.repo, channel=CHANNEL)
        if plan:
            plans.start_setting(ctx.conn, subject.id, PlanSetting.PLAN)
    _log("ticket started", ticket=subject.id, already=started.already)
    state = "was already started" if started.already else "is started"
    said = [f"{subject} {state}, privately: workers read it and write nothing to it; their reports stay in canopy."]
    if plan:
        said.append("It is planned first: nothing is implemented until the operator approves its plan.")
    if started.running is not None:
        run = started.running
        kind = "private" if run.private else "public, dispatched before this start, so it may write to the ticket"
        said.append(f"Run {run.id} ({run.kind}, {kind}) is still working it.")
    else:
        said.append("The next tick picks it up.")
    return "\n".join(said)


def _stop(ctx: Context, ref: str, *, now: bool, wrap_up: bool) -> str:
    subject = _ref(ref, "stop")
    if wrap_up and subject.kind != conversation.TICKET:
        raise conversation.Refused("unsupported", "wrap_up is for a ticket's run")
    if subject.kind == conversation.TASK:
        return _stop_task(ctx, int(subject.id), now=now)
    if subject.kind == conversation.EPIC:
        return _stop_epic(ctx, int(subject.id), now=now)
    if subject.kind == conversation.EXPLORATION:
        return _stop_exploration(ctx, int(subject.id), now=now)
    if subject.kind == conversation.PR:
        if now:
            raise conversation.Refused("unsupported", "now is for a ticket's, task's, or epic's run; a review finishes")
        stopped_review = review_requests.stop(ctx.conn, subject)
        _log("review request stopped", pr=subject.id)
        said = f"{subject}'s review request is stopped; nothing reviews it now."
        running = stopped_review.running
        return f"{said}\nReview run {running.id} of it is still running and will finish." if running else said
    stopped = conversation.stop(ctx.conn, subject, channel=CHANNEL)
    _log("ticket stopped", ticket=subject.id, now=now, wrap_up=wrap_up)
    said = f"{subject} {'was already stopped' if stopped.already else 'is stopped'}; nothing dispatches it now."
    run = stopped.running
    if run is None:
        return said
    if wrap_up:
        how = (
            "is asked to wrap up: it hears it on its next tool call, keeps its work, and ends"
            if halt.wrap_up(ctx, run, logs.for_tick(None))
            else "had already ended"
        )
    elif not now:
        how = "is still working it and will finish; stop with now ends it"
    else:
        how = "was ended and its slots returned" if halt.end(ctx, run, logs.for_tick(None)) else "had already ended"
    return f"{said}\nRun {run.id} ({run.kind}) {how}."


def _stop_task(ctx: Context, task_id: int, *, now: bool) -> str:
    stopped = tasks.stop(ctx.conn, task_id)
    _log("task stopped", task=task_id, now=now)
    if stopped.already:
        said = f"task:{task_id} was already stopped."
    elif stopped.dropped:
        said = f"task:{task_id} is stopped; it had not started, and nothing starts it now."
    else:
        said = f"task:{task_id} is stopped; nothing starts it again."
    run = stopped.running
    if run is None:
        return said
    if not now:
        return f"{said}\nIts run {run.id} is still working and will finish; stop with now ends it."
    return f"{said}\nIts run {run.id} {_ended(task_run.stop_now(ctx, run, logs.for_tick(None)))}"


def _stop_epic(ctx: Context, epic_id: int, *, now: bool) -> str:
    stopped = epics.stop(ctx.conn, epic_id)
    _log("epic stopped", epic=epic_id, now=now)
    said = (
        f"epic:{epic_id} was already stopped."
        if stopped.already
        else f"epic:{epic_id} is stopped; no plan run of it starts again. Its members are left as they are."
    )
    run = stopped.running
    if run is None:
        return said
    if not now:
        return f"{said}\nIts plan run {run.id} is still working and will finish; stop with now ends it."
    return f"{said}\nIts plan run {run.id} {_ended(epic_runs.stop_now(ctx, run, logs.for_tick(None)))}"


def _stop_exploration(ctx: Context, exploration_id: int, *, now: bool) -> str:
    if now:
        raise conversation.Refused(
            "unsupported",
            "now is for a run; a stop ends an exploration's running round as it is",
        )
    stopped = explorations.stop(ctx.conn, exploration_id)
    _log("exploration stopped", exploration=exploration_id)
    ref = f"{explorations.PREFIX}{exploration_id}"
    said = (
        f"{ref} was already stopped."
        if stopped.already
        else f"{ref} is stopped; no round of it starts again. Its brief stays to read."
    )
    running = stopped.running
    if running is None or exploration_round.stop_running(ctx, exploration_id) is None:
        return said
    return f"{said}\nIts round {running.n} was running, and is ended."


def _ended(how: ending.Ending) -> str:
    match how:
        case ending.Ending.ENDED:
            return "was ended and its slots returned."
        case ending.Ending.KEPT:
            return f"was ended, but a slot it held was not returned; {ending.KEPT_NOTE}"
        case ending.Ending.GONE:
            return "had already ended."
        case _ as unreachable:
            assert_never(unreachable)


def _reply(ctx: Context, ref: str, text: str) -> str:
    """Reply as `canopy reply` does: a letter answers a running run's question, else the words are a message or note.

    Returns:
        What it recorded.
    """
    subject = _ref(ref, "reply")
    letter = _letter(text)
    if subject.kind == conversation.RUN and not letter:
        return _message_run(ctx, subject, text)
    if subject.kind == conversation.RUN or (subject.kind == conversation.REVIEW and _running_review(ctx, subject)):
        return _answer(ctx, subject, text)
    if subject.kind == conversation.REVIEW:
        return _note_review(ctx, subject, text, letter=letter)
    chores = chore_view.defined(ctx.config, ctx.workspace)
    replied = conversation.reply(ctx.conn, subject, text, channel=CHANNEL, chores=chores)
    _log("operator replied", subject=str(subject), message_id=replied.message_id)
    answered = f", answering message {replied.answers}" if replied.answers is not None else ""
    if not replied.new:
        return f"Message {replied.message_id} on {subject} already says this{answered}; nothing new recorded."
    said = f"Recorded message {replied.message_id} on {subject}{answered}."
    if subject.kind == conversation.TASK:
        running = next((r for r in tasks.runs_of(ctx.conn, int(subject.id)) if r.status is RunStatus.RUNNING), None)
        then = (
            f"Its run {running.id} is still working; the first tick after it ends starts the next run."
            if running is not None
            else "The next tick starts its next run, on its branch."
        )
        said = f"{said}\n{then}"
    return said


def _letter(text: str) -> bool:
    """Whether a reply is a lone letter, which answers a question, rather than words.

    Returns:
        True for one ASCII letter, whatever space is around it.
    """
    said = text.strip()
    return len(said) == 1 and said.isascii() and said.isalpha()


def _message_run(ctx: Context, subject: Ref, text: str) -> str:
    replied = conversation.reply(ctx.conn, subject, text, channel=CHANNEL, state_dir=ctx.state_dir)
    _log("run messaged", subject=str(subject), message_id=replied.message_id, new=replied.new, told=replied.told)
    if not replied.new:
        return f"Message {replied.message_id} to {subject} already says this; nothing new recorded."
    if replied.told:
        heard = "Its agent hears that it waits on its next tool call, and reads it through canopy's tool."
    else:
        heard = "Its agent was not told of it, its run ending first: the ticket's next run reads it."
    return f"Recorded message {replied.message_id} to {subject}.\n{heard}"


def _running_review(ctx: Context, subject: Ref) -> bool:
    run = review_runs.get_review_run(ctx.conn, int(subject.id))
    return run is not None and run.status is ReviewRunStatus.RUNNING


def _answer(ctx: Context, subject: Ref, text: str) -> str:
    answered = conversation.answer(ctx.conn, subject, text, state_dir=ctx.state_dir)
    _log("question answered", subject=str(subject), answer=answered.letter, already=answered.already)
    said = f"{subject}'s question: {one_line(answered.question.ask)}"
    if answered.already:
        said = f"{said}\nIt was already answered {answered.letter}: {answered.option}. Nothing new recorded."
    else:
        said = f"{said}\nAnswered {answered.letter}: {answered.option}."
    heard = "Its agent hears it on its next tool call." if answered.heard else "Its agent had ended, and won't hear it."
    return f"{said}\n{heard}"


def _note_review(ctx: Context, subject: Ref, text: str, *, letter: bool) -> str:
    """Note on an ended review's draft what its revision should change; a lone letter it asked for is refused.

    Returns:
        What it recorded.

    Raises:
        conversation.Refused: (`ended`) A letter, on a review that asked a question and has ended.
    """
    run_id = int(subject.id)
    run = review_runs.get_review_run(ctx.conn, run_id)
    standing = cards.of(run) if run is not None else None
    if letter and standing is not None and standing.card is not None and standing.card.question is not None:
        raise conversation.Refused(
            "ended",
            f"{subject} has ended; its agent can no longer hear an answer. A note on its draft says more than a "
            "letter.",
        )
    noted = review_drafts_manage.note(ctx.conn, ctx.config, run_id, text, channel=CHANNEL)
    _log("review draft noted", review_run_id=run_id, note=noted.id)
    return (
        f"Recorded note {noted.id} on review run {run_id}'s draft, at version {noted.after_version}. The next tick "
        "revises it, unless the operator changes the draft first."
    )


def _ref(text: str, verb: str) -> Ref:
    ref = conversation.parse_ref(text)
    conversation.check_verb(ref, verb)
    return ref


def _log(message: str, **fields: object) -> None:
    logs.for_tick(None).info(message, extra={**fields, "channel": CHANNEL, "via": VIA})
