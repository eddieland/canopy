"""A task may return once, only within its first budget (DESIGN §50)."""

import io
import json
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Final
from unittest import mock

import pytest

from canopy.core import conversation, db, pause, records
from canopy.core.context import Context, db_path
from canopy.core.vocab import CheckInStatus as State
from canopy.core.vocab import RunStatus
from canopy.infra import logs
from canopy.loop import attention, repeat
from canopy.runs import check_ins, task_run, task_starts, tasks
from tests.canopy.helpers import FakeTime, console, in_tick, inline_context, operator, present, private_worker_does
from tests.conftest import CanopyEnv, GitPool, Journals

TEXT: Final = "Compare rollout 91 with yesterday's."
WRITE: Final = ["sh", "-c", f"echo baseline > {tasks.REPORT}"]


@pytest.fixture
def job(canopy_env: CanopyEnv, git_pool: GitPool) -> Context:
    """Two real clones and a fake runtime reached through the supported command, under either suite."""
    assert git_pool.slots
    lines = canopy_env.user_file.read_text().splitlines()
    canopy_env.user_file.write_text(
        "\n".join(line for line in lines if not line.startswith(("private_worker_cmd", "version ="))) + "\n",
    )
    ctx = inline_context(canopy_env)
    tasks.submit(ctx.conn, ctx.workspace, TEXT, repo=None, project=None, channel="cli", allow_check_in=True)
    return ctx


def start(ctx: Context) -> list[task_starts.Started]:
    with in_tick(ctx.conn) as tick_id:
        return task_starts.start_queued(ctx, tick_id, logs.for_tick(tick_id))


def wait() -> dict[str, object]:
    due = db.parse_time(db.now()) + timedelta(minutes=15)
    return {"status": "waiting", "summary": "Rollout 91", "check_in": {"by": db.format_time(due), "next": "Compare."}}


def state(ctx: Context) -> records.TaskCheckIn:
    return present(check_ins.get(ctx.conn, 1))


def sleep(ctx: Context) -> records.TaskCheckIn:
    [parent] = start(ctx)
    with (
        private_worker_does(WRITE, result=wait()),
        mock.patch.object(
            check_ins,
            "_clock",
            autospec=True,
            side_effect=[0, 4, 4, 724],
        ),
    ):
        task_run.execute(ctx, parent.run_id, out=io.StringIO())
    return state(ctx)


def test_a_clean_exit_keeps_the_report_and_debits_the_first_run(job: Context) -> None:
    row = sleep(job)
    [run] = tasks.runs_of(job.conn, 1)
    assert row.status is State.PENDING, (row, run.result_json)
    assert row.active_seconds == 33 * 60
    assert row.setup_seconds == 30 * 60 - 4
    assert row.reason == "Rollout 91"
    assert row.parent_id == run.id
    assert run.cost_usd == 0.25
    assert run.report_sha256
    assert present(tasks.latest_report(job.conn, job.state_dir, 1))[1].strip() == "baseline"
    assert not Path(run.slot_path, tasks.REPORT).exists()
    assert not tasks.running(job.conn)
    assert not tasks.messages_of(job.conn, 1)
    assert not tasks.awaiting(job.conn)
    assert not tasks.queued(job.conn)
    assert start(job) == []


def test_an_instruction_replaces_the_wait_and_is_not_another_allowance(job: Context) -> None:
    sleep(job)
    conversation.reply(job.conn, conversation.Ref(conversation.TASK, "1"), "Stop comparing.", channel="cli")
    assert state(job).status is State.SUPERSEDED
    [new] = start(job)
    assert new.run_id != state(job).parent_id
    assert check_ins.turn(job, present(tasks.get_run(job.conn, new.run_id))) is None


@pytest.mark.parametrize("failure", ["dirty", "runtime_error", "process_failed", "wind_down"])
def test_close_checks_the_worker_independently(job: Context, failure: str) -> None:
    [parent] = start(job)
    errors = [{"name": "Error", "message": "failed"}] if failure == "runtime_error" else []
    with (
        private_worker_does(
            WRITE,
            result=wait(),
            exit_code=int(failure == "process_failed"),
            errors=json.dumps(errors),
        ),
        mock.patch.object(
            check_ins,
            "_clock",
            autospec=True,
            side_effect=[0, 1, 1, 2450 if failure == "wind_down" else 5],
        ),
        mock.patch.object(check_ins.result, "clean", autospec=True, return_value=failure != "dirty"),
    ):
        task_run.execute(job, parent.run_id, out=io.StringIO())
    assert state(job).status is State.REFUSED
    assert state(job).blocker == failure
    assert not tasks.queued(job.conn)


