"""How the window's plans were approved, and what their PRs needed after (DESIGN §11, §25): the Plans report.

The web UI's Plans page shows it, and `canopy plans` prints it.

Reads only. Over the same window as `canopy spend` and `canopy health` (whole local days, today's so far included): the
ticket plans written in it, each with how it went (approved by its planner, approved by the operator as written or
after a change, replaced by a newer plan, dropped, or still waiting), how long its approval took against its length,
measured from its file as its planner wrote it (`plan_metrics`), and the `resume` runs its ticket needed once it was
approved. Split by the level of `policy.planner_may_approve` its plan run's prompt offered, so a level is judged on
what it let through before the key is loosened (#1872), and a ticket's first plan apart from a replan, one written
after an earlier plan of its ticket: a replan is offered `off` while that plan is current, so it would otherwise be
counted with the first plans written before the key was set (#2505). Where the planner approved any first plan, those
are split again by its planner's effort estimate, since it approves mostly small ones, and a small plan needs fewer
resumes whoever approves it.

A plan is sent back by a comment on it or, more often, by a reply on its ticket, so the two are counted apart: its
comments are those in its plan threads, and its replies the operator's messages on its ticket, but for a verb's
instruction, and its authorized repliers' comments on it, each while the plan waited.

A plan the operator approved as written says little about the plan by itself: whether its PR then needed a `resume`
says more. A ticket's resumes after its approval are its PR's, since a ticket is never planned once it has a branch.
They keep coming until the loop marks the ticket done, so each group also counts them over its done tickets alone.
Feedback plans (DESIGN §32) are the Reviews report's, not here. A plan run from before canopy kept the level it offered
has none, and is counted apart.
"""

from __future__ import annotations

import json
import statistics
from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum
from typing import TYPE_CHECKING, Final

from canopy.core import conversation, db, plan_lengths, plan_metrics, plans, records, spend, sql
from canopy.core.vocab import PlanEffort, PlannerApproval, PlanStatus, ResumeReason, RunKind

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Collection, Iterable, Mapping, Sequence
    from datetime import datetime
    from pathlib import Path

#: The kinds that count as a `resume`: the retired `fix-ci` counts as one with the reason `ci` (DESIGN §8).
RESUMES: Final = (RunKind.RESUME, RunKind.FIX_CI)
#: A page of a plan, in the plan editor's lines (`plan_metrics.Metrics.lines`): about a screen at 1440 pixels tall.
PAGE_LINES: Final = 50
#: Where the length table cuts a plan's length, in lines: under a page, under 2, 4, 6, 8, and 10, and the rest.
LENGTH_BOUNDS: Final = (PAGE_LINES, 2 * PAGE_LINES, 4 * PAGE_LINES, 6 * PAGE_LINES, 8 * PAGE_LINES, 10 * PAGE_LINES)


class Outcome(StrEnum):
    """How a plan went, as the report sorts it."""

    #: The harness approved it on its planner's word that it needs no review.
    PLANNER = "planner"
    #: The operator approved the ticket's first plan as its planner wrote it, with no comment on it in its plan threads.
    #: A reply on its ticket while it waited is counted apart, `PlanRow.replies`: one that sent it back led to a replan.
    AS_WRITTEN = "as_written"
    #: The operator approved it after editing it or commenting on it, or after sending an earlier plan of its ticket
    #: back for a new one.
    REVISED = "revised"
    #: A newer plan of its ticket replaced it before it was approved: sent back.
    REPLACED = "replaced"
    #: Superseded before it was approved with no plan after it: skipped, or forgotten.
    DROPPED = "dropped"
    #: Proposed, waiting on the operator.
    WAITING = "waiting"


#: The outcomes of a plan that was approved, the planner's first.
APPROVED: Final = (Outcome.PLANNER, Outcome.AS_WRITTEN, Outcome.REVISED)
#: The levels in the order the report gives them, `off` to `lenient`, then None, for a plan run that kept none.
LEVELS: Final[Sequence[PlannerApproval | None]] = (*PlannerApproval, None)


