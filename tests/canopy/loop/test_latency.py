"""How long an external event waits for the tick that acts on it, over a journal written by hand (ROADMAP M39).

A comment, a review, a review comment, a check run, and a commit status's run each wait for the first live tick that
decided about their ticket after canopy observed them, the harness's decision as much as the overseer's; a cursor the
harness moved and a refusal decide nothing; an item no tick acted on, and one a connector backfilled, are counted apart;
the window is by the item's source time; and the report splits by local day or hour, and gives each item as data.

A run a live tick started waits from the overseer's ask, its recorded run, to its start, counted by its kind, and the
harness's own are counted but not timed, and the ask from the start of the tick it was made in; an event is timed on to
the start of the first run its acting tick started on its ticket.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Final
from unittest import mock

import pytest

from canopy.cli import latency as latency_cli
from canopy.cli.main import main
from canopy.core import db, item_numbers, records, sql
from canopy.core.vocab import (
    CheckConclusion,
    Decider,
    NumberedItem,
    RecordedKind,
    RecordedStatus,
    ReviewDraftStatus,
    ReviewItem,
    ReviewRunStatus,
    RunKind,
)
from canopy.loop import harness, latency
from tests.canopy.helpers import in_zone
from tests.canopy.scenario_helpers import dispatches

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Mapping

    from tests.canopy.scenario_helpers import Scenario
    from tests.conftest import CanopyEnv

NOW: Final = datetime(2026, 10, 8, 12, tzinfo=UTC)
PR: Final = "https://github.com/acme/api/pull/7"
#: A PR of another ticket, whose items show that canopy read each kind long before the tests' own.
EARLIER_PR: Final = "https://github.com/acme/api/pull/1"


@pytest.fixture(autouse=True)
def kinds_read(conn: sqlite3.Connection) -> None:
    """Canopy observed an item of each kind a year before, so no test's item is the first it ever read of its kind."""
    for kind in NumberedItem:
        subject = "PROJ-0" if kind is NumberedItem.COMMENT else EARLIER_PR
        item_numbers.take(conn, kind, subject, "earlier", at=at(NOW, -365 * 24 * 60))


def at(moment: datetime, minutes: float) -> str:
    """The journal's time `minutes` after `moment`."""
    return db.format_time(moment + timedelta(minutes=minutes))


def ticket(conn: sqlite3.Connection, key: str, pr: str | None = None) -> None:
    """A ticket `key`, with a unit whose PR is `pr`, if any."""
    db.touch_ticket(conn, key, "/ws")
    if pr is not None:
        records.insert(records.TicketUnit, ticket_key=key, repo="api", pr_url=pr).run(conn)


def commented(conn: sqlite3.Connection, key: str, ident: str, source_at: str, observed_at: str, **kw: str) -> None:
    """A comment on `key` at `source_at`, first observed at `observed_at`; `source="worker"` for a worker's own."""
    number = item_numbers.take(conn, NumberedItem.COMMENT, key, ident, at=observed_at)
    records.insert(
        records.ObservedComment,
        ticket=key,
        id=ident,
        author="alice",
        commented_at=source_at,
        body="Please rename it.",
        truncated=0,
        source=kw.get("source", "tracker"),
        observed_at=observed_at,
        number=number,
    ).run(conn)


def reviewed(
    conn: sqlite3.Connection,
    item: ReviewItem,
    ident: int,
    source_at: str,
    observed_at: str,
    pr: str = PR,
) -> None:
    """A review item of `pr` at `source_at`, first observed at `observed_at` and last read a day later."""
    kind = item_numbers.of_review(item)
    records.insert(
        records.ObservedReview,
        pr_url=pr,
        item=item,
        id=ident,
        bot=0,
        created_at=source_at,
        body="Looks off.",
        thread_id="PRRT_1" if item is ReviewItem.COMMENT else None,
        # A later read replaces the row's `observed_at`: its number keeps the first.
        observed_at=at(db.parse_time(observed_at), 24 * 60),
        number=item_numbers.take(conn, kind, pr, ident, at=observed_at),
    ).run(conn)


def check_completed(conn: sqlite3.Connection, run_id: int, observed_at: str) -> None:
    """A check run of `PR` a source first observed completed, failing, at `observed_at`."""
    records.insert(
        records.ObservedCheckRun,
        pr_url=PR,
        run_id=run_id,
        name="test",
        head_sha="a" * 40,
        conclusion=CheckConclusion.FAILURE,
        observed_at=observed_at,
        number=item_numbers.take(conn, NumberedItem.CHECK_RUN, PR, run_id, at=observed_at),
    ).run(conn)


