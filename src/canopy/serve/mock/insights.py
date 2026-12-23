"""The mock journal's tickets that What changed is read from (DESIGN §11): a month to compare, and the four before it.

`history` tells a few tickets a month, each its own story, too few to say anything of a month against the ones before.
These fill the keys between them, small tickets of the same workspace, so the reports' home has something true to say:

- Its workers' questions wait minutes, not most of a day: the operator began answering from their phone in September.
- Its tickets cost less than half what they did, on smaller changes.
- They take longer from the first run to the merge, and more of them go back for CI.
- Three pushes were refused by a hook that never refused one before, which is a new failure.
- One ran out of time, as others had before: a known failure, and no more often than chance would make it.

Every run started on Sep 19 or before, so a page's last 7 days, and the 7 before them, read as they did, and October's
cost is still the fixtures' day alone. The runs and messages take ids after every other fixture's, and tick 1
dispatched them, as it did `history`'s. They keep no PR, as a ticket from before canopy read them has none, so the pull
requests page is as it was, and each lands when its tick marked it done. What is too thin to say is left so: hardly a
plan was written before September.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Final

from canopy.core import conversation, db, records, workspace
from canopy.core.vocab import Phase, ResumeReason, RunKind, RunStatus
from canopy.serve.mock import history

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Mapping, Sequence
    from pathlib import Path

#: The last run id left free: these runs take theirs after it, so what opens run 99 as one canopy never ran still does.
_LAST_ID: Final = 100
#: What the hook that refused three pushes said, as the harness recorded it: each its own branch and push.
_REFUSED: Final = "the push of agent/{} was refused: remote: pre-receive hook declined, policy check {} failed"


@dataclass(frozen=True)
class Small:
    """A small ticket that landed: one worker's change, the questions it asked, and what review and CI sent back."""

    key: str
    title: str
    repo: str
    started: datetime
    #: How long after its first run started the loop marked it done, in hours.
    hours: float
    #: What its runs cost together.
    cost_usd: float
    #: Each question its runs stopped on in turn, with how long it waited for the operator, in hours.
    asked: Sequence[tuple[str, float]] = ()
    #: How many resumes its reviews sent back, an hour apart.
    reviews: int = field(default=0, kw_only=True)
    #: How many resumes CI sent back.
    ci: int = 0
    #: The id of the push check a hook refused a run's push with; None for a ticket whose every push went through.
    refused: int | None = None
    #: Whether a run ran past its hour.
    timed_out: bool = False

    @property
    def done_at(self) -> str:
        """When the loop marked it done, a journal time."""
        return db.format_time(self.started + timedelta(hours=self.hours))


def _on(month: int, day: int, hour: int = 9) -> datetime:
    return datetime(2026, month, day, hour, tzinfo=UTC)


