"""The tickets canopy has a record of, and the operator's verbs on one: start, stop, reply, send, forget, grant, choose.

Choosing is of the persona or the model one of the ticket's agents runs in or on. A split's pieces left are started
in one action, each as a ticket is (ROADMAP M74).
"""

from __future__ import annotations

import contextlib
import functools
from collections.abc import Callable
from typing import Final

from fastapi import APIRouter, HTTPException

from canopy.core import conversation, db, hides, passed_reviews, personas, plans, ticket_models
from canopy.core.vocab import PlanSetting
from canopy.infra import lock, logs
from canopy.runs import drafts, follow_ups
from canopy.runtime.report import ModelList
from canopy.serve import views
from canopy.serve.api.deps import BackendDep
from canopy.serve.api.refs import REFUSED, WEB, RefusedError, TicketKey, not_found, ticket_ref
from canopy.serve.schema import Granted, Replied, ReplyRequest, TicketSummary
from canopy.serve.schema.model import AgentModel, ModelRequest
from canopy.serve.schema.persona import AgentPersona, PersonaRequest
from canopy.serve.schema.ticket import (
    ForgetRequest,
    Forgot,
    GrantRequest,
    Hid,
    HiddenTicket,
    HideRequest,
    LeftSendRequest,
    LeftSent,
    PiecesStarted,
    Started,
    StartRequest,
    Stopped,
    StopRequest,
    TicketDetail,
)

TAG: Final = "tickets"
router = APIRouter(tags=[TAG])
_log = logs.for_tick(None)


@router.get("/tickets", operation_id="listTickets", summary="List the tickets")
def tickets(backend: BackendDep) -> list[TicketSummary]:
    """The journal's tickets, most recent activity first, at most 200."""
    with backend.open() as ctx:
        return views.tickets(ctx)


@router.get(
    "/tickets/{key}",
    operation_id="getTicket",
    summary="Get a ticket",
    responses={**REFUSED, **not_found("ticket")},
)
def ticket(key: TicketKey, backend: BackendDep) -> TicketDetail:
    """One ticket: what `canopy show` prints, its latest 100 messages, and its latest 20 decisions.

    A key that is not a ticket's is refused `bad_ref` or `unsupported`; one canopy has no record of is a 404.
    """
    ref = ticket_ref(key, "show")
    with backend.open() as ctx:
        found = views.ticket(backend, ctx, ref.id)
    if found is None:
        raise HTTPException(status_code=404, detail=f"canopy has no record of {ref}")
    return found


@router.post("/tickets/{key}/start", operation_id="startTicket", summary="Start a ticket", responses=REFUSED)
def start(key: TicketKey, backend: BackendDep, body: StartRequest | None = None) -> Started:
    """`canopy start`: work the ticket privately, in place of a queue label; its conversation stays in the journal.

    The body may also say whether it is planned first, as `canopy start --plan` and `canopy plan --skip` do, and choose
    the persona and the model of any of its agents, as its overrides, as `canopy persona` and `canopy model` do, with
    the start: the CLI's guards hold, and a choice refused starts nothing.
    """
    ref = ticket_ref(key, "start")
    chosen = body if body is not None else StartRequest()
    with backend.open() as ctx:
        try:
            if chosen.models:
                # Each model's list is read first, so the runtime is never started while the journal's write lock is
                # held, and only for the operator, as a choice from `/models` reads it.
                conversation.check_operator()
            models = [(m, backend.model_list_for(ctx, m.model)) for m in chosen.models]
            # The dispatch lock is held as the other plan verbs hold it, so a dispatch reads the plan setting before
            # the start or after it; one transaction, so the start and its choices land together, or, one refused,
            # none of them does.
            held = lock.hold(ctx.dispatch_lock_path, wait=True) if chosen.plan is not None else contextlib.nullcontext()
            with held, db.transaction(ctx.conn):
                started = conversation.start(ctx.conn, ctx.config, ref, repo=ctx.repo, channel=WEB)
                if chosen.plan is not None:
                    plans.start_setting(ctx.conn, ref.id, PlanSetting.PLAN if chosen.plan else PlanSetting.SKIP)
                for p in chosen.personas:
                    personas.choose(ctx.conn, ctx.config, ref.id, p.agent, p.persona, channel=WEB)
                for m, listed in models:
                    ticket_models.choose(
                        ctx.conn,
                        ctx.config,
                        ref.id,
                        m.agent,
                        m.model,
                        listing=_read(listed),
                        channel=WEB,
                        state_dir=ctx.state_dir,
                    )
        except conversation.Refused as r:
            raise RefusedError(r) from None
    _log.info(
        "ticket started",
        extra={
            "ticket": ref.id,
            "already": started.already,
            "plan": chosen.plan,
            "personas": {p.agent: p.persona for p in chosen.personas},
            "models": {m.agent: m.model for m in chosen.models},
            "channel": WEB,
        },
    )
    run = started.running
    return Started(
        already=started.already,
        running_run=run.id if run is not None else None,
        running_private=run.private if run is not None else None,
    )


