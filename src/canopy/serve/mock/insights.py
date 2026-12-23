"""The mock journal's tickets that What changed is read from (DESIGN §11): a month to compare, and the four before it.

`history` tells a few tickets a month, each its own story, too few to say anything of a month against the ones before.
These fill the keys between them, small tickets of the same workspace, so the reports' home has something true to say:

- Its workers' questions wait minutes, not most of a day: the operator began answering from their phone in September.
- Its tickets cost less than half what they did, on smaller changes.
- They take longer from the first run to the merge, and more of their runs go back for CI.
- Three pushes were refused by a hook that never refused one before, which is a new failure.

Every run started on Sep 19 or before, so a page's last 7 days, and the 7 before them, read as they did, and October's
cost is still the fixtures' day alone. The runs and messages take ids after every other fixture's, and tick 1
dispatched them, as it did `history`'s. They keep no PR, as a ticket from before canopy read them has none, so the pull
requests page is as it was, and each lands when its tick marked it done. What is too thin to say is left so: hardly a
plan was written before September.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Final

from canopy.core import conversation, db, records, sql, workspace
from canopy.core.vocab import Phase, ResumeReason, RunKind, RunStatus
from canopy.serve.mock import history

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Mapping, Sequence
    from pathlib import Path

#: What the hook that refused three pushes said, as the harness recorded it: each its own branch and push.
_REFUSED: Final = "the push of agent/{} was refused: remote: pre-receive hook declined, policy check {} failed"


@dataclass(frozen=True)
class Small:
    """A small ticket that landed: one worker's change, a question it stopped on, and what CI sent back."""

    key: str
    title: str
    repo: str
    started: datetime
    #: How long after its first run started the loop marked it done, in hours.
    hours: float
    #: What its runs cost together.
    cost_usd: float
    #: The question its first run stopped on, and how long that waited for the operator, in hours; None for none.
    question: str | None = None
    waited: float = 0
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


#: The tickets, the oldest first: the four months before, and then the month from Sep 9.
TICKETS: Final[Sequence[Small]] = (
    Small("ABC-050", "Trim trailing spaces in names", "api", _on(5, 13), 31, 2.94),
    Small("ABC-051", "Sort the export by date", "web", _on(5, 19), 28, 3.21, "Newest first, or oldest?", 6.5),
    Small("ABC-053", "Show the plan on invoices", "web", _on(5, 27), 44, 3.62, "Which name, internal or sold?", 9),
    Small("ABC-054", "Log slow queries", "api", _on(6, 2), 26, 2.71, "Slow is over 200 ms, or 1 s?", 5.25),
    Small("ABC-056", "Retry the avatar upload", "mobile", _on(6, 8), 39, 3.05, timed_out=True),
    Small("ABC-057", "Hide archived projects", "web", _on(6, 9), 52, 3.44, "Hide them in lists too?", 14),
    Small("ABC-059", "Validate phone numbers", "api", _on(6, 16), 30, 2.88, "Reject, or warn and save?", 7.75),
    Small("ABC-061", "Add a print stylesheet", "web", _on(6, 29), 27, 2.63),
    Small("ABC-062", "Copy link on share", "mobile", _on(7, 6), 47, 3.17, "The short link, or the full one?", 11),
    Small("ABC-064", "Round totals per line", "api", _on(7, 7), 33, 2.97, "Half up, or half even?", 4.5),
    Small("ABC-065", "Empty state for reports", "web", _on(7, 9), 29, 2.52, ci=1),
    Small("ABC-069", "Remember the last filter", "web", _on(8, 4), 41, 3.36, "Per user, or per browser?", 8.25),
    Small("ABC-070", "Purge expired sessions", "api", _on(8, 6), 35, 2.79, timed_out=True),
    Small("ABC-072", "Bigger tap targets", "mobile", _on(8, 18), 50, 3.28, "The tab bar as well?", 16),
    Small("ABC-074", "Sum hours by week", "web", _on(8, 27), 36, 3.02, "Weeks start Monday, or by locale?", 6),
    Small("ABC-075", "Index orders by customer", "api", _on(9, 1), 32, 2.86),
    Small("ABC-077", "Name the default branch", "api", _on(9, 9), 92, 1.18, "main, or per repository?", 0.3, ci=1),
    Small("ABC-078", "Badge for unread notes", "mobile", _on(9, 9, 14), 104, 1.31, "Count, or a dot?", 0.2, ci=1),
    Small("ABC-080", "Collapse long comments", "web", _on(9, 10), 118, 1.09, "Over how many lines?", 0.5, ci=2),
    Small("ABC-081", "Limit the upload size", "api", _on(9, 10, 13), 97, 1.24, "25 MB, or per plan?", 0.75, ci=1),
    Small("ABC-083", "Undo for deleted rows", "web", _on(9, 11), 133, 1.42, "For how long?", 0.4, ci=1, refused=4117),
    Small("ABC-084", "Sort tags by use", "web", _on(9, 11, 15), 126, 0.98, "Ties by name?", 0.25, ci=2),
    Small("ABC-086", "Quieter push sounds", "mobile", _on(9, 14), 109, 1.15, "Honor Do Not Disturb?", 0.6, ci=1),
    Small(
        "ABC-087",
        "Expire invite links",
        "api",
        _on(9, 14, 13),
        141,
        1.27,
        "After 7 days?",
        0.35,
        ci=1,
        refused=4180,
    ),
    Small("ABC-089", "Keyboard help overlay", "web", _on(9, 15), 99, 1.06, "Open it with ?, or F1?", 0.9, ci=2),
    Small("ABC-090", "Archive old exports", "api", _on(9, 15, 14), 112, 1.33, "Older than a year?", 0.45, ci=1),
    Small("ABC-092", "Remember the map zoom", "mobile", _on(9, 16), 121, 1.12, ci=1, refused=4236),
    Small("ABC-093", "Link errors to the docs", "web", _on(9, 17), 95, 0.94, "Which version of them?", 0.3),
    Small("ABC-094", "Shorter export names", "web", _on(9, 18), 88, 1.21, ci=1),
    Small("ABC-095", "Count retries per job", "api", _on(9, 19), 86, 1.03, ci=1),
)