@dataclass(frozen=True)
class PlanRow:
    """A ticket plan written in the window, the newest first: how it went, and what its ticket needed after."""

    plan_id: int
    ticket: str
    #: The plan run that wrote it.
    run_id: int
    created_at: str
    #: Its file's size as its planner wrote it, in bytes.
    size: int
    #: How long it is, measured from its file as its planner wrote it; None when that file could not be read.
    metrics: plan_metrics.Metrics | None
    effort: PlanEffort | None
    #: The level its plan run's prompt offered its planner; None for a run from before canopy kept it.
    level: PlannerApproval | None
    outcome: Outcome
    #: When it was approved; None when it was not.
    approved_at: str | None
    #: Whether its file was edited before its approval: the hash approved is not the hash written.
    edited: bool
    #: The operator's comments and replies in its ticket's plan threads between when it was written and when it was
    #: approved, replaced, or now.
    comments: int
    #: Over the same span, the operator's messages on its ticket, but for a verb's instruction, and the comments on it
    #: by an account in `trust.authorized_repliers` that carry none of the workers' marks.
    replies: int
    #: The ticket's plans before it, which it replaced.
    earlier: int
    #: Whether an `implement` followed it.
    implemented: bool
    #: The `resume` runs its ticket started once it was approved, `RESUMES`, and how many named each reason.
    resumes: int
    reasons: Mapping[ResumeReason, int]
    #: Whether the loop has marked its ticket done, so its resumes are all in.
    done: bool
    #: What its own run cost; None when it reported none.
    cost_usd: float | None

    @property
    def replan(self) -> bool:
        """Whether it was written after an earlier plan of its ticket, sent back, dropped, or approved."""
        return self.earlier > 0

    @property
    def to_approve(self) -> timedelta | None:
        """From when it was written to its approval; None when it was not approved."""
        if self.approved_at is None:
            return None
        return db.parse_time(self.approved_at) - db.parse_time(self.created_at)

    def as_json(self) -> dict[str, object]:
        """Return the plan's row as one JSON object.

        Returns:
            Its fields by name, `ticket_key` for its ticket, `level` null where its run kept none, `metrics` null where
            it was not measured, and `hours_to_approve` for `to_approve`, in hours to a hundredth.
        """
        return {
            "plan_id": self.plan_id,
            "ticket_key": self.ticket,
            "run_id": self.run_id,
            "created_at": self.created_at,
            "size": self.size,
            "metrics": None if self.metrics is None else _metrics_json(self.metrics),
            "effort": self.effort,
            "level": self.level,
            "outcome": self.outcome,
            "approved_at": self.approved_at,
            "hours_to_approve": _hours(self.to_approve),
            "edited": self.edited,
            "comments": self.comments,
            "replies": self.replies,
            "earlier": self.earlier,
            "implemented": self.implemented,
            "resumes": self.resumes,
            "reasons": dict(self.reasons),
            "done": self.done,
            "cost_usd": self.cost_usd,
        }


@dataclass(frozen=True)
class Group:
    """The window's approved plans of one level and one outcome, first plans or replans, and what followed them."""

    #: None for the plans whose run kept no level.
    level: PlannerApproval | None
    #: Whether they are replans (`PlanRow.replan`), which the operator approves as `revised`; else first plans.
    replan: bool
    outcome: Outcome
    plans: int
    #: Of those, the ones whose file was edited before approval.
    edited: int
    #: Of those, the ones commented on in their plan threads while they waited (`PlanRow.comments`).
    commented: int
    #: Of those, the ones with a reply on their ticket while they waited (`PlanRow.replies`).
    replied: int
    #: The median of their times to approval.
    median_to_approve: timedelta | None
    #: The medians of their lengths in the plan editor's lines and of their words, of those measured; None with none.
    median_lines: int | None
    median_words: int | None
    #: Those an `implement` followed, and of those, the ones whose ticket needed at least one `resume`, done or not.
    implemented: int
    with_resume: int
    #: Every `resume` after them, their tickets done or not.
    resumes: int
    #: Those whose ticket the loop marked done, so their count is final.
    done: int
    #: Of those done, the ones whose ticket needed at least one `resume`: a final count.
    done_with_resume: int
    #: Every `resume` after those done: a final count.
    done_resumes: int

    def as_json(self) -> dict[str, object]:
        """Return the group's counts and medians as one JSON object.

        Returns:
            Its fields by name, `level` null for the runs that kept none, and `median_hours_to_approve` in hours to a
            hundredth.
        """
        return {
            "level": self.level,
            "replan": self.replan,
            "outcome": self.outcome,
            "plans": self.plans,
            "edited": self.edited,
            "commented": self.commented,
            "replied": self.replied,
            "median_hours_to_approve": _hours(self.median_to_approve),
            "median_lines": self.median_lines,
            "median_words": self.median_words,
            "implemented": self.implemented,
            "with_resume": self.with_resume,
            "resumes": self.resumes,
            "done": self.done,
            "done_with_resume": self.done_with_resume,
            "done_resumes": self.done_resumes,
        }


