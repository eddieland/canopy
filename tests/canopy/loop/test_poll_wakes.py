"""The loop's poll ends its wait when a tick would record or list something new (DESIGN §39, ROADMAP M39).

Each story runs the loop with a `tracker` and a `vcs` source, both the fake connector, polled every two minutes, ticks
thirty minutes apart with idle pacing off, and five minutes the least gap between them. The tracker's answer changes
during the first wait, from the loop's clock's minute 0 on, so the poll at minute 2 reads it.
"""

from __future__ import annotations

import json
from datetime import timedelta
from typing import TYPE_CHECKING, Final
from unittest import mock

import pytest

from canopy.core import connector_runs, db
from canopy.core.vocab import Decider, TickStatus
from canopy.infra import lock
from canopy.loop import tick
from tests.canopy.helpers import DRAFTS_PR, KEY, LABEL, waits
from tests.canopy.scenario_helpers import dispatches, loops, pushes

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Callable, Sequence
    from pathlib import Path

    from canopy.core.context import Context
    from tests.canopy.scenario_helpers import Scenario

#: Both sources, the fake connector playing each under its own name. The loop's clock is a fake one, and the journal's
#: the wall's, so a poll minutes before a tick on the first ended moments before it on the second: each tick reads for
#: itself, as these stories tell what it reads.
SOURCES: Final = {
    "every_minutes": 2,
    "reuse_poll_seconds": 0,
    "sources": {
        "jira": {"kind": "tracker", "cmd": "connector jira", "timeout_minutes": 1},
        "github": {"kind": "vcs", "cmd": "connector github", "timeout_minutes": 1},
    },
}
#: Ticks thirty minutes apart, idle pacing off, and at least five minutes from one's start to the next's.
PACE: Final = {"interval_minutes": 30, "idle_max_minutes": 30, "min_gap_minutes": 5}
#: An authorized replier's comment on KEY.
REPLY: Final[dict[str, object]] = {
    "kind": "comment",
    "ticket": KEY,
    "id": "10001",
    "author": "acc-1",
    "time": "2026-10-20T10:00Z",
    "body": "Go.",
}


def ticket(
    *,
    labels: Sequence[dict[str, object]] = (),
    state: str = "open",
    title: str = "Fix the build",
) -> dict[str, object]:
    """KEY's `ticket` line, as the tracker shows it."""
    return {"kind": "ticket", "key": KEY, "title": title, "state": state, "labels": list(labels)}


def labeled(*more: dict[str, object], state: str = "open", title: str = "Fix the build") -> dict[str, object]:
    """KEY's `ticket` line with the queue label, and `more` labels after it."""
    return ticket(labels=[{"name": LABEL}, *more], state=state, title=title)


@pytest.fixture
def polled(scenario: Scenario, connector_state: Path) -> Path:
    """The two sources and the pace configured, and KEY seen. Yields the connector's state."""
    scenario.configures("private", connect=SOURCES)
    scenario.configures(loop=PACE, trust={"authorized_repliers": ["acc-1"]})
    scenario.seen(KEY)
    return connector_state


@pytest.mark.usefixtures("git_pool")
def test_a_poll_that_changes_a_harness_decision_ends_the_wait_no_sooner_than_the_minimum_gap(
    scenario: Scenario,
    polled: Path,
) -> None:
    tracker_shows(polled, labeled())
    scenario.polls()
    scenario.starts(dispatches())
    # The label is off KEY as the loop starts, so the overseer is left KEY; once back on, the harness waits on its run.
    tracker_shows(polled, ticket())
    looped = loops(scenario, *waits(KEY), at={0: lambda: tracker_shows(polled, labeled())})
    assert looped.woken_by == ["start", "poll"]
    assert looped.started == [0, 5]  # the poll at minute 2 ended the wait, which the gap held to minute 5
    first, second = looped.ticks
    assert (first.overseer_ran, second.overseer_ran, second.status) == (True, False, TickStatus.OK)
    assert 'msg="wait ended" by=poll' in looped.printed
    decided = scenario.conn.execute(
        "SELECT ticket_key, action FROM decisions WHERE tick_id = ? AND decider = ? AND ticket_key IS NOT NULL",
        (second.id, Decider.HARNESS),
    ).fetchall()
    assert [tuple(r) for r in decided] == [(KEY, "wait")]


