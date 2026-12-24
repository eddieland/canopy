"""Journal rows as the API's models: attention, the loop's state, runs, tickets and their conversations, decisions.

It also holds what the other views share: a run's models, and the text helpers that lay out what an agent wrote.

Reads only. Every text that came from an agent or the tracker stays untrusted: control characters are dropped from
message bodies as `canopy show` drops them, run summaries are cut but keep their line breaks, and the UI renders all of
it as text.
"""

from __future__ import annotations

import functools
import json
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Final, Protocol, assert_never

from canopy.core import (
    agent_models,
    cards,
    contract,
    conversation,
    db,
    epics,
    hides,
    items,
    notice,
    passed_reviews,
    pause,
    personas,
    plans,
    records,
    run_models,
    ticket_models,
)
from canopy.core import spend as spending
from canopy.core.items import fingerprint, grouped
from canopy.core.vocab import ModelsRead, ReviewRunStatus, RunKind, RunStatus
from canopy.runs import attachments, drafts, follow_ups, worker
from canopy.runs import changes as changes_kept
from canopy.serve import change_views, checklist_views, desk_views, draft_views, feedback_plan_views, memory_views
from canopy.serve.schema import (
    Attachment,
    AttachmentLimits,
    Attachments,
    AttentionItem,
    Capacity,
    CardStep,
    ChecklistAnswer,
    ChecklistStretch,
    Comment,
    CostTotal,
    Decision,
    FeedbackPlanWritten,
    Limit,
    LoopState,
    Message,
    MessageKind,
    MessageSource,
    ModelCost,
    ModelsServed,
    NoticeChannel,
    Pause,
    PauseChannel,
    ReviewDiff,
    Run,
    RunActivity,
    RunCard,
    RunCardQuestion,
    RunCardStep,
    RunChange,
    RunRange,
    RunsSince,
    RunState,
    RunWorktree,
    ServedModel,
    StartStatus,
    TicketSummary,
    WorkerNotice,
)
from canopy.serve.schema.model import AgentModel, TrialDraw
from canopy.serve.schema.persona import AgentPersona, PersonaChoice
from canopy.serve.schema.spend import SpendModel
from canopy.serve.schema.ticket import (
    HiddenTicket,
    LeftFeedback,
    Piece,
    PieceState,
    TicketDetail,
    TicketForget,
    TicketMembership,
    Unit,
)
from canopy.serve.transcript_views import raw_output, removed_after, session_transcript

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Iterable, Mapping, Sequence
    from datetime import datetime

    from canopy.core.config import Policy
    from canopy.core.context import Context
    from canopy.core.items import Item
    from canopy.serve import backend as served
    from canopy.serve.backend import Backend
    from canopy.serve.schema.transcript import RawOutput, Transcript

#: How many runs that ended the runs list carries, after the running ones.
RECENT_RUNS: Final = 50
#: How many tickets the tickets list carries, by most recent activity.
TICKETS: Final = 200
#: A ticket's page: its latest runs, messages, and decisions.
TICKET_RUNS: Final = 10
TICKET_MESSAGES: Final = 100
TICKET_DECISIONS: Final = 20
#: The most of a run's summary a page is sent: as much as a worker's result may hold, so a page shows it whole and folds
#: it in a list itself. Only a harness note longer than that is cut.
SUMMARY_LENGTH: Final = worker.MAX_TEXT
#: The windows the spend figures and a chore's spend cover: the last day and the last 30.
SPEND_DAY_HOURS: Final = 24
SPEND_MONTH_HOURS: Final = 30 * 24
#: The local days a ticket's worker spend by model covers: the Spend page's longest window, which its line links to.
TICKET_MODEL_DAYS: Final = 30
_CHORE: Final = "chore:"
_PR: Final = "pr:"
#: A one-off task's item (DESIGN §36): no ticket, chore, or PR, but the task's own page.
_TASK: Final = "task:"
#: An epic's item (DESIGN §43): its plan waiting on the operator, read on the epic's plan page.
_EPIC: Final = "epic:"
#: An exploration's item (DESIGN §47): it speaks up, and is read on the exploration's page.
_EXPLORATION: Final = "exploration:"
_SOURCES: Final[dict[str, MessageSource]] = {
    "worker": "worker",
    "operator": "operator",
    "tracker": "tracker",
    "canopy": "canopy",
}
_PAUSE_CHANNELS: Final[dict[str, PauseChannel]] = {"loop": "loop", "cli": "cli", "web": "web"}
_NOTICE_CHANNELS: Final[dict[str, NoticeChannel]] = {"cli": "cli", "web": "web"}
_KINDS: Final[dict[str, MessageKind]] = {
    "report": "report",
    "question": "question",
    "reply": "reply",
    "comment": "comment",
    "note": "note",
}


