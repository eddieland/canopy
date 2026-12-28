"""A task may return twice, only within its first budget (DESIGN §50)."""

import io
import json
import os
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

from canopy.core import agent_models, config, conversation, db, pause, records, run_inbox, run_models
from canopy.core.context import Context, db_path
from canopy.core.vocab import CheckInStatus as State
from canopy.core.vocab import ModelsRead, RunStatus
from canopy.infra import logs
from canopy.loop import attention, repeat
from canopy.runs import check_ins, task_run, task_sessions, task_starts, tasks
from canopy.runtime.report import Called, ModelUse
from canopy.runtime.session_models import private
from tests.canopy.helpers import (
    FakeTime,
    agent_runs,
    console,
    in_tick,
    inline_context,
    main_moves,
    operator,
    present,
    private_worker_does,
)
from tests.canopy.web_helpers import refused, signed_in_client
from tests.conftest import CanopyEnv, GitPool, Journals, executable, git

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
    tasks.submit(
        ctx.conn,
        ctx.workspace,
        TEXT,
        repo=None,
        project=None,
        channel="cli",
        allow_check_in=True,
        runtime=ctx.config.runtime,
    )
    return ctx


def start(ctx: Context) -> list[task_starts.Started]:
    with in_tick(ctx.conn) as tick_id:
        return task_starts.start_queued(ctx, tick_id, logs.for_tick(tick_id))


def wait() -> dict[str, object]:
    due = db.parse_time(db.now()) + timedelta(minutes=15)
    return {"status": "waiting", "summary": "Rollout 91", "check_in": {"by": db.format_time(due), "next": "Compare."}}


def state(ctx: Context) -> records.TaskCheckIn:
    return present(check_ins.get(ctx.conn, 1))


def before_wait(ctx: Context, number: int) -> None:
    if number == 2:
        assert sleep(ctx).status is State.PENDING
        check_ins.edit(ctx.conn, 1, "wake")


def sleep(ctx: Context, number: int = 1) -> records.TaskCheckIn:
    before_wait(ctx, number)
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
    row = state(ctx)
    assert row.number == number, row
    assert row.status is State.PENDING, row
    return row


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


@pytest.mark.parametrize("number", [1, 2])
def test_an_instruction_replaces_the_wait_and_is_not_another_allowance(job: Context, number: int) -> None:
    sleep(job, number)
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


@pytest.mark.parametrize("number", [1, 2])
def test_after_downtime_only_one_tick_can_return_the_task(job: Context, number: int) -> None:
    row = sleep(job, number)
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
@pytest.mark.parametrize("number", [1, 2])
def test_deadline_or_budget_exhaustion_gets_one_attention_item(
    job: Context,
    number: int,
    capsys: pytest.CaptureFixture[str],
    *,
    expired: bool,
) -> None:
    row = sleep(job, number)
    if not expired:
        records.update(records.TaskCheckIn).set(active_seconds=59).where("id = ?", row.id).run(job.conn)
    with mock.patch.object(db, "now", autospec=True, return_value=row.expires_at if expired else row.due_at):
        assert start(job) == []
        assert start(job) == []
    assert state(job).status is State.REFUSED
    [item] = attention.listed(job)
    assert item.reason == "check_in_refused"
    assert item.detail.startswith("First return refused." if number == 1 else "Second return refused.")
    assert operator("task", "list") == 0
    assert "task:1  check-in refused" in capsys.readouterr().out
    assert "Rollout" not in str(item)
    assert "canopy reply task:1" in item.detail
    c, _ = signed_in_client(job)
    [shown] = c.get("/api/attention").json()
    assert shown["task"] == 1
    assert shown["detail"] == item.detail
    [listed] = c.get("/api/tasks").json()
    assert listed["standing"] == "refused"
    assert listed["check_ins"][-1]["problem"] in item.detail
    conversation.reply(job.conn, conversation.Ref(conversation.TASK, "1"), "Try again.", channel="cli")
    assert not attention.listed(job)


def intercept[**P, T](call: Callable[P, T], then: Callable[[], object]) -> Callable[P, T]:
    def wrapped(*args: P.args, **kwargs: P.kwargs) -> T:
        result = call(*args, **kwargs)
        then()
        return result

    return wrapped


def interrupt() -> None:
    raise InterruptedError


@pytest.mark.parametrize("number", [1, 2])
def test_a_stop_at_claim_never_reaches_spawn(job: Context, number: int) -> None:
    row = sleep(job, number)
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
@pytest.mark.parametrize("number", [1, 2])
def test_a_kill_on_either_side_of_the_close_is_atomic(job: Context, number: int, *, after: bool) -> None:
    before_wait(job, number)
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
    assert bool(tasks.runs_of(job.conn, 1)[-1].report_sha256) is after