#: The tickets, the oldest first: of the four months before, and then of the month from Sep 9.
TICKETS: Final[Sequence[Small]] = (
    Small(
        "ABC-051",
        "Sort the export by date",
        "web",
        _on(5, 19),
        52,
        3.21,
        (("Newest first, or oldest?", 6.5), ("Undated rows last?", 9), ("Dates as shown, or ISO?", 5.25)),
        timed_out=True,
        reviews=3,
    ),
    Small(
        "ABC-056",
        "Say why a login failed",
        "api",
        _on(6, 2),
        47,
        2.94,
        (("Say which was wrong?", 7), ("Same words for a locked account?", 10)),
        reviews=3,
    ),
    Small(
        "ABC-059",
        "Validate phone numbers",
        "api",
        _on(6, 16),
        58,
        3.44,
        (("Reject, or warn and save?", 14), ("Which countries?", 7.75), ("Check the rows already saved?", 11)),
        reviews=3,
    ),
    Small(
        "ABC-064",
        "Fold long addresses",
        "mobile",
        _on(7, 7),
        44,
        3.08,
        (("Fold at two lines?", 5.5), ("On the receipt too?", 12)),
        timed_out=True,
        reviews=3,
    ),
    Small(
        "ABC-065",
        "Trim names on save",
        "api",
        _on(7, 21),
        51,
        2.87,
        (("Inner spaces as well?", 7.25), ("Names already saved?", 9.75)),
        timed_out=True,
        reviews=3,
    ),
    Small(
        "ABC-069",
        "Remember the last filter",
        "web",
        _on(8, 4),
        55,
        3.36,
        (("Per user, or per browser?", 8.25), ("The sort order too?", 4.5), ("Forget it at sign-out?", 16)),
        timed_out=True,
        reviews=3,
    ),
    Small(
        "ABC-074",
        "Sum hours by week",
        "web",
        _on(8, 25),
        49,
        3.02,
        (("Weeks start Monday, or by locale?", 6), ("Round each day, or the sum?", 8), ("Show empty weeks?", 9.5)),
        reviews=3,
    ),
    Small("ABC-077", "Name the default branch", "api", _on(9, 9), 92, 1.18, (("main, or per repository?", 0.3),), ci=1),
    Small(
        "ABC-078",
        "Badge for unread notes",
        "mobile",
        _on(9, 9, 14),
        104,
        1.31,
        (("Count, or a dot?", 0.2),),
        ci=1,
    ),
    Small("ABC-080", "Collapse long comments", "web", _on(9, 10), 118, 1.09, (("Over how many lines?", 0.5),), ci=1),
    Small("ABC-081", "Limit the upload size", "api", _on(9, 10, 13), 97, 1.24, ci=1),
    Small("ABC-083", "Undo for deleted rows", "web", _on(9, 11), 133, 1.42, (("For how long?", 0.4),), 1, 4117),
    Small("ABC-084", "Sort tags by use", "web", _on(9, 11, 15), 126, 0.98, (("Ties by name?", 0.25),), ci=1),
    Small("ABC-086", "Quieter push sounds", "mobile", _on(9, 14), 109, 1.15, ci=1),
    Small("ABC-087", "Expire invite links", "api", _on(9, 14, 13), 141, 1.27, (("After 7 days?", 0.35),), 1, 4180),
    Small("ABC-092", "Remember the map zoom", "mobile", _on(9, 16), 121, 1.12, (("Per map?", 0.45),), 1, 4236),
    Small(
        "ABC-094",
        "Shorter export names",
        "web",
        _on(9, 18),
        88,
        1.21,
        (("Keep the date?", 0.9), ("Spaces, or dashes?", 0.35)),
        ci=1,
        timed_out=True,
    ),
)


def seed(conn: sqlite3.Connection, root: Path) -> None:
    """Insert each ticket in TICKETS as merged: its row, its runs with why each ran, and its questions."""
    run_id = _LAST_ID
    for ticket in TICKETS:
        _land(conn, root, ticket)
        runs = _runs(ticket)
        for run, cost in zip(runs, _costs(ticket, runs), strict=True):
            run_id += 1
            _insert(conn, root, ticket, run_id, run, cost=cost)


@dataclass(frozen=True)
class _Planned:
    """One of a ticket's runs, before it is a row."""

    kind: RunKind
    hours: float
    minutes: int
    status: RunStatus
    result: Mapping[str, object]
    #: Its share of what the ticket cost.
    weight: int
    reason: ResumeReason | None = None
    #: The question it stopped on, and how long that waited, in hours.
    asked: tuple[str, float] | None = None


# A ticket's runs in turn: the implement, over again where it ran out of time; a resume for each question answered; a
# review's comments; a push refused and its retry; and what CI sent back, a day apart.
def _runs(ticket: Small) -> list[_Planned]:
    runs: list[_Planned] = []
    at, kind, reason = 0.0, RunKind.IMPLEMENT, None
    if ticket.timed_out:
        late = {"harness": "the worker ran past its 60 minutes and was stopped"}
        runs.append(_Planned(RunKind.IMPLEMENT, at, 60, RunStatus.TIMEOUT, late, 2))
        at += 1.5
    for question, waited in ticket.asked:
        stopped = {"summary": "Stopped to ask.", "question": question}
        runs.append(_Planned(kind, at, 12, RunStatus.BLOCKED, stopped, 2, reason, asked=(question, waited)))
        at, kind, reason = at + waited + 0.5, RunKind.RESUME, ResumeReason.REPLY
    runs.append(_Planned(kind, at, 20, RunStatus.DONE, {"summary": f"{ticket.title}."}, 3, reason))
    at += 2
    for _ in range(ticket.reviews):
        said = {"summary": "Changed what the review asked for."}
        runs.append(_Planned(RunKind.RESUME, at, 11, RunStatus.DONE, said, 1, ResumeReason.REVIEW))
        at += 1
    if ticket.refused is not None:
        note = {"harness": _REFUSED.format(ticket.key, ticket.refused)}
        runs.append(_Planned(RunKind.RESUME, at, 9, RunStatus.FAILED, note, 1, ResumeReason.CI))
        at += 1
    fixed = {"summary": "Fixed the check that failed."}
    runs.extend(
        _Planned(RunKind.RESUME, at + 24 * n, 14, RunStatus.DONE, fixed, 1, ResumeReason.CI) for n in range(ticket.ci)
    )
    return runs