def attention(backend: Backend, ctx: Context) -> list[AttentionItem]:
    """The attention list, in the order `canopy status` shows it: by ticket (`items.grouped`, DESIGN §14).

    A running run's question names the run (DESIGN §41): its ticket is the run's, or the review's when it has one, and
    it is listed with that ticket's items.

    Returns:
        One item per entry, its subject split into a ticket key, a chore name, a PR, a task's, an epic's, or an
        exploration's id, or a run's or a review's id, with the ticket's title, and its detail without control
        characters.
    """
    items = backend.attention(ctx)
    found: list[AttentionItem] = []
    for item in (i for group in grouped(items, _asking(ctx.conn, items)) for i in group.items):
        key = item.ticket_key
        chore = key.removeprefix(_CHORE) if key is not None and key.startswith(_CHORE) else None
        pr = key.removeprefix(_PR) if key is not None and key.startswith(_PR) else None
        task = int(key.removeprefix(_TASK)) if key is not None and key.startswith(_TASK) else None
        epic = _numbered(key, _EPIC)
        run = _numbered(key, cards.RUN_PREFIX)
        review = _numbered(key, cards.REVIEW_PREFIX)
        exploration = _numbered(key, _EXPLORATION)
        named = (chore, pr, task, epic, exploration, run, review)
        ticket = key if key is not None and all(n is None for n in named) else None
        if run is not None or review is not None:
            ticket = _asked_about(ctx.conn, run, review)
        row = db.get_ticket(ctx.conn, ticket) if ticket is not None else None
        found.append(
            AttentionItem(
                id=fingerprint(item.ticket_key, item.reason, item.repo),
                subject=item.subject,
                ticket_key=ticket,
                ticket_title=ticket_title(row.title) if row is not None else None,
                chore=chore,
                repo=item.repo,
                reason=item.reason,
                detail=conversation.printable(item.detail),
                since=db.parse_time(item.since),
                finding=item.finding,
                pr=pr,
                task=task,
                epic=epic,
                exploration=exploration,
                run=run,
                review=review,
            ),
        )
    return found


def hidden_tickets(backend: Backend, ctx: Context) -> list[HiddenTicket]:
    """The tickets the operator hid from the attention list, by key (DESIGN §14), as of the backend's clock.

    Returns:
        One per hide that holds, with its ticket's title.
    """
    found: list[HiddenTicket] = []
    for hide in hides.hidden(ctx.conn, backend.clock()):
        row = db.get_ticket(ctx.conn, hide.ticket_key)
        found.append(
            HiddenTicket(
                ticket_key=hide.ticket_key,
                ticket_title=ticket_title(row.title) if row is not None else None,
                hidden_at=db.parse_time(hide.hidden_at),
                until=db.parse_time(hide.until) if hide.until is not None else None,
            ),
        )
    return found


def _numbered(key: str | None, prefix: str) -> int | None:
    """The id an item's key names after `prefix`, as `run:41` names run 41.

    Returns:
        The id; None for a key without the prefix, or one whose rest is no id.
    """
    if key is None or not key.startswith(prefix) or not key.removeprefix(prefix).isdigit():
        return None
    return int(key.removeprefix(prefix))


def _asking(conn: sqlite3.Connection, items: Iterable[Item]) -> dict[str, str]:
    """The ticket each running run's question among `items` is about, by the run or review the item names.

    Returns:
        By `run:41` or `review:5`, its ticket's key; a review of a PR no ticket owns has none.
    """
    found: dict[str, str] = {}
    for item in items:
        run, review = _numbered(item.ticket_key, cards.RUN_PREFIX), _numbered(item.ticket_key, cards.REVIEW_PREFIX)
        if item.ticket_key is None or (run is None and review is None):
            continue
        ticket = _asked_about(conn, run, review)
        if ticket is not None:
            found[item.ticket_key] = ticket
    return found


def _asked_about(conn: sqlite3.Connection, run: int | None, review: int | None) -> str | None:
    """The ticket a running run's question is about: the worker's or planner's run's, or the review's.

    Returns:
        The ticket key; None for a review of a PR no ticket owns, or a run the journal no longer holds.
    """
    if run is not None:
        found = records.select(records.Run).where("id = ?", run).one(conn)
        return found.ticket_key if found is not None else None
    reviewed = records.select(records.ReviewRun).where("id = ?", review).one(conn)
    if reviewed is None:
        return None
    return reviewed.ticket_key or None


def loop_state(ctx: Context) -> LoopState:
    """Whether the operator paused the loop, and how, the notice to workers, memory's tiers, and what may run at once.

    Returns:
        No pause while the loop runs, and no notice without one in force. A pause's channel the schema does not know
        reads as `loop`, and a notice's as `cli`.
    """
    held = pause.paused(ctx.conn)
    paused = None
    if held is not None:
        paused = Pause(since=db.parse_time(held.since), channel=_PAUSE_CHANNELS.get(held.channel, "loop"))
    remembered = memory_views.state(ctx)
    limits = ctx.config.capacity
    capacity = Capacity(workers=limits.max_workers, reviews=limits.max_reviews, chores=limits.max_chores)
    told = notice.current(ctx.conn)
    if told is None:
        return LoopState(capacity=capacity, paused=paused, memory=remembered)
    worker_notice = WorkerNotice(
        text=told.text,
        since=db.parse_time(told.set_at),
        lapses_at=db.parse_time(told.lapses_at),
        channel=_NOTICE_CHANNELS.get(told.channel, "cli"),
    )
    return LoopState(capacity=capacity, paused=paused, notice=worker_notice, memory=remembered)


