"""What changed (DESIGN §11): each figure over two windows written by hand, the guards on what it says, its reads."""

import json
import re
import sqlite3
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime, timedelta
from typing import Final
from unittest import mock

import pytest

from canopy.core import db, health, records, samples
from canopy.core.vocab import ResumeReason, RunKind, RunStatus
from canopy.serve import insights
from canopy.serve.insights import Changes, Figure, Metric, Verdict
from tests.canopy.helpers import in_zone, present, worker_ran

NOW: Final = datetime(2026, 11, 8, 12, tzinfo=UTC)
#: The first moment of the last 7 days, in UTC.
START: Final = datetime(2026, 11, 2, tzinfo=UTC)
WEEK: Final = 7


@pytest.fixture(autouse=True)
def utc() -> Iterator[None]:
    """This machine's clock in UTC, so a window starts where the tests say."""
    with in_zone("UTC"):
        yield


def at(days: float, hours: float = 0) -> str:
    """The journal time `days` and `hours` after the window starts; before it when negative."""
    return db.format_time(START + timedelta(days=days, hours=hours))


def figure(
    found: Changes,
    metric: Metric,
    kind: RunKind | None = None,
    reason: ResumeReason | None = None,
) -> Figure:
    """The one figure of `metric`, `kind`, and `reason`."""
    [only] = [f for f in found.figures if (f.metric, f.kind, f.reason) == (metric, kind, reason)]
    return only


def failed(conn: sqlite3.Connection, started: str, note: str, *, key: str) -> int:
    """A run of `key` that failed, as the harness explained it: return its id."""
    run_id = worker_ran(conn, RunKind.IMPLEMENT, started, key=key, status=RunStatus.FAILED)
    records.update(records.Run).set(result_json=json.dumps({"harness": note})).where("id = ?", run_id).run(conn)
    return run_id


def landed(
    conn: sqlite3.Connection,
    started: str,
    *,
    key: str,
    cost: float,
    hours: float,
    resumes: Sequence[ResumeReason] = (),
) -> list[int]:
    """A ticket marked done `hours` after its first run started, at `cost` in all, resumed for each of `resumes`.

    Returns its runs.
    """
    first = db.parse_time(started)
    runs = [
        worker_ran(
            conn,
            RunKind.RESUME if n else RunKind.IMPLEMENT,
            db.format_time(first + timedelta(minutes=n)),
            key=key,
            cost=cost / (len(resumes) + 1),
            reasons=[resumes[n - 1]] if n else [],
        )
        for n in range(len(resumes) + 1)
    ]
    done = db.format_time(first + timedelta(hours=hours))
    records.update(records.Ticket).set(done=1).where("key = ?", key).run(conn)
    tick = present(records.insert(records.Tick, started_at=done, dry_run=0).run(conn).lastrowid)
    records.insert(
        records.Decision,
        tick_id=tick,
        ticket_key=key,
        action="done",
        rationale="merged",
        created_at=done,
    ).run(conn)
    return runs


def said(
    conn: sqlite3.Connection,
    when: str,
    source: str,
    *,
    key: str,
    run: int | None = None,
    sub: str | None = None,
) -> None:
    """A message of `key`'s conversation: a worker's question of `run`, or what the operator said."""
    records.insert(
        records.Message,
        subject_kind="ticket",
        subject_id=key,
        at=when,
        source=source,
        kind="question" if run else "reply",
        channel="run" if run else "web",
        run_id=run,
        submission=sub,
        body="x",
    ).run(conn)


def test_a_window_holds_the_runs_that_started_from_its_first_midnight_and_the_days_before_end_there(
    conn: sqlite3.Connection,
) -> None:
    """Both windows' edges: the first moment of each is in it, and the last before it is not."""
    before = [
        worker_ran(conn, RunKind.IMPLEMENT, when, key="A-1")
        for when in (at(-28), db.format_time(START - timedelta(milliseconds=1)))
    ]
    worker_ran(conn, RunKind.IMPLEMENT, db.format_time(START - timedelta(days=28, milliseconds=1)), key="A-1")
    after = worker_ran(conn, RunKind.IMPLEMENT, at(0), key="A-1")
    found = insights.changes(conn, NOW, WEEK)
    assert (str(found.after.first), str(found.after.last)) == ("2026-11-02", "2026-11-08")
    assert (str(found.before.first), str(found.before.last)) == ("2026-10-05", "2026-11-01")
    assert found.before.until == found.after.since == at(0)
    ended = figure(found, Metric.FAILED)
    assert (ended.before.n, ended.after.n) == (len(before), 1) == (2, 1)
    assert after