def status_ended(conn: sqlite3.Connection, observed_at: str, conclusion: CheckConclusion | None) -> None:
    """A commit status run of `PR` a source first observed ended at `observed_at`; running, with no conclusion."""
    records.insert(
        records.ObservedStatusRun,
        pr_url=PR,
        name="ci/jenkins",
        head_sha="a" * 40,
        conclusion=conclusion,
        observed_at=observed_at,
    ).run(conn)


def ticked(
    conn: sqlite3.Connection,
    started_at: str,
    decided: Mapping[str, str],
    *,
    woken_by: str | None = "timer",
    decider: Decider = Decider.OVERSEER,
    dry_run: bool = False,
) -> int:
    """A tick that started at `started_at` and, a few seconds later, recorded each action of `decided` by ticket."""
    tick_id = records.insert(records.Tick, started_at=started_at, dry_run=int(dry_run), woken_by=woken_by).run(conn)
    assert tick_id.lastrowid is not None
    for key, action in decided.items():
        records.insert(
            records.Decision,
            tick_id=tick_id.lastrowid,
            ticket_key=key,
            action=action,
            rationale="r",
            created_at=at(db.parse_time(started_at), 0.1),
            decider=decider,
        ).run(conn)
    return tick_id.lastrowid


def started(
    conn: sqlite3.Connection,
    tick_id: int | None,
    kind: str,
    started_at: str,
    *,
    ticket: str | None = None,
    asked_at: str | None = None,
) -> int:
    """A run of `kind` that tick `tick_id` started at `started_at`, and its recorded run, if the overseer asked for it.

    `kind` is a worker's run kind, or a review, a revision, or a chore, each in its own table; `asked_at` is when the
    overseer asked for it, None for the harness's own.

    Returns:
        The run's id.
    """
    match kind:
        case RecordedKind.REVIEW | RecordedKind.REVISION:
            recorded = RecordedKind(kind)
            draft = None if recorded is RecordedKind.REVIEW else drafted(conn)
            run = records.insert(
                records.ReviewRun,
                tick_id=tick_id,
                pr_url=PR,
                sha="a" * 40,
                ticket_key=ticket,
                started_at=started_at,
                log_path="r.log",
                pid=1,
                revises=draft,
                revises_version=None if draft is None else 1,
            ).run(conn)
        case RecordedKind.CHORE:
            recorded = RecordedKind.CHORE
            run = records.insert(
                records.ChoreRun,
                tick_id=tick_id,
                chore="tidy",
                started_at=started_at,
                log_path="c.log",
                pid=1,
            ).run(conn)
        case _:
            recorded = RecordedKind.DISPATCH
            assert ticket is not None
            run = records.insert(
                records.Run,
                tick_id=tick_id,
                ticket_key=ticket,
                kind=RunKind(kind),
                branch="b",
                started_at=started_at,
                log_path="w.log",
                pid=1,
            ).run(conn)
    run_id = db.rowid(run)
    if asked_at is not None:
        assert tick_id is not None
        records.insert(
            records.RecordedRun,
            tick_id=tick_id,
            kind=recorded,
            request="{}",
            ticket_key=ticket,
            status=RecordedStatus.STARTED,
            run_id=run_id,
            recorded_at=asked_at,
            closed_at=started_at,
        ).run(conn)
    return run_id


def drafted(conn: sqlite3.Connection) -> int:
    """A draft of a review of `PR` a year before, out of every window, for a revision to revise.

    Returns:
        The draft's id.
    """
    year_ago = at(NOW, -365 * 24 * 60)
    tick_id = ticked(conn, year_ago, {})
    review = records.insert(
        records.ReviewRun,
        tick_id=tick_id,
        pr_url=PR,
        sha="a" * 40,
        started_at=year_ago,
        log_path="r.log",
    ).run(conn)
    draft = records.insert(
        records.ReviewDraft,
        review_run_id=db.rowid(review),
        pr_url=PR,
        sha="a" * 40,
        status=ReviewDraftStatus.WAITING,
        created_at=year_ago,
    ).run(conn)
    return db.rowid(draft)


def rows(found: latency.Latencies) -> dict[str, tuple[object, ...]]:
    """Each row of `found` by kind: items, acted, by poll, not acted, median, p90, and from observed."""
    return {
        k.kind: (k.items, k.acted, k.by_poll, k.not_acted, k.median, k.p90, k.observed_median)
        for k in (*found.kinds, found.total)
    }