def run_raw_output(ctx: Context, run_id: int) -> RawOutput | None:
    """The end of a run's log as written, its setup commands' output and its worker's stderr included (DESIGN §22).

    Returns:
        The tail, without control characters, or a `no_output` status when the log is missing or not a regular file;
        None if there is no such run.
    """
    row = db.get_run(ctx.conn, run_id)
    if row is None:
        return None
    log = Path(str(row.log_path))
    return raw_output(log, removed_after(ctx.conn, log, row.ended_at, "run_files_days"))


def run_change_diff(ctx: Context, run_id: int, repo: str) -> ReviewDiff | None:
    """The diff of what run `run_id` changed in `repo`, kept beside its log as it ended (DESIGN §45).

    Returns:
        The diff, within a review's diff's bounds; None if there is no such run, or it kept no diff of `repo` that is
        still there to read.
    """
    row = db.get_run(ctx.conn, run_id)
    if row is None:
        return None
    return change_views.run_diff(ctx.conn, run_id, repo, log_path=str(row.log_path))


def run_detail(ctx: Context, run_id: int) -> Run | None:
    """One run, with the worktrees it leased whatever its status, or None if there is no such run.

    The journal keeps a run's slots once it ends, so an ended run's page still says where it worked.

    Returns:
        The run, the worktrees' paths from the workspace root.
    """
    row = db.get_run(ctx.conn, run_id)
    if row is None:
        return None
    root = ctx.workspace.root
    held = db.all_run_slots(ctx.conn, [run_id])[run_id]
    served = models_served(ctx.conn, "runs", run_id, ended=row.ended_at is not None, session_id=row.session_id)
    wrote = feedback_plan_views.written(ctx, run_id) if row.kind == RunKind.FEEDBACK_PLAN else None
    limit = ctx.config.runtime.worker_timeout_minutes
    worktrees = [run_worktree(s, root) for s in held]
    answers = checklist_views.run_answers(ctx.conn, run_id)
    stretches, left_out = checklist_views.run_stretches(
        ctx.conn,
        run_id,
        log_path=str(row.log_path),
        ended_at=row.ended_at,
    )
    changed = change_views.run_changes_of(
        ctx.conn,
        run_id,
        log_path=str(row.log_path),
        ended_at=row.ended_at,
        prs={u.repo: u.pr_url for u in db.units(ctx.conn, str(row.ticket_key)) if u.repo and u.pr_url},
    )
    return run(
        row,
        root,
        worktrees,
        served,
        wrote,
        checklist=answers,
        stretches=stretches,
        stretches_left_out=left_out,
        changes=changed,
        timeout_minutes=limit,
    )


def models_served(
    conn: sqlite3.Connection,
    table: run_models.RunTable,
    run_id: int,
    *,
    ended: bool,
    session_id: str | None,
) -> ModelsServed:
    """Which models served a run, as canopy last read them from its session (DESIGN §13, Each agent's model).

    Returns:
        The models when its session was read, else why there are none to show yet, or ever.
    """
    read = run_models.reads_of(conn, table, [run_id]).get(run_id)
    return _served(read, run_models.of_run(conn, table, run_id), ended=ended, session_id=session_id)


def run_transcript(ctx: Context, run_id: int) -> Transcript | None:
    """A run's session in its log, or None if there is no such run.

    Returns:
        The transcript, its status saying whether the run recorded a session and whether its log could be read.
    """
    row = db.get_run(ctx.conn, run_id)
    if row is None:
        return None
    log = Path(str(row.log_path))
    removed = removed_after(ctx.conn, log, row.ended_at, "run_files_days")
    return session_transcript(
        log,
        row.session_id,
        removed,
        run_models.replies_of(ctx.conn, "runs", run_id),
        version=ctx.config.runtime.version,
    )


def decision(row: records.Decision) -> Decision:
    """One decision, named as `canopy decisions` names it, its rationale with its line breaks.

    Returns:
        The decision, its subject `chore:NAME` for a chore, `pr:URL` for a PR with no ticket, else the ticket's.
    """
    if row.chore is not None:
        subject = f"{_CHORE}{row.chore}"
    elif row.ticket_key is None and row.pr is not None:
        subject = f"{_PR}{row.pr}"
    else:
        subject = items.subject(row.ticket_key, row.repo)
    return Decision(
        id=row.id,
        tick_id=row.tick_id,
        at=db.parse_time(row.created_at),
        subject=subject,
        ticket_key=row.ticket_key,
        repo=row.repo,
        chore=row.chore,
        pr=row.pr,
        action=row.action,
        rationale=lines(row.rationale),
        decider=row.decider.value if row.decider is not None else None,
    )


def runs(ctx: Context) -> list[Run]:
    """Running runs, oldest first, then the ones that ended most recently, the one that ended last first.

    Returns:
        The running runs with the worktrees they hold, then at most `RECENT_RUNS` that ended.
    """
    running = db.running_runs(ctx.conn, "runs")
    recent = db.recent_runs(ctx.conn, RECENT_RUNS)
    slots = db.all_run_slots(ctx.conn, [int(r.id) for r in running])
    root = ctx.workspace.root
    running_models = ModelsServed(status="running")
    limit = ctx.config.runtime.worker_timeout_minutes
    return [
        *(
            run(
                r,
                root,
                [run_worktree(s, root) for s in slots[int(r.id)]],
                running_models,
                timeout_minutes=limit,
            )
            for r in running
        ),
        *(run(r, root, models=m) for r, m in zip(recent, runs_served(ctx.conn, recent), strict=True)),
    ]


