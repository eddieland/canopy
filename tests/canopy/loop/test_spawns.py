"""The tick starts every run the overseer asks for, as it asks or once its run has ended (DESIGN §40, ROADMAP M40)."""

from __future__ import annotations

import functools
import os
import signal
import sqlite3
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal
from unittest import mock

import pytest

from canopy.core import conversation, db, overseer_runs, pools, records, sql, treehouse
from canopy.core.vocab import Decider, RecordedStatus, ResumeReason, RunKind, RunStatus, TickStatus
from canopy.infra import logs, procs
from canopy.loop import claims, harness_dispatches, repeat, spawns
from canopy.runs import dispatch, policy
from tests.canopy.helpers import (
    KEY,
    LABEL,
    READ_PR,
    InlineRunner,
    ancestors,
    check_fails,
    chore_reports,
    chore_runs,
    context,
    decisions,
    in_tick,
    journal_counts,
    last_tick,
    mcp_session,
    overseer_calls,
    overseer_said,
    present,
    tick_starts,
    ticket_sets,
    tool_call,
    tracker_holds,
    wait_for_run,
    waits,
)
from tests.canopy.review_helpers import CLEAN, PR, head, reviewer_reports
from tests.canopy.scenario_helpers import asks, chores_ended, dispatches, due_chore, pushes, reviews, revises

if TYPE_CHECKING:
    from collections.abc import Iterator

    from tests.canopy.scenario_helpers import Scenario
    from tests.conftest import CanopyEnv, GitPool

#: A chore with no `when`, which the harness runs (DESIGN §37), and one with a `when`, which the overseer decides.
MINE, THEIRS = "deps", "build-health"
#: Starts the runs a tick recorded, as `tick_starts` does, in a process of its own that a SIGKILL ends at the point its
#: second argument names: before the run's process is spawned, just after, just after with that process killed first,
#: before it claims its run, or as the run's decision is recorded.
DIES_STARTING: Final = """
import os, signal, sys
from unittest import mock
from canopy.core import db
from canopy.infra import procs
from tests.canopy.helpers import tick_starts

tick_id, point = int(sys.argv[1]), sys.argv[2]
spawn = procs.SubprocessRunner.spawn

def dies(*args, **kwargs):
    if point == "after_spawn":
        spawn(*args, **kwargs)
    if point == "both":
        # Its interpreter has barely started, so it has claimed nothing.
        os.kill(spawn(*args, **kwargs), signal.SIGKILL)
    os.kill(os.getpid(), signal.SIGKILL)

owner, name = (db, "record_decision") if point == "at_decision" else (procs.SubprocessRunner, "spawn")
with mock.patch.object(owner, name, autospec=True, side_effect=dies):
    tick_starts(tick_id=tick_id)
"""


@pytest.mark.usefixtures("git_pool")
def test_a_dispatch_starts_as_the_overseer_asks_for_it_while_its_run_goes_on(scenario: Scenario) -> None:
    ticked = scenario.tick(dispatches(), journal_counts(scenario.env, settled=True), hold=True)
    # The overseer's last command, after its ask, found the run started: before the overseer's run ended.
    assert overseer_said(scenario.agent_log) == "1 0 0 0"
    [working] = ticked.working
    # The tick's child, not the overseer's descendant, and it runs on now the overseer is gone.
    assert ancestors(present(working.row.pid))[0] == os.getpid()
    assert procs.alive(present(working.row.pid))
    assert [(d.ticket_key, d.action, d.decider) for d in ticked.decisions if "dispatch:" in d.action] == [
        (KEY, "dispatch:implement", Decider.OVERSEER),
    ]
    [recorded] = recorded_of(scenario.conn, ticked.tick.id)
    assert (recorded.status, recorded.run_id) == (RecordedStatus.STARTED, working.row.id)
    assert ticked.tick.status == TickStatus.OK
    working.finishes()