@pytest.mark.parametrize("after", [False, True])
@pytest.mark.parametrize("number", [1, 2])
def test_a_kill_on_either_side_of_spawn_cannot_replay_it(job: Context, number: int, *, after: bool) -> None:
    row = sleep(job, number)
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


@pytest.mark.parametrize("waiting", [True, False])
def test_the_final_return_retries_a_missing_result_but_never_a_third_wait(
    job: Context,
    agent_log: Path,
    *,
    waiting: bool,
) -> None:
    sleep(job, 2)
    check_ins.edit(job.conn, 1, "wake")
    [child] = start(job)
    # A second invocation would successfully report done, hiding the rejected request.
    done = json.dumps({"status": "done", "summary": "Compared."})
    result = wait() if waiting else {"status": "finished"}
    with private_worker_does(result=result, resent=done, session="ses_last"):
        outcome = task_run.execute(job, child.run_id, out=io.StringIO())
    if waiting:
        assert len(agent_runs(agent_log)) == 3
        assert outcome.status is RunStatus.UNKNOWN
        assert (state(job).status, state(job).blocker) == (State.REFUSED, "next:return_limit")
        [item] = attention.listed(job)
        assert item.detail.startswith("Third return refused.")
    else:
        assert len(agent_runs(agent_log)) == 4
        assert outcome.status is RunStatus.DONE
        assert state(job).status is State.FINISHED
    assert start(job) == []


def test_a_third_wait_at_wind_down_names_the_request_and_keeps_the_warning(job: Context, agent_log: Path) -> None:
    row = sleep(job, 2)
    check_ins.edit(job.conn, 1, "wake")
    [child] = start(job)
    elapsed = present(row.active_seconds) - 50
    done = json.dumps({"status": "done", "summary": "Compared."})
    with (
        private_worker_does(result=wait(), resent=done, session="ses_last"),
        mock.patch.object(check_ins, "_clock", autospec=True, side_effect=[0, 1, 1, 1 + elapsed]),
    ):
        task_run.execute(job, child.run_id, out=io.StringIO())
    assert len(agent_runs(agent_log)) == 3
    [item] = attention.listed(job)
    assert item.detail.startswith("Third return refused. The request came after the warning to finish.")
    assert (state(job).number, state(job).status) == (2, State.REFUSED)
    assert not start(job)


@pytest.mark.parametrize("removed", [True, False])
def test_the_final_return_refuses_a_changed_report_even_if_an_older_copy_matches(
    job: Context,
    agent_log: Path,
    *,
    removed: bool,
) -> None:
    row = sleep(job, 2)
    parent = tasks.report_path(job.state_dir, 1, present(row.parent_id))
    if removed:
        parent.unlink()
    else:
        parent.write_text("different")
    check_ins.edit(job.conn, 1, "wake")
    [child] = start(job)
    outcome = task_run.execute(job, child.run_id, out=io.StringIO())
    assert len(agent_runs(agent_log)) == 2
    assert outcome.status is RunStatus.CRASHED
    assert (state(job).status, state(job).blocker) == (State.REFUSED, "report_changed")
    [item] = attention.listed(job)
    assert item.detail.startswith("Second return refused.")
    assert start(job) == []


@pytest.mark.parametrize("remove", [True, False])
def test_a_return_without_a_report_does_not_restore_an_older_one(job: Context, *, remove: bool) -> None:
    before_wait(job, 2)
    [middle] = start(job)
    command = f"test -s {tasks.REPORT} && " + (f"rm {tasks.REPORT}" if remove else f": > {tasks.REPORT}")
    with private_worker_does(["sh", "-c", command], result=wait()):
        task_run.execute(job, middle.run_id, out=io.StringIO())
    row = state(job)
    assert (row.number, row.status) == (2, State.PENDING)
    assert present(tasks.get_run(job.conn, middle.run_id)).report_sha256 is None
    assert present(tasks.latest_report(job.conn, job.state_dir, 1))[1].strip() == "baseline"
    check_ins.edit(job.conn, 1, "wake")
    [last] = start(job)
    with private_worker_does(["test", "!", "-s", tasks.REPORT], result={"status": "done", "summary": "Compared."}):
        outcome = task_run.execute(job, last.run_id, out=io.StringIO())
    assert outcome.status is RunStatus.DONE, outcome.note
    assert state(job).status is State.FINISHED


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
        waiting = capsys.readouterr().out
        assert "check-in waiting" in waiting
        assert "First return" in waiting
        assert "in 2h" in waiting
        assert operator("check-in", "wake", "task:1") == 0
        assert state(job).due_at == now
        assert operator("show", "task:1") == 0
        shown = capsys.readouterr().out
        assert "task:1: due" in shown
        assert "Rollout 91" in shown
        assert "Compare." in shown
        assert "33m active and 29m56s setup left" in shown
        assert when in shown
        assert present(row.due_at) in shown
        assert not tasks.running(job.conn)
        assert operator("check-in", "cancel", "task:1") == 0
        assert operator("check-in", "wake", "task:1") != 0
        assert state(job).status is State.CANCELLED
        assert not start(job)