class SessionRow(Protocol):
    """A row of the `runs` table, whole or some of its columns, by what tells whether its session has been read."""

    @property
    def id(self) -> int:
        """The run's id."""
        ...

    @property
    def ended_at(self) -> str | None:
        """When it ended, None while it runs."""
        ...

    @property
    def session_id(self) -> str | None:
        """The runtime's session, None for a run that made none."""
        ...


def runs_served(conn: sqlite3.Connection, rows: Sequence[SessionRow]) -> list[ModelsServed]:
    """Which models served each of the `runs` table's `rows`, as `models_served` says for one, in one read.

    Returns:
        Each row's models, in the order of `rows`.
    """
    ids = [int(r.id) for r in rows]
    reads, models = run_models.reads_of(conn, "runs", ids), run_models.of_runs(conn, "runs", ids)
    return [
        _served(reads.get(i), models[i], ended=r.ended_at is not None, session_id=r.session_id)
        for i, r in zip(ids, rows, strict=True)
    ]


def runs_since(ctx: Context, since: datetime) -> RunsSince:
    """What the runs did since `since`: how many ended, and how many PRs they opened.

    A PR counts as opened when a run that ended since names it and no run that ended before does, so a resume naming
    its ticket's PR again opens nothing.

    Returns:
        The counts, from every run the journal holds, not only the recent ones the runs list carries.
    """
    cut = db.format_time(since)
    ended = 0
    named_before: set[str] = set()
    named_since: set[str] = set()
    for row in db.ended_run_results(ctx.conn):
        prs = contract.stored_prs(contract.stored_object(row.result_json))
        if str(row.ended_at) >= cut:
            ended += 1
            named_since.update(prs)
        else:
            named_before.update(prs)
    return RunsSince(ended=ended, prs_opened=len(named_since - named_before))


def shown_path(path: str, root: Path) -> str:
    """A worktree's path as a page shows it: from the workspace root when under it, else whole.

    A workspace's pool paths then read as `.treehouse/web-3f9c2a1b/1/web`.

    Returns:
        `path` relative to `root`, or unchanged when it is outside it.
    """
    found = Path(path)
    return str(found.relative_to(root)) if found.is_relative_to(root) else path


def run_worktree(slot: records.RunSlot, root: Path) -> RunWorktree:
    """A slot a run leased, as the API sends it: its repository, its path as a page shows it, and its whole path.

    Returns:
        The worktree, named for its directory when the slot names no repository, as one from before canopy kept it.
    """
    return RunWorktree(
        repo=slot.repo or Path(slot.slot_path).name,
        path=shown_path(slot.slot_path, root),
        absolute=slot.slot_path,
    )


def run(
    row: db.ShownRun,
    root: Path,
    worktrees: list[RunWorktree] | None = None,
    models: ModelsServed | None = None,
    feedback_plan: FeedbackPlanWritten | None = None,
    *,
    checklist: Sequence[ChecklistAnswer] = (),
    stretches: Sequence[ChecklistStretch] = (),
    stretches_left_out: int = 0,
    changes: Sequence[RunChange] = (),
    ranges: Sequence[RunRange] = (),
    timeout_minutes: int | None = None,
) -> Run:
    """One run's row, with the `worktrees` it leased, its paths from the workspace `root`.

    On the run's own page it carries `models`, the models that served it, for a `feedback-plan` run `feedback_plan`,
    the plan it wrote, `checklist`, what it answered of its repositories' lists, and `stretches`, what it pushed after
    being shown them, with how many more it pushed, `stretches_left_out`, and `changes`, what it changed in each
    repository with the files it touched; in its ticket's runs list, `ranges`, the commits and their size alone.
    `timeout_minutes`, a worker's time limit, says when a step in its progress is stuck; with None, none is.

    Returns:
        The run as the API sends it. A status it does not know reads as `failed`.
    """
    result = contract.stored_object(row.result_json)
    status = str(row.status)
    return Run(
        id=int(row.id),
        ticket_key=str(row.ticket_key),
        ticket_title=ticket_title(row.ticket_title),
        kind=str(row.kind),
        reasons=list(db.reasons_in(row)),
        status=status,
        state=run_state(status),
        private=bool(row.private),
        ticket_stopped=bool(row.ticket_stopped),
        branch=str(row.branch) or None,
        started_at=db.parse_time(str(row.started_at)),
        ended_at=db.parse_time(str(row.ended_at)) if row.ended_at else None,
        summary=said(row),
        prs=contract.stored_prs(result),
        session_id=str(row.session_id) if row.session_id else None,
        cost_usd=float(row.cost_usd) if row.cost_usd is not None else None,
        new_tokens=new_tokens(row),
        peak_context=int(row.tokens_peak_context) if row.tokens_peak_context is not None else None,
        worktrees=worktrees or [],
        log_path=shown_path(str(row.log_path), root),
        activity=activity(row) if status == "running" else None,
        card=card(row, running=status == "running", timeout_minutes=timeout_minutes),
        persona=str(row.persona) if row.persona is not None else None,
        persona_digest=str(row.persona_digest) if row.persona_digest is not None else None,
        model=str(row.model) if row.model is not None else None,
        models=models,
        feedback_plan=feedback_plan,
        checklist=list(checklist),
        checklist_stretches=list(stretches),
        checklist_stretches_left_out=stretches_left_out,
        changes=list(changes),
        ranges=list(ranges),
        records_changes=row.ended_at is not None and changes_kept.recorded(str(row.kind)),
    )