def test_each_kind_waits_for_the_first_live_tick_after_it_was_observed(conn: sqlite3.Connection) -> None:
    """A tick before canopy observed the item, or a dry run, did not act on it; the poll-woken tick after did."""
    ticket(conn, "PROJ-1", PR)
    base = NOW - timedelta(hours=2)
    ticked(conn, at(base, -1), {"PROJ-1": "wait"})
    commented(conn, "PROJ-1", "c1", at(base, 0), at(base, 1))
    reviewed(conn, ReviewItem.REVIEW, 11, at(base, 0.5), at(base, 1))
    reviewed(conn, ReviewItem.COMMENT, 12, at(base, 0.5), at(base, 1))
    reviewed(conn, ReviewItem.PR_COMMENT, 12, at(base, 0.5), at(base, 1))
    check_completed(conn, 21, at(base, 1.5))
    ticked(conn, at(base, 1.6), {"PROJ-1": "dispatch:resume"}, dry_run=True)
    ticked(conn, at(base, 2), {"PROJ-1": "dispatch:resume"}, woken_by=latency.POLL)
    found = latency.measure(conn, NOW, 7)
    assert found.days == 7
    assert rows(found) == {
        "comment": (1, 1, 1, 0, 120.0, 120.0, 60.0),
        "review": (1, 1, 1, 0, 90.0, 90.0, 60.0),
        "review_comment": (1, 1, 1, 0, 90.0, 90.0, 60.0),
        "pr_comment": (1, 1, 1, 0, 90.0, 90.0, 60.0),
        # No source time: only canopy's own part of its wait.
        "check_run": (1, 1, 1, 0, None, None, 30.0),
        "status_run": (0, 0, 0, 0, None, None, None),
        "all": (5, 5, 5, 0, 90.0, 120.0, 60.0),
    }


def test_the_harness_deciding_acts_and_a_cursor_or_a_refusal_does_not(conn: sqlite3.Connection) -> None:
    """A cursor moved and a refusal decide nothing about the ticket; the harness's own `wait` does."""
    ticket(conn, "PROJ-2")
    base = NOW - timedelta(hours=3)
    commented(conn, "PROJ-2", "c2", at(base, 0), at(base, 2))
    ticked(conn, at(base, 3), {"PROJ-2": harness.CURSOR_ACTION}, decider=Decider.HARNESS)
    ticked(conn, at(base, 4), {"PROJ-2": "refused:decided"})
    assert rows(latency.measure(conn, NOW, 7))["comment"] == (1, 0, 0, 1, None, None, None)
    ticked(conn, at(base, 10), {"PROJ-2": "wait"}, decider=Decider.HARNESS)
    assert rows(latency.measure(conn, NOW, 7))["comment"] == (1, 1, 0, 0, 600.0, 600.0, 480.0)


def test_items_no_tick_acted_on_are_counted_apart_and_canopys_own_are_not_counted(conn: sqlite3.Connection) -> None:
    """A tick deciding about another ticket acts on none of this one's; a worker's comment is no external event."""
    ticket(conn, "PROJ-3")
    ticket(conn, "PROJ-4")
    base = NOW - timedelta(hours=1)
    commented(conn, "PROJ-3", "c3", at(base, 0), at(base, 1))
    commented(conn, "PROJ-3", "c4", at(base, 0), at(base, 1), source="worker")
    # A review of a PR no ticket's unit names is no ticket's event.
    reviewed(conn, ReviewItem.REVIEW, 31, at(base, 0), at(base, 1))
    ticked(conn, at(base, 2), {"PROJ-4": "dispatch:implement"})
    found = rows(latency.measure(conn, NOW, 7))
    assert found["comment"] == (1, 0, 0, 1, None, None, None)
    assert found["review"] == (0, 0, 0, 0, None, None, None)
    assert found["all"] == (1, 0, 0, 1, None, None, None)


def test_an_item_a_ticks_own_read_observed_is_that_ticks(conn: sqlite3.Connection) -> None:
    """A tick that observed the item in its own read and then decided acted on it from when it observed it."""
    ticket(conn, "PROJ-5")
    base = NOW - timedelta(hours=1)
    commented(conn, "PROJ-5", "c5", at(base, -1), at(base, 0.05))
    ticked(conn, at(base, 0), {"PROJ-5": "wait"})
    assert rows(latency.measure(conn, NOW, 7))["comment"] == (1, 1, 0, 0, 63.0, 63.0, 0.0)


def test_the_window_is_by_the_items_source_time(conn: sqlite3.Connection) -> None:
    """An item from three days ago is in a week's window and not in a day's; a check run's is by its observation."""
    ticket(conn, "PROJ-6", PR)
    old = NOW - timedelta(days=3)
    commented(conn, "PROJ-6", "c6", at(old, 0), at(old, 1))
    check_completed(conn, 61, at(old, 1))
    commented(conn, "PROJ-6", "c7", at(NOW, -30), at(NOW, -29))
    ticked(conn, at(old, 2), {"PROJ-6": "wait"})
    ticked(conn, at(NOW, -28), {"PROJ-6": "wait"})
    with in_zone("UTC"):
        week, day = rows(latency.measure(conn, NOW, 7)), rows(latency.measure(conn, NOW, 1))
    assert (week["comment"][0], week["check_run"][0]) == (2, 1)
    assert (day["comment"][0], day["check_run"][0]) == (1, 0)