RECORDING: Final = Path(__file__).parents[1] / "runtime" / "opencode2" / "recorded"


#: Play back a real pair of standalone launches through the result server, including the existing export.
#: Substitute the test checkout, its root commit and the stdin turns (which include this task's paths and clock).
REPLAY: Final = """#!/usr/bin/env python3
import json, os, sys
from pathlib import Path

root = Path(os.environ["RECORDING"])
if "--version" in sys.argv:
    print("2.6.7")
elif "OPENCODE_DB" not in os.environ:
    assert not any(arg.startswith("--session") for arg in sys.argv)
    sys.exit(1)
else:
    store = Path(os.environ["OPENCODE_DB"])
    if sys.argv[1] == "run":
        launch = 2 if store.exists() else 1
        data = json.loads((root / f"task{launch}.json").read_text())
        events = (root / f"task{launch}.jsonl").read_text()
        if launch == 2:
            assert "--session=" + data["info"]["id"] in sys.argv
            previous = json.loads(store.read_text())["messages"]
            tail = data["messages"][-4:]
            if len(previous) == 8:
                # A third turn with its own reply ids, in the shape of the second recording.
                for message in tail:
                    new = message["id"] + "x"
                    events = events.replace(message["id"], new)
                    message["id"] = new
            elif "REPLAY_WAIT" in os.environ:
                events = events.replace('{"status":"done","summary":"Compared."}', os.environ["REPLAY_WAIT"])
            data["messages"] = previous + tail
        data["info"]["projectID"] = os.environ["REPLAY_PROJECT"]
        data["info"]["location"]["directory"] = str(Path.cwd())
        data["messages"][-4]["text"] = sys.stdin.read()
        store.write_text(json.dumps(data))
        print(events, end="")
    else:
        assert sys.argv[1:3] == ["session", "export"]
        print(store.read_text())
"""


@pytest.mark.parametrize("change", ["none", "store", "provider", "base", "branch", "twice"])
def test_a_recorded_task_returns_and_a_late_read_cannot_double_charge(
    job: Context,
    canopy_env: CanopyEnv,
    tmp_path: Path,
    git_pool: GitPool,
    change: str,
) -> None:
    canopy_env.configure(canopy_env.user_file, {"runtime": {"models": {"worker": "lab/sonnet"}}})
    ctx = replace(job, config=config.load(canopy_env.root, canopy_env.user_file))
    home = tmp_path / "settings"
    settings = home / "opencode" / "opencode.json"
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_text(json.dumps({"provider": {"lab": {"options": {"apiKey": "local"}}}}))
    executable(tmp_path / "opencode", REPLAY)
    env = {
        "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
        "RECORDING": str(RECORDING),
        "REPLAY_PROJECT": git("rev-list", "--max-parents=0", "HEAD", cwd=git_pool.slots[0]),
        "XDG_CONFIG_HOME": str(home),
        "XDG_DATA_HOME": str(tmp_path / "data"),
    }
    with (
        mock.patch.dict(os.environ, env),
        mock.patch.object(agent_models, "check", autospec=True),
        mock.patch.object(db, "now", autospec=True, return_value="2026-12-27T22:00:28.000Z") as clock,
    ):
        if change == "branch":
            branch = tasks.branch(ctx.config.trust.branch_prefix, 1)
            git("push", "origin", f"HEAD:refs/heads/{branch}", cwd=git_pool.slots[1])
        [started] = start(ctx)
        first = task_run.execute(ctx, started.run_id, out=io.StringIO())
        row = state(ctx)
        assert row.status is State.PENDING, (row, first.note)
        assert row.session_note == "verified", row
        saved = check_ins.Checkpoint.model_validate_json(present(row.checkpoint_json))
        evidence = present(saved.session)
        store = private.path(evidence.name)
        if change == "store":
            store.write_bytes(b"an extra turn")
        if change == "provider":
            settings.write_text(settings.read_text().replace("local", "different"))
        if change in {"base", "branch"}:
            main_moves(git_pool, "rollout")
        clock.return_value = row.due_at
        if change == "twice":
            os.environ["REPLAY_WAIT"] = json.dumps(wait())
        [returning] = start(ctx)
        second = task_run.execute(ctx, returning.run_id, out=io.StringIO())
        if change == "base":
            assert state(ctx).session_note == "fresh (base moved)"
        if change == "twice":
            assert state(ctx).status is State.PENDING
            assert state(ctx).number == 2
            clock.return_value = state(ctx).due_at
            [last] = start(ctx)
            assert task_run.execute(ctx, last.run_id, out=io.StringIO()).status is RunStatus.DONE
        if change not in {"none", "branch", "twice"}:
            assert present(state(ctx).session_note).startswith("fresh (")
            assert store.exists()
            assert not start(ctx)  # Even a failed fresh launch has spent the claim.
            return
        assert state(ctx).session_note == "continued"
        assert not store.exists()
        assert second.status is RunStatus.DONE
        assert state(ctx).status is State.FINISHED
    check_charges(ctx, evidence.session, count=3 if change == "twice" else 2)