# What each run cost, to the cent, and all of them what the ticket did.
def _costs(ticket: Small, runs: Sequence[_Planned]) -> list[float]:
    whole = sum(run.weight for run in runs)
    costs = [round(ticket.cost_usd * run.weight / whole, 2) for run in runs]
    costs[-1] = round(ticket.cost_usd - sum(costs[:-1]), 2)
    return costs


def _land(conn: sqlite3.Connection, root: Path, ticket: Small) -> None:
    branch = f"agent/{ticket.key}"
    records.insert(
        records.Ticket,
        key=ticket.key,
        repo=str(root),
        first_seen_at=db.format_time(ticket.started - timedelta(hours=1)),
        last_seen_at=ticket.done_at,
        changed_at=ticket.done_at,
        title=ticket.title,
        phase=Phase.MERGED,
        branch=branch,
        done=1,
    ).run(conn)
    records.insert(
        records.TicketUnit,
        ticket_key=ticket.key,
        repo=ticket.repo,
        branch=branch,
        phase=Phase.MERGED,
    ).run(conn)
    records.insert(
        records.Decision,
        tick_id=1,
        created_at=ticket.done_at,
        ticket_key=ticket.key,
        repo=ticket.repo,
        action="done",
        rationale="merged",
    ).run(conn)


def _insert(conn: sqlite3.Connection, root: Path, ticket: Small, run_id: int, run: _Planned, *, cost: float) -> None:
    started = ticket.started + timedelta(hours=run.hours)
    ended = started + timedelta(minutes=run.minutes)
    records.insert(
        records.Run,
        id=run_id,
        tick_id=1,
        ticket_key=ticket.key,
        kind=run.kind,
        branch=f"agent/{ticket.key}",
        started_at=db.format_time(started),
        ended_at=db.format_time(ended),
        status=run.status,
        result_json=json.dumps(run.result),
        log_path=str(root.absolute() / workspace.WORKSPACE_STATE_DIR / "runs" / f"{run_id}.log"),
        session_id=f"ses_mock{run_id}",
        cost_usd=cost,
        tokens_input=int(cost * 40_000),
        tokens_output=int(cost * 6_000),
        tokens_reasoning=int(cost * 2_000),
        tokens_cache_read=int(cost * 330_000),
        tokens_cache_write=int(cost * 8_000),
        tokens_peak_context=int(cost * 60_000),
        definitions_digest=history.FIRST_SNAPSHOT,
    ).run(conn)
    records.insert(
        records.RunModelRead,
        run_table="runs",
        run_id=run_id,
        status="found",
        attempts=1,
        read_at=db.format_time(ended + timedelta(minutes=1)),
        runtime_version=history.FIRST_RUNTIME,
    ).run(conn)
    records.insert(
        records.RunModel,
        run_table="runs",
        run_id=run_id,
        model=history.SONNET,
        replies=max(1, round(cost * 30)),
        cost_usd=cost,
    ).run(conn)
    if run.reason is not None:
        records.insert(records.RunReason, run_id=run_id, reason=run.reason).run(conn)
    if run.asked is not None:
        _ask(conn, ticket.key, run_id, ended, run.asked)


# The question a run stopped on, and the operator's answer to it.
def _ask(conn: sqlite3.Connection, key: str, run_id: int, ended: datetime, asked: tuple[str, float]) -> None:
    question, waited = asked
    subject = {"subject_kind": conversation.TICKET, "subject_id": key}
    [sent] = records.insert(
        records.Message,
        **subject,
        at=db.format_time(ended),
        source="worker",
        kind="question",
        channel="run",
        run_id=run_id,
        body=question,
    ).returned(conn)
    records.insert(
        records.Message,
        **subject,
        at=db.format_time(ended + timedelta(hours=waited)),
        source="operator",
        kind="reply",
        channel="web",
        body="Yes, the first of those.",
        answers=sent.id,
    ).run(conn)