def test_status_runs_count_from_when_a_source_first_observed_them_ended(conn: sqlite3.Connection) -> None:
    """A commit status's run counts as a check run does, from when first observed ended; one still running does not."""
    ticket(conn, "PROJ-1", PR)
    base = NOW - timedelta(hours=2)
    status_ended(conn, at(base, 1), CheckConclusion.FAILURE)
    status_ended(conn, at(base, 1.5), None)
    ticked(conn, at(base, 2), {"PROJ-1": "wait"})
    found = rows(latency.measure(conn, NOW, 7))
    assert found["status_run"] == (1, 1, 0, 0, None, None, 60.0)
    assert found["all"] == (1, 1, 0, 0, None, None, 60.0)


def test_an_item_a_connector_backfilled_is_counted_apart(conn: sqlite3.Connection) -> None:
    """A PR comment made before canopy read any, in the first read of its kind on its PR, waits for no tick of the loop.

    A later one on that PR is a wait, and so is a PR's first review or first PR comment, once canopy reads their kind.
    """
    # Canopy begins to read PR comments, at `base`.
    records.delete(records.ItemNumber).where("kind = ?", NumberedItem.PR_COMMENT).run(conn)
    other = "https://github.com/acme/api/pull/8"
    ticket(conn, "PROJ-7", PR)
    ticket(conn, "PROJ-8", other)
    base = NOW - timedelta(days=1)
    reviewed(conn, ReviewItem.PR_COMMENT, 31, at(base, -3 * 24 * 60), at(base, 0))
    reviewed(conn, ReviewItem.PR_COMMENT, 32, at(base, -3 * 24 * 60 + 5), at(base, 0))
    reviewed(conn, ReviewItem.REVIEW, 41, at(base, 30), at(base, 31), pr=other)
    reviewed(conn, ReviewItem.PR_COMMENT, 42, at(base, 40), at(base, 41), pr=other)
    reviewed(conn, ReviewItem.PR_COMMENT, 33, at(base, 60), at(base, 61))
    ticked(conn, at(base, 62), {"PROJ-7": "wait", "PROJ-8": "wait"})
    found = latency.measure(conn, NOW, 7)
    by_kind = {k.kind: k for k in found.kinds}
    assert (by_kind["pr_comment"].items, by_kind["pr_comment"].backfilled) == (2, 2)
    assert (by_kind["pr_comment"].median, by_kind["pr_comment"].p90) == (720.0, 1320.0)
    assert (by_kind["review"].items, by_kind["review"].backfilled, by_kind["review"].median) == (1, 0, 1920.0)
    assert (found.total.items, found.total.backfilled) == (3, 2)
    # Each item is still measured, as data, and marked.
    assert [(i.kind, i.backfilled, i.latency) for i in found.items] == [
        (latency.Kind.PR_COMMENT, True, (3 * 24 * 60 + 62) * 60.0),
        (latency.Kind.PR_COMMENT, True, (3 * 24 * 60 + 57) * 60.0),
        (latency.Kind.REVIEW, False, 1920.0),
        (latency.Kind.PR_COMMENT, False, 1320.0),
        (latency.Kind.PR_COMMENT, False, 120.0),
    ]