@dataclass(frozen=True)
class Effort:
    """The window's approved first plans of one level and one effort estimate, by who approved them.

    Only at a level where the planner approved one, so the planner's approvals are set beside the operator's at the
    same effort. The resumes are their done tickets' alone, so each count is final.
    """

    #: None for the plans whose run kept no level.
    level: PlannerApproval | None
    #: None for the plans whose planner gave no estimate.
    effort: PlanEffort | None
    #: True for the planner's approvals; False for the operator's, as written or revised.
    by_planner: bool
    #: How many approved first plans of the level and effort this approver approved.
    plans: int
    #: Of those, the ones whose ticket the loop marked done.
    done: int
    #: Of those done, the ones whose ticket needed at least one `resume`.
    done_with_resume: int
    #: Every `resume` after those done.
    done_resumes: int

    def as_json(self) -> dict[str, object]:
        """Return the split's counts as one JSON object.

        Returns:
            Its fields by name, `level` and `effort` null where there was none.
        """
        return {
            "level": self.level,
            "effort": self.effort,
            "by_planner": self.by_planner,
            "plans": self.plans,
            "done": self.done,
            "done_with_resume": self.done_with_resume,
            "done_resumes": self.done_resumes,
        }


@dataclass(frozen=True)
class Length:
    """The window's plans the operator approved, of one size bucket, and how long approving them took."""

    #: The bucket's bounds in the plan editor's lines, `[low, high)`; `high` None for the last.
    low: int
    high: int | None
    plans: int
    median_to_approve: timedelta | None
    #: Of those, the ones approved as written.
    as_written: int

    def as_json(self) -> dict[str, object]:
        """Return the bucket's counts and median as one JSON object.

        Returns:
            `low`, `high` (null for the last), `plans`, `median_hours_to_approve` in hours to a hundredth, and
            `as_written`.
        """
        return {
            "low": self.low,
            "high": self.high,
            "plans": self.plans,
            "median_hours_to_approve": _hours(self.median_to_approve),
            "as_written": self.as_written,
        }


@dataclass(frozen=True)
class Plans:
    """How the window's plans were approved, and what their tickets needed after."""

    since: str
    until: str
    days: int
    #: The newest first.
    plans: Sequence[PlanRow]
    #: The first plans, then the replans; within each, by level, `off` to `lenient`, then the unrecorded; within each,
    #: by outcome as `APPROVED` orders them.
    groups: Sequence[Group]
    #: By level as the groups are, then by effort, `small` to `large`, then none; the operator's before the planner's.
    efforts: Sequence[Effort]
    #: The smallest first; each one with a plan in it.
    lengths: Sequence[Length]

    def count(self, outcome: Outcome) -> int:
        """How many of the window's plans went `outcome`.

        Returns:
            The count; 0 for none.
        """
        return sum(1 for p in self.plans if p.outcome is outcome)

    def as_json(self) -> dict[str, object]:
        """Return the report as one JSON object.

        Returns:
            `since`, `until`, `days`, `page_lines`, `outcomes`, each outcome's count, then `groups`, `efforts`,
            `lengths`, and `plans`, each a list of its rows as their `as_json` gives them.
        """
        return {
            "since": self.since,
            "until": self.until,
            "days": self.days,
            "page_lines": PAGE_LINES,
            "outcomes": {o: self.count(o) for o in Outcome},
            "groups": [g.as_json() for g in self.groups],
            "efforts": [e.as_json() for e in self.efforts],
            "lengths": [n.as_json() for n in self.lengths],
            "plans": [p.as_json() for p in self.plans],
        }