def test_a_share_that_moved_is_said_with_its_runs_and_which_way_is_better(conn: sqlite3.Connection) -> None:
    """40 tickets a run each, none failed, then 20 of which half did: found, a move for the worse."""
    for n in range(40):
        worker_ran(conn, RunKind.IMPLEMENT, at(-1 - n % 28, 1), key=f"A-{n}")
    for n in range(20):
        status = RunStatus.CRASHED if n < 10 else RunStatus.DONE
        worker_ran(conn, RunKind.IMPLEMENT, at(n % 6), key=f"B-{n}", status=status)
    found = insights.changes(conn, NOW, WEEK)
    ended = figure(found, Metric.FAILED)
    assert (ended.before.hits, ended.before.n, ended.after.hits, ended.after.n) == (0, 40, 10, 20)
    assert (ended.before.value, ended.after.value, ended.verdict) == (0, 0.5, Verdict.MOVED)
    # The share of one kind takes the side; that of all kinds together may only have more of the kind that fails most.
    alone = figure(found, Metric.FAILED, kind=RunKind.IMPLEMENT)
    assert (alone.before.value, alone.after.value, alone.verdict, alone.good) == (0, 0.5, Verdict.MOVED, False)
    assert ended.good is None
    counted = present(ended.after.counted)
    assert (counted.total, counted.ids, counted.statuses) == (10, None, insights.FAILED)
    assert ended.before.counted is None
    # Nothing was resumed, so nothing is said of resumes.
    assert figure(found, Metric.RESUMED).verdict is Verdict.STEADY
    assert figure(found, Metric.RESUMED).good is None


def test_more_resumes_for_one_reason_are_not_fewer_for_another(conn: sqlite3.Connection) -> None:
    """A review sends every ticket back once, before and after, while CI goes from half of them to each one, twice.

    As a share of runs the review's would fall from 40% to a quarter, by arithmetic alone.
    """
    ci, review = ResumeReason.CI, ResumeReason.REVIEW
    before = [
        landed(conn, at(-20, n / 9), key=f"A-{n}", cost=1, hours=5, resumes=[review, *[ci] * (n % 2)])
        for n in range(80)
    ]
    after = [landed(conn, at(1, n / 9), key=f"B-{n}", cost=1, hours=5, resumes=[ci, review, ci]) for n in range(40)]
    found = insights.changes(conn, NOW, WEEK)
    reviewed, checked = (figure(found, Metric.RESUMED_FOR, reason=why) for why in (review, ci))
    assert (reviewed.before.value, reviewed.after.value, reviewed.verdict) == (1, 1, Verdict.STEADY)
    assert (checked.before.value, checked.after.value, checked.verdict) == (0.5, 1, Verdict.MOVED)
    assert checked.good is False
    # Two resumes for CI are one ticket, which the link opens by the first of them.
    assert present(checked.after.counted).ids == [runs[1] for runs in after]
    assert present(reviewed.after.counted).ids == [runs[2] for runs in after]
    assert present(checked.before.counted).ids == [runs[2] for runs in before[1::2]]
    assert present(checked.after.of).ids == [runs[0] for runs in after]