def test_the_items_split_by_local_day_or_hour(conn: sqlite3.Connection) -> None:
    """Each day of the window, or each hour of the day, has a row of every kind together, by the item's local time."""
    ticket(conn, "PROJ-1")
    late = datetime(2026, 10, 7, 23, 30, tzinfo=UTC)
    early = datetime(2026, 10, 8, 3, tzinfo=UTC)
    commented(conn, "PROJ-1", "c1", at(late, 0), at(late, 1))
    ticked(conn, at(late, 2), {"PROJ-1": "wait"})
    commented(conn, "PROJ-1", "c2", at(early, 0), at(early, 1))
    ticked(conn, at(early, 3), {"PROJ-1": "wait"})

    def counted(found: latency.Latencies) -> dict[str, tuple[int, float | None]]:
        return {b.at: (b.total.items, b.total.median) for b in found.buckets if b.total.items}

    with in_zone("UTC"):
        by_day = latency.measure(conn, NOW, 2, "day")
        by_hour = latency.measure(conn, NOW, 2, "hour")
        lines = latency_cli.render(by_day)
    assert [b.at for b in by_day.buckets] == ["2026-10-07", "2026-10-08"]
    assert counted(by_day) == {"2026-10-07": (1, 120.0), "2026-10-08": (1, 180.0)}
    assert len(by_hour.buckets) == 24
    assert counted(by_hour) == {"03": (1, 180.0), "23": (1, 120.0)}
    assert lines[10:14] == [
        "",
        "local day   items  acted  by poll  not acted  backfilled  median    p90  from observed",
        "2026-10-07      1      1        0          0           0   2m00s  2m00s          1m00s",
        "2026-10-08      1      1        0          0           0   3m00s  3m00s          2m00s",
    ]
    # Nine hours ahead, both fall on the morning of the 8th.
    with in_zone("Asia/Tokyo"):
        assert counted(latency.measure(conn, NOW, 2, "day")) == {"2026-10-08": (2, 150.0)}
        assert counted(latency.measure(conn, NOW, 2, "hour")) == {"08": (1, 120.0), "12": (1, 180.0)}


def run_rows(found: latency.Latencies) -> dict[str, tuple[object, ...]]:
    """Each runs row of `found` by kind: runs, asked, ask median, ask p90, events, their median and p90, observed."""
    assert found.runs_total is not None
    return {
        r.kind: (
            r.runs,
            r.asked,
            r.ask_median,
            r.ask_p90,
            r.events,
            r.event_median,
            r.event_p90,
            r.event_observed_median,
        )
        for r in (*found.runs, found.runs_total)
    }


def test_each_run_waits_from_the_overseers_ask_to_its_start(conn: sqlite3.Connection) -> None:
    """A run the overseer asked for is timed from its ask; the harness's own is counted, untimed; each kind its row.

    A run of a dry run, and a chore the operator tried by hand, no live tick started.
    """
    ticket(conn, "PROJ-1", PR)
    base = NOW - timedelta(hours=2)
    tick_id = ticked(conn, at(base, 0), {})
    started(conn, tick_id, RunKind.IMPLEMENT, at(base, 2.5), ticket="PROJ-1", asked_at=at(base, 1))
    started(conn, tick_id, RunKind.IMPLEMENT, at(base, 3), ticket="PROJ-1", asked_at=at(base, 2.5))
    started(conn, tick_id, RecordedKind.REVIEW, at(base, 3), ticket="PROJ-1", asked_at=at(base, 1.5))
    started(conn, tick_id, RecordedKind.REVISION, at(base, 2.5), asked_at=at(base, 2))
    started(conn, tick_id, RecordedKind.CHORE, at(base, 3))
    started(conn, None, RecordedKind.CHORE, at(base, 4))
    dry = ticked(conn, at(base, 10), {}, dry_run=True)
    started(conn, dry, RunKind.RESUME, at(base, 11), ticket="PROJ-1", asked_at=at(base, 10.5))
    found = latency.measure(conn, NOW, 7)
    assert run_rows(found) == {
        "implement": (2, 2, 60.0, 90.0, 0, None, None, None),
        "review": (1, 1, 90.0, 90.0, 0, None, None, None),
        "revision": (1, 1, 30.0, 30.0, 0, None, None, None),
        "chore": (1, 0, None, None, 0, None, None, None),
        "all": (5, 4, 60.0, 90.0, 0, None, None, None),
    }
    assert [(r.kind, r.asked_at, r.ask) for r in found.started] == [
        ("implement", at(base, 1), 90.0),
        ("revision", at(base, 2), 30.0),
        ("chore", None, None),
        ("implement", at(base, 2.5), 30.0),
        ("review", at(base, 1.5), 90.0),
    ]
    # The window is by the run's start: three days on, a day's holds none of them.
    with in_zone("UTC"):
        assert run_rows(latency.measure(conn, NOW + timedelta(days=3), 1)) == {
            "all": (0, 0, None, None, 0, None, None, None),
        }