def check_charges(ctx: Context, session: str, *, count: int) -> None:
    runs = tasks.runs_of(ctx.conn, 1)
    assert len(runs) == count
    for run in runs:
        assert run.session_id == session
        due = run_models.Due("task_runs", run.id, session, 0)
        run_models.record(ctx.conn, due, ModelsRead.FOUND, [ModelUse("lab/sonnet", 4, 0.01260)])
        [model] = run_models.of_run(ctx.conn, "task_runs", run.id)
        assert model.replies == 2
        assert model.cost_usd == pytest.approx(0.00630)
        assert model.cost_usd == run.cost_usd


@pytest.mark.parametrize(("pushed", "advances"), [(False, 1), (True, 1), (False, 2), (True, 2)])
def test_a_return_tracks_a_forward_base_only_without_its_own_branch(
    job: Context,
    git_pool: GitPool,
    agent_log: Path,
    *,
    pushed: bool,
    advances: int,
) -> None:
    branch = tasks.branch(job.config.trust.branch_prefix, 1)
    old = present(git_pool.remote_head("main"))
    if pushed:
        seed = git_pool.slots[1]
        (seed / "task.txt").write_text("mine")
        git("add", "task.txt", cwd=seed)
        git("commit", "--quiet", "-m", "task work", cwd=seed)
        git("push", "origin", f"HEAD:refs/heads/{branch}", cwd=seed)
    head = git_pool.remote_head(branch)
    row = sleep(job)
    for step in range(advances):
        main_moves(git_pool, f"rollout_{step}")
    new = present(git_pool.remote_head("main"))
    assert old != new
    with mock.patch.object(db, "now", autospec=True, return_value=row.due_at):
        [child] = start(job)
        claimed = check_ins.Checkpoint.model_validate_json(present(state(job).checkpoint_json))
        assert (claimed.base, claimed.claimed_base) == (old, new)
        with private_worker_does(
            ["sh", "-c", f"git rev-parse HEAD > {tasks.REPORT}"],
            result={"status": "done", "summary": "Compared."},
        ):
            outcome = task_run.execute(job, child.run_id, out=io.StringIO())
        assert outcome.status is RunStatus.DONE, outcome.note
        assert not start(job)
    assert present(tasks.latest_report(job.conn, job.state_dir, 1))[1].strip() == (head if pushed else new)
    assert git_pool.remote_head(branch) == head
    assert state(job).status is State.FINISHED
    if not pushed:
        assert state(job).session_note == "fresh (base moved)"
    _, worker = agent_runs(agent_log)
    assert f"The base advanced from {old} to {new}" in worker["stdin"].split("Previous observations")[0]


@pytest.mark.parametrize("change", ["rewritten", "deleted", "other_origin"])
def test_the_claim_refuses_a_replaced_or_missing_base(job: Context, git_pool: GitPool, change: str) -> None:
    row = sleep(job)
    if change == "rewritten":
        replacement = git("commit-tree", "main^{tree}", "-m", "new root", cwd=git_pool.origin)
        git("update-ref", "refs/heads/main", replacement, cwd=git_pool.origin)
    elif change == "deleted":
        git("update-ref", "-d", "refs/heads/main", cwd=git_pool.origin)
    else:
        git("remote", "set-url", "origin", git_pool.origin.as_uri(), cwd=git_pool.slots[0])
    with (
        mock.patch.object(db, "now", autospec=True, return_value=row.due_at),
        mock.patch.object(task_starts, "_spawn", autospec=True) as spawn,
    ):
        assert not start(job)
        spawn.assert_not_called()
    assert state(job).status is State.REFUSED
    assert state(job).child_id is None
    assert state(job).blocker == "checkpoint_changed"