def card(row: records.Row, *, running: bool, timeout_minutes: int | None) -> RunCard | None:
    """A run's, a review run's, or a task run's progress as the API sends it (DESIGN §41), or None when it wrote none.

    `timeout_minutes`, the run's time limit, says when a working step is stuck; with None, none is.

    Returns:
        The progress, with how old its update is, and while the run runs whether and when it goes stale, and when
        each working step is stuck: a page judges the time.
    """
    standing = cards.of(row)
    found = standing.card
    if found is None or standing.at is None:
        return None
    return RunCard(
        summary=found.summary,
        now=found.now,
        done=[CardStep(step=d.step, proof=d.proof) for d in found.done],
        next=list(found.next),
        stuck=found.stuck,
        at=standing.at,
        calls_since=standing.calls_since,
        stale=running and standing.calls_since >= cards.STALE_CALLS,
        stale_at=standing.at + timedelta(minutes=cards.STALE_MINUTES) if running else None,
        steps=[
            RunCardStep(
                title=s.title,
                status=s.status,
                stage=s.stage,
                stuck_at=cards.stuck_at(standing, s.title, timeout_minutes)
                if running and timeout_minutes is not None
                else None,
            )
            for s in found.steps
        ],
        percent=cards.percent(found),
        stage=cards.working_stage(found),
        question=_question(standing),
    )


def _question(standing: cards.Standing) -> RunCardQuestion | None:
    """The question a run's progress asks, as the API sends it, with the operator's answer.

    Returns:
        The question; None when it asks none.
    """
    question = standing.card.question if standing.card is not None else None
    if question is None or standing.asked_at is None:
        return None
    return RunCardQuestion(
        ask=question.ask,
        options=list(question.options),
        recommend=question.recommend,
        asked_at=standing.asked_at,
        answer=standing.answer,
        answered_at=standing.answered_at,
    )


def _served(
    read: records.RunModelRead | None,
    models: Sequence[records.RunModel],
    *,
    ended: bool,
    session_id: str | None,
) -> ModelsServed:
    """What a run's last read of its session for its models, `read`, and the `models` it found, show (DESIGN §13).

    Returns:
        The models when the read found them, else why there are none to show yet, or ever.
    """
    if read is None and not ended:
        return ModelsServed(status="running")
    if models:
        # Shown whatever the last read: a read again keeps them while it is due, fails, or finds the session gone.
        return ModelsServed(
            status="found",
            models=[ServedModel(model=m.model, replies=m.replies, cost_usd=m.cost_usd) for m in models],
        )
    if read is None:
        return ModelsServed(status="unread" if session_id else "no_session")
    match read.status:
        case ModelsRead.FOUND:
            return ModelsServed(status="found")
        case ModelsRead.MISSING:
            return ModelsServed(status="missing")
        case ModelsRead.FAILED:
            return ModelsServed(status="failed", error=read.error)
        case _:
            assert_never(read.status)


def activity(row: records.Run | records.Tick) -> RunActivity | None:
    """A run's or a tick's latest tool call, as the API sends it (DESIGN §8).

    Returns:
        The call; None before the first.
    """
    tool, at = row.activity_tool, row.activity_at
    if tool is None or at is None:
        return None
    return RunActivity(tool=str(tool), did=str(row.activity or ""), at=db.parse_time(str(at)))


def run_state(status: str) -> RunState:
    """What the web UI colors a run that has `status` as (DESIGN §22).

    Returns:
        The run's state. A status canopy does not know reads as `failed`.
    """
    try:
        known = RunStatus(status)
    except ValueError:
        return "failed"
    match known:
        case RunStatus.RUNNING:
            return "running"
        case RunStatus.BLOCKED:
            return "blocked"
        case RunStatus.DONE:
            return "done"
        case RunStatus.STOPPED:
            return "stopped"
        case RunStatus.FAILED | RunStatus.UNKNOWN | RunStatus.UNPUSHED | RunStatus.CRASHED | RunStatus.TIMEOUT:
            return "failed"
        case _:
            assert_never(known)


def review_state(status: ReviewRunStatus) -> RunState:
    """What the web UI colors a review run that has `status` as, a revision of a review's draft among them.

    Returns:
        The run's state: every ending but `done` is failed.
    """
    match status:
        case ReviewRunStatus.RUNNING:
            return "running"
        case ReviewRunStatus.DONE:
            return "done"
        case ReviewRunStatus.FAILED | ReviewRunStatus.UNKNOWN | ReviewRunStatus.TIMEOUT | ReviewRunStatus.CRASHED:
            return "failed"
        case _:
            assert_never(status)