def test_a_run_the_overseer_asked_for_is_timed_from_its_ticks_start_to_the_ask(conn: sqlite3.Connection) -> None:
    """The leg before the ask, per kind of run: the tick's start to the ask; the harness's own have none."""
    ticket(conn, "PROJ-1", PR)
    base = NOW - timedelta(hours=2)
    first = ticked(conn, at(base, 0), {})
    started(conn, first, RunKind.RESUME, at(base, 95 / 60), ticket="PROJ-1", asked_at=at(base, 1.5))
    started(conn, first, RecordedKind.REVIEW, at(base, 3), ticket="PROJ-1")
    # Each ask is timed from its own tick's start.
    second = ticked(conn, at(base, 10), {})
    started(conn, second, RunKind.RESUME, at(base, 11), ticket="PROJ-1", asked_at=at(base, 10.5))
    started(conn, second, RecordedKind.CHORE, at(base, 14), asked_at=at(base, 13))
    found = latency.measure(conn, NOW, 7)
    assert [(r.kind, r.tick_started_at, r.tick_ask, r.ask) for r in found.started] == [
        ("resume", at(base, 0), 90.0, 5.0),
        ("review", at(base, 0), None, None),
        ("resume", at(base, 10), 30.0, 30.0),
        ("chore", at(base, 10), 180.0, 60.0),
    ]
    assert found.runs_total is not None
    assert {r.kind: (r.tick_ask_median, r.tick_ask_p90) for r in (*found.runs, found.runs_total)} == {
        "resume": (60.0, 90.0),
        "review": (None, None),
        "chore": (180.0, 180.0),
        "all": (90.0, 180.0),
    }
    as_json = found.runs_total.as_json()
    assert (as_json["tick_ask_median_s"], as_json["tick_ask_p90_s"]) == (90.0, 180.0)
    assert [r.as_json()["tick_ask_s"] for r in found.started] == [90.0, None, 30.0, 180.0]


def test_an_event_is_timed_to_the_first_run_its_acting_tick_started_on_its_ticket(conn: sqlite3.Connection) -> None:
    """The acting tick's worker or review on the item's ticket, whichever started first; a later tick's run is not it.

    An item whose acting tick started no run on its ticket has none, and a backfilled one is in no count.
    """
    ticket(conn, "PROJ-1", PR)
    ticket(conn, "PROJ-2")
    base = NOW - timedelta(hours=2)
    commented(conn, "PROJ-1", "c1", at(base, 0), at(base, 1))
    check_completed(conn, 21, at(base, 1.5))
    commented(conn, "PROJ-2", "c2", at(base, 0), at(base, 1))
    acting = ticked(conn, at(base, 2), {"PROJ-1": "dispatch:resume", "PROJ-2": "wait"})
    started(conn, acting, RecordedKind.REVIEW, at(base, 5), ticket="PROJ-1")
    started(conn, acting, RunKind.RESUME, at(base, 4), ticket="PROJ-1", asked_at=at(base, 3))
    later = ticked(conn, at(base, 20), {"PROJ-2": "dispatch:resume"})
    started(conn, later, RunKind.RESUME, at(base, 22), ticket="PROJ-2", asked_at=at(base, 21))
    found = latency.measure(conn, NOW, 7)
    assert [(i.ticket, i.kind, i.run_kind, i.run_started_at, i.to_run, i.to_run_observed) for i in found.items] == [
        ("PROJ-1", latency.Kind.COMMENT, "resume", at(base, 4), 240.0, 180.0),
        ("PROJ-2", latency.Kind.COMMENT, None, None, None, None),
        # No source time: only canopy's part of its wait.
        ("PROJ-1", latency.Kind.CHECK_RUN, "resume", at(base, 4), None, 150.0),
    ]
    assert run_rows(found) == {
        "resume": (2, 2, 60.0, 60.0, 2, 240.0, 240.0, 165.0),
        "review": (1, 0, None, None, 0, None, None, None),
        "all": (3, 2, 60.0, 60.0, 2, 240.0, 240.0, 165.0),
    }
    # Each kind of event counts those a run answered, and their wait to it.
    answered = {k.kind: (k.acted, k.ran, k.run_median, k.run_p90, k.run_observed_median) for k in found.kinds}
    assert answered["comment"] == (2, 1, 240.0, 240.0, 180.0)
    assert answered["check_run"] == (1, 1, None, None, 150.0)
    assert (found.total.ran, found.total.run_median, found.total.run_observed_median) == (2, 240.0, 165.0)


def test_an_event_is_matched_to_a_start_only_from_its_observation_onwards(conn: sqlite3.Connection) -> None:
    """An earlier review cannot answer a comment first observed while its worker is being started."""
    ticket(conn, "PROJ-1", PR)
    base = NOW - timedelta(hours=2)
    acting = ticked(conn, at(base, 2), {})
    started(conn, acting, RecordedKind.REVIEW, at(base, 3), ticket="PROJ-1")
    commented(conn, "PROJ-1", "c1", at(base, 1), at(base, 4))
    started(conn, acting, RunKind.RESUME, at(base, 4), ticket="PROJ-1", asked_at=at(base, 3.5))
    records.insert(
        records.Decision,
        tick_id=acting,
        ticket_key="PROJ-1",
        action="dispatch:resume",
        rationale="r",
        created_at=at(base, 4),
    ).run(conn)

    [item] = latency.measure(conn, NOW, 7).items
    assert (item.run_kind, item.to_run, item.to_run_observed) == (RunKind.RESUME, 180, 0)