@router.post(
    "/tickets/{key}/pieces/start",
    operation_id="startPieces",
    summary="Start the pieces of a ticket's split left to start",
    responses=REFUSED,
)
def start_pieces(key: TicketKey, backend: BackendDep) -> PiecesStarted:
    """`canopy start KEY --pieces`: start each piece of the ticket's split not yet started, in the order filed.

    Each is started as `canopy start` starts a ticket, privately, all in one transaction: a refusal starts none.
    Refused `inside_run` inside canopy's own ticks and runs, `no_pieces` for a ticket whose runs filed none, and
    `none_left` when every piece is started or closed. Work found outside the ticket is never started here.
    """
    ref = ticket_ref(key, "start")
    with backend.open() as ctx:
        try:
            started = follow_ups.start_pieces(ctx.conn, ctx.config, ref.id, repo=ctx.repo, channel=WEB)
        except conversation.Refused as r:
            raise RefusedError(r) from None
    _log.info("pieces started", extra={"ticket": ref.id, "pieces": started, "channel": WEB})
    return PiecesStarted(started=started)


@router.post("/tickets/{key}/stop", operation_id="stopTicket", summary="Stop a ticket", responses=REFUSED)
def stop(key: TicketKey, body: StopRequest, backend: BackendDep) -> Stopped:
    """`canopy stop`: no new dispatches; a running run finishes unless `now` ends it, as `--now` does."""
    ref = ticket_ref(key, "stop")
    with backend.open() as ctx:
        try:
            stopped = conversation.stop(ctx.conn, ref, channel=WEB)
        except conversation.Refused as r:
            raise RefusedError(r) from None
        _log.info("ticket stopped", extra={"ticket": ref.id, "now": body.now, "channel": WEB})
        run = stopped.running
        ended = run is not None and body.now and backend.end_run(ctx, run)
    return Stopped(already=stopped.already, running_run=run.id if run is not None else None, ended=ended)


@router.post("/tickets/{key}/replies", operation_id="replyTicket", summary="Reply on a ticket", responses=REFUSED)
def reply(key: TicketKey, body: ReplyRequest, backend: BackendDep) -> Replied:
    """`canopy reply`: add the operator's message to the ticket's conversation, answering its latest question.

    Idempotent on the submission id: a retried submission records nothing new.
    """
    ref = ticket_ref(key, "reply")
    with backend.open() as ctx:
        try:
            replied = conversation.reply(ctx.conn, ref, body.body, channel=WEB, submission=body.submission)
        except conversation.Refused as r:
            raise RefusedError(r) from None
    _log.info("operator replied", extra={"ticket": ref.id, "message_id": replied.message_id, "channel": WEB})
    return Replied(message_id=replied.message_id, answers=replied.answers, new=replied.new)


