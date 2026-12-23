"""The runs behind a figure (DESIGN §11): which a report's filters match, over a journal written by hand."""

import re
import sqlite3
from collections.abc import Collection
from datetime import UTC, date, datetime
from typing import Final

import pytest

from canopy.core import db, evidence, records, sql
from canopy.core.evidence import Filters
from canopy.core.vocab import PlanEffort, ResumeReason, RunKind, RunStatus
from tests.canopy.helpers import in_zone

NOW: Final = datetime(2026, 11, 8, 12, tzinfo=UTC)
EVER: Final = date(2020, 1, 1)


def ran(
    conn: sqlite3.Connection,
    started: str,
    kind: RunKind = RunKind.IMPLEMENT,
    status: RunStatus = RunStatus.DONE,
    *,
    key: str = "PROJ-1",
    ended: str | None = None,
    cost: float | None = None,
    asked: str | None = None,
    served: Collection[str] = (),
    repos: Collection[str] = (),
    reasons: Collection[ResumeReason] = (),
    plan: int | None = None,
) -> int:
    """A run of `key` that started at `started`, with what is recorded beside it: return its id."""
    db.touch_ticket(conn, key, "/ws")
    tick_id = db.start_tick(conn, dry_run=False)
    run_id = db.rowid(
        records.insert(
            records.Run,
            tick_id=tick_id,
            ticket_key=key,
            kind=kind,
            branch="",
            started_at=started,
            ended_at=ended,
            status=status,
            log_path="l",
            cost_usd=cost,
            model=asked,
            plan_id=plan,
        ).run(conn),
    )
    for repo in repos:
        lease = f"{run_id}-{repo}"
        records.insert(
            records.RunSlot,
            run_id=run_id,
            repo=repo,
            slot_path=f"/slots/{lease}",
            lease_id=lease,
            lease_holder="canopy",
        ).run(conn)
    for reason in reasons:
        records.insert(records.RunReason, run_id=run_id, reason=reason).run(conn)
    for model in served:
        records.insert(records.RunModel, run_table="runs", run_id=run_id, model=model, replies=1, cost_usd=0.1).run(
            conn,
        )
    return run_id


def planned(conn: sqlite3.Connection, run_id: int, effort: PlanEffort | None, *, key: str = "PROJ-1") -> int:
    """The plan of `key` that `run_id` wrote, judged `effort`: return its id."""
    return db.rowid(
        records.insert(
            records.Plan,
            ticket_key=key,
            run_id=run_id,
            created_at="2026-11-08T00:00:00.000Z",
            sha256="0",
            size=1,
            effort=effort,
        ).run(conn),
    )


def ids(conn: sqlite3.Connection, filters: Filters) -> list[int]:
    """The ids of the runs `filters` match, newest first, which its counts add up to."""
    found = evidence.find(conn, filters, NOW)
    assert sum(c.runs for c in found.counted) == len(found.runs)
    return [r.id for r in found.runs]


def test_a_match_is_counted_whole_and_read_a_page_at_a_time(conn: sqlite3.Connection) -> None:
    """The counts are of every matching run, whichever page is read, and a run with no cost is not priced."""
    day = "2026-11-08T0{}:00:00.000Z"
    first = ran(conn, day.format(1), ended=day.format(2), cost=1.5)
    second = ran(conn, day.format(1), status=RunStatus.TIMEOUT, cost=2.0)
    third = ran(conn, day.format(3), RunKind.PLAN, RunStatus.RUNNING)
    fourth = ran(conn, day.format(4), cost=0.5)
    found = evidence.find(conn, Filters(), NOW, limit=2, offset=1)
    assert [r.id for r in found.runs] == [third, second]
    assert [r.id for r in evidence.find(conn, Filters(), NOW, limit=2, offset=3).runs] == [first]
    assert [(c.kind, c.status, c.runs, c.priced, c.cost_usd, c.failed) for c in found.counted] == [
        (RunKind.IMPLEMENT, RunStatus.DONE, 2, 2, 2.0, False),
        (RunKind.IMPLEMENT, RunStatus.TIMEOUT, 1, 1, 2.0, True),
        (RunKind.PLAN, RunStatus.RUNNING, 1, 0, None, False),
    ]
    listed = {r.id: r for r in evidence.find(conn, Filters(), NOW).runs}
    assert list(listed) == [fourth, third, second, first]
    assert listed[first].minutes == pytest.approx(60)
    assert listed[third].minutes is None