def test_a_start_committed_mid_report_is_visible_to_the_next_report(
    conn: sqlite3.Connection,
    canopy_env: CanopyEnv,
) -> None:
    """A start committed between the event and run reads enters both tables on the next read."""
    writer = canopy_env.journal()
    ticket(conn, "PROJ-1", PR)
    base = NOW - timedelta(hours=2)
    commented(conn, "PROJ-1", "c1", at(base, 0), at(base, 1))
    acting = ticked(conn, at(base, 2), {"PROJ-1": "dispatch:implement"})
    query = latency._started  # noqa: SLF001 - interleave the write at the second report query

    def starting(since: str, until: str) -> sql.Select:
        started(writer, acting, RunKind.IMPLEMENT, at(base, 3), ticket="PROJ-1", asked_at=at(base, 2.5))
        return query(since, until)

    with mock.patch.object(latency, "_started", autospec=True, side_effect=starting):
        before = latency.measure(conn, NOW, 7)
    after = latency.measure(conn, NOW, 7)
    assert run_rows(before) == {"all": (0, 0, None, None, 0, None, None, None)}
    assert run_rows(after)[RunKind.IMPLEMENT] == (1, 1, 30, 30, 1, 180, 180, 120)


def test_a_review_row_that_never_launched_is_not_a_start(conn: sqlite3.Connection) -> None:
    """A review can record its run before asking the pool for a slot and then be refused."""
    ticket(conn, "PROJ-1", PR)
    base = NOW - timedelta(hours=2)
    commented(conn, "PROJ-1", "c1", at(base, 0), at(base, 1))
    acting = ticked(conn, at(base, 2), {"PROJ-1": "dispatch:resume"})
    failed = started(conn, acting, RecordedKind.REVIEW, at(base, 3), ticket="PROJ-1")
    records.update(records.ReviewRun).set(pid=None, status=ReviewRunStatus.CRASHED).where("id = ?", failed).run(conn)
    started(conn, acting, RunKind.RESUME, at(base, 4), ticket="PROJ-1", asked_at=at(base, 3.5))

    found = latency.measure(conn, NOW, 7)
    assert run_rows(found) == {
        "resume": (1, 1, 30, 30, 1, 240, 240, 180),
        "all": (1, 1, 30, 30, 1, 240, 240, 180),
    }


def test_the_overseers_dispatch_is_timed_from_its_ask(scenario: Scenario) -> None:
    """A dispatch the overseer asks for in a tick is recorded at the ask and started after its run, then timed."""
    scenario.tick(dispatches())
    [run] = latency.measure(scenario.conn, datetime.now(UTC), 1).started
    assert (run.kind, run.ticket) == (RunKind.IMPLEMENT, "PROJ-1")
    assert run.asked_at is not None
    assert run.tick_ask is not None
    assert run.tick_ask >= 0
    assert run.ask is not None
    assert run.ask >= 0