@pytest.mark.parametrize(
    ("before", "after"),
    [
        pytest.param([labeled()], [labeled(), REPLY], id="a new comment"),
        pytest.param([labeled()], [labeled({"name": "needs-human"})], id="a row"),
    ],
)
def test_a_poll_that_lists_something_new_to_the_overseer_ends_the_wait(
    scenario: Scenario,
    polled: Path,
    before: Sequence[dict[str, object]],
    after: Sequence[dict[str, object]],
) -> None:
    tracker_shows(polled, *before)
    looped = loops(scenario, *waits(KEY), at={0: lambda: tracker_shows(polled, *after)})
    assert (looped.woken_by, looped.started) == (["start", "poll"], [0, 5])


@pytest.mark.usefixtures("git_pool")
def test_a_poll_that_newly_lists_a_ticket_the_harness_waited_on_ends_the_wait(
    scenario: Scenario,
    polled: Path,
) -> None:
    tracker_shows(polled, labeled())
    scenario.polls()
    scenario.starts(dispatches())
    # The harness waits on KEY's run until the tracker shows KEY closed, which leaves it to the overseer.
    looped = loops(scenario, *waits(KEY), at={0: lambda: tracker_shows(polled, labeled(state="closed"))})
    assert (looped.woken_by, looped.started) == (["start", "poll"], [0, 5])
    assert [t.overseer_ran for t in looped.ticks] == [False, True]


@pytest.mark.parametrize(
    ("again", "exit_code"),
    [
        pytest.param(lambda: [labeled(), REPLY], 0, id="the same"),
        pytest.param(lambda: [labeled(), REPLY], 7, id="nonzero exit"),
        pytest.param(lambda: [labeled(title="Fix the build, again"), {**REPLY, "body": "Edited."}], 0, id="an edit"),
    ],
)
def test_a_poll_that_reads_only_what_the_latest_tick_saw_ends_no_wait(
    scenario: Scenario,
    polled: Path,
    again: Callable[[], list[dict[str, object]]],
    exit_code: int,
) -> None:
    tracker_shows(polled, labeled(), REPLY)
    looped = loops(scenario, *waits(KEY), at={0: lambda: tracker_shows(polled, *again(), exit_code=exit_code)})
    assert (looped.woken_by, looped.started) == (["start", "timer"], [0, 30])


def test_a_tick_a_poll_woke_is_not_idle_so_the_wait_after_it_is_not_lengthened(
    scenario: Scenario,
    polled: Path,
) -> None:
    scenario.configures(loop={"idle_max_minutes": 120})
    tracker_shows(polled, labeled())
    looped = loops(scenario, *waits(KEY), ticks=3, at={0: lambda: tracker_shows(polled, labeled(), REPLY)})
    # The comment wakes the loop at minute 5; the overseer's look at it is no second look, so the timer comes 30
    # minutes on, not 60, and the tick it brings, which finds nothing new, is idle.
    assert (looped.woken_by, looped.started) == (["start", "poll", "timer"], [0, 5, 35])
    assert [t.idle for t in looped.ticks] == [False, False, True]


def test_a_failed_poll_ends_the_wait_once_and_the_first_whole_read_ends_it_again(
    scenario: Scenario,
    polled: Path,
) -> None:
    tracker_shows(polled, labeled())
    looped = loops(
        scenario,
        *waits(KEY),
        ticks=3,
        at={0: lambda: tracker_fails(polled), 16: lambda: tracker_shows(polled, labeled())},
    )
    # Failed from minute 0: the poll at 2 ends the wait, and the tick at 5 reads it failed and raises it. The polls at
    # 7 to 15 fail too and end nothing; the one at 17 reads it whole again.
    assert (looped.woken_by, looped.started) == (["start", "poll", "poll"], [0, 5, 17])
    raised = [
        [str(r[0]) for r in scenario.conn.execute("SELECT action FROM decisions WHERE tick_id = ?", (t.id,))]
        for t in looped.ticks
    ]
    assert ["attention:connector_failed" in actions for actions in raised] == [False, True, False]