def test_fewer_new_tickets_of_the_same_life_are_never_better_or_worse(conn: sqlite3.Connection) -> None:
    """Every ticket is resumed three times, one to three weeks on: starting fewer leaves the week mostly resumes."""
    tickets = [(-49 + n // 6, n) for n in range(6 * 49)] + [(n // 2, 1000 + n) for n in range(2 * 7)]
    for day, n in tickets:
        for later in (0, 7, 14, 21):
            if day + later < 7:
                kind, why = (RunKind.RESUME, [ResumeReason.REVIEW]) if later else (RunKind.IMPLEMENT, [])
                worker_ran(conn, kind, at(day + later), key=f"A-{n}", reasons=why)
    resumed = figure(insights.changes(conn, NOW, WEEK), Metric.RESUMED)
    assert (resumed.before.value, resumed.after.value) == (0.75, pytest.approx(0.9))
    assert (resumed.verdict, resumed.good) == (Verdict.MOVED, None)


def test_more_runs_of_the_kind_that_fails_most_are_never_better_or_worse(conn: sqlite3.Connection) -> None:
    """Neither kind fails more: one implement in ten and three resumes in ten, but the week has far more resumes."""
    for first, days, implements, resumes in ((-28, 28, 400, 100), (0, 7, 100, 400)):
        for kind, runs, failing in ((RunKind.IMPLEMENT, implements, 1), (RunKind.RESUME, resumes, 3)):
            for n in range(runs):
                status = RunStatus.FAILED if n % 10 < failing else RunStatus.DONE
                worker_ran(conn, kind, at(first + days * n / runs), key=f"{kind}{first}-{n}", status=status)
    found = insights.changes(conn, NOW, WEEK)
    ended = figure(found, Metric.FAILED)
    assert (ended.before.value, ended.after.value) == (pytest.approx(0.14), pytest.approx(0.26))
    assert (ended.verdict, ended.good) == (Verdict.MOVED, None)
    by_kind = [f for f in found.figures if f.metric is Metric.FAILED and f.kind in {RunKind.IMPLEMENT, RunKind.RESUME}]
    assert [f.verdict for f in by_kind] == [Verdict.STEADY] * 2


def test_a_reply_s_resumes_moving_is_neither_better_nor_worse(conn: sqlite3.Connection) -> None:
    for n in range(40):
        landed(conn, at(-20, n / 9), key=f"A-{n}", cost=1, hours=5)
    for n in range(20):
        landed(conn, at(1, n / 9), key=f"B-{n}", cost=1, hours=5, resumes=[ResumeReason.REPLY])
    reply = figure(insights.changes(conn, NOW, WEEK), Metric.RESUMED_FOR, reason=ResumeReason.REPLY)
    assert (reply.verdict, reply.good) == (Verdict.MOVED, None)


def test_a_retired_fix_ci_run_is_a_resume_for_ci(conn: sqlite3.Connection) -> None:
    [first, second] = landed(conn, at(1), key="A-1", cost=1, hours=5, resumes=[ResumeReason.CONFLICT])
    records.update(records.Run).set(kind=RunKind.FIX_CI).where("id = ?", second).run(conn)
    found = insights.changes(conn, NOW, WEEK)
    for why in (ResumeReason.CI, ResumeReason.CONFLICT):
        side = figure(found, Metric.RESUMED_FOR, reason=why).after
        assert (present(side.counted).ids, present(side.of).ids) == ([second], [first])


@pytest.mark.parametrize(("runs", "verdict"), [(9, Verdict.THIN), (10, Verdict.MOVED)])
def test_under_ten_samples_on_a_side_is_too_few_to_say(conn: sqlite3.Connection, runs: int, verdict: Verdict) -> None:
    """Every run failing where none did is still nothing to say of nine runs."""
    for n in range(40):
        worker_ran(conn, RunKind.IMPLEMENT, at(-1 - n % 28, 1), key=f"A-{n}")
    for n in range(runs):
        worker_ran(conn, RunKind.IMPLEMENT, at(n % 6), key=f"B-{n}", status=RunStatus.CRASHED)
    ended = figure(insights.changes(conn, NOW, WEEK), Metric.FAILED)
    assert (ended.after.n, ended.after.hits, ended.verdict) == (runs, runs, verdict)
    assert (ended.after.value is None) == (verdict is Verdict.THIN)


def test_one_ticket_s_bad_week_is_not_the_workspace_s(conn: sqlite3.Connection) -> None:
    """Eight failures in twenty runs say something of the workspace over eight tickets, and nothing over one."""
    for n in range(40):
        worker_ran(conn, RunKind.IMPLEMENT, at(-1 - n % 28, 1), key=f"A-{n}")
    for n in range(20):
        worker_ran(
            conn,
            RunKind.IMPLEMENT,
            at(n % 6),
            key=f"B-{n}" if n >= 8 else "B-0",
            status=RunStatus.FAILED if n < 8 else RunStatus.DONE,
        )
    assert figure(insights.changes(conn, NOW, WEEK), Metric.FAILED).verdict is Verdict.STEADY
    for n, [run_id] in enumerate(conn.execute("SELECT id FROM runs WHERE ticket_key = 'B-0' ORDER BY id").fetchall()):
        db.touch_ticket(conn, f"C-{n}", "/ws")
        records.update(records.Run).set(ticket_key=f"C-{n}").where("id = ?", run_id).run(conn)
    assert figure(insights.changes(conn, NOW, WEEK), Metric.FAILED).verdict is Verdict.MOVED


def test_what_a_landed_ticket_took_is_its_median_by_when_it_landed(conn: sqlite3.Connection) -> None:
    """Twelve tickets at $4 in 50 hours, some resumed, then ten at $1 in 5, each in one run; cost has no better way."""
    before = [
        landed(
            conn,
            at(-20, n),
            key=f"A-{n}",
            cost=4 + n / 10,
            hours=50 + n,
            resumes=[ResumeReason.CI] if n < 9 else [],
        )
        for n in range(12)
    ]
    after = [landed(conn, at(1, n), key=f"B-{n}", cost=1 + n / 10, hours=5 + n) for n in range(10)]
    # Started before the window and landed in it: this window's.
    after.append(landed(conn, at(-1), key="B-99", cost=1.45, hours=30))
    found = insights.changes(conn, NOW, WEEK)
    cost, took, once = (figure(found, m) for m in (Metric.COST_TO_LAND, Metric.TIME_TO_LAND, Metric.ONE_RUN))
    assert (cost.before.n, cost.after.n, cost.verdict, cost.good) == (12, 11, Verdict.MOVED, None)
    assert (cost.before.value, cost.after.value) == (pytest.approx(4.55), pytest.approx(1.45))
    assert (took.before.value, took.after.value, took.good) == (55.5, 10, True)
    assert (once.before.hits, once.before.n, once.after.hits, once.after.n, once.good) == (3, 12, 11, 11, True)
    runs = sorted(run for ticket in before for run in ticket)
    assert present(cost.before.of).ids == present(took.before.of).ids == runs
    # A ticket is its first run, so the runs a link opens are as many as the tickets it counts.
    assert present(once.before.of).ids == sorted(ticket[0] for ticket in before)
    assert present(once.after.counted).ids == sorted(ticket[0] for ticket in after)


def test_a_median_that_moved_by_little_is_steady_however_sure(conn: sqlite3.Connection) -> None:
    """Every ticket of the window a tenth cheaper than any before: surely lower, and not by enough to say."""
    for n in range(40):
        landed(conn, at(-20, n), key=f"A-{n}", cost=1 + n / 10_000, hours=5)
    for n in range(20):
        landed(conn, at(1, n), key=f"B-{n}", cost=0.9 + n / 10_000, hours=5)
    cost = figure(insights.changes(conn, NOW, WEEK), Metric.COST_TO_LAND)
    assert (cost.p < 0.001, cost.enough, cost.verdict) == (True, False, Verdict.STEADY)


def test_a_question_waits_until_the_operator_s_next_message_in_the_window_that_came_in(
    conn: sqlite3.Connection,
) -> None:
    """A question asked before the window and answered in it is its; an instruction is no answer, nor a second reply."""
    run = worker_ran(conn, RunKind.IMPLEMENT, at(-1), key="A-1")
    said(conn, at(0, -2), "worker", key="A-1", run=run)
    said(conn, at(0, 1), "operator", key="A-1", sub="instruction/1")
    said(conn, at(0, 3), "operator", key="A-1")
    said(conn, at(0, 9), "operator", key="A-1")
    # Another ticket's question, still waiting.
    waiting = worker_ran(conn, RunKind.IMPLEMENT, at(1), key="A-2")
    said(conn, at(1), "worker", key="A-2", run=waiting)
    with mock.patch.object(samples, "THIN_BELOW", 1):
        wait = figure(insights.changes(conn, NOW, WEEK), Metric.ANSWER_WAIT)
    assert (wait.before.n, wait.after.n, wait.after.value) == (0, 1, 5)
    assert present(wait.after.of).ids == [run]


def test_a_failure_seen_on_three_tickets_and_never_in_the_days_before_is_new(conn: sqlite3.Connection) -> None:
    """Alike but for what each was on; one also seen before, or on two tickets, however often, is not new."""
    for n in range(40):
        worker_ran(conn, RunKind.IMPLEMENT, at(-1 - n % 28), key=f"A-{n}")
    for n in range(20):
        worker_ran(conn, RunKind.IMPLEMENT, at(n % 6, 1), key=f"B-{n}")
    failed(conn, at(-3), "the lock was held by pid 41", key="A-1")
    for n in range(3):
        failed(conn, at(n), f"the lock was held by pid {n}", key=f"B-{n}")
    for n in range(6):
        failed(conn, at(n), "out of memory", key=f"B-{n % 2}")
    new = [failed(conn, at(n, 2), f"push of agent/B-{n} refused: check {n} failed", key=f"B-{n}") for n in range(3)]
    [only] = [f for f in insights.changes(conn, NOW, WEEK).figures if f.metric is Metric.NEW_FAILURE]
    assert (only.verdict, only.good, only.status, only.before.hits) == (Verdict.MOVED, False, RunStatus.FAILED, 0)
    assert only.note == "push of agent/B-2 refused: check 2 failed"
    assert (only.after.hits, only.after.n, present(only.after.counted).ids) == (3, 32, new)


@pytest.mark.parametrize(("before", "verdict"), [(29, Verdict.THIN), (30, Verdict.MOVED)])
def test_a_failure_is_new_only_against_as_many_runs_as_it_came_in(
    conn: sqlite3.Connection,
    before: int,
    verdict: Verdict,
) -> None:
    """A young workspace, busier now than before: that 29 runs never failed so says little of the 30 since."""
    for n in range(before):
        worker_ran(conn, RunKind.IMPLEMENT, at(-1 - n % 28), key=f"A-{n}")
    for n in range(27):
        worker_ran(conn, RunKind.IMPLEMENT, at(n % 6), key=f"B-{n}")
    for n in range(3):
        failed(conn, at(n), "out of memory", key=f"C-{n}")
    new = figure(insights.changes(conn, NOW, WEEK), Metric.NEW_FAILURE)
    assert (new.before.n, new.after.n, new.verdict) == (before, 30, verdict)
    assert new.after.hits == (3 if verdict is Verdict.MOVED else 0)


def test_a_failure_seen_before_is_said_when_it_comes_far_more_often(conn: sqlite3.Connection) -> None:
    """One that began the day before the window is no new failure, and still no news to miss: 1 of 81 runs, then 12."""
    for n in range(80):
        worker_ran(conn, RunKind.IMPLEMENT, at(-1 - n % 28), key=f"A-{n}")
    first = failed(conn, at(-1), "the push was refused", key="A-80")
    for n in range(20):
        worker_ran(conn, RunKind.IMPLEMENT, at(n % 6), key=f"B-{n}")
    again = [failed(conn, at(n % 6, 1), "the push was refused", key=f"C-{n}") for n in range(12)]
    known = figure(insights.changes(conn, NOW, WEEK), Metric.KNOWN_FAILURE)
    assert (known.verdict, known.good, known.note) == (Verdict.MOVED, False, "the push was refused")
    assert (known.before.hits, known.before.n, known.after.hits, known.after.n) == (1, 81, 12, 32)
    assert (present(known.before.counted).ids, present(known.after.counted).ids) == ([first], again)
    # All on one ticket, it is that ticket's trouble.
    for run_id in again:
        records.update(records.Run).set(ticket_key="C-0").where("id = ?", run_id).run(conn)
    assert figure(insights.changes(conn, NOW, WEEK), Metric.KNOWN_FAILURE).verdict is Verdict.STEADY


def test_a_failure_that_stopped_moved_for_the_better(conn: sqlite3.Connection) -> None:
    """Chosen to test by how often it came on both sides, so one that no longer comes is read as well."""
    for n in range(60):
        failed(conn, at(-1 - n % 28), "out of memory", key=f"A-{n}")
        worker_ran(conn, RunKind.IMPLEMENT, at(-1 - n % 28), key=f"B-{n}")
    for n in range(30):
        worker_ran(conn, RunKind.IMPLEMENT, at(n % 6), key=f"C-{n}")
    known = figure(insights.changes(conn, NOW, WEEK), Metric.KNOWN_FAILURE)
    assert (known.verdict, known.good, known.note) == (Verdict.MOVED, True, "out of memory")
    assert (known.before.hits, known.after.hits, known.after.counted) == (60, 0, None)


def test_a_failure_as_common_as_before_is_steady(conn: sqlite3.Connection) -> None:
    """The share it takes of the runs that ended has to double, or halve, however sure the difference is."""
    for n in range(4000):
        worker_ran(conn, RunKind.IMPLEMENT, at(-1 - n % 28), key=f"A-{n}")
    for n in range(1000):
        worker_ran(conn, RunKind.IMPLEMENT, at(n % 6), key=f"B-{n}")
    for n in range(800):
        failed(conn, at(-1 - n % 28), "out of memory", key=f"C-{n}")
    for n in range(300):
        failed(conn, at(n % 6), "out of memory", key=f"D-{n}")
    known = figure(insights.changes(conn, NOW, WEEK), Metric.KNOWN_FAILURE)
    assert (known.p < 0.001, known.enough, known.verdict) == (True, False, Verdict.STEADY)


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ("the push of agent/ABC-92 was refused", "the push of agent/ABC-9 was refused"),
        ("no slot in /home/me/.treehouse/web-1/3/web", "no slot in ~/pool/web-2/11/web"),
        ("ran past its 60 minutes", "ran past its 90 minutes"),
        ("see https://ci.example/a/1?x=2 for why", "see https://ci.example/b for why"),
        ("commit 3f9c2a1b is not on the branch", "commit 9988aa0 is not on the branch"),
    ],
)
def test_two_notes_of_one_failure_have_one_signature(one: str, other: str) -> None:
    assert insights.signature(one) == insights.signature(other)
    assert insights.signature(one) != insights.signature("the worker's output had no result")