@pytest.mark.usefixtures("git_pool")
def test_a_guard_that_refuses_a_start_while_the_overseer_runs_is_recorded_as_its_refusal(scenario: Scenario) -> None:
    # The claims, checked again at the start: the ask, served in the overseer's tools' process, passed them.
    aged = dispatch.Refusal("stale", "the observation the dispatch rests on is past its bound")
    with mock.patch.object(claims, "check", autospec=True, side_effect=aged):
        ticked = scenario.tick(dispatches(), journal_counts(scenario.env, settled=True))
    assert overseer_said(scenario.agent_log) == "0 0 0 0"
    assert [(d.ticket_key, d.action) for d in ticked.decisions if d.action != "queried"] == [(KEY, "refused:stale")]
    [recorded] = recorded_of(scenario.conn, ticked.tick.id)
    assert (recorded.status, recorded.run_id) == (RecordedStatus.REFUSED, None)
    assert ticked.tick.status == TickStatus.OK


@pytest.mark.usefixtures("git_pool")
def test_an_ask_with_no_slot_to_lease_yet_starts_once_the_overseers_run_has_ended(scenario: Scenario) -> None:
    leased: list[str] = []
    lease = treehouse.TreehousePool.lease

    def first_full(pool: treehouse.TreehousePool, key: str, *, base: str | None = None) -> pools.Lease:
        leased.append(key)
        if len(leased) == 1:
            raise pools.PoolError("every slot of repo is leased")
        return lease(pool, key, base=base)

    with mock.patch.object(treehouse.TreehousePool, "lease", autospec=True, side_effect=first_full):
        ticked = scenario.tick(
            dispatches(),
            journal_counts(scenario.env, logged="no slot for a recorded run yet"),
            worker=pushes(),
        )
    # Left recorded while the overseer ran, with no refusal, and started after it, with a slot then.
    assert overseer_said(scenario.agent_log) == "0 0 0 1"
    assert len(leased) == 2
    assert [(d.ticket_key, d.action) for d in ticked.decisions if d.action != "queried"] == [
        (KEY, "dispatch:implement"),
    ]
    [run] = ticked.runs
    [recorded] = recorded_of(scenario.conn, ticked.tick.id)
    assert (recorded.status, recorded.run_id) == (RecordedStatus.STARTED, run.id)


@pytest.mark.usefixtures("git_pool")
def test_what_is_left_to_the_overseers_end_starts_then_in_order_with_the_harnesss(
    scenario: Scenario,
    github_state: Path,
) -> None:
    check_fails(github_state)
    scenario.run(dispatches("PROJ-2"), worker=pushes(prs={"repo": READ_PR}))
    due_chore(scenario, MINE)
    asks = [dispatches(), dispatches("PROJ-2", RunKind.RESUME, reasons=[ResumeReason.CONFLICT])]
    # A tick that never reads its asks while the overseer runs leaves each to the start after it.
    with (
        mock.patch.object(spawns, "POLL_SECONDS", 3600),
        chore_reports({"status": "ok", "summary": "fine", "findings": []}),
    ):
        ticked = scenario.tick(*asks, journal_counts(scenario.env), hold=True)
        assert overseer_said(scenario.agent_log) == "1 0 0 2"
        # Started after it, in §7's order: the resume, a repair, before the implement asked first, then the
        # harness's chore, after every run.
        started = [(d.ticket_key, d.chore, d.action, d.decider) for d in ticked.decisions if "dispatch:" in d.action]
        assert started == [
            ("PROJ-2", None, "dispatch:resume", Decider.OVERSEER),
            (KEY, None, "dispatch:implement", Decider.OVERSEER),
            (None, MINE, "dispatch:chore", Decider.HARNESS),
        ]
        assert [w.row.ticket_key for w in ticked.working] == ["PROJ-2", KEY]
        for working in ticked.working:
            # Each `_run` is the tick's child, not the overseer's descendant, and runs on now the overseer is gone.
            assert ancestors(present(working.row.pid))[0] == os.getpid()
            assert procs.alive(present(working.row.pid))
        assert [r.status for r in recorded_of(scenario.conn, ticked.tick.id)] == [RecordedStatus.STARTED] * 2
        assert ticked.tick.status == TickStatus.OK
        for working in ticked.working:
            working.finishes()
        chores_ended(scenario.conn)