def report(
    conn: sqlite3.Connection,
    state_dir: Path,
    now: datetime,
    days: int,
    *,
    repliers: Collection[str] = (),
    measure: bool = True,
) -> Plans:
    """How the plans written over the last `days` local days were approved, today's so far included.

    Each plan's measurements are the journal's (`plan_lengths`), or measured from its file under `state_dir`, as its
    planner wrote it, where the journal has none yet. With `measure` False none is read or measured: every plan's
    `metrics` is None, so no group or length has a median of them, for a read that shows none. `repliers` are the
    accounts of `trust.authorized_repliers`, whose comments on a ticket count among its plans' replies.

    Returns:
        The report; a window with no plan has no rows, groups, or lengths.
    """
    start, end = spend.window(now, days)
    since, until = db.format_time(start), db.format_time(end)
    with db.read_snapshot(conn):
        written = (
            records.select(records.Plan)
            .where("created_at >= ? AND created_at < ?", since, until)
            .order_by("created_at DESC, id DESC")
            .all(conn)
        )
        keys = sorted({p.ticket_key for p in written})
        # One parameter for the keys, not one each: a long window may hold more than SQLite takes.
        named = json.dumps(keys)
        of_tickets = records.select(records.Plan).where("ticket_key IN (SELECT value FROM json_each(?))", named)
        every = of_tickets.order_by("id").all(conn)
        titled = records.select(records.Ticket).where("key IN (SELECT value FROM json_each(?))", named)
        tickets = {t.key: t for t in titled.all(conn)}
        runs = _runs(conn, keys)
        said = _comments(conn, keys)
        replied = _replies(conn, keys, repliers)
        reasons = db.run_reasons(conn, [r.id for r in runs if r.kind is RunKind.RESUME])
        measured = plan_lengths.read(conn, state_dir, written) if measure else {}
    by_ticket: dict[str, list[records.Plan]] = {}
    for p in every:
        by_ticket.setdefault(p.ticket_key, []).append(p)
    ran: dict[str, list[_Run]] = {}
    for r in runs:
        ran.setdefault(r.ticket_key, []).append(r)
    rows = [
        _row(
            p,
            by_ticket[p.ticket_key],
            ran.get(p.ticket_key, []),
            reasons,
            said=said.get(p.ticket_key, []),
            replied=replied.get(p.ticket_key, []),
            metrics=measured.get(p.id),
            done=(t := tickets.get(p.ticket_key)) is not None and t.done,
        )
        for p in written
    ]
    return Plans(
        since=since,
        until=until,
        days=days,
        plans=rows,
        groups=_groups(rows),
        efforts=_efforts(rows),
        lengths=_lengths(rows),
    )


@dataclass(frozen=True)
class _Run(records.View):
    """A worker run on a ticket the report reads: a plan run, an implement, or a resume."""

    id: int
    ticket_key: str
    kind: RunKind
    started_at: str
    plan_id: int | None
    plan_review: PlannerApproval | None
    cost_usd: float | None


def _runs(conn: sqlite3.Connection, keys: Collection[str]) -> list[_Run]:
    query = (
        sql.select("id, ticket_key, kind, started_at, plan_id, plan_review, cost_usd")
        .from_("runs")
        .where(
            "ticket_key IN (SELECT value FROM json_each(?)) AND kind IN (?, ?, ?, ?)",
            json.dumps(list(keys)),
            RunKind.PLAN,
            RunKind.IMPLEMENT,
            *RESUMES,
        )
        .order_by("id")
    )
    return records.fetch_all(conn, _Run, query)


@dataclass(frozen=True)
class _Said(records.View):
    """When the operator commented on a ticket's plan or replied in one of its threads, or replied on the ticket."""

    ticket_key: str
    created_at: str


# Every comment and reply on the tickets' plans, by ticket, oldest first.
def _comments(conn: sqlite3.Connection, keys: Collection[str]) -> dict[str, list[str]]:
    keyed = json.dumps(list(keys))
    threads = (
        sql.select("ticket_key, created_at")
        .from_("plan_threads")
        .where("ticket_key IN (SELECT value FROM json_each(?))", keyed)
    )
    replies = (
        sql.select("t.ticket_key, r.created_at")
        .from_("plan_replies r")
        .join("plan_threads t ON t.id = r.thread_id")
        .where("t.ticket_key IN (SELECT value FROM json_each(?))", keyed)
    )
    return _by_ticket([*records.fetch_all(conn, _Said, threads), *records.fetch_all(conn, _Said, replies)])