@pytest.mark.parametrize("refetched", [False, True])
def test_another_advance_between_claim_and_launch_does_not_change_the_claim(
    job: Context,
    git_pool: GitPool,
    *,
    refetched: bool,
) -> None:
    row = sleep(job)
    main_moves(git_pool, "before_claim")
    accepted = git_pool.remote_head("main")
    with (
        mock.patch.object(db, "now", autospec=True, return_value=row.due_at),
        mock.patch.object(task_run, "_run_agent", autospec=True) as launch,
    ):
        [child] = start(job)
        main_moves(git_pool, "after_claim")
        if refetched:
            # Another lease can advance a shared remote-tracking ref as well as origin.
            git("fetch", "origin", cwd=Path(present(tasks.get_run(job.conn, child.run_id)).slot_path))
        outcome = task_run.execute(job, child.run_id, out=io.StringIO())
        launch.assert_not_called()
        assert outcome.status is RunStatus.CRASHED
        assert not start(job)
    assert state(job).status is State.REFUSED
    saved = check_ins.Checkpoint.model_validate_json(present(state(job).checkpoint_json))
    assert saved.claimed_base == accepted


def test_a_move_during_session_preparation_costs_no_worker(job: Context, git_pool: GitPool, agent_log: Path) -> None:
    row = sleep(job)
    move = intercept(task_sessions.prepare, lambda: main_moves(git_pool, "during_setup"))
    with (
        mock.patch.object(db, "now", autospec=True, return_value=row.due_at),
        mock.patch.object(task_sessions, "prepare", autospec=True, side_effect=move),
    ):
        [child] = start(job)
        outcome = task_run.execute(job, child.run_id, out=io.StringIO())
        assert outcome.status is RunStatus.CRASHED
        assert not start(job)
    assert state(job).status is State.REFUSED
    assert state(job).blocker == "checkpoint_changed"
    assert len(agent_runs(agent_log)) == 1


@pytest.mark.parametrize("change", ["new_branch", "lost_branch"])
def test_reauthorization_never_falls_back_to_base(job: Context, git_pool: GitPool, change: str) -> None:
    branch = tasks.branch(job.config.trust.branch_prefix, 1)
    if change == "lost_branch":
        git("push", "origin", f"HEAD:refs/heads/{branch}", cwd=git_pool.slots[1])
    row = sleep(job)
    assert row.status is State.PENDING
    if change == "new_branch":
        git("push", "origin", f"HEAD:refs/heads/{branch}", cwd=git_pool.slots[1])
    else:
        git("push", "origin", "--delete", branch, cwd=git_pool.slots[1])
    with (
        mock.patch.object(db, "now", autospec=True, return_value=row.due_at),
        mock.patch.object(task_run, "_run_agent", autospec=True) as launch,
    ):
        [child] = start(job)
        outcome = task_run.execute(job, child.run_id, out=io.StringIO())
        launch.assert_not_called()
        assert outcome.status is RunStatus.CRASHED
        assert state(job).status is State.REFUSED
        assert not start(job)


def test_actual_untracked_work_left_after_a_request_breaks_the_checkpoint(job: Context) -> None:
    [first] = start(job)
    slot = Path(present(tasks.get_run(job.conn, first.run_id)).slot_path)
    dirty = intercept(task_run._run_agent, lambda: (slot / "loose.txt").write_text("loose"))  # noqa: SLF001
    with (
        private_worker_does(result=wait()),
        mock.patch.object(task_run, "_run_agent", autospec=True, side_effect=dirty),
    ):
        task_run.execute(job, first.run_id, out=io.StringIO())
    assert state(job).blocker == "dirty"
    assert not check_ins.pending(job.conn)


def test_a_due_return_waits_for_capacity_and_a_live_tick(job: Context) -> None:
    row = sleep(job)
    with mock.patch.object(db, "now", autospec=True, return_value=row.due_at):
        assert check_ins.wake_needed(job.conn)
        with in_tick(job.conn, dry_run=True) as tick:
            assert not task_starts.start_queued(job, tick, logs.for_tick(tick))
            assert state(job) == row
            with pytest.raises(conversation.Refused):
                check_ins.edit(job.conn, 1, "wake")
        tasks.submit(job.conn, job.workspace, "other work", repo=None, project=None, channel="cli")
        [other] = start(job)
        assert other.task_id == 2
        assert state(job).blocker == "capacity"
        assert not check_ins.wake_needed(job.conn)
        with private_worker_does(result={"status": "done", "summary": "Good."}):
            task_run.execute(job, other.run_id, out=io.StringIO())
        assert start(job)[0].task_id == 1