@pytest.mark.usefixtures("git_pool")
def test_a_review_and_a_chore_the_overseer_asks_for_start_as_asked_and_outside_its_tree(
    reviewing: CanopyEnv,
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    due_chore(scenario, THEIRS, when="Weekdays only.")
    sha = head(git_pool)
    with (
        reviewer_reports(CLEAN, sleep=60),
        chore_reports({"status": "ok", "summary": "fine", "findings": []}, sleep=60),
    ):
        ticked = scenario.tick(reviews(sha, ticket=KEY), chore_runs(THEIRS), journal_counts(reviewing, settled=True))
        assert overseer_said(scenario.agent_log) == "0 1 1 0"
        assert [d.action for d in ticked.decisions if "dispatch:" in d.action] == ["dispatch:review", "dispatch:chore"]
        with alive(scenario.conn, "review_runs") as review, alive(scenario.conn, "chore_runs") as chore:
            for pid in (review, chore):
                assert ancestors(pid)[0] == os.getpid()


@pytest.mark.usefixtures("git_pool")
def test_a_recorded_run_holds_its_ticket_and_its_worker_in_every_count(scenario: Scenario) -> None:
    scenario.configures(capacity={"max_workers": 2})
    with scenario.ticking():
        scenario.overseer(dispatches())
        second = scenario.overseer(dispatches(), error=True)
        assert "refused (running): recorded run 1 is already PROJ-1's one run" in second.text
        # The harness's runs to come hold a worker ahead of this one: with the recorded run, none is left.
        with mock.patch.object(harness_dispatches, "reserved", autospec=True, return_value=1):
            held = scenario.overseer(dispatches("PROJ-2"), error=True)
        assert "refused (reserved): 1 of 2 workers are free" in held.text
        scenario.configures(capacity={"max_workers": 1})
        full = scenario.overseer(dispatches("PROJ-2"), error=True)
        assert "1 of 1 workers are running, counting 1 recorded for the tick to start after the overseer" in full.text
        assert scenario.conn.execute("SELECT count(*) FROM runs").fetchone()[0] == 0
    wait_for_run(scenario.conn, 1)


@pytest.mark.usefixtures("git_pool")
def test_two_simultaneous_asks_record_one_run(scenario: Scenario) -> None:
    """Two overseer calls contend for the same ticket and only one can reserve it."""
    tracker_holds(scenario.conn, KEY)
    request = tool_call("dispatch", **dispatches().arguments)
    with scenario.ticking() as tick_id, ThreadPoolExecutor(max_workers=2) as callers:
        first = callers.submit(mcp_session, request)
        second = callers.submit(mcp_session, request)
        answers = [first.result().said(), second.result().said()]
        [refused] = [answer for answer in answers if answer.error]
        assert "refused (running)" in refused.text
        [only] = recorded_of(scenario.conn, tick_id)
        assert only.status is RecordedStatus.RECORDED
    wait_for_run(scenario.conn, 1)
    assert records.select(records.Run).where("ticket_key = ?", KEY).count(scenario.conn) == 1


@pytest.mark.usefixtures("git_pool")
@pytest.mark.parametrize("early_result", [RecordedStatus.STARTED, RecordedStatus.REFUSED])
def test_an_early_finish_or_refusal_does_not_release_the_asks_capacity(
    scenario: Scenario,
    early_result: RecordedStatus,
) -> None:
    """The overseer cannot spend a worker twice by waiting for an early run to end or be refused."""
    scenario.configures(capacity={"max_workers": 1})
    with scenario.ticking() as tick_id:
        overseer = overseer_runs.start(scenario.conn, tick_id)
        scenario.overseer(dispatches())
        ctx = context(scenario.env)
        [asked] = recorded_of(scenario.conn, tick_id)
        if early_result is RecordedStatus.REFUSED:
            refused = dispatch.Refusal("stale", "the observation expired between the ask and the start")
            with mock.patch.object(claims, "check", autospec=True, side_effect=refused):
                spawns.start(ctx, asked, slot_later=True)
        else:
            spawns.start(ctx, asked, slot_later=True)
            wait_for_run(scenario.conn, 1)
        assert recorded_of(scenario.conn, tick_id)[0].status is early_result
        assert "refused (running)" in scenario.overseer(dispatches(), error=True).text
        assert "refused (capacity)" in scenario.overseer(dispatches("PROJ-2"), error=True).text
        overseer_runs.end(scenario.conn, overseer, None)
    assert len(recorded_of(scenario.conn, tick_id)) == 1


@pytest.mark.usefixtures("git_pool")
@pytest.mark.parametrize("early", [True, False], ids=["already-started", "fallback"])
def test_the_overseers_failure_preserves_its_accepted_ask(scenario: Scenario, *, early: bool) -> None:
    """An accepted ask starts exactly once, whether the overseer fails before or after the watch sees it."""
    with mock.patch.object(spawns, "POLL_SECONDS", 0.25 if early else 3600):
        ticked = scenario.tick(
            dispatches(),
            journal_counts(scenario.env, settled=early),
            code=1,
            exit_code=1,
            hold=True,
        )
    [working] = ticked.working
    [recorded] = recorded_of(scenario.conn, ticked.tick.id)
    assert ticked.tick.status is TickStatus.OVERSEER_FAILED
    assert recorded.run_id == working.row.id
    assert recorded.status is RecordedStatus.STARTED
    assert procs.alive(present(working.row.pid))
    assert overseer_said(scenario.agent_log) == ("1 0 0 0" if early else "0 0 0 1")
    working.finishes()


@pytest.mark.usefixtures("git_pool")
def test_aborting_the_overseer_leaves_its_unstarted_ask_for_recovery(scenario: Scenario) -> None:
    tracker_holds(scenario.conn, KEY)
    interrupt = [sys.executable, "-c", f"import os, signal; os.kill({os.getpid()}, signal.SIGINT)"]
    signal_times = iter((0.0, repeat.SAME_SIGNAL_SECONDS + 1))
    with (
        mock.patch.object(spawns, "POLL_SECONDS", 3600),
        repeat.signals(repeat.Stop(), clock=lambda: next(signal_times)),
    ):
        cancelled = scenario.tick(dispatches(), interrupt, interrupt, code=1)

    assert cancelled.tick.status is TickStatus.RUNNING
    abandoned = cancelled.tick.id
    [ask] = recorded_of(scenario.conn, abandoned)
    assert (ask.status, ask.run_id) == (RecordedStatus.RECORDED, None)
    ticked = scenario.tick(dispatches())
    assert present(db.get_tick(scenario.conn, abandoned)).status is TickStatus.ABANDONED
    [ask] = recorded_of(scenario.conn, abandoned)
    assert (ask.status, ask.run_id) == (RecordedStatus.UNSTARTED, None)
    assert len(ticked.runs) == 1
    assert records.select(records.Run).where("ticket_key = ?", KEY).count(scenario.conn) == 1


@pytest.mark.usefixtures("git_pool")
@pytest.mark.parametrize(("change", "guard"), [("stop", "stopped"), ("notice", "notice_changed")])
def test_a_recorded_run_whose_ground_moved_before_the_spawn_is_refused_then(
    scenario: Scenario,
    change: str,
    guard: str,
) -> None:
    # A ticket the operator stops is one they started (DESIGN §22).
    label = None if change == "stop" else LABEL
    if label is None:
        scenario.operator("start", KEY)
    scenario.run(dispatches(label=label))
    with scenario.ticking() as tick_id:
        # The tick read the journal before the operator moved.
        scenario.conn.execute("UPDATE ticks SET read_at = ? WHERE id = ?", ("2026-01-01T00:00:00.000Z", tick_id))
        scenario.overseer(dispatches(kind=RunKind.RESUME, label=label, reasons=[ResumeReason.CI]))
        if change == "stop":
            scenario.operator("stop", KEY)
        else:
            scenario.operator("notice", "CI is down.")
    assert [(d.ticket_key, d.action) for d in db.decisions_for_tick(scenario.conn, tick_id)] == [
        (KEY, f"refused:{guard}"),
    ]
    [recorded] = recorded_of(scenario.conn, tick_id)
    assert (recorded.status, recorded.run_id) == (RecordedStatus.REFUSED, None)
    assert scenario.conn.execute("SELECT count(*) FROM runs WHERE tick_id = ?", (tick_id,)).fetchone()[0] == 0


@pytest.mark.usefixtures("git_pool")
def test_a_run_a_dead_tick_recorded_is_closed_unstarted_by_the_next_and_counts_toward_no_limit(
    scenario: Scenario,
) -> None:
    scenario.configures("workspace", policy={"max_implement_attempts": 1})
    # The tick's process dies after the ask: its row stays running, its run recorded.
    tracker_holds(scenario.conn)
    with in_tick(scenario.conn) as dead:
        assert not overseer_calls(dispatches(), runner=InlineRunner()).error
    assert [r.status for r in recorded_of(scenario.conn, dead)] == [RecordedStatus.RECORDED]
    ticked = scenario.tick(dispatches(), worker=pushes())
    assert present(db.get_tick(scenario.conn, dead)).status == TickStatus.ABANDONED
    [unstarted] = recorded_of(scenario.conn, dead)
    assert (unstarted.status, unstarted.run_id) == (RecordedStatus.UNSTARTED, None)
    assert unstarted.closed_at is not None
    # No later tick started it, and it spent no attempt: the next tick's own dispatch, at a limit of one, ran.
    assert scenario.conn.execute("SELECT count(*) FROM runs WHERE tick_id = ?", (dead,)).fetchone()[0] == 0
    [run] = ticked.runs
    assert (run.key, run.status) == (KEY, "done")
    assert policy.attempts(scenario.conn)[policy.unit(KEY, "repo")][RunKind.IMPLEMENT] == 1


@pytest.mark.usefixtures("git_pool")
@pytest.mark.parametrize("point", ["after_spawn", "at_decision"])
def test_a_run_a_dead_tick_started_has_its_decision_and_cursors_recorded_by_the_next(
    scenario: Scenario,
    point: str,
) -> None:
    answer = answered(scenario)
    with pushes(), in_tick(scenario.conn) as dead:
        dispatch_reply(answer)
        dies_starting(dead, point)
        # The run outlives the tick that started it, and answers the operator.
        assert wait_for_run(scenario.conn, 2).status is RunStatus.DONE
    scenario.tick(*waits(KEY))
    assert present(db.get_tick(scenario.conn, dead)).status == TickStatus.ABANDONED
    [dispatched] = db.decisions_for_tick(scenario.conn, dead)
    assert (dispatched.ticket_key, dispatched.action, dispatched.decider) == (
        KEY,
        "dispatch:resume",
        Decider.OVERSEER,
    )
    assert dispatched.rationale.startswith("run 2: agent/PROJ-1-work in repo at ")
    assert f"; label {LABEL}; for reply" in dispatched.rationale
    [recorded] = recorded_of(scenario.conn, dead)
    assert (recorded.status, recorded.run_id) == (RecordedStatus.STARTED, 2)
    # The operator's answer is handled, so no later tick starts a second run for it.
    assert present(db.get_ticket(scenario.conn, KEY)).last_message_id == answer


@pytest.mark.usefixtures("git_pool")
def test_a_run_that_died_with_its_tick_before_it_claimed_its_row_has_its_decision(scenario: Scenario) -> None:
    answer = answered(scenario)
    with in_tick(scenario.conn) as dead:
        dispatch_reply(answer)
        dies_starting(dead, "both")
    died = present(db.get_run(scenario.conn, 2))
    assert (died.status, died.pid) == (RunStatus.RUNNING, None)
    scenario.tick(*waits(KEY))
    # It started, so it is on the record and handled what it was for, as any run that crashes did.
    assert present(db.get_run(scenario.conn, 2)).status is RunStatus.CRASHED
    assert [d.action for d in db.decisions_for_tick(scenario.conn, dead)] == ["dispatch:resume"]
    [recorded] = recorded_of(scenario.conn, dead)
    assert (recorded.status, recorded.run_id) == (RecordedStatus.STARTED, 2)
    assert present(db.get_ticket(scenario.conn, KEY)).last_message_id == answer
    assert not procs.lifelock(Path(died.log_path)).exists()


@pytest.mark.usefixtures("git_pool")
def test_a_run_a_dead_tick_never_spawned_leaves_what_it_was_for_new(scenario: Scenario) -> None:
    answer = answered(scenario)
    with in_tick(scenario.conn) as dead:
        dispatch_reply(answer)
        dies_starting(dead, "before_spawn")
    scenario.tick(*waits(KEY))
    assert present(db.get_run(scenario.conn, 2)).status == RunStatus.CRASHED
    assert db.decisions_for_tick(scenario.conn, dead) == []
    [recorded] = recorded_of(scenario.conn, dead)
    assert (recorded.status, recorded.run_id) == (RecordedStatus.UNSTARTED, None)
    assert present(db.get_ticket(scenario.conn, KEY)).last_message_id is None


@pytest.mark.usefixtures("git_pool")
@pytest.mark.parametrize("spawned", [True, False], ids=["spawned", "never spawned"])
def test_a_dead_ticks_run_the_operator_stopped_handled_its_reply_only_if_it_was_spawned(
    scenario: Scenario,
    *,
    spawned: bool,
) -> None:
    answer = answered(scenario)
    scenario.operator("start", KEY)
    with in_tick(scenario.conn) as dead:
        dispatch_reply(answer)
        dies_starting(dead, "both" if spawned else "before_spawn")
    scenario.operator("stop", KEY, "--now")
    assert present(db.get_run(scenario.conn, 2)).status is RunStatus.STOPPED
    scenario.tick()
    [recorded] = recorded_of(scenario.conn, dead)
    actions = [d.action for d in db.decisions_for_tick(scenario.conn, dead)]
    moved = present(db.get_ticket(scenario.conn, KEY)).last_message_id
    if spawned:
        assert (recorded.status, actions, moved) == (RecordedStatus.STARTED, ["dispatch:resume"], answer)
    else:
        assert (recorded.status, actions, moved) == (RecordedStatus.UNSTARTED, [], None)


@pytest.mark.usefixtures("git_pool")
@pytest.mark.parametrize("private", [False, True], ids=["public", "private"])
def test_a_ticket_set_moves_no_cursor_past_what_a_run_not_started_yet_handles(
    scenario: Scenario,
    *,
    private: bool,
) -> None:
    """Moved, it had the start refuse the run, with the reply it was for, and the newer one, counted as handled."""
    answer = answered(scenario)
    if private:
        scenario.operator("start", KEY)
    scenario.operator("reply", KEY, "And bump the version.")
    newer = conversation.operator_messages_after(scenario.conn, KEY, answer)[-1].id
    with pushes(), in_tick(scenario.conn) as tick_id:
        dispatch_reply(answer)
        for cursor in (answer, newer):
            assert overseer_calls(ticket_sets(KEY, cursors={"message": str(cursor)})).error
        tick_starts(tick_id=tick_id)
        assert wait_for_run(scenario.conn, 2).status is RunStatus.DONE
        # Once it has started, the overseer may say the newer one needs nothing.
        assert present(db.get_ticket(scenario.conn, KEY)).last_message_id == answer
        assert not overseer_calls(ticket_sets(KEY, cursors={"message": str(newer)})).error
    actions = [d.action for d in db.decisions_for_tick(scenario.conn, tick_id)]
    assert actions == ["refused:not_started", "refused:not_started", "dispatch:resume"]


def test_a_review_and_a_chore_a_dead_tick_started_have_their_decisions_recorded_by_the_next(
    reviewing: CanopyEnv,
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    due_chore(scenario, THEIRS, when="Weekdays only.")
    sha = head(git_pool)
    dead: list[int] = []
    with reviewer_reports(CLEAN), chore_reports({"status": "ok", "summary": "fine", "findings": []}):
        for move in (reviews(sha, ticket=KEY), chore_runs(THEIRS)):
            with in_tick(scenario.conn) as tick_id:
                assert not overseer_calls(move).error
                dies_starting(tick_id, "after_spawn")
            dead.append(tick_id)
        chores_ended(scenario.conn)
        reviews_ended(scenario.conn)
        scenario.tick(*waits(KEY))
    review, chore = (db.decisions_for_tick(scenario.conn, tick_id) for tick_id in dead)
    assert [(d.pr, d.action, d.rationale.split(":")[0]) for d in review] == [(PR, "dispatch:review", "review run 1")]
    assert [(d.chore, d.action, d.rationale) for d in chore] == [(THEIRS, "dispatch:chore", "chore run 1")]


def test_a_review_and_a_chore_that_died_with_their_ticks_have_their_decisions(
    reviewing: CanopyEnv,
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    due_chore(scenario, THEIRS, when="Weekdays only.")
    dead: list[int] = []
    for move in (reviews(head(git_pool), ticket=KEY), chore_runs(THEIRS)):
        with in_tick(scenario.conn) as tick_id:
            assert not overseer_calls(move).error
            dies_starting(tick_id, "both")
        dead.append(tick_id)
    scenario.tick(*waits(KEY))
    made = [[d.action for d in db.decisions_for_tick(scenario.conn, tick_id)] for tick_id in dead]
    assert made == [["dispatch:review"], ["dispatch:chore"]]


def test_a_run_its_tick_did_not_start_is_closed_unstarted_as_the_tick_closes(scenario: Scenario) -> None:
    with (
        mock.patch.object(spawns, "POLL_SECONDS", 3600),
        mock.patch.object(spawns, "make", autospec=True, side_effect=RuntimeError("no spawns today")),
    ):
        # A dispatch's decision is recorded as it starts: the wait is what this tick owes its ticket (DESIGN §40).
        ticked = scenario.tick(*waits(KEY), dispatches())
    # What raised is logged, never the tick's outcome; the next tick decides the ticket again.
    assert ticked.tick.status == TickStatus.OK
    [recorded] = recorded_of(scenario.conn, ticked.tick.id)
    assert recorded.status == RecordedStatus.UNSTARTED
    assert scenario.conn.execute("SELECT count(*) FROM runs").fetchone()[0] == 0


def test_a_dry_run_records_no_run_and_watches_for_none(scenario: Scenario) -> None:
    with mock.patch.object(spawns, "_Watch", autospec=True) as watch:
        ticked = scenario.tick(dispatches(), dry_run=True)
    assert ticked.actions[-1] == "dispatch:implement"
    assert scenario.conn.execute("SELECT count(*) FROM recorded_runs").fetchone()[0] == 0
    watch.assert_not_called()


def test_a_revision_a_dead_tick_started_has_its_decision_recorded_by_the_next(
    reviewed: int,
    scenario: Scenario,
) -> None:
    scenario.operator("reply", f"review:{reviewed}", "Say it more gently.")
    with reviewer_reports(CLEAN), in_tick(scenario.conn) as dead:
        assert not overseer_calls(revises(reviewed)).error
        dies_starting(dead, "after_spawn")
        reviews_ended(scenario.conn)
    scenario.tick(*waits(KEY))
    [(action, rationale)] = decisions(scenario.conn, dead)
    assert action == "dispatch:review"
    assert rationale.startswith(f"revision run {reviewed + 1} of review run {reviewed}'s draft in ")


@pytest.mark.usefixtures("git_pool")
def test_a_run_whose_decision_could_not_be_recorded_as_it_started_is_not_refused(scenario: Scenario) -> None:
    record = db.record_decision
    failed: list[str] = []

    def first_locked(conn: sqlite3.Connection, tick_id: int, key: str | None, action: str, *args: str) -> int:
        if action == "dispatch:implement" and not failed:
            failed.append(action)
            raise sqlite3.OperationalError("database is locked")
        return record(conn, tick_id, key, action, *args)

    with pushes(), scenario.ticking() as tick_id:
        scenario.overseer(dispatches())
        with mock.patch.object(db, "record_decision", autospec=True, side_effect=first_locked):
            spawns.make(context(scenario.env), tick_id, logs.for_tick(tick_id))
        assert wait_for_run(scenario.conn, 1).status is RunStatus.DONE
    assert failed == ["dispatch:implement"]
    assert [d.action for d in db.decisions_for_tick(scenario.conn, tick_id)] == ["dispatch:implement"]
    [recorded] = recorded_of(scenario.conn, tick_id)
    assert (recorded.status, recorded.run_id) == (RecordedStatus.STARTED, 1)


@pytest.mark.usefixtures("git_pool")
def test_a_run_whose_decision_its_own_tick_never_got_to_record_is_recorded_by_the_next(scenario: Scenario) -> None:
    record = db.record_decision
    failed: list[str] = []

    def locked(
        conn: sqlite3.Connection,
        tick_id: int,
        key: str | None,
        action: str,
        *args: str,
        **named: str | None,
    ) -> int:
        if action == "dispatch:implement":
            failed.append(action)
            raise sqlite3.OperationalError("database is locked")
        return functools.partial(record, conn, tick_id, key, action, *args, **named)()

    with mock.patch.object(db, "record_decision", autospec=True, side_effect=locked):
        scenario.tick(dispatches(), worker=pushes())
    # As it was started, and again as what that raised was caught.
    assert len(failed) == 2
    tick_id = last_tick(scenario.conn).id
    [recorded] = recorded_of(scenario.conn, tick_id)
    assert (recorded.status, recorded.run_id) == (RecordedStatus.RECORDED, 1)

    scenario.tick(*waits(KEY))
    assert "dispatch:implement" in [d.action for d in db.decisions_for_tick(scenario.conn, tick_id)]
    [recorded] = recorded_of(scenario.conn, tick_id)
    assert (recorded.status, recorded.run_id) == (RecordedStatus.STARTED, 1)


def answered(scenario: Scenario) -> int:
    """KEY's first run asks the operator, who answers: the answer's id, which a `resume` for `reply` handles."""
    scenario.run(worker=asks())
    scenario.operator("reply", KEY, "Use the new name.")
    [answer] = conversation.operator_messages_after(scenario.conn, KEY, 0)
    tracker_holds(scenario.conn)
    return answer.id


def dispatch_reply(answer: int) -> None:
    """The overseer asks for the `resume` that handles message `answer`."""
    move = dispatches(kind=RunKind.RESUME, reasons=[ResumeReason.REPLY], cursors={"message": str(answer)})
    said = overseer_calls(move)
    assert not said.error, said.text


def dies_starting(tick_id: int, point: str) -> None:
    """Start what tick `tick_id` recorded in a process that dies at `point`, as `DIES_STARTING` names it."""
    root = Path(__file__).parents[3]
    path = os.pathsep.join(p for p in (str(root), os.environ.get("PYTHONPATH")) if p)
    argv = [sys.executable, "-c", DIES_STARTING, str(tick_id), point]
    died = procs.SubprocessRunner().run(argv, env={"PYTHONPATH": path})
    assert died.returncode == -signal.SIGKILL, died.stderr


def reviews_ended(conn: sqlite3.Connection) -> None:
    """Wait for every review run to end, so none outlives the test."""
    deadline = time.monotonic() + 30
    while records.select(records.ReviewRun).where("status = 'running'").exists(conn):
        assert time.monotonic() < deadline, "a review run did not end"
        time.sleep(0.05)


def recorded_of(conn: sqlite3.Connection, tick_id: int) -> list[records.RecordedRun]:
    """Every run tick `tick_id` recorded, whatever became of it."""
    query = sql.select("*").from_("recorded_runs").where("tick_id = ?", tick_id).order_by("id")
    return records.fetch_all(conn, records.RecordedRun, query)


@contextmanager
def alive(conn: sqlite3.Connection, table: Literal["review_runs", "chore_runs"]) -> Iterator[int]:
    """Run 1 of `table` while it runs, its agent started, and then its process and its agent stopped.

    Yields:
        The pid of its own process, `canopy _review` or `canopy _chore`.
    """
    query = sql.select("pid, agent_pid, log_path").from_("{}", sql.name(table)).where("id = 1")
    deadline = time.monotonic() + 30
    row = sql.execute(conn, query).fetchone()
    while (row is None or row["agent_pid"] is None) and time.monotonic() < deadline:
        time.sleep(0.05)
        row = sql.execute(conn, query).fetchone()
    assert row is not None
    assert row["agent_pid"] is not None, f"{table} 1 never started its agent"
    pid, agent = int(row["pid"]), int(row["agent_pid"])
    try:
        assert procs.running(Path(row["log_path"]), pid)
        yield pid
    finally:
        procs.kill_group(agent)
        procs.kill_group(pid)