def new_tokens(
    row: records.Run | records.ChoreRun | records.ReviewRun | records.TaskRun | records.Tick,
) -> int | None:
    """A run's, a chore run's, or a tick's tokens, every kind but cache reads; None when the runtime reported none.

    Cache reads are left out: each model call reads again what the calls before it were sent, so their sum grows with
    the number of calls. The peak context says how large that grew.

    Returns:
        The sum of the counts the runtime reported, a missing one counting as none.
    """
    found = [row.tokens_input, row.tokens_output, row.tokens_reasoning, row.tokens_cache_write]
    return sum(int(t) for t in found if t is not None) if any(t is not None for t in found) else None


def said(row: records.Run | records.ChoreRun | records.EpicRun | records.TaskRun) -> str | None:
    """What a run's or a chore run's result says, the harness's note first, with its line breaks, and cut.

    Returns:
        At most `SUMMARY_LENGTH` characters, or None when the result says nothing.
    """
    note = contract.stored_note(contract.stored_object(row.result_json))
    return lines(note)[:SUMMARY_LENGTH].rstrip() or None


def lines(text: str) -> str:
    """Agent-written text as a page lays it out: control characters dropped, line breaks kept, trailing space cut.

    Returns:
        The text, without blank lines at its start or end.
    """
    return "\n".join(line.rstrip() for line in conversation.printable(text).splitlines()).strip("\n")


def ticket_title(value: object) -> str | None:
    """A ticket's title on one line. The `ticket-set` tool stored it so; this keeps a page from relying on that.

    Returns:
        The title, its whitespace collapsed and control characters dropped, or None when it is missing or empty.
    """
    return " ".join(conversation.printable(str(value)).split()) or None if value else None


def tickets(ctx: Context) -> list[TicketSummary]:
    """The journal's tickets, most recent activity first.

    Returns:
        At most `TICKETS` tickets, as the tickets list shows them.
    """
    return [summary(ctx, row) for row in db.recent_tickets(ctx.conn, TICKETS)]


def summary(ctx: Context, row: db.ActiveTicket) -> TicketSummary:
    """A ticket row, with `active_at` as `db.recent_tickets` adds it, as the tickets list shows it.

    Returns:
        The ticket, with whether it was started privately, the question it awaits, its running run, if any, and
        whether its plan or its feedback plan waits on the operator.
    """
    conn = ctx.conn
    key = str(row.key)
    record = conversation.start_of(conn, key)
    status: StartStatus | None = None
    if record is not None:
        status = "started" if conversation.is_started(record) else "stopped"
    # A public ticket's questions are on the tracker, but for a planner's, which canopy holds (DESIGN §25).
    waiting = conversation.latest_question(conn, key) if status == "started" else None
    if record is None:
        waiting = plans.question(conn, key)
    running = db.running_run_of(conn, key)
    ticket = db.get_ticket(conn, key)
    return TicketSummary(
        key=key,
        title=ticket_title(row.title),
        private=record is not None,
        start=status,
        phase=str(row.phase) if row.phase else None,
        last_decision=db.last_decision_of(conn, key),
        done=bool(row.done),
        branch=str(row.branch) if row.branch else None,
        active_at=db.parse_time(str(row.active_at)),
        latest_message_id=db.latest_message_of(conn, conversation.TICKET, key),
        awaiting=waiting.id if waiting is not None else None,
        running_run=running.id if running is not None else None,
        plan_waits=ticket is not None and plans.waits(conn, ticket),
        feedback_plan=feedback_plan_views.waiting(ctx, key),
    )


def ticket(backend: Backend, ctx: Context, key: str) -> TicketDetail | None:
    """One ticket, as `canopy show` prints it, or None if the journal has no record of it.

    Returns:
        The ticket, its units, its limits, and its latest runs, messages, and decisions.
    """
    rows = db.recent_tickets(ctx.conn, 1, key=key)
    if not rows:
        return None
    [row] = rows
    ran = db.runs_of(ctx.conn, key, TICKET_RUNS)
    ranges = change_views.ranges_of(ctx.conn, [int(r.id) for r in ran])
    served = ticket_models.last_served(ctx.conn, key)
    units = [
        Unit(
            repo=str(u.repo) if u.repo else None,
            pr_url=str(u.pr_url) if u.pr_url else None,
            phase=str(u.phase) if u.phase else None,
        )
        for u in db.units(ctx.conn, key)
    ]
    reviews = [
        (u.repo, found)
        for u in units
        if u.pr_url is not None and (found := backend.review_limit(ctx, u.pr_url)) is not None
    ]
    return TicketDetail(
        ticket=summary(ctx, row),
        units=units,
        limits=[limit(found) for found in backend.limits(ctx, key)]
        + [limit(found, repo=repo) for repo, found in reviews],
        runs=[
            run(
                r,
                ctx.workspace.root,
                models=m,
                ranges=ranges.get(int(r.id), ()),
                timeout_minutes=ctx.config.runtime.worker_timeout_minutes,
            )
            for r, m in zip(ran, runs_served(ctx.conn, ran), strict=True)
        ],
        messages=[message(m) for m in db.messages_of(ctx.conn, conversation.TICKET, key, TICKET_MESSAGES)],
        forgets=[forget(f) for f in db.forgets_of(ctx.conn, key)],
        decisions=[decision(d) for d in db.decisions_about(ctx.conn, key, TICKET_DECISIONS)],
        cost=_ticket_cost(ctx.conn, key),
        drafts=draft_views.of_ticket(ctx.conn, key),
        personas=[agent_persona(n) for n in personas.next_for(ctx.conn, ctx.config, key)],
        persona_names=[p.name for p in personas.listed(ctx.config)],
        models=[agent_model(n, served) for n in ticket_models.next_for(ctx.conn, ctx.config, key, ctx.state_dir)],
        worker_models=_worker_models(backend, ctx, key),
        attachments=attachments_of(ctx, conversation.Ref(conversation.TICKET, key)),
        left_feedback=[left_feedback(p) for p in _left(ctx, key)],
        desk=desk_views.ticket_desk(backend, ctx, key),
        membership=membership(ctx, key),
        pieces=[piece(p) for p in follow_ups.pieces(ctx.conn, key)],
    )