@pytest.mark.parametrize("number", [1, 2])
def test_clock_jump_past_the_minimum_during_cleanup_cannot_arm_a_wait(
    job: Context,
    number: int,
    capsys: pytest.CaptureFixture[str],
) -> None:
    before_wait(job, number)
    original = db.now()
    clock = mock.create_autospec(db.now, return_value=original)
    due = wait()

    def jump() -> None:
        clock.return_value = db.format_time(db.parse_time(original) + timedelta(minutes=14))

    with (
        mock.patch.object(db, "now", clock),
        private_worker_does(WRITE, result=due),
        mock.patch.object(task_run, "release", autospec=True, side_effect=intercept(task_run.release, jump)),
    ):
        [parent] = start(job)
        outcome = task_run.execute(job, parent.run_id, out=io.StringIO())
    assert outcome.status is RunStatus.FAILED
    assert outcome.status is present(tasks.get_run(job.conn, parent.run_id)).status
    assert state(job).status is State.REFUSED
    [item] = attention.listed(job)
    which = "First" if number == 1 else "Second"
    assert item.detail.startswith(f"{which} return refused. The requested time was invalid")
    assert operator("show", "task:1") == 0
    assert f"{which} return refused." in capsys.readouterr().out
    c, _ = signed_in_client(job)
    [entry] = c.get("/api/tasks/1").json()["task"]["check_ins"]
    assert entry["number"] == 1
    assert entry["problem"].startswith(f"{which} return refused.")


@pytest.mark.parametrize(
    "settings",
    [{"version": 1}, {"max_run_cost_usd": 1.25}, {"worker_cmd_prefix": "custom"}],
)
def test_opt_in_requires_a_supported_runtime_and_no_dollar_cap(
    job: Context,
    canopy_env: CanopyEnv,
    settings: dict[str, object],
    capsys: pytest.CaptureFixture[str],
) -> None:
    canopy_env.configure(canopy_env.user_file, {"runtime": settings})
    assert operator("task", "submit", "--allow-check-in", "later") != 0
    assert "--allow-check-in requires" in capsys.readouterr().err
    assert tasks.get(job.conn, 2) is None
    assert operator("task", "submit", "plain") == 0
    assert check_ins.get(job.conn, 2) is None


def test_a_return_gets_the_smaller_allowance_even_when_a_limit_changes(job: Context) -> None:
    row = sleep(job)
    with mock.patch.object(db, "now", autospec=True, return_value=row.due_at):
        [child] = start(job)
        run = present(tasks.get_run(job.conn, child.run_id))
        for minutes, allowed in ((90, 33), (12, 12)):
            runtime = job.config.runtime.model_copy(update={"worker_timeout_minutes": minutes})
            with mock.patch.object(check_ins, "_clock", autospec=True, side_effect=[0, 1, 1]):
                turn = present(check_ins.turn(job, run))
                assert turn.before_agent(runtime) == allowed * 60
                assert turn.setup == present(row.setup_seconds) - 1


def test_two_waits_share_the_same_active_setup_and_wall_clocks(job: Context) -> None:
    row = sleep(job, 2)
    first, second = records.select(records.TaskCheckIn).order_by("number").all(job.conn)
    assert first.status is State.FINISHED
    assert first.child_id == second.parent_id
    assert first.expires_at == second.expires_at
    assert second.active_seconds == (45 - 24) * 60
    assert second.setup_seconds == 30 * 60 - 8
    assert tasks.messages_of(job.conn, 1) == []
    with mock.patch.object(db, "now", autospec=True, return_value=row.due_at):
        [child] = start(job)
        with private_worker_does(result={"status": "done", "summary": "Done."}):
            result = task_run.execute(job, child.run_id, out=io.StringIO())
        assert result.status is RunStatus.DONE
        assert state(job).status is State.FINISHED
        assert [r.cost_usd for r in tasks.runs_of(job.conn, 1)] == [0.25] * 3
        assert len(tasks.messages_of(job.conn, 1)) == 1
        assert not start(job)