@pytest.mark.usefixtures("git_pool")
@pytest.mark.parametrize(
    ("passed", "woken_by", "started"),
    [
        pytest.param(31, ["start", "poll"], [0, 5], id="waited out"),
        pytest.param(20, ["start", "timer"], [0, 30], id="still waiting"),
    ],
)
def test_feedback_that_waited_out_its_time_on_pending_checks_ends_the_wait(
    scenario: Scenario,
    polled: Path,
    passed: int,
    woken_by: list[str],
    started: list[int],
) -> None:
    """Its end drops `ci_running`, which adds no row, so it is news of its own (`policy.feedback_ci_wait_minutes`)."""
    scenario.configures("private", trust={"trusted_reviewers": ["octocat"]})
    tracker_shows(polled, labeled())
    scenario.polls()
    scenario.run(dispatches(slug="work"), worker=pushes(prs={"repo": DRAFTS_PR}))
    pr = {"kind": "pr", "url": DRAFTS_PR, "repository": "acme/api", "number": 7, "head_sha": "abc1234"}
    queued = {"kind": "check", "pr": DRAFTS_PR, "head_sha": "abc1234", "name": "build", "status": "queued"}
    asked = {"kind": "review", "pr": DRAFTS_PR, "item": "review", "id": 901, "author": "octocat"}
    github = [{**pr, "state": "open", "mergeable": "mergeable", "author": "me"}, queued]
    github.append({**asked, "state": "changes_requested", "time": "2026-10-20T10:00Z", "body": "Rename it."})
    polled.write_text(json.dumps({"jira": {"lines": [labeled()], "query": [KEY]}, "github": {"lines": github}}))
    scenario.polls()
    looped = loops(scenario, *waits(KEY), at={1: lambda: scenario.time_passes(minutes=passed)})
    assert (looped.woken_by, looped.started) == (woken_by, started)


@pytest.mark.parametrize(
    ("every", "gap", "read_at", "ticked_at"),
    [
        # A poll takes longer than the time between two, so another is due as the one from minute 1 ends.
        pytest.param(1, 1, [1], 2.5, id="past the gap"),
        # The next poll is due as the gap that held the wake ends, half a minute after the one that found the change.
        pytest.param(2, 4, [2], 4, id="held by the gap"),
    ],
)
def test_a_wake_whose_time_has_come_starts_the_tick_without_another_poll(
    scenario: Scenario,
    polled: Path,
    every: int,
    gap: int,
    read_at: list[float],
    ticked_at: float,
) -> None:
    scenario.configures("private", connect={"every_minutes": every, "reuse_poll_seconds": 60})
    scenario.configures(loop={"min_gap_minutes": gap})
    tracker_shows(polled, labeled())
    looped = loops(
        scenario,
        *waits(KEY),
        at={0: lambda: tracker_shows(polled, labeled(), REPLY)},
        poll_seconds=90,
    )
    assert looped.woken_by == ["start", "poll"]
    assert (looped.polled, looped.started) == (read_at, [0, ticked_at])
    # The tick takes the read of the poll that woke it, so the sources are read once for the change, not twice.
    taken = scenario.conn.execute("SELECT tick_id, reused_by FROM connector_runs ORDER BY id").fetchall()
    first, second = (t.id for t in looped.ticks)
    assert [tuple(r) for r in taken] == [(first, None), (first, None), (None, second), (None, second)]


def test_the_first_poll_after_a_tick_is_due_from_the_ticks_read_not_its_end(scenario: Scenario, polled: Path) -> None:
    scenario.configures(loop={"min_gap_minutes": 1})
    tracker_shows(polled, labeled())
    # The comment lands behind the tick's read, which is at its start: the tick goes on for 105 seconds.
    looped = loops(
        scenario,
        *waits(KEY),
        at={0: lambda: tracker_shows(polled, labeled(), REPLY)},
        tick_seconds=105,
    )
    # Due two minutes after the read, the poll comes at the wait's first look past them, half a minute after the tick.
    assert looped.woken_by == ["start", "poll"]
    assert (looped.polled, looped.started) == ([2.25], [0, 2.25])


def test_a_change_behind_a_long_ticks_read_is_acted_on_as_the_gap_from_its_start_ends(
    scenario: Scenario,
    polled: Path,
) -> None:
    scenario.configures(loop={"min_gap_minutes": 3})
    tracker_shows(polled, labeled())
    looped = loops(
        scenario,
        *waits(KEY),
        at={0: lambda: tracker_shows(polled, labeled(), REPLY)},
        poll_seconds=30,
        tick_seconds=105,
    )
    # The poll found the comment at minute 2.75. Counted from the first tick's end, the gap would hold it to 4.75.
    assert looped.woken_by == ["start", "poll"]
    assert (looped.polled, looped.started) == ([2.25], [0, 3])