@router.post(
    "/tickets/{key}/sends",
    operation_id="sendLeftFeedback",
    summary="Send feedback a ticket left with no worker to one",
    responses=REFUSED,
)
def send(key: TicketKey, body: LeftSendRequest, backend: BackendDep) -> LeftSent:
    """`canopy send KEY N...`: a reply on the ticket naming feedback its review cursors left, the operator's go-ahead.

    Idempotent on the submission id: a retried submission records nothing new (DESIGN §7).
    """
    ref = ticket_ref(key, "send")
    numbers = sorted(set(body.numbers))
    with backend.open() as ctx:
        try:
            sent = passed_reviews.send(
                ctx.conn,
                ctx.config.trust,
                functools.partial(drafts.sent_by_pr, ctx.conn),
                ref.id,
                numbers,
                channel=WEB,
                submission=body.submission,
            )
        except conversation.Refused as r:
            raise RefusedError(r) from None
    _log.info(
        "left feedback sent",
        extra={"ticket": ref.id, "numbers": numbers, "message_id": sent.replied.message_id, "channel": WEB},
    )
    return LeftSent(numbers=numbers, message_id=sent.replied.message_id, new=sent.replied.new)


# Forgetting cannot be undone from here, so the request carries the ticket's key as the operator typed it, and a
# mismatch is refused before anything is read (DESIGN §22).
@router.post("/tickets/{key}/forget", operation_id="forgetTicket", summary="Forget a ticket's work", responses=REFUSED)
def forget(key: TicketKey, body: ForgetRequest, backend: BackendDep) -> Forgot:
    """`canopy forget`: drop the ticket's branch and PRs, so its next `implement` starts over.

    Cannot be undone: `confirm` must be the ticket's key, or it is refused `not_confirmed` before anything is read.
    The branch and PRs it returns are the operator's to close and delete.
    """
    ref = ticket_ref(key, "forget")
    if body.confirm != ref.id:
        raise RefusedError(conversation.Refused("not_confirmed", f"type {ref} to confirm forgetting its work"))
    with backend.open() as ctx:
        try:
            forgot = conversation.forget(ctx.conn, ref, channel=WEB, dispatch_lock=ctx.dispatch_lock_path)
        except conversation.Refused as r:
            raise RefusedError(r) from None
    _log.info("ticket forgotten", extra={"ticket": ref.id, "branch": forgot.branch, "prs": forgot.prs, "channel": WEB})
    return Forgot(branch=forgot.branch, prs=forgot.prs)


@router.get("/attention/hidden", operation_id="listHiddenTickets", summary="List the tickets hidden from attention")
def hidden(backend: BackendDep) -> list[HiddenTicket]:
    """The tickets the operator hid from the attention list, as `canopy status` names them (DESIGN §14)."""
    with backend.open() as ctx:
        return views.hidden_tickets(backend, ctx)


@router.post(
    "/tickets/{key}/hide",
    operation_id="hideTicket",
    summary="Hide a ticket from the attention list",
    responses=REFUSED,
)
def hide(key: TicketKey, body: HideRequest, backend: BackendDep) -> Hid:
    """`canopy hide KEY`: none of the ticket's items is listed or notified until the hide lapses or is taken back.

    With `minutes`, `--for`: the hide lapses then. With `undo`, `--undo`: the ticket's items are listed again. The
    loop works a hidden ticket as before.
    """
    ref = ticket_ref(key, "hide")
    if body.undo and body.minutes is not None:
        raise RefusedError(conversation.Refused("bad_duration", "taking a hide back takes no duration"))
    with backend.open() as ctx:
        try:
            if body.undo:
                hides.unhide(ctx.conn, ref)
                until = None
            else:
                until = hides.hide(ctx.conn, ref, minutes=body.minutes, channel=WEB).until
        except conversation.Refused as r:
            raise RefusedError(r) from None
        backend.write_attention(ctx)
        now_hidden = views.hidden_tickets(backend, ctx)
    _log.info(
        "ticket unhidden" if body.undo else "ticket hidden",
        extra={"subject": str(ref), "until": until, "channel": WEB},
    )
    return Hid(hidden=now_hidden)


