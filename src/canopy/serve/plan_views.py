"""A ticket's plans as the API sends them (DESIGN §25): the newest, the earlier ones, and the comments.

A plan's text is read from its file every time, bounded and never through a link, as `canopy show` reads it; the
journal holds only its status and hashes. The text is model-written, and the UI draws it in the plan editor, which keeps
HTML and images as characters (D113).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from canopy.core import (
    conversation,
    db,
    epic_changes,
    epics,
    personas,
    plan_export,
    plan_lengths,
    plan_metrics,
    plan_threads,
    plans,
    records,
)
from canopy.core.vocab import PlanStatus, RunKind
from canopy.serve.schema.persona import RunPersona
from canopy.serve.schema.plan import (
    FollowedEpicPlan,
    PlanFile,
    PlanReplyView,
    PlanSummary,
    PlanThreadView,
    TicketPlans,
)

if TYPE_CHECKING:
    import sqlite3

    from canopy.core.context import Context


def ticket_plans(ctx: Context, key: str) -> TicketPlans | None:
    """The ticket's plans, or None if the journal has no record of the ticket.

    Returns:
        Whether it needs a plan and why, the plan run writing one now, when the operator asked for changes no planner
        has read, the newest plan as its file stands, every plan, and the operator's comments.
    """
    ticket = db.get_ticket(ctx.conn, key)
    if ticket is None:
        return None
    found = plans.history(ctx.conn, key)
    running = db.running_run_of(ctx.conn, key)
    planning = running.id if running is not None and running.kind == RunKind.PLAN else None
    asked = plans.changes_asked(ctx.conn, ticket)
    measured = plan_lengths.read(ctx.conn, ctx.state_dir, found)
    return TicketPlans(
        needed=epics.plan_needed(ctx.conn, ctx.state_dir, ctx.config.policy, key, ticket.plan_setting),
        trivial=epics.trivial(ctx.conn, ctx.state_dir, key, ctx.config.policy.planner_may_approve),
        setting=ticket.plan_setting.value if ticket.plan_setting is not None else None,
        policy=ctx.config.policy.plan,
        planning=planning,
        changes_asked=db.parse_time(asked) if asked is not None else None,
        newest=plan_file(ctx, found[-1]) if found else None,
        plans=[plan_summary(ctx.conn, p, measured.get(p.id)) for p in found],
        threads=[thread_view(t) for t in plan_threads.threads(ctx.conn, key)],
    )


def plan_file(ctx: Context, plan: records.Plan) -> PlanFile:
    """A plan as its file stands now.

    Returns:
        The plan, the persona its planner wrote in, its path, its text or why it is not a plan any more, its hash,
        whether it was edited, what of its ticket's text changed since its approval, and the pieces its split lists.
    """
    path = plans.path_for(ctx.state_dir, plan.ticket_key, plan.run_id)
    reading = plans.read(path)
    title = db.ticket_titles(ctx.conn, [plan.ticket_key]).get(plan.ticket_key)
    measured = plan_lengths.read(ctx.conn, ctx.state_dir, [plan]).get(plan.id)
    # Counted from the file as it stands, as approving its split counts them (`plans.approve`).
    pieces = plan_metrics.split_pieces(reading.text) if reading.text is not None else 0
    public = conversation.start_of(ctx.conn, plan.ticket_key) is None
    return PlanFile(
        plan=plan_summary(ctx.conn, plan, measured),
        persona=run_persona(ctx, plan.run_id),
        path=str(path),
        archive_name=plan_export.name("plan", plan, reading.text or "", ticket_title=title),
        text=reading.text,
        problem=reading.problem,
        sha256=reading.sha256,
        edited=reading.sha256 != plan.sha256,
        changed_since_approval=plan.status is PlanStatus.APPROVED and reading.sha256 != plan.approved_sha256,
        ticket_changed=plans.ticket_changed(ctx.conn, plan),
        epic_changed=_held_by_epic(ctx.conn, plan),
        split_pieces=pieces,
        split_approvable=public and pieces >= plans.MIN_PIECES,
    )


def run_persona(ctx: Context, run_id: int) -> RunPersona | None:
    """The persona run `run_id` wrote in, with the instructions it read (DESIGN §31).

    The journal keeps a persona's text once per digest, from the run that first carried it. A run from before canopy
    kept texts has its persona's file read instead, but only while the file's digest is still the run's: a text the run
    never read is not shown as its.

    Returns:
        The persona, or None for a run from before canopy recorded one.
    """
    run = records.select(records.Run).where("id = ?", run_id).one(ctx.conn)
    if run is None or run.persona is None or run.persona_digest is None:
        return None
    kept = db.persona_text(ctx.conn, run.persona_digest)
    if kept is not None:
        return RunPersona(name=run.persona, digest=run.persona_digest, text=kept)
    try:
        now = personas.load(ctx.config, run.persona)
    except personas.PersonaError as e:
        return RunPersona(name=run.persona, digest=run.persona_digest, problem=f"canopy kept no text, and {e.reason}")
    if now.digest != run.persona_digest:
        return RunPersona(
            name=run.persona,
            digest=run.persona_digest,
            problem="canopy kept no text, and its file has been edited since the run read it",
        )
    return RunPersona(name=run.persona, digest=run.persona_digest, text=now.text)


def plan_summary(
    conn: sqlite3.Connection,
    plan: records.Plan,
    measured: plan_metrics.Metrics | None,
) -> PlanSummary:
    """A plan's status and approval, and the epic plan it was written against, never its text.

    `measured` is its measurements, from which it is marked large; None when it could not be measured.

    Returns:
        The plan, as the API sends it.
    """
    return PlanSummary(
        id=plan.id,
        run_id=plan.run_id,
        status=plan.status.value,
        created_at=db.parse_time(plan.created_at),
        approved_at=db.parse_time(plan.approved_at) if plan.approved_at is not None else None,
        approved_channel=plan.approved_channel,
        approved_reason=plan.approved_reason,
        effort=plan.effort.value if plan.effort is not None else None,
        split=plan.split.value if plan.split is not None else None,
        split_reason=plan.split_reason,
        split_approved=plan.approved_split,
        steps=measured.steps if measured is not None else None,
        large=measured is not None and measured.large(),
        epic_plan=followed(conn, plan.epic_plan_id) if plan.epic_plan_id is not None else None,
    )


def followed(conn: sqlite3.Connection, epic_plan_id: int) -> FollowedEpicPlan | None:
    """The approved epic plan a member's plan was written against, and when a newer one was approved, if one was.

    Returns:
        The epic plan, or None should the journal hold no such plan.
    """
    found = records.select(records.EpicPlan).where("id = ?", epic_plan_id).one(conn)
    if found is None:
        return None
    latest = epics.approved_plan(conn, found.epic_id)
    # Approval moves only forward, to a plan written later: the latest, when it is another, is a newer one.
    since = latest.approved_at if latest is not None and latest.id != found.id else None
    return FollowedEpicPlan(
        epic_id=found.epic_id,
        plan_id=found.id,
        sha256=found.approved_sha256,
        approved_at=db.parse_time(found.approved_at) if found.approved_at is not None else None,
        newer_approved_at=db.parse_time(since) if since is not None else None,
    )


def thread_view(found: plan_threads.Thread) -> PlanThreadView:
    """A comment thread on the ticket's plan, with its replies.

    Returns:
        The thread, as the API sends it.
    """
    t = found.thread
    return PlanThreadView(
        id=t.id,
        quote=t.quote,
        prefix=t.prefix,
        suffix=t.suffix,
        body=t.body,
        at=db.parse_time(t.created_at),
        resolved=t.resolved_at is not None,
        read=found.read,
        replies=[PlanReplyView(id=r.id, body=r.body, at=db.parse_time(r.created_at)) for r in found.replies],
    )


def _held_by_epic(conn: sqlite3.Connection, plan: records.Plan) -> list[str]:
    """The ids of its epic's plan that hold the implement `plan` would govern, as the dispatch guard reads them (§43).

    Returns:
        The ids, in the epic plan's order; none for a plan other than the one they hold, or when nothing holds.
    """
    found = epic_changes.held(conn, plan.ticket_key)
    return list(found.ids) if found is not None and found.plan_id == plan.id else []