def piece(found: follow_ups.Fate) -> Piece:
    """A piece of a ticket's split, as the API sends it: closed once seen closed, else started or not (ROADMAP M74).

    Returns:
        It, by key, with its repository and where it stands.
    """
    state: PieceState = "closed" if found.closed_at is not None else "started" if found.started else "not_started"
    closed_as = found.closed_as.value if found.closed_as is not None else None
    return Piece(key=found.key, repo=found.repo, state=state, closed_as=closed_as)


def membership(ctx: Context, key: str) -> TicketMembership | None:
    """The epic ticket `key` is a member of, and the entries it fulfils, as its planner meets them (DESIGN §43).

    An entry a later approved plan dropped is set apart, as the epic's page sets it; while no approved plan can be
    read, every entry it was registered against stands.

    Returns:
        The membership, or None for a ticket of no epic.
    """
    member = epics.membership(ctx.conn, key)
    if member is None:
        return None
    found = epics.member_epic(ctx.conn, ctx.state_dir, key)
    if found is not None and found.epic_id != member.epic_id:
        # It reads the membership again: one the operator replaced between the two reads is not mixed with this one.
        found = None
    return TicketMembership(
        epic_id=member.epic_id,
        entries=list(found.entries) if found is not None else epics.entries_of(ctx.conn, member.id),
        dropped=list(found.dropped) if found is not None else [],
        added_at=db.parse_time(member.added_at),
    )


def left_feedback(item: passed_reviews.Left) -> LeftFeedback:
    """Feedback a ticket left with no worker, as the API sends it.

    Returns:
        It, with why it was left and the tick that left it.
    """
    return LeftFeedback(
        number=item.number,
        repo=item.repo,
        pr_url=item.pr_url,
        item=item.item.value,
        id=item.id,
        author=item.author,
        path=item.path,
        line=item.line,
        url=item.url,
        body=item.body,
        reason=item.reason.value,
        decider=item.decider.value,
        tick_id=item.tick_id,
    )


def _left(ctx: Context, key: str) -> list[passed_reviews.Left]:
    """The feedback on ticket `key`'s PRs left with no worker, as `canopy show` lists it.

    Returns:
        Each item still left, oldest first.
    """
    sent_by = functools.partial(drafts.sent_by_pr, ctx.conn)
    return passed_reviews.left(ctx.conn, ctx.config.trust, sent_by, [key]).get(key, [])


def attachments_of(ctx: Context, ref: conversation.Ref) -> Attachments:
    """A ticket's, a task's, or an epic's attachments, as `canopy show` lists them, with their limits (§22).

    Returns:
        Each attachment it holds, and `policy`'s limits.
    """
    limits = attachment_limits(ctx.config.policy)
    return Attachments(items=[attachment(a) for a in attachments.of(ctx.conn, ref)], **limits.model_dump())


def attachment_limits(policy: Policy) -> AttachmentLimits:
    """The limits `policy` holds each ticket's, task's, or epic's attachments to, in files and bytes (§22).

    Returns:
        How many one subject may hold, and how many bytes one and all of them may.
    """
    limits = attachments.Limits.from_policy(policy)
    return AttachmentLimits(
        max_files=limits.files,
        max_file_bytes=limits.file_bytes,
        max_total_bytes=limits.total_bytes,
    )


def attachment(row: records.Attachment) -> Attachment:
    """One attachment, as the API sends it.

    Returns:
        Its name, size, channel, and when it was attached.
    """
    return Attachment(name=row.name, size=row.size, channel=row.channel, added_at=db.parse_time(row.added_at))


def agent_persona(found: personas.Next) -> AgentPersona:
    """The persona one of a ticket's agents writes in at its next run, as the API sends it.

    Returns:
        The agent, its persona, where that comes from, the persona of its next run alone, if one is chosen, and why
        its run would refuse the one it gets, if it would.
    """
    return AgentPersona(
        agent=found.agent,
        persona=found.name,
        source=found.source,
        error=found.error,
        once=found.once,
        several=list(found.several),
    )