# Every reply on the tickets, by ticket, oldest first: the operator's messages but for a verb's instruction, such as a
# feedback plan's approval, which asks for no change (as `plans` reads them), and the comments of `repliers` that carry
# none of the workers' marks. A worker runs as the operator, so its comment can be a replier's account's: the tracker
# source records one with the workers' marks as source `worker`, not `tracker` (D069), so it is left out here. A
# tracker comment is timed by when it was written, not when a source observed it.
def _replies(conn: sqlite3.Connection, keys: Collection[str], repliers: Collection[str]) -> dict[str, list[str]]:
    query = (
        sql.select("subject_id AS ticket_key, coalesce(commented_at, at) AS created_at")
        .from_("messages")
        .where(
            "subject_kind = ? AND subject_id IN (SELECT value FROM json_each(?))",
            conversation.TICKET,
            json.dumps(list(keys)),
        )
        .where(
            "((source = 'operator' AND coalesce(submission, '') NOT GLOB ?)"
            " OR (source = 'tracker' AND channel = ? AND author IN (SELECT value FROM json_each(?))))",
            f"{conversation.INSTRUCTION}*",
            conversation.TRACKER,
            json.dumps(list(repliers)),
        )
    )
    return _by_ticket(records.fetch_all(conn, _Said, query))


def _by_ticket(said: Iterable[_Said]) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for s in said:
        found.setdefault(s.ticket_key, []).append(s.created_at)
    return {key: sorted(times) for key, times in found.items()}


def _row(
    plan: records.Plan,
    ticket_plans: Sequence[records.Plan],
    runs: Sequence[_Run],
    reasons: Mapping[int, Sequence[ResumeReason]],
    *,
    said: Iterable[str],
    replied: Iterable[str],
    metrics: plan_metrics.Metrics | None,
    done: bool,
) -> PlanRow:
    earlier = sum(1 for p in ticket_plans if p.id < plan.id)
    after = next((p for p in ticket_plans if p.id > plan.id), None)
    # Its comments and replies are the ones made while it was the ticket's plan: until it was approved, or replaced,
    # or now.
    end = plan.approved_at or (after.created_at if after is not None else None)
    comments = _while(plan.created_at, end, said)
    edited = plan.approved_sha256 is not None and plan.approved_sha256 != plan.sha256
    wrote = next((r for r in runs if r.id == plan.run_id), None)
    resumes = (
        []
        if plan.approved_at is None
        else [r for r in runs if r.kind in RESUMES and _at(r.started_at) >= _at(plan.approved_at)]
    )
    counted: dict[ResumeReason, int] = {}
    for r in resumes:
        for reason in reasons.get(r.id, ()) if r.kind is RunKind.RESUME else (ResumeReason.CI,):
            counted[reason] = counted.get(reason, 0) + 1
    return PlanRow(
        plan_id=plan.id,
        ticket=plan.ticket_key,
        run_id=plan.run_id,
        created_at=plan.created_at,
        size=plan.size,
        metrics=metrics,
        effort=plan.effort,
        level=None if wrote is None else wrote.plan_review,
        outcome=_outcome(plan, after, edited=edited, comments=comments, earlier=earlier),
        approved_at=plan.approved_at,
        edited=edited,
        comments=comments,
        replies=_while(plan.created_at, end, replied),
        earlier=earlier,
        implemented=any(r.kind is RunKind.IMPLEMENT and r.plan_id == plan.id for r in runs),
        resumes=len(resumes),
        reasons={reason: counted[reason] for reason in ResumeReason if reason in counted},
        done=done,
        cost_usd=None if wrote is None else wrote.cost_usd,
    )


# How many of `times` fall from `start` up to `end`, or with no end, from `start` on.
def _while(start: str, end: str | None, times: Iterable[str]) -> int:
    return sum(1 for at in times if _at(start) <= _at(at) and (end is None or _at(at) < _at(end)))


def _outcome(
    plan: records.Plan,
    after: records.Plan | None,
    *,
    edited: bool,
    comments: int,
    earlier: int,
) -> Outcome:
    if plan.approved_at is not None:
        if plan.approved_channel == plans.PLANNER:
            return Outcome.PLANNER
        return Outcome.REVISED if edited or comments or earlier else Outcome.AS_WRITTEN
    if plan.status is PlanStatus.PROPOSED:
        return Outcome.WAITING
    return Outcome.DROPPED if after is None else Outcome.REPLACED