def seed(conn: sqlite3.Connection, root: Path) -> None:
    """Insert each ticket in TICKETS as merged: its row, its runs with why each ran, and its question."""
    run_id = records.fetch_value(conn, int, sql.select("max(id)").from_("runs")) or 0
    for ticket in TICKETS:
        _land(conn, root, ticket)
        for n, run in enumerate(_runs(ticket)):
            run_id += 1
            _insert(conn, root, ticket, run_id, run, first=n == 0)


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


# A ticket's runs in turn: the implement, which may stop on its question; what the answer, a timeout, or a refused push
# sent back; and CI's, a day apart.
def _runs(ticket: Small) -> list[_Planned]:
    done: dict[str, object] = {"summary": f"{ticket.title}."}
    first = _Planned(RunKind.IMPLEMENT, 0, 25, RunStatus.DONE, done, 5)
    if ticket.question is None:
        runs = [first]
    else:
        asked: dict[str, object] = {"summary": "Stopped to ask.", "question": ticket.question}
        runs = [
            _Planned(RunKind.IMPLEMENT, 0, 12, RunStatus.BLOCKED, asked, 2),
            _Planned(RunKind.RESUME, 0.5 + ticket.waited, 20, RunStatus.DONE, done, 3, ResumeReason.REPLY),
        ]
    at = runs[-1].hours + 2
    if ticket.timed_out:
        late = {"harness": "the worker ran past its 60 minutes and was stopped"}
        runs.insert(0, _Planned(RunKind.IMPLEMENT, 0, 60, RunStatus.TIMEOUT, dict(late), 2))
        runs[1] = _Planned(RunKind.IMPLEMENT, 1.5, 25, RunStatus.DONE, done, 5)
    if ticket.refused is not None:
        note = {"harness": _REFUSED.format(ticket.key, ticket.refused)}
        runs.append(_Planned(RunKind.RESUME, at, 9, RunStatus.FAILED, dict(note), 1, ResumeReason.CI))
        at += 1
    fixed: dict[str, object] = {"summary": "Fixed the check that failed."}
    runs.extend(
        _Planned(RunKind.RESUME, at + 24 * n, 14, RunStatus.DONE, fixed, 1, ResumeReason.CI) for n in range(ticket.ci)
    )
    return runs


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


def _insert(conn: sqlite3.Connection, root: Path, ticket: Small, run_id: int, run: _Planned, *, first: bool) -> None:
    started = ticket.started + timedelta(hours=run.hours)
    ended = started + timedelta(minutes=run.minutes)
    cost = round(ticket.cost_usd * run.weight / sum(r.weight for r in _runs(ticket)), 4)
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
    if first and ticket.question is not None:
        _ask(conn, ticket, run_id, ended)


# The question a run stopped on, and the operator's answer to it.
def _ask(conn: sqlite3.Connection, ticket: Small, run_id: int, ended: datetime) -> None:
    subject = {"subject_kind": conversation.TICKET, "subject_id": ticket.key}
    question = records.insert(
        records.Message,
        **subject,
        at=db.format_time(ended),
        source="worker",
        kind="question",
        channel="run",
        run_id=run_id,
        body=ticket.question,
    ).returned(conn)
    records.insert(
        records.Message,
        **subject,
        at=db.format_time(ended + timedelta(hours=ticket.waited)),
        source="operator",
        kind="reply",
        channel="web",
        body="Yes, the first of those.",
        answers=question[0].id,
    ).run(conn)