def agent_model(found: ticket_models.Next, served: Mapping[ticket_models.Agent, str] | None = None) -> AgentModel:
    """The model one of a ticket's agents runs on at its next run, as the API sends it.

    Args:
        found: The agent's next model, and where it comes from.
        served: The model that served each agent's latest read run for the ticket (`ticket_models.last_served`); None
            when it is not wanted, which sends none.

    Returns:
        The agent, its model, or None for the runtime's default, where that comes from, the model's variant, the
        model that last served it, and the ticket's draw into a workers' trial.
    """
    variant = agent_models.parse(found.model).variant if found.model is not None else None
    return AgentModel(
        agent=found.agent,
        model=found.model,
        source=found.source,
        variant=variant,
        dropped_variant=found.dropped_variant,
        rule=found.rule,
        last_served=served.get(found.agent) if served is not None else None,
        trial=TrialDraw(arm=found.trial.arm, until=found.trial.until) if found.trial is not None else None,
    )


def persona_choice(found: personas.Listed) -> PersonaChoice:
    """A persona a run could get, as the API sends it, its error worded as `canopy personas` words it.

    Returns:
        Its name, whether it is the operator's, the agents it is the default for, why a run would refuse it, and
        its description.
    """
    return PersonaChoice(
        name=found.name,
        yours=found.yours,
        defaults=list(found.defaults),
        error=found.error,
        description=found.description,
    )


def forget(found: records.Forget) -> TicketForget:
    """One forget of a ticket, as the API sends it.

    Returns:
        The forget, its PRs decoded from the journal's JSON.
    """
    return TicketForget(
        at=db.parse_time(found.at),
        channel=found.channel,
        run_id=found.run_id,
        message_id=found.message_id,
        branch=found.branch,
        prs=json.loads(found.prs) if found.prs is not None else None,
    )


def _ticket_cost(conn: sqlite3.Connection, key: str) -> CostTotal:
    row = db.ticket_cost(conn, key)
    cost = row.cost_usd
    return CostTotal(
        runs=int(row.runs),
        reviews=int(row.reviews),
        priced=int(row.priced),
        cost_usd=float(cost) if cost is not None else None,
        models=[ModelCost(model=m.model, runs=m.runs, cost_usd=m.cost_usd) for m in run_models.of_ticket(conn, key)],
        unread_cost_usd=run_models.unread_of_ticket(conn, key),
    )


def spend_model(found: spending.ModelSpend) -> SpendModel:
    """What one kind's runs spent on one model, as the API sends it.

    Returns:
        The row, with the workspace's beside it when it is a ticket's.
    """
    return SpendModel(
        kind=found.kind,
        model=found.model,
        runs=found.runs,
        replies=found.replies,
        cost_usd=found.cost_usd,
        ended=found.ended,
        failed=found.failed,
        workspace_runs=found.workspace_runs,
        workspace_cost_usd=found.workspace_cost_usd,
        asked=found.asked,
        unread=found.unread,
    )


# A ticket's worker runs by model over the Spend page's longest window, by the backend's clock, as its By model reads
# them for the ticket.
def _worker_models(backend: Backend, ctx: Context, key: str) -> list[SpendModel]:
    start, end = spending.window(backend.clock(), TICKET_MODEL_DAYS)
    since, until = db.format_time(start), db.format_time(end)
    return [spend_model(m) for m in spending.models(ctx.conn, since, until, ticket=key, kind="workers")]


def limit(found: served.Limit, *, repo: str | None = None) -> Limit:
    """A limit the backend found, as the API sends it; `repo` names the unit whose PR a review limit is on.

    Returns:
        The limit, its repository `repo` when the backend's names none.
    """
    return Limit.model_validate(
        {
            "kind": found.kind,
            "repo": found.repo or repo,
            "pr_url": found.pr_url,
            "runs": found.runs,
            "granted": found.granted,
            "limit": found.limit,
        },
    )


def message(row: records.Message) -> Message:
    """One message, its body without control characters.

    Returns:
        The message as the API sends it, with the tracker comment it came from, if any, and for one sent to a running
        run, that run, when canopy wrote it where the run's agent reads it, and when the agent fetched it (DESIGN §44).
        A source or kind the schema does not know reads as a tracker comment.
    """
    comment = None
    if row.comment_id is not None:
        comment = Comment(
            id=row.comment_id,
            author=str(row.author),
            at=str(row.commented_at),
            truncated=row.truncated,
        )
    return Message(
        id=row.id,
        at=db.parse_time(row.at),
        # Anything the schema does not know is shown as the least trusted: a tracker comment.
        source=_SOURCES.get(row.source, "tracker"),
        kind=_KINDS.get(row.kind, "comment"),
        channel=row.channel,
        run_id=row.run_id,
        task_run_id=row.task_run_id,
        answers=row.answers,
        body=conversation.printable(row.body),
        comment=comment,
        to_run=row.to_run_id,
        delivered_at=db.parse_time(row.delivered_at) if row.delivered_at else None,
        fetched_at=db.parse_time(row.fetched_at) if row.fetched_at else None,
    )