def test_after_downtime_only_one_tick_can_return_the_task(job: Context) -> None:
    row = sleep(job)
    tasks.submit(job.conn, job.workspace, "Other work", repo=None, project=None, channel="cli")
    [other] = start(job)
    assert tasks.runs_of(job.conn, 2)[0].slot_path == tasks.runs_of(job.conn, 1)[0].slot_path
    with private_worker_does(result={"status": "done", "summary": "Done."}):
        task_run.execute(job, other.run_id, out=io.StringIO())
    barrier = threading.Barrier(2, timeout=30)

    def contender() -> list[task_starts.Started]:
        with closing(Journals()) as opened:
            conn = opened.open(db_path(job.workspace), migrate=False)
            tick_id = db.start_tick(conn, dry_run=False)
            barrier.wait()
            return task_starts.start_queued(replace(job, conn=conn), tick_id, logs.for_tick(tick_id))

    late = db.format_time(db.parse_time(present(row.due_at)) + timedelta(hours=4))
    with mock.patch.object(db, "now", autospec=True, return_value=late), ThreadPoolExecutor(2) as pool:
        first, second = pool.submit(contender), pool.submit(contender)
        [child] = first.result() + second.result()
        assert state(job).child_id == child.run_id
        command = ["sh", "-c", f"grep baseline {tasks.REPORT} && echo compared >> {tasks.REPORT}"]
        with private_worker_does(command, result={"status": "done", "summary": "Compared."}):
            outcome = task_run.execute(job, child.run_id, out=io.StringIO())
        assert outcome.status is RunStatus.DONE, outcome.note
        assert state(job).status is State.FINISHED
        assert present(tasks.latest_report(job.conn, job.state_dir, 1))[1].splitlines() == ["baseline", "compared"]
        assert start(job) == []


@pytest.mark.parametrize("expired", [True, False])
def test_deadline_or_budget_exhaustion_gets_one_attention_item(job: Context, *, expired: bool) -> None:
    row = sleep(job)
    if not expired:
        records.update(records.TaskCheckIn).set(active_seconds=59).where("task_id = ?", 1).run(job.conn)
    with mock.patch.object(db, "now", autospec=True, return_value=row.expires_at if expired else row.due_at):
        assert start(job) == []
        assert start(job) == []
    assert state(job).status is State.REFUSED
    [item] = attention.listed(job)
    assert item.reason == "check_in_refused"
    assert "Rollout" not in str(item)


def intercept[**P, T](call: Callable[P, T], then: Callable[[], object]) -> Callable[P, T]:
    def wrapped(*args: P.args, **kwargs: P.kwargs) -> T:
        result = call(*args, **kwargs)
        then()
        return result

    return wrapped


def interrupt() -> None:
    raise InterruptedError


def test_a_stop_at_claim_never_reaches_spawn(job: Context) -> None:
    row = sleep(job)
    tick_id = db.start_tick(job.conn, dry_run=False)
    stop_at_claim = intercept(tasks.insert_run, lambda: tasks.stop(job.conn, 1))
    with (
        mock.patch.object(db, "now", autospec=True, return_value=row.due_at),
        mock.patch.object(tasks, "insert_run", autospec=True, side_effect=stop_at_claim),
        mock.patch.object(task_starts, "_spawn", autospec=True) as spawn,
    ):
        assert task_starts.start_queued(job, tick_id, logs.for_tick(tick_id)) == []
        spawn.assert_not_called()
    assert state(job).status is State.STOPPED
    assert not tasks.running(job.conn)


@pytest.mark.parametrize("after", [False, True])
def test_a_kill_on_either_side_of_the_close_is_atomic(job: Context, *, after: bool) -> None:
    [parent] = start(job)
    run = present(tasks.get_run(job.conn, parent.run_id))
    # Before commit the fault rolls back all the closing writes. Afterwards reconcile is a no-op.
    target, method = (tasks, "close_run") if after else (check_ins, "close")
    kill = intercept(tasks.close_run, interrupt) if after else intercept(check_ins.close, interrupt)
    with (
        private_worker_does(WRITE, result=wait()),
        mock.patch.object(target, method, autospec=True, side_effect=kill),
        pytest.raises(InterruptedError),
    ):
        task_run.execute(job, parent.run_id, out=io.StringIO())
    assert bool(tasks.running(job.conn)) is not after
    assert bool(check_ins.pending(job.conn)) is after
    task_run.end(job, run, RunStatus.CRASHED, "dead", logs.for_tick(run.tick_id))
    assert state(job).status is (State.PENDING if after else State.REFUSED)
    assert bool(tasks.runs_of(job.conn, 1)[0].report_sha256) is after