def _groups(rows: Sequence[PlanRow]) -> list[Group]:
    found: list[Group] = []
    for replan in (False, True):
        for level in LEVELS:
            for outcome in APPROVED:
                theirs = [r for r in rows if r.replan is replan and r.level == level and r.outcome is outcome]
                if not theirs:
                    continue
                implemented = [r for r in theirs if r.implemented]
                done = [r for r in theirs if r.done]
                found.append(
                    Group(
                        level=level,
                        replan=replan,
                        outcome=outcome,
                        plans=len(theirs),
                        edited=sum(1 for r in theirs if r.edited),
                        commented=sum(1 for r in theirs if r.comments),
                        replied=sum(1 for r in theirs if r.replies),
                        median_to_approve=_median([w for r in theirs if (w := r.to_approve) is not None]),
                        median_lines=_middle([m.lines for r in theirs if (m := r.metrics) is not None]),
                        median_words=_middle([m.words for r in theirs if (m := r.metrics) is not None]),
                        implemented=len(implemented),
                        with_resume=sum(1 for r in implemented if r.resumes),
                        resumes=sum(r.resumes for r in theirs),
                        done=len(done),
                        done_with_resume=sum(1 for r in done if r.resumes),
                        done_resumes=sum(r.resumes for r in done),
                    ),
                )
    return found


# The approved first plans of each level the planner approved one at, by effort and approver: a replan is never the
# planner's to approve while its ticket's plan is current, so it is left out, as it would weigh on the operator's side.
def _efforts(rows: Sequence[PlanRow]) -> list[Effort]:
    first = [r for r in rows if not r.replan and r.outcome in APPROVED]
    found: list[Effort] = []
    for level in LEVELS:
        at_level = [r for r in first if r.level == level]
        if not any(r.outcome is Outcome.PLANNER for r in at_level):
            continue
        for effort in (*PlanEffort, None):
            for by_planner in (False, True):
                theirs = [r for r in at_level if r.effort == effort and (r.outcome is Outcome.PLANNER) is by_planner]
                if not theirs:
                    continue
                done = [r for r in theirs if r.done]
                found.append(
                    Effort(
                        level=level,
                        effort=effort,
                        by_planner=by_planner,
                        plans=len(theirs),
                        done=len(done),
                        done_with_resume=sum(1 for r in done if r.resumes),
                        done_resumes=sum(r.resumes for r in done),
                    ),
                )
    return found


# The plans the operator approved, by length: the planner's approvals take no time, so they would only pull it down.
# A plan whose file could not be measured is left out.
def _lengths(rows: Iterable[PlanRow]) -> list[Length]:
    bounds = list(zip((0, *LENGTH_BOUNDS), (*LENGTH_BOUNDS, None), strict=True))
    approved = [
        (r, m.lines)
        for r in rows
        if r.outcome in (Outcome.AS_WRITTEN, Outcome.REVISED) and (m := r.metrics) is not None
    ]
    found: list[Length] = []
    for low, high in bounds:
        theirs = [r for r, lines in approved if low <= lines and (high is None or lines < high)]
        if theirs:
            found.append(
                Length(
                    low=low,
                    high=high,
                    plans=len(theirs),
                    median_to_approve=_median([w for r in theirs if (w := r.to_approve) is not None]),
                    as_written=sum(1 for r in theirs if r.outcome is Outcome.AS_WRITTEN),
                ),
            )
    return found


# A journal time as a datetime, so two compare by instant whatever their spelling.
def _at(stamp: str) -> datetime:
    return db.parse_time(stamp)


def _middle(values: Collection[int]) -> int | None:
    return round(statistics.median(values)) if values else None


def _median(waits: Collection[timedelta]) -> timedelta | None:
    return timedelta(seconds=statistics.median(w.total_seconds() for w in waits)) if waits else None


# A span in hours to a hundredth, as the JSON gives it; None for none.
def _hours(span: timedelta | None) -> float | None:
    return None if span is None else round(span.total_seconds() / 3600, 2)


def _metrics_json(found: plan_metrics.Metrics) -> dict[str, int]:
    return {
        "words": found.words,
        "lines": found.lines,
        "code_blocks": found.code_blocks,
        "tables": found.tables,
        "diagrams": found.diagrams,
        "steps": found.steps,
        "decisions": found.decisions,
    }