def test_the_days_are_this_machine_s_with_both_ends_in(conn: sqlite3.Connection) -> None:
    """A day runs from its local midnight to the next, so a run just past UTC's midnight is the day before's here."""
    before = ran(conn, "2026-11-07T04:59:59.999Z")
    start = ran(conn, "2026-11-07T05:00:00.000Z")
    end = ran(conn, "2026-11-08T04:59:59.999Z")
    after = ran(conn, "2026-11-08T05:00:00.000Z")
    with in_zone("America/New_York"):
        assert ids(conn, Filters(first=date(2026, 11, 7), last=date(2026, 11, 7))) == [end, start]
        assert ids(conn, Filters(first=date(2026, 11, 7))) == [after, end, start]
        assert ids(conn, Filters(first=EVER, last=date(2026, 11, 6))) == [before]
        assert ids(conn, Filters(first=date(2026, 11, 8), last=date(2026, 11, 6))) == []


def test_with_nothing_else_to_bound_it_a_match_is_of_the_last_days(conn: sqlite3.Connection) -> None:
    """Thirty days, ending with the last day given or today; a run or a ticket named is found however old it is."""
    old = ran(conn, "2026-10-09T23:59:00.000Z")
    within = ran(conn, "2026-10-10T00:00:00.000Z")
    found = evidence.find(conn, Filters(kinds=(RunKind.IMPLEMENT,)), NOW)
    assert (found.first, found.last) == (date(2026, 10, 10), date(2026, 11, 8))
    assert [r.id for r in found.runs] == [within]
    earlier = evidence.find(conn, Filters(last=date(2026, 10, 9)), NOW)
    assert (earlier.first, earlier.last) == (date(2026, 9, 10), date(2026, 10, 9))
    assert [r.id for r in earlier.runs] == [old]
    named = evidence.find(conn, Filters(ids=(old,)), NOW)
    assert (named.first, named.last, [r.id for r in named.runs]) == (None, None, [old])
    assert ids(conn, Filters(tickets=("PROJ-1",))) == [within, old]
    assert ids(conn, Filters(tickets=("PROJ-1",), last=date(2026, 10, 9))) == [old]


def test_each_filter_keeps_the_runs_it_names_and_they_narrow_together(conn: sqlite3.Connection) -> None:
    """Any value of one filter will do, and every filter must."""
    at = "2026-11-08T0{}:00:00.000Z"
    one = ran(conn, at.format(1), key="PROJ-1", repos=("web",))
    joint = ran(conn, at.format(2), RunKind.RESUME, RunStatus.FAILED, key="PROJ-2", repos=("api", "web"))
    third = ran(conn, at.format(3), RunKind.RESUME, RunStatus.CRASHED, key="PROJ-3")
    assert ids(conn, Filters(ids=(one, third, 999))) == [third, one]
    assert ids(conn, Filters(tickets=("PROJ-1", "PROJ-2"))) == [joint, one]
    assert ids(conn, Filters(kinds=(RunKind.RESUME,))) == [third, joint]
    assert ids(conn, Filters(statuses=(RunStatus.DONE, RunStatus.CRASHED))) == [third, one]
    # A run in two repositories is counted once under each, never twice under one.
    assert ids(conn, Filters(repo="web")) == [joint, one]
    assert ids(conn, Filters(repo="api")) == [joint]
    assert ids(conn, Filters(repo="web", kinds=(RunKind.RESUME,), statuses=(RunStatus.FAILED,))) == [joint]
    assert ids(conn, Filters(repo="api", tickets=("PROJ-1",))) == []