@pytest.mark.parametrize("number", [1, 2])
@pytest.mark.parametrize("action", ["reply", "stop", "postpone", "cancel"])
def test_an_edit_between_poll_and_claim_wins(job: Context, number: int, action: str) -> None:
    row = sleep(job, number)
    shown = (row.id, row.revision)
    later = db.format_time(db.parse_time(present(row.due_at)) + timedelta(hours=1))

    def edit() -> None:
        if action == "reply":
            conversation.reply(job.conn, conversation.Ref(conversation.TASK, "1"), "Compare now.", channel="cli")
        elif action == "stop":
            tasks.stop(job.conn, 1)
        else:
            check_ins.edit(job.conn, 1, action, later if action == "postpone" else None, shown=shown)

    tick_id = db.start_tick(job.conn, dry_run=False)
    with (
        mock.patch.object(db, "now", autospec=True, return_value=row.due_at),
        mock.patch.object(check_ins, "at_claim", autospec=True, side_effect=intercept(check_ins.at_claim, edit)),
    ):
        assert not task_starts.start_queued(job, tick_id, logs.for_tick(tick_id))
    assert not tasks.running(job.conn)
    assert state(job).child_id is None
    with pytest.raises(conversation.Refused, match="changed"):
        check_ins.edit(job.conn, 1, "wake", shown=shown)
    if action == "reply":
        [ordinary] = start(job)
        assert check_ins.turn(job, present(tasks.get_run(job.conn, ordinary.run_id))) is None
    elif action == "postpone":
        assert state(job).due_at == later
    else:
        assert state(job).status is (State.CANCELLED if action == "cancel" else State.STOPPED)
        assert not start(job)


@pytest.mark.parametrize("number", [1, 2])
def test_a_fetched_instruction_before_close_beats_sleep_and_queues_once(job: Context, number: int) -> None:
    before_wait(job, number)
    [run] = start(job)

    def reply() -> None:
        conversation.reply(
            job.conn,
            conversation.Ref(conversation.TASK, "1"),
            "Compare now.",
            channel="web",
            state_dir=job.state_dir,
        )
        when = db.parse_time(db.now()) + timedelta(seconds=1)
        call = Called(run_inbox.tool_name(), completed=True, input={}, started_at=when)
        run_inbox.record_fetch(job.conn, "task_runs", run.run_id, call)

    with (
        private_worker_does(result=wait()),
        mock.patch.object(task_run, "keep_report", autospec=True, side_effect=intercept(task_run.keep_report, reply)),
    ):
        outcome = task_run.execute(job, run.run_id, out=io.StringIO())
    assert outcome.status is RunStatus.FAILED
    assert state(job).status is State.SUPERSEDED
    [message] = tasks.messages_of(job.conn, 1)
    assert message.fetched_at
    [ordinary] = start(job)
    assert present(tasks.get_run(job.conn, ordinary.run_id)).message_id == message.id
    assert not start(job)


@pytest.mark.parametrize("pushed", [False, True])
def test_each_wait_checks_ancestry_from_its_own_base(job: Context, git_pool: GitPool, *, pushed: bool) -> None:
    branch = tasks.branch(job.config.trust.branch_prefix, 1)
    if pushed:
        git("push", "origin", f"HEAD:refs/heads/{branch}", cwd=git_pool.slots[1])
    head = git_pool.remote_head(branch)
    row = sleep(job)
    for number in (1, 2):
        before = present(git_pool.remote_head("main"))
        main_moves(git_pool, f"advance_{number}")
        after = present(git_pool.remote_head("main"))
        with mock.patch.object(db, "now", autospec=True, return_value=row.due_at):
            [child] = start(job)
            claimed = check_ins.Checkpoint.model_validate_json(present(state(job).checkpoint_json))
            assert (claimed.base, claimed.claimed_base) == (before, after)
            with private_worker_does(
                ["sh", "-c", f"git rev-parse HEAD > {tasks.REPORT}"],
                result=wait() if number == 1 else {"status": "done"},
            ):
                assert task_run.execute(job, child.run_id, out=io.StringIO()).status is RunStatus.DONE
            assert present(tasks.latest_report(job.conn, job.state_dir, 1))[1].strip() == (head or after)
            row = state(job)
    assert row.status is State.FINISHED
    assert not start(job)