@router.post(
    "/tickets/{key}/grants",
    operation_id="grantTicket",
    summary="Grant a ticket's unit a run",
    responses=REFUSED,
)
def grant(key: TicketKey, body: GrantRequest, backend: BackendDep) -> Granted:
    """`canopy grant KEY KIND --repo NAME`, for one more run: the unit may have one more run of the kind than now.

    Every run still counts (D030), and it dispatches nothing: the next tick decides. `repo` may be left out when the
    ticket has had runs in one repository only; else it is refused `unknown_repo`, as a ticket with no runs is.
    """
    ref = ticket_ref(key, "grant")
    with backend.open() as ctx:
        try:
            granted = backend.grant(ctx, ref, body.kind, body.repo)
        except conversation.Refused as r:
            raise RefusedError(r) from None
    _log.info(
        "attempts granted",
        extra={"ticket": ref.id, "repo": granted.repo, "kind": body.kind, "runs": 1, "channel": WEB},
    )
    return Granted(kind=body.kind, repo=granted.repo, runs=granted.runs, limit=granted.limit)


@router.post(
    "/tickets/{key}/personas",
    operation_id="chooseTicketPersona",
    summary="Choose a persona for one of a ticket's agents",
    responses=REFUSED,
)
def persona(key: TicketKey, body: PersonaRequest, backend: BackendDep) -> AgentPersona:
    """`canopy persona KEY NAME --agent AGENT`, or with no `persona` `--clear` (DESIGN §31).

    It covers every run of that agent for the ticket, from its next, until cleared. A name with no file is refused
    `unknown_persona`, and a file canopy would not put in a prompt `bad_persona`.
    """
    ref = ticket_ref(key, "persona")
    with backend.open() as ctx:
        try:
            now = personas.choose(ctx.conn, ctx.config, ref.id, body.agent, body.persona, channel=WEB)
        except conversation.Refused as r:
            raise RefusedError(r) from None
    _log.info(
        "persona chosen" if body.persona is not None else "persona cleared",
        extra={"ticket": ref.id, "agent": body.agent, "persona": body.persona, "channel": WEB},
    )
    return views.agent_persona(now)


@router.post(
    "/tickets/{key}/models",
    operation_id="chooseTicketModel",
    summary="Choose a model for one of a ticket's agents",
    responses=REFUSED,
)
def model(key: TicketKey, body: ModelRequest, backend: BackendDep) -> AgentModel:
    """`canopy model KEY MODEL --agent AGENT`, or with no `model` `--clear` (DESIGN §13).

    It covers every run of that agent for the ticket, from its next, until cleared. A model the runtime does not list,
    or a variant the model does not, is refused `unknown_model`, and a list that cannot be read `model_list_failed`.
    """
    ref = ticket_ref(key, "model")
    with backend.open() as ctx:
        try:
            now = ticket_models.choose(
                ctx.conn,
                ctx.config,
                ref.id,
                body.agent,
                body.model,
                # The backend's list carries the variants whether or not the model names one.
                listing=lambda _variants: backend.model_list_for(ctx, body.model),
                channel=WEB,
                state_dir=ctx.state_dir,
            )
        except conversation.Refused as r:
            raise RefusedError(r) from None
        served = ticket_models.last_served(ctx.conn, ref.id)
    _log.info(
        "model chosen" if body.model is not None else "model cleared",
        extra={"ticket": ref.id, "agent": body.agent, "model": body.model, "channel": WEB},
    )
    return views.agent_model(now, served)


def _read(listed: ModelList) -> Callable[[bool], ModelList]:
    """A choice's `listing` that hands back the list already read for it.

    Returns:
        The listing.
    """
    return lambda _variants: listed