def test_what_came_in_during_a_tick_longer_than_the_gap_starts_the_next_before_any_poll(
    scenario: Scenario,
    polled: Path,
) -> None:
    scenario.configures(loop={"min_gap_minutes": 1})
    tracker_shows(polled, labeled())
    ran = tick.run

    def replied_to(
        ctx: Context,
        *,
        dry_run: bool,
        woken_by: tick.WokenBy | None = None,
        ui: str | None = None,
    ) -> tick.Outcome:
        outcome = ran(ctx, dry_run=dry_run, woken_by=woken_by, ui=ui)
        if woken_by == "start":
            scenario.operator("reply", KEY, "Go ahead.")
        return outcome

    with mock.patch.object(tick, "run", new=replied_to):  # a function, as `loops` specs its own patch from it
        looped = loops(scenario, *waits(KEY), tick_seconds=150)
    # A poll is due too, two minutes after the tick's read, and would hold the reply for as long as it takes.
    assert looped.woken_by == ["start", "message"]
    assert (looped.polled, looped.started) == ([], [0, 2.5])


@pytest.mark.parametrize("act", ["reply", "change"])
def test_what_a_tick_found_the_lock_held_for_still_starts_the_one_after(
    scenario: Scenario,
    polled: Path,
    act: str,
) -> None:
    """A `canopy tick` by hand holds the lock as the loop's second tick, started for `act`, comes to it."""
    scenario.configures(loop={"min_gap_minutes": 1})
    tracker_shows(polled, labeled())
    ran = tick.run
    came: list[tick.WokenBy | None] = []

    def second_finds_the_lock_held(
        ctx: Context,
        *,
        dry_run: bool,
        woken_by: tick.WokenBy | None = None,
        ui: str | None = None,
    ) -> tick.Outcome:
        came.append(woken_by)
        if len(came) == 2:
            with lock.hold(ctx.lock_path):
                return ran(ctx, dry_run=dry_run, woken_by=woken_by, ui=ui)
        outcome = ran(ctx, dry_run=dry_run, woken_by=woken_by, ui=ui)
        if len(came) == 1:
            if act == "reply":
                scenario.operator("reply", KEY, "Go ahead.")
            else:
                tracker_shows(polled, labeled(), REPLY)
        return outcome

    with mock.patch.object(tick, "run", new=second_finds_the_lock_held):  # as above
        looped = loops(scenario, *waits(KEY), ticks=3, tick_seconds=150)
    woken_by = "message" if act == "reply" else "poll"
    assert looped.woken_by[1:] == [woken_by]
    assert came == ["start", woken_by, woken_by]


def test_a_tick_that_reads_late_holds_the_next_poll_until_the_interval_after_its_read(
    scenario: Scenario,
    polled: Path,
) -> None:
    """No source is read again sooner than `connect.every_minutes`, however long a tick took to come to its read."""
    tracker_shows(polled, labeled())
    began = connector_runs.read_began

    def late(conn: sqlite3.Connection, tick_id: int) -> str | None:
        read = began(conn, tick_id)
        return None if read is None else db.format_time(db.parse_time(read) + timedelta(seconds=60))

    with mock.patch.object(connector_runs, "read_began", autospec=True, side_effect=late):
        looped = loops(scenario, *waits(KEY), tick_seconds=105)
    assert looped.polled[0] == 3.25  # the first look past minute 3, two minutes after the read


def test_a_tick_that_read_nothing_has_the_next_poll_wait_from_its_end(
    scenario: Scenario,
    polled: Path,
    treehouse_state: Path,
) -> None:
    tracker_shows(polled, labeled())
    treehouse_state.write_text("not json")
    looped = loops(scenario, *waits(KEY), tick_seconds=105)
    assert looped.ticks[0].status == TickStatus.RECONCILE_FAILED
    assert looped.polled[0] == 3.75


def test_a_timer_that_runs_out_starts_the_tick_without_another_poll(scenario: Scenario, polled: Path) -> None:
    scenario.configures(loop={"interval_minutes": 6, "idle_max_minutes": 6})
    tracker_shows(polled, labeled())
    looped = loops(scenario, *waits(KEY), poll_seconds=90)
    # The poll due at minute 6, as the wait ends, is not run: the tick reads the sources itself.
    assert (looped.woken_by, looped.polled, looped.started) == (["start", "timer"], [2, 4], [0, 6])


def tracker_shows(state: Path, *lines: dict[str, object], exit_code: int = 0) -> None:
    """Have the `tracker` source read `lines` whole, its query finding KEY; the `vcs` source reads all it is asked."""
    state.write_text(json.dumps({"jira": {"lines": list(lines), "query": [KEY], "exit": exit_code}}))


def tracker_fails(state: Path) -> None:
    """Have the `tracker` source fail, printing nothing and exiting 1."""
    state.write_text(json.dumps({"jira": {"end": None, "exit": 1}}))