@pytest.mark.parametrize("limit", ["setup", "expiry", "active"])
def test_the_second_request_cannot_replenish_any_limit(job: Context, limit: str) -> None:
    row = sleep(job)
    if limit == "expiry":
        # Ten minutes remain when it returns. The fake result server also checks the real wall clock.
        expires = db.format_time(db.parse_time(present(row.due_at)) + timedelta(minutes=10))
        records.update(records.TaskCheckIn).set(expires_at=expires).where("id = ?", row.id).run(job.conn)
    with mock.patch.object(db, "now", autospec=True, return_value=row.due_at):
        [run] = start(job)
        setup = present(row.setup_seconds) if limit == "setup" else 1
        elapsed = present(row.active_seconds) - 50 if limit == "active" else 1
        with (
            private_worker_does(result=wait()),
            mock.patch.object(check_ins, "_clock", autospec=True, side_effect=[0, setup, setup, setup + elapsed]),
        ):
            task_run.execute(job, run.run_id, out=io.StringIO())
        assert state(job).status is State.REFUSED
        assert state(job).blocker == {"setup": "budget", "expiry": "next:expired", "active": "next:wind_down"}[limit]
        [item] = attention.listed(job)
        assert item.detail.startswith("First return refused." if limit == "setup" else "Second return refused.")
        assert not start(job)


def test_a_stale_web_page_cannot_edit_a_claim_or_the_next_return(job: Context) -> None:
    first = sleep(job)
    c, headers = signed_in_client(job)
    url = "/api/tasks/1/check-in"
    cancel = {"id": first.id, "revision": first.revision, "action": "cancel"}
    [listed] = c.get("/api/tasks").json()
    assert listed["standing"] == "waiting"
    [shown] = listed["check_ins"]
    assert shown["reason"] == first.reason
    assert "checkpoint_json" not in shown
    assert refused(c.post("/api/tasks/2/check-in", json=cancel, headers=headers)).startswith("stale")
    assert c.post(url, headers=headers, json={"id": first.id, "action": "wake"}).status_code == 422
    with mock.patch.object(db, "now", autospec=True, return_value=first.due_at):
        [claimed] = start(job)
    assert refused(c.post(url, json=cancel, headers=headers)).startswith("stale")
    live = c.get("/api/tasks/1").json()["task"]
    assert live["standing"] == "running"
    assert live["latest"]["id"] == live["check_ins"][0]["child_id"] == claimed.run_id
    with private_worker_does(WRITE, result=wait()):
        task_run.execute(job, claimed.run_id, out=io.StringIO())
    second = state(job)
    assert second.revision == first.revision
    assert second.id != first.id
    assert refused(c.post(url, json=cancel, headers=headers)).startswith("stale")
    page = c.get("/api/tasks/1").json()
    old, new = page["task"]["check_ins"]
    assert old["launch"].startswith("Started a fresh session")
    assert new["parent_id"] == old["child_id"]
    assert [run["cost_usd"] for run in page["runs"]] == [0.25, 0.25]
    current = {**cancel, "id": second.id}
    later = db.format_time(db.parse_time(db.now()) + timedelta(hours=2))
    assert c.post(url, json={**current, "action": "postpone", "when": later}, headers=headers).status_code == 200
    assert refused(c.post(url, json=current, headers=headers)).startswith("stale")
    assert state(job).due_at == later
    assert c.post(url, json={**current, "revision": state(job).revision}, headers=headers).status_code == 200
    assert state(job).status is State.CANCELLED
    assert [e.channel for e in records.select(records.TaskCheckInEdit).all(job.conn)] == ["web", "web"]


def test_a_bad_saved_time_cannot_hide_the_refusal_or_the_way_to_reply(job: Context) -> None:
    row = sleep(job)
    c, headers = signed_in_client(job)
    url = "/api/tasks/1/check-in"
    body = {"id": row.id, "revision": row.revision, "action": "postpone"}
    due = db.parse_time(present(row.due_at))
    near = db.format_time(due + timedelta(hours=1))
    expiry = db.format_time(db.parse_time(near) + timedelta(seconds=59))
    records.update(records.TaskCheckIn).set(expires_at=expiry).where("id = ?", row.id).run(job.conn)
    assert refused(c.post(url, json={**body, "when": near}, headers=headers)).startswith("expired")
    assert not records.select(records.TaskCheckInEdit).all(job.conn)
    records.update(records.TaskCheckIn).set(expires_at="bad").where("id = ?", row.id).run(job.conn)
    assert start(job) == []
    [entry] = c.get("/api/tasks/1").json()["task"]["check_ins"]
    assert entry["status"] == "refused"
    assert entry["expires_at"] is None
    [item] = c.get("/api/attention").json()
    assert entry["problem"] in item["detail"]
    assert "Reply to continue" in item["detail"]
    assert c.post("/api/tasks/1/stop", json={"now": False}, headers=headers).status_code == 200
    assert not c.get("/api/attention").json()