def test_with_no_days_the_shortest_window_with_enough_to_say_is_read(conn: sqlite3.Connection) -> None:
    """A run a day is thin in a week and enough in a fortnight; an empty journal reads the longest, and says nothing."""
    empty = insights.changes(conn, NOW)
    assert (empty.days, empty.of(Verdict.MOVED), empty.of(Verdict.THIN)) == (30, 0, len(empty.figures))
    for n in range(70):
        worker_ran(conn, RunKind.IMPLEMENT, at(6 - n), key=f"A-{n}")
    with mock.patch.object(insights, "_from_landed", autospec=True, return_value=()):
        assert insights.changes(conn, NOW).days == 14


def test_failures_agree_with_the_health_reports(conn: sqlite3.Connection) -> None:
    """The workers' failed share is the health report's own two counts, whatever each run ended as."""
    for n, status in enumerate(RunStatus):
        for kind in RunKind:
            worker_ran(conn, kind, at(1, n), key=f"A-{n}", status=status)
    workers = [o for o in health.report(conn, NOW, WEEK).outcomes if o.kind == "workers"]
    ended = figure(insights.changes(conn, NOW, WEEK), Metric.FAILED).after
    assert ended.hits == sum(o.runs for o in workers if o.failed) > 0
    assert ended.n == sum(o.runs for o in workers)