def test_the_report_is_printed_as_a_table(conn: sqlite3.Connection) -> None:
    """A row per kind and the total, each duration to the second, `-` where none is known."""
    ticket(conn, "PROJ-1", PR)
    base = NOW - timedelta(hours=2)
    commented(conn, "PROJ-1", "c1", at(base, 0), at(base, 1))
    commented(conn, "PROJ-1", "c2", at(base, 0), at(base, 1))
    check_completed(conn, 21, at(base, 1.5))
    status_ended(conn, at(base, 1.5), CheckConclusion.SUCCESS)
    ticked(conn, at(base, 2.25), {"PROJ-1": "wait"}, woken_by=latency.POLL)
    commented(conn, "PROJ-1", "c3", at(base, 60), at(base, 61))
    tick_id = records.fetch_value(conn, int, sql.select("max(id)").from_("ticks"))
    started(conn, tick_id, RunKind.RESUME, at(base, 3.5), ticket="PROJ-1", asked_at=at(base, 3))
    started(conn, tick_id, RecordedKind.CHORE, at(base, 4))
    with in_zone("UTC"):
        lines = latency_cli.render(latency.measure(conn, NOW, 7))
    assert lines == [
        "External events over 7 days, since 2026-10-02 UTC: how long each waited for a tick to act.",
        "",
        "kind            items  acted  by poll  not acted  backfilled  median    p90  from observed",
        "comment             3      2        2          1           0   2m15s  2m15s          1m15s",
        "review              0      0        0          0           0       -      -              -",
        "review comment      0      0        0          0           0       -      -              -",
        "PR comment          0      0        0          0           0       -      -              -",
        "check run           1      1        1          0           0       -      -            45s",
        "status run          1      1        1          0           0       -      -            45s",
        "all                 5      4        4          1           0   2m15s  2m15s          1m00s",
        "",
        "Of those, the events whose acting tick started a run on their ticket: how long each waited for its start.",
        "",
        "kind            ran  median    p90  from observed",
        "comment           2   3m30s  3m30s          2m30s",
        "review            0       -      -              -",
        "review comment    0       -      -              -",
        "PR comment        0       -      -              -",
        "check run         1       -      -          2m00s",
        "status run        1       -      -          2m00s",
        "all               4   3m30s  3m30s          2m15s",
        "",
        "Runs started over 7 days: how long each waited from its ask, and the events it answered from theirs.",
        "",
        "run kind  runs  asked  tick to ask  ask median  ask p90  events  event median  event p90  from observed",
        "resume       1      1          45s         30s      30s       4         3m30s      3m30s          2m15s",
        "chore        1      0            -           -        -       0             -          -              -",
        "all          2      1          45s         30s      30s       4         3m30s      3m30s          2m15s",
        "",
        "Latency runs from the item's time at its source; from observed, from when canopy first observed it.",
        "A check or status run has no source time: its latency is unknown, and the total's reads the other kinds.",
        "Backfilled: made before canopy read its kind, and first observed by its first read; in no other column.",
        "Asked: the runs the overseer asked for, timed from the ask; the harness's own record no ask.",
        "Tick to ask: the median from the start of the tick a run was asked in to its ask.",
        "Events: those whose acting tick started a run of the kind on their ticket, timed to its start.",
    ]


def test_canopy_latency_prints_the_last_days(canopy_env: CanopyEnv, capsys: pytest.CaptureFixture[str]) -> None:
    """`--json` prints it as data, in seconds, each item too; `--by` splits it; `--days` takes at least one day."""
    conn = canopy_env.journal()
    now = datetime.now(UTC)
    ticket(conn, "PROJ-1")
    commented(conn, "PROJ-1", "c1", at(now, -10), at(now, -9))
    ticked(conn, at(now, -8), {"PROJ-1": "wait"}, woken_by=latency.POLL)
    assert main(["latency"]) == 0
    line = ["comment", "1", "1", "1", "0", "0", "2m00s", "2m00s", "1m00s"]
    assert capsys.readouterr().out.splitlines()[3].split() == line
    assert main(["latency", "--days", "2", "--json"]) == 0
    found = json.loads(capsys.readouterr().out)
    assert found["days"] == 2
    assert found["kinds"][0] == {
        "kind": "comment",
        "items": 1,
        "acted": 1,
        "by_poll": 1,
        "not_acted": 0,
        "backfilled": 0,
        "median_s": 120.0,
        "p90_s": 120.0,
        "observed_median_s": 60.0,
        "ran": 0,
        "run_median_s": None,
        "run_p90_s": None,
        "run_observed_median_s": None,
    }
    assert [k["kind"] for k in found["kinds"]] == [
        "comment",
        "review",
        "review_comment",
        "pr_comment",
        "check_run",
        "status_run",
    ]
    assert found["total"]["items"] == 1
    assert "by" not in found
    assert found["items"] == [
        {
            "kind": "comment",
            "ticket": "PROJ-1",
            "source_at": at(now, -10),
            "observed_at": at(now, -9),
            "backfilled": False,
            "acted_at": at(now, -8),
            "by_poll": True,
            "latency_s": 120.0,
            "observed_s": 60.0,
            "run_kind": None,
            "run_started_at": None,
            "to_run_s": None,
            "to_run_observed_s": None,
        },
    ]
    assert found["runs"] == []
    assert found["runs_total"] == {
        "kind": "all",
        "runs": 0,
        "asked": 0,
        "events": 0,
        "tick_ask_median_s": None,
        "tick_ask_p90_s": None,
        "ask_median_s": None,
        "ask_p90_s": None,
        "event_median_s": None,
        "event_p90_s": None,
        "event_observed_median_s": None,
    }
    assert found["started"] == []
    assert main(["latency", "--by", "hour", "--json"]) == 0
    found = json.loads(capsys.readouterr().out)
    assert found["by"] == "hour"
    assert [b["at"] for b in found["buckets"]] == [f"{hour:02d}" for hour in range(24)]
    assert sum(b["items"] for b in found["buckets"]) == 1
    assert main(["latency", "--by", "day"]) == 0
    assert "local day" in capsys.readouterr().out
    assert main(["latency", "--days", "0"]) == 2
    assert main(["latency", "--by", "week"]) == 2
