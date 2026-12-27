"""A task may return once, only within its first budget (DESIGN §50)."""

import io
import json
from datetime import timedelta
from pathlib import Path
from typing import Final
from unittest import mock

import pytest

from canopy.core import conversation, db, records
from canopy.core.context import Context
from canopy.core.vocab import CheckInStatus as State
from canopy.infra import logs
from canopy.runs import check_ins, task_run, task_starts, tasks
from tests.canopy.helpers import in_tick, inline_context, present, private_worker_does
from tests.conftest import CanopyEnv, GitPool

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