def test_every_read_is_bounded_by_its_window_or_a_key(conn: sqlite3.Connection) -> None:
    """No figure reads a table whole: a journal in a test is too small for a slow plan to show, so the plan is held."""
    landed(conn, at(1), key="A-1", cost=1, hours=5)
    pr = "https://github.com/acme/web/pull/7"
    run = worker_ran(conn, RunKind.RESUME, at(1, 1), key="A-1", prs={"web": pr}, reasons=[ResumeReason.CI])
    said(conn, at(1, 1), "worker", key="A-1", run=run)
    said(conn, at(1, 2), "operator", key="A-1")
    asked: list[str] = []
    conn.set_trace_callback(asked.append)
    insights.changes(conn, NOW, WEEK)
    conn.set_trace_callback(None)
    reads = [q for q in asked if q.startswith(("SELECT", "WITH"))]
    assert len(reads) >= 10
    for query in reads:
        # What the read was handed as a list of its own, by its name or the one the query gives it.
        names = ["json_each", *re.findall(r"json_each\(.*?\) (\w+)", query)]
        given = {f"SCAN {name} VIRTUAL TABLE INDEX 1:" for name in names}
        plan = [str(step[3]) for step in conn.execute(f"EXPLAIN QUERY PLAN {query}")]
        scans = [step for step in plan if step.startswith("SCAN") and step not in given]
        assert not scans, (query, plan)
        if re.search(r"FROM runs\b", query) and "started_at >=" in query:
            assert any("runs_spent (started_at>" in step for step in plan), (query, plan)