@pytest.mark.parametrize("after", [False, True])
def test_a_kill_on_either_side_of_spawn_cannot_replay_it(job: Context, *, after: bool) -> None:
    row = sleep(job)
    kill = intercept(task_starts._spawn, interrupt) if after else InterruptedError  # noqa: SLF001
    with mock.patch.object(db, "now", autospec=True, return_value=row.due_at):
        with mock.patch.object(task_starts, "_spawn", autospec=True, side_effect=kill), pytest.raises(InterruptedError):
            start(job)
        [child] = tasks.running(job.conn)
        assert state(job).child_id == child.id
        assert bool(child.pid) is after
        task_run.end(job, child, RunStatus.CRASHED, "dead", logs.for_tick(child.tick_id))
        assert state(job).status is State.REFUSED
        assert start(job) == []


@pytest.mark.parametrize("problem", ["second_request", "report_changed"])
def test_the_return_cannot_sleep_or_use_changed_evidence(job: Context, problem: str) -> None:
    row = sleep(job)
    if problem == "report_changed":
        tasks.report_path(job.state_dir, 1, present(row.parent_id)).write_text("different")
    with mock.patch.object(db, "now", autospec=True, return_value=row.due_at):
        [child] = start(job)
        with private_worker_does(result=wait()):
            outcome = task_run.execute(job, child.run_id, out=io.StringIO())
        assert outcome.status is (RunStatus.UNKNOWN if problem == "second_request" else RunStatus.CRASHED)
        assert state(job).status is State.REFUSED
        assert start(job) == []


def test_clock_jump_past_due_waits_for_resume_and_the_minimum_gap(job: Context) -> None:
    row = sleep(job)
    clock = FakeTime()
    due = db.parse_time(present(row.due_at))
    pause.pause(job.conn, channel="cli")

    def now() -> str:
        return db.format_time(due + timedelta(hours=-6 if clock.now < 1 else 6))

    def resume() -> None:
        if clock.now >= 3:
            pause.resume(job.conn)

    clock.on_sleep = resume
    with mock.patch.object(db, "now", autospec=True, side_effect=now):
        woke = repeat._wait(  # noqa: SLF001
            console()[0],
            job,
            repeat.Stop(),
            100,
            sleep=clock.sleep,
            clock=clock.clock,
            earliest=2,
            log=logs.for_tick(None),
            live_tasks=True,
        )
    assert woke == "task"
    assert 3 <= clock.now < 5
    assert not tasks.running(job.conn)


def test_the_command_is_off_by_default_and_only_accepts_tasks(job: Context, capsys: pytest.CaptureFixture[str]) -> None:
    assert operator("--help") == 0
    assert "--allow-check-in" in capsys.readouterr().out
    assert operator("task", "submit", "plain") == 0
    assert check_ins.get(job.conn, 2) is None
    assert operator("task", "submit", "--allow-check-in", "later") == 0
    assert present(check_ins.get(job.conn, 3)).status is State.ALLOWED
    assert operator("check-in", "wake", "run:1") != 0
    assert operator("check-in", "wake", "task:3") != 0


def test_operator_edits_are_local_and_retain_the_deadlines(job: Context, capsys: pytest.CaptureFixture[str]) -> None:
    row = sleep(job)
    now = db.now()
    when = db.format_time(db.parse_time(now) + timedelta(hours=2))
    with mock.patch.object(db, "now", autospec=True, return_value=now):
        assert operator("check-in", "postpone", "task:1", "soon") != 0
        assert operator("check-in", "postpone", "task:1", when) == 0
        assert state(job).due_at == when
        assert operator("status") == 0
        assert "check-in waiting" in capsys.readouterr().out
        assert operator("check-in", "wake", "task:1") == 0
        assert state(job).due_at == now
        assert operator("show", "task:1") == 0
        shown = capsys.readouterr().out
        assert "task:1: due" in shown
        assert "Rollout 91" in shown
        assert "Compare." in shown
        assert "1980s active" in shown
        assert when in shown
        assert present(row.due_at) in shown
        assert not tasks.running(job.conn)
        assert operator("check-in", "cancel", "task:1") == 0
        assert operator("check-in", "wake", "task:1") != 0
        assert state(job).status is State.CANCELLED
        assert not start(job)