def test_a_model_is_the_one_that_served_or_until_read_the_one_asked_for(conn: sqlite3.Connection) -> None:
    """A run whose session names other models did not run on the one it asked for."""
    at = "2026-11-08T0{}:00:00.000Z"
    unread = ran(conn, at.format(1), asked="a/auto")
    routed = ran(conn, at.format(2), asked="a/auto", served=("a/one", "a/two"))
    assert ids(conn, Filters(model="a/auto")) == [unread]
    assert ids(conn, Filters(model="a/two")) == [routed]
    # Another table's run of the same id says nothing of this one's.
    records.insert(records.RunModel, run_table="ticks", run_id=unread, model="b/x", replies=1, cost_usd=0.1).run(conn)
    assert ids(conn, Filters(model="b/x")) == []
    assert ids(conn, Filters(model="a/auto")) == [unread]


def test_a_retired_fix_ci_run_counts_as_a_resume_for_ci(conn: sqlite3.Connection) -> None:
    """The reason that replaced the kind finds both; another reason finds only the resumes it names."""
    at = "2026-11-08T0{}:00:00.000Z"
    retired = ran(conn, at.format(1), RunKind.FIX_CI)
    both = ran(conn, at.format(2), RunKind.RESUME, reasons=(ResumeReason.CI, ResumeReason.REVIEW))
    assert ids(conn, Filters(reason=ResumeReason.CI)) == [both, retired]
    assert ids(conn, Filters(reason=ResumeReason.REVIEW)) == [both]
    assert ids(conn, Filters(reason=ResumeReason.REPLY)) == []


def test_an_effort_is_the_plan_s_a_run_wrote_or_followed(conn: sqlite3.Connection) -> None:
    """The planner's run and each run on its plan are of its effort; a plan with no estimate is of none."""
    at = "2026-11-08T0{}:00:00.000Z"
    planner = ran(conn, at.format(1), RunKind.PLAN)
    small = planned(conn, planner, PlanEffort.SMALL)
    unsized = planned(conn, ran(conn, at.format(2), RunKind.PLAN, key="PROJ-2"), None, key="PROJ-2")
    follower = ran(conn, at.format(3), plan=small)
    ran(conn, at.format(4), key="PROJ-2", plan=unsized)
    assert ids(conn, Filters(effort=PlanEffort.SMALL)) == [follower, planner]
    assert ids(conn, Filters(effort=PlanEffort.LARGE)) == []


@pytest.mark.parametrize(
    ("filters", "led_by"),
    [
        (Filters(), r"INDEX runs_spent \(started_at>\? AND started_at<\?\)"),
        (Filters(kinds=(RunKind.RESUME,), statuses=(RunStatus.FAILED,)), r"INDEX runs_spent \(started_at>\? AND"),
        (Filters(repo="web"), r"INDEX runs_spent \(started_at>\? AND"),
        (Filters(model="a/b"), r"INDEX runs_spent \(started_at>\? AND"),
        (Filters(reason=ResumeReason.CI), r"INDEX runs_spent \(started_at>\? AND"),
        (Filters(effort=PlanEffort.SMALL), r"INDEX runs_spent \(started_at>\? AND"),
        (Filters(ids=(1, 2)), r"INTEGER PRIMARY KEY \(rowid=\?\)"),
        (Filters(ids=(1, 2), first=EVER, last=EVER), r"INTEGER PRIMARY KEY \(rowid=\?\)"),
        (Filters(tickets=("PROJ-1",)), r"INDEX runs_ticket(_kind)? \(ticket_key=\?\)"),
        (Filters(tickets=("PROJ-1",), first=EVER, last=EVER), r"INDEX runs_ticket \(ticket_key=\? AND started_at>\?"),
    ],
)
def test_each_filter_is_read_by_an_index(conn: sqlite3.Connection, filters: Filters, led_by: str) -> None:
    """The window, the runs, or the tickets named lead each read, and what is beside a run is found by its key.

    A journal in a test is too small for a slow plan to show in its time, so the plan is what is held.
    """
    where = evidence._where(filters, *filters.within(NOW.date()))  # noqa: SLF001
    for query in (evidence._counted(where), evidence._page(where, 10, 0)):  # noqa: SLF001
        plan = [str(step[3]) for step in sql.execute(conn, sql.frag("EXPLAIN QUERY PLAN {}", query))]
        [runs] = [step for step in plan if re.match(r"(SEARCH|SCAN) r\b", step)]
        assert re.search(led_by, runs), plan
        assert not [step for step in plan if step.startswith("SCAN")], plan
