"""Reconcile (DESIGN §6 step 3), harness attention items for runs (DESIGN §14), and live ticks end to end."""

import contextlib
import json
import os
import shutil
import signal
import sqlite3
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Final
from unittest import mock

import pytest

from canopy.cli.main import main
from canopy.core import chore_runs, config, db, dead_runs, definitions, hostgit, pools, records, review_runs, treehouse
from canopy.core.vocab import RunStatus, StartStatus, TickStatus
from canopy.infra import lock, logs, procs
from canopy.loop import attention
from canopy.runs import ending, epic_runs, halt, reconcile, task_run, task_starts, tasks, tidy
from tests.canopy.helpers import (
    DEAD_PID,
    READ_PR,
    WORKER_DONE,
    InlineRunner,
    agent_runs,
    check_fails,
    commit_and_push,
    epic_planning,
    in_tick,
    inline_context,
    last_tick,
    operator,
    overseer_calls,
    overseer_does,
    pool,
    present,
    tick_starts,
    tracker_holds,
    wait_for_run,
    waits,
    worker_does,
)
from tests.canopy.scenario_helpers import Scenario, dispatches, pushes
from tests.conftest import CanopyEnv, GitPool, executable, git, pool_state


def lease(env: CanopyEnv, key: str) -> dict[str, str]:
    """Lease a slot for ticket `key` from the pool canopy reads, which treehouse finds by its directory and root."""
    argv = ["treehouse", "get", "--lease", "--lease-holder", f"canopy:{key}", "--json"]
    result = procs.SubprocessRunner().run(argv, cwd=env.repo, env={"TREEHOUSE_ROOT": str(env.root)})
    assert result.ok, result.stderr
    leased: dict[str, str] = json.loads(result.stdout)
    return leased


def add_run(
    conn: sqlite3.Connection,
    key: str,
    leased: Mapping[str, str],
    *,
    pid: int | None,
    status: str = "running",
) -> int:
    tick_id = db.start_tick(conn, dry_run=False)
    db.finish_tick(conn, tick_id, TickStatus.OK, "test")
    db.touch_ticket(conn, key, "repo")
    run_id = db.insert_run(
        conn,
        tick_id=tick_id,
        key=key,
        kind="implement",
        branch=f"agent/{key}-work",
        slots=[
            db.RunSlot(
                repo="repo",
                slot_path=Path(leased["path"]),
                lease_id=leased["lease_id"],
                lease_holder=leased["lease_holder"],
                base_branch="main",
            ),
        ],
        runs_dir=Path("/state/runs"),
    )
    if pid is not None:
        db.claim_run(conn, "runs", run_id, pid)
    if status != "running":
        db.finish_run(conn, "runs", run_id, RunStatus(status), json.dumps({"summary": "gave up"}))
    return run_id


def last_tick_decisions(conn: sqlite3.Connection) -> list[tuple[str | None, str, str]]:
    tick = last_tick(conn)
    return [(d.ticket_key, d.action, d.rationale) for d in db.decisions_for_tick(conn, tick.id)]


def test_a_run_whose_process_died_is_crashed_its_worker_killed_and_its_slot_returned(
    scenario: Scenario,
    treehouse_state: Path,
    git_pool: GitPool,
) -> None:
    dies = scenario.starts(worker=pushes())
    lives = scenario.starts(dispatches("PROJ-2"), worker=pushes())
    left_behind = present(dies.row.worker_pid)
    dies.dies()
    assert procs.alive(left_behind)  # the worker leads its own group, so it outlives the run's process

    # The harness waits on PROJ-2 for the worker still running it (DESIGN §37); the overseer, on PROJ-1.
    ticked = scenario.tick(*waits("PROJ-1"))
    assert ticked.actions == ["attention:crashed", "wait", "queried", "wait"]
    crashed = dies.row
    assert crashed.status == "crashed"
    assert json.loads(present(crashed.result_json)) == {"harness": "the worker process is gone"}
    deadline = time.monotonic() + 30
    while procs.alive(left_behind) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not procs.alive(left_behind)
    assert git_pool.remote_head("agent/PROJ-1-work") is None  # killed before it pushed
    assert [s["status"] for s in pool(treehouse_state)] == ["available", "leased"]
    assert scenario.state()["capacity"]["running"] == 1
    assert scenario.ticket_state("PROJ-1")["last_run"]["status"] == "crashed"  # for the overseer
    assert scenario.attention() == [("PROJ-1", "crashed")]

    assert lives.finishes().status == "done"  # a run that lives is left to end as it would have
    assert git_pool.remote_head("agent/PROJ-2-work") is not None


def test_a_run_never_claimed_is_crashed_and_its_slot_returned(
    canopy_env: CanopyEnv,
    treehouse_state: Path,
    agent_log: Path,
    conn: sqlite3.Connection,
) -> None:
    with overseer_does(*waits("PROJ-1")):
        never_started = add_run(conn, "PROJ-1", lease(canopy_env, "PROJ-1"), pid=None)
        assert main(["tick"]) == 0
    run = present(db.get_run(conn, never_started))
    assert run.status == "crashed"
    assert json.loads(present(run.result_json)) == {"harness": "the worker process is gone"}
    assert [s["status"] for s in pool(treehouse_state)] == ["available"]
    assert last_tick_decisions(conn)[0][:2] == ("PROJ-1", "attention:crashed")


def test_a_run_a_stop_killed_is_closed_stopped_though_the_stop_died_before_closing_it(
    canopy_env: CanopyEnv,
    treehouse_state: Path,
    agent_log: Path,
    conn: sqlite3.Connection,
) -> None:
    """`canopy stop --now` records that it was asked before it kills: a run it killed but never closed is no crash."""
    with overseer_does(*waits("PROJ-1")):
        killed = add_run(conn, "PROJ-1", lease(canopy_env, "PROJ-1"), pid=DEAD_PID)
        assert db.ask_stop(conn, "runs", killed)
        assert main(["tick"]) == 0
    run = present(db.get_run(conn, killed))
    assert run.status == "stopped"
    assert json.loads(present(run.result_json)) == {"harness": reconcile.STOP_NOTE}
    assert [s["status"] for s in pool(treehouse_state)] == ["available"]
    assert attention.from_runs(conn) == []
    # Asked of a run that has ended, it records nothing.
    assert not db.ask_stop(conn, "runs", killed)


def test_a_worker_is_alive_while_it_holds_its_lifelock_whatever_its_pid(
    canopy_env: CanopyEnv,
    treehouse_state: Path,
    agent_log: Path,
    conn: sqlite3.Connection,
) -> None:
    # The lock beside a run's log says whether its `_run` lives; the pid counts only for a run that has none.
    with overseer_does(*waits("PROJ-1", "PROJ-2")):
        holding = add_run(conn, "PROJ-1", lease(canopy_env, "PROJ-1"), pid=DEAD_PID)
        let_go = add_run(conn, "PROJ-2", lease(canopy_env, "PROJ-2"), pid=os.getpid())
        runs = canopy_env.state_dir / "runs"
        for run_id in (holding, let_go):
            conn.execute("UPDATE runs SET log_path = ? WHERE id = ?", (str(runs / f"{run_id}.log"), run_id))
        os.close(lock.take(procs.lifelock(runs / f"{let_go}.log")))
        held = lock.take(procs.lifelock(runs / f"{holding}.log"))
        try:
            assert main(["tick"]) == 0
        finally:
            os.close(held)
        statuses = {r: (run.status if (run := db.get_run(conn, r)) else None) for r in (holding, let_go)}
        assert statuses == {holding: "running", let_go: "crashed"}
        # The crashed run's lock file goes with its row; the running one's stays, as it says the run lives.
        assert not procs.lifelock(runs / f"{let_go}.log").exists()
        assert procs.lifelock(runs / f"{holding}.log").exists()


def test_old_definitions_snapshots_are_removed_only_when_no_run_is_live(
    canopy_env: CanopyEnv,
    treehouse_state: Path,
    agent_log: Path,
    conn: sqlite3.Connection,
) -> None:
    with overseer_does(*waits("PROJ-1")):
        old = canopy_env.state_dir / "runtime" / "0123456789abcdef"
        old.mkdir(parents=True)
        live = add_run(conn, "PROJ-1", lease(canopy_env, "PROJ-1"), pid=os.getpid())

        # A live run may be one of an earlier canopy, still loading the old snapshot.
        assert main(["tick", "--dry-run"]) == 0
        assert old.is_dir()

        db.finish_run(conn, "runs", live, RunStatus.DONE, "{}")
        assert main(["tick", "--dry-run"]) == 0
        assert not old.exists()
        current = definitions.ensure(canopy_env.state_dir, config.load(canopy_env.root))
        assert [p.name for p in (canopy_env.state_dir / "runtime").iterdir()] == [current.name]


def live_review(env: CanopyEnv) -> int:
    """Record a review run claimed by this process, so it reads as live: return its id."""
    conn = env.journal()
    with in_tick(conn) as tick_id:
        run_id = review_runs.insert_review_run(
            conn,
            tick_id=tick_id,
            pr_url="https://github.com/acme/repo/pull/1",
            sha="0123456789abcdef0123456789abcdef01234567",
            ticket=None,
            repo="repo",
            purpose="request",
            logs_dir=env.state_dir / "reviews",
        )
    assert db.claim_run(conn, "review_runs", run_id, os.getpid())
    return run_id


def live_task(env: CanopyEnv) -> int:
    """Submit a task and start its run, claimed by this process, as a live tick starts one: return the run's id."""
    assert operator("task", "submit", "Tidy the README.") == 0
    ctx = inline_context(env)
    with in_tick(ctx.conn) as tick_id:
        [started] = task_starts.start_queued(ctx, tick_id, logs.for_tick(tick_id))
    return started.run_id


def live_chore(env: CanopyEnv) -> int:
    """Record a chore run claimed by this process, so it reads as live: return its id."""
    conn = env.journal()
    run_id = chore_runs.insert_chore_run(
        conn,
        tick_id=None,
        chore="tidy",
        logs_dir=env.state_dir / "chore-runs" / "tidy",
    )
    assert db.claim_run(conn, "chore_runs", run_id, os.getpid())
    return run_id


@pytest.mark.parametrize(
    ("table", "start"),
    [
        ("review_runs", live_review),
        ("task_runs", live_task),
        ("epic_runs", epic_planning),
        ("chore_runs", live_chore),
    ],
)
@pytest.mark.usefixtures("git_pool", "agent_log")
def test_a_live_run_of_any_kind_keeps_old_definitions_snapshots(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    table: db.RunTable,
    start: Callable[[CanopyEnv], int],
) -> None:
    """Issue #2202: a review alone was live, and a tick removed the snapshot OpenCode 2 still read its agent from."""
    old = canopy_env.state_dir / "runtime" / "0123456789abcdef"
    old.mkdir(parents=True)
    run_id = start(canopy_env)
    with overseer_does():
        assert main(["tick", "--dry-run"]) == 0
        assert old.is_dir()

        db.finish_run(conn, table, run_id, dead_runs.CRASHED[table], "{}")
        assert main(["tick", "--dry-run"]) == 0
        assert not old.exists()


@pytest.mark.parametrize(
    ("table", "start"),
    [
        ("review_runs", live_review),
        ("task_runs", live_task),
        ("epic_runs", epic_planning),
        ("chore_runs", live_chore),
    ],
)
@pytest.mark.usefixtures("git_pool", "agent_log")
def test_a_lifelock_left_by_a_process_that_died_closing_its_run_is_removed_once_nothing_holds_it(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    table: db.RunTable,
    start: Callable[[CanopyEnv], int],
) -> None:
    run_id = start(canopy_env)
    [row] = db.running_runs(conn, table)
    path = procs.lifelock(Path(row.log_path))
    held = lock.take(path)
    db.finish_run(conn, table, run_id, dead_runs.CRASHED[table], "{}")
    with overseer_does():
        # Its process closed the row and has more to do before it exits.
        assert main(["tick", "--dry-run"]) == 0
        assert path.exists()

        os.close(held)
        assert main(["tick", "--dry-run"]) == 0
        assert not path.exists()


@pytest.mark.parametrize(("table", "start"), [("task_runs", live_task), ("epic_runs", epic_planning)])
@pytest.mark.usefixtures("git_pool", "agent_log")
def test_a_task_or_plan_run_whose_close_was_cut_short_is_finished(
    canopy_env: CanopyEnv,
    treehouse_state: Path,
    conn: sqlite3.Connection,
    table: db.RunTable,
    start: Callable[[CanopyEnv], int],
) -> None:
    start(canopy_env)
    [row] = db.running_runs(conn, table)
    log_path = Path(row.log_path)
    os.close(lock.take(procs.lifelock(log_path)))
    objects = log_path.with_suffix(".objects")
    tidy.make_objects(objects)
    ctx = inline_context(canopy_env)
    with (
        mock.patch.object(tidy, "tidy", autospec=True, side_effect=KeyboardInterrupt),
        pytest.raises(KeyboardInterrupt),
    ):
        reconcile.run(ctx, logs.for_tick(None))
    assert db.running_runs(conn, table) == []

    reconcile.run(ctx, logs.for_tick(None))
    assert not objects.exists()
    assert not procs.lifelock(log_path).exists()
    assert {s["status"] for s in pool(treehouse_state)} == {"available"}


@pytest.mark.parametrize("leased_again", [False, True])
@pytest.mark.usefixtures("git_pool", "agent_log")
def test_a_task_s_report_is_kept_from_its_slot_only_while_its_own_lease_holds_it(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    *,
    leased_again: bool,
) -> None:
    """The process that closed the run died before it read the report; its slot may be another run's by now."""
    run_id = live_task(canopy_env)
    run = present(tasks.get_run(conn, run_id))
    lifelock = procs.lifelock(Path(run.log_path))
    os.close(lock.take(lifelock))
    db.finish_run(conn, "task_runs", run_id, RunStatus.CRASHED, "{}")
    slot = Path(run.slot_path)
    ctx = inline_context(canopy_env)
    if leased_again:
        pool_ = ctx.pool("repo")
        pool_.return_slot(slot, lease_id=run.lease_id, lease_holder=run.lease_holder)
        assert pool_.lease_as("operator:PROJ-2").path == slot
    report = slot / tasks.REPORT
    report.write_text("What I found.\n")

    reconcile.run(ctx, logs.for_tick(None))

    assert not lifelock.exists()
    assert report.exists() is leased_again
    assert (present(tasks.get_run(conn, run_id)).report_sha256 is None) is leased_again


def live_worker(env: CanopyEnv) -> int:
    """Start a ticket's run, claimed by this process: return its id."""
    conn = env.journal()
    tracker_holds(conn)
    with in_tick(conn):
        runner = InlineRunner()
        assert not overseer_calls(dispatches(slug="work"), runner=runner).error
        tick_starts(runner)
    [run] = db.running_runs(conn, "runs")
    assert db.claim_run(conn, "runs", run.id, os.getpid())
    return run.id


#: Each kind of run that leases slots, by its table, and what starts one.
LEASING: Final = [("runs", live_worker), ("task_runs", live_task), ("epic_runs", epic_planning)]


def dead_with_slots(
    env: CanopyEnv,
    conn: sqlite3.Connection,
    table: db.RunTable,
) -> list[records.TaskRun | records.EpicRunSlot | records.RunSlot]:
    """The slots of the one running run in `table`, whose process is gone now."""
    [row] = db.running_runs(conn, table)
    os.close(lock.take(procs.lifelock(Path(row.log_path))))
    if table == "runs":
        return list(db.run_slots(conn, row.id))
    if table == "epic_runs":
        return list(epic_runs.slots_of(conn, row.id))
    return [present(tasks.get_run(conn, row.id))]


@pytest.mark.parametrize(("table", "start"), LEASING)
@pytest.mark.usefixtures("git_pool", "agent_log")
def test_no_slot_changes_hands_while_a_dead_run_is_closed(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    table: db.RunTable,
    start: Callable[[CanopyEnv], int],
) -> None:
    """A tick beside `canopy stop --now` would return its slot, lease it again, and have it tidied under the new run."""
    start(canopy_env)
    assert dead_with_slots(canopy_env, conn, table)
    ctx = inline_context(canopy_env)
    busy: list[bool] = []

    def tidies(*_: object, **__: object) -> bool:
        assert db.running_runs(conn, table) == []
        busy.append(lock.held(ctx.dispatch_lock_path))
        return True

    with mock.patch.object(tidy, "tidy", autospec=True, side_effect=tidies):
        reconcile.run(ctx, logs.for_tick(None))
    assert busy
    assert all(busy)


@pytest.mark.parametrize(("table", "start"), LEASING)
@pytest.mark.usefixtures("git_pool", "agent_log")
def test_a_slot_a_dead_run_had_returned_is_left_to_the_run_that_has_it_now(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    table: db.RunTable,
    start: Callable[[CanopyEnv], int],
) -> None:
    """A run returns its slots before its row is closed, so one that dies between the two is closed by a later tick."""
    start(canopy_env)
    ctx = inline_context(canopy_env)
    [slot, *_] = dead_with_slots(canopy_env, conn, table)
    path = Path(slot.slot_path)
    pool_ = ctx.pool("repo")
    pool_.return_slot(path, lease_id=slot.lease_id, lease_holder=slot.lease_holder)
    assert pool_.lease_as("operator:PROJ-2").path == path
    (path / "work.txt").write_text("not committed yet\n")
    git("add", "work.txt", cwd=path)
    (path / tasks.REPORT).write_text("What the other found.\n")

    with mock.patch.object(tidy, "tidy", autospec=True, return_value=True) as tidied:
        reconcile.run(ctx, logs.for_tick(None))
    assert str(path) not in {str(call.args[1]) for call in tidied.call_args_list}
    assert db.running_runs(conn, table) == []
    assert (path / tasks.REPORT).exists()
    assert "work.txt" in git("diff", "--cached", "--name-only", cwd=path)


@pytest.mark.parametrize(("table", "start"), LEASING)
@pytest.mark.usefixtures("git_pool", "agent_log")
def test_a_stop_kills_the_process_a_dispatch_spawned_as_it_waited(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    table: db.RunTable,
    start: Callable[[CanopyEnv], int],
) -> None:
    """The stop read the run before it had a process; its slot must not go back with one at work in it.

    What that process recorded of the slot since is what the slot is tidied by.
    """
    run_id = start(canopy_env)
    records.update(records.of_table(table)).set(pid=None).where("id = ?", run_id).run(conn)
    ctx = inline_context(canopy_env)
    log = logs.for_tick(None)
    real_hold = lock.hold
    spawned, agent = 4_000_001, 4_000_002

    def dispatched(path: Path, *, wait: bool) -> contextlib.AbstractContextManager[object]:
        if db.running_runs(conn, table):
            assert db.claim_run(conn, table, run_id, spawned)
            db.set_agent_pid(conn, table, run_id, agent)
            if table == "runs":
                db.set_slot_link(conn, run_id, "repo", b"gitdir: /recorded\n")
            elif table == "task_runs":
                tasks.set_git_link(conn, run_id, b"gitdir: /recorded\n")
            else:
                epic_runs.set_git_link(conn, run_id, "repo", b"gitdir: /recorded\n")
        return real_hold(path, wait=wait)

    with (
        mock.patch.object(lock, "hold", autospec=True, side_effect=dispatched),
        mock.patch.object(procs, "kill_group", autospec=True, return_value=True) as killed,
        mock.patch.object(tidy, "tidy", autospec=True, return_value=True) as tidied,
    ):
        if table == "runs":
            assert halt.end(ctx, present(db.get_run(conn, run_id)), log)
        elif table == "task_runs":
            assert task_run.stop_now(ctx, present(tasks.get_run(conn, run_id)), log) is ending.Ending.ENDED
        else:
            assert epic_runs.stop_now(ctx, present(epic_runs.get_run(conn, run_id)), log) is ending.Ending.ENDED
    assert [call.args[0] for call in killed.call_args_list] == [spawned, agent]
    assert [call.kwargs["link"] for call in tidied.call_args_list] == [b"gitdir: /recorded\n"]
    assert db.running_runs(conn, table) == []


@pytest.mark.parametrize(("table", "start"), LEASING)
@pytest.mark.usefixtures("git_pool", "agent_log")
def test_a_dead_run_s_objects_stay_when_its_pool_lists_its_slot_no_more(
    canopy_env: CanopyEnv,
    treehouse_state: Path,
    conn: sqlite3.Connection,
    table: db.RunTable,
    start: Callable[[CanopyEnv], int],
) -> None:
    """A slot on a volume not mounted was not returned, though treehouse forgets it, and only it names the commits."""
    start(canopy_env)
    [row] = db.running_runs(conn, table)
    [slot, *_] = dead_with_slots(canopy_env, conn, table)
    objects = Path(row.log_path).with_suffix(".objects")
    tidy.make_objects(objects)
    (objects / "kept").touch()
    path = Path(slot.slot_path)
    path.parent.rename(path.parent.with_name("moved"))
    state = json.loads(treehouse_state.read_text())
    for listed in state["pools"].values():
        listed["slots"] = [s for s in listed["slots"] if s["path"] != str(path)]
    treehouse_state.write_text(json.dumps(state))

    reconcile.run(inline_context(canopy_env), logs.for_tick(None))
    assert db.running_runs(conn, table) == []
    assert (objects / "kept").exists()


@pytest.mark.parametrize("leased_again", [False, True])
@pytest.mark.parametrize(("table", "start"), LEASING)
@pytest.mark.usefixtures("git_pool", "agent_log")
def test_a_slot_the_operator_returned_untidied_keeps_what_it_needs(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    table: db.RunTable,
    start: Callable[[CanopyEnv], int],
    *,
    leased_again: bool,
) -> None:
    """Free, it is tidied before the run's objects go; someone else's, it is left alone, and the objects stay.

    So does a slot made at the path of one moved away look, which may hold the only commits that name the objects.
    """
    start(canopy_env)
    ctx = inline_context(canopy_env)
    [row] = db.running_runs(conn, table)
    [slot, *_] = dead_with_slots(canopy_env, conn, table)
    objects = Path(row.log_path).with_suffix(".objects")
    tidy.make_objects(objects)
    (objects / "kept").touch()
    path = Path(slot.slot_path)
    pool_ = ctx.pool("repo")
    pool_.return_slot(path, lease_id=slot.lease_id, lease_holder=slot.lease_holder)
    if leased_again:
        assert pool_.lease_as("operator:PROJ-2").path == path

    with mock.patch.object(tidy, "tidy", autospec=True, return_value=True) as tidied:
        reconcile.run(ctx, logs.for_tick(None))
    assert db.running_runs(conn, table) == []
    assert (str(path) in {str(call.args[1]) for call in tidied.call_args_list}) is not leased_again
    assert (objects / "kept").exists() is leased_again


@pytest.mark.parametrize(("table", "start"), LEASING)
@pytest.mark.usefixtures("worktree_pool", "agent_log")
def test_a_git_file_a_dead_run_changed_is_put_back_in_a_slot_another_has_now(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    table: db.RunTable,
    start: Callable[[CanopyEnv], int],
) -> None:
    """Returned by hand, the slot was not tidied; git on the host would run what the worker's link names."""
    run_id = start(canopy_env)
    ctx = inline_context(canopy_env)
    [slot, *_] = dead_with_slots(canopy_env, conn, table)
    path = Path(slot.slot_path)
    link = present(hostgit.read_link(path))
    if table == "runs":
        db.set_slot_link(conn, run_id, "repo", link)
    elif table == "task_runs":
        tasks.set_git_link(conn, run_id, link)
    else:
        epic_runs.set_git_link(conn, run_id, "repo", link)
    pool_ = ctx.pool("repo")
    pool_.return_slot(path, lease_id=slot.lease_id, lease_holder=slot.lease_holder)
    assert pool_.lease_as("operator:PROJ-2").path == path
    (path / "work.txt").write_text("not committed yet\n")
    git("add", "work.txt", cwd=path)
    hostgit.restore_link(path, b"gitdir: /planted\n")

    reconcile.run(ctx, logs.for_tick(None))
    assert hostgit.read_link(path) == link
    assert "work.txt" in git("diff", "--cached", "--name-only", cwd=path)


def test_a_git_file_is_not_put_back_in_a_slot_moved_away_whose_path_another_worktree_has(
    worktree_pool: tuple[Path, list[Path]],
    tmp_path: Path,
) -> None:
    """The run's link names the git directory of the slot that moved: written here, git would act on that one."""
    primary, [slot, _] = worktree_pool
    link = present(hostgit.read_link(slot))
    git("worktree", "move", str(slot), str(tmp_path / "moved"), cwd=primary)
    git("worktree", "add", "--quiet", "--detach", str(slot), cwd=primary)
    another = present(hostgit.read_link(slot))
    assert another != link

    tidy.restore_git_file(slot, link, logs.for_tick(None), {})
    assert hostgit.read_link(slot) == another


@pytest.mark.parametrize(("table", "start"), LEASING)
@pytest.mark.usefixtures("git_pool", "agent_log")
def test_objects_kept_for_a_slot_that_is_another_s_outlast_a_close_cut_short(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    table: db.RunTable,
    start: Callable[[CanopyEnv], int],
) -> None:
    """The close kept them and died before its lifelock's file went, so the next tick finishes it, by the same rule."""
    start(canopy_env)
    ctx = inline_context(canopy_env)
    [row] = db.running_runs(conn, table)
    [slot, *_] = dead_with_slots(canopy_env, conn, table)
    objects = Path(row.log_path).with_suffix(".objects")
    tidy.make_objects(objects)
    (objects / "kept").touch()
    path = Path(slot.slot_path)
    pool_ = ctx.pool("repo")
    pool_.return_slot(path, lease_id=slot.lease_id, lease_holder=slot.lease_holder)
    assert pool_.lease_as("operator:PROJ-2").path == path
    with (
        mock.patch.object(procs, "drop_lifelock", autospec=True, side_effect=KeyboardInterrupt),
        pytest.raises(KeyboardInterrupt),
    ):
        reconcile.run(ctx, logs.for_tick(None))
    assert db.running_runs(conn, table) == []

    reconcile.run(ctx, logs.for_tick(None))
    assert (objects / "kept").exists()
    assert not procs.lifelock(Path(row.log_path)).exists()


@pytest.mark.usefixtures("git_pool", "agent_log")
def test_a_closed_run_whose_slot_cannot_be_returned_keeps_no_dead_run_open(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
) -> None:
    epic_planning(canopy_env)
    [closed] = db.running_runs(conn, "epic_runs")
    os.close(lock.take(procs.lifelock(Path(closed.log_path))))
    stuck = {s.lease_id for s in epic_runs.slots_of(conn, closed.id)}
    real_return = treehouse.return_slot

    def fails_for_it(
        runner: procs.Runner,
        path: Path,
        *,
        lease_id: str,
        lease_holder: str,
        pool: treehouse.Pool,
    ) -> pools.ReturnOutcome:
        if lease_id in stuck:
            raise treehouse.TreehouseError("index.lock exists")
        return real_return(runner, path, lease_id=lease_id, lease_holder=lease_holder, pool=pool)

    ctx = inline_context(canopy_env)
    with (
        mock.patch.object(tidy, "tidy", autospec=True, side_effect=KeyboardInterrupt),
        pytest.raises(KeyboardInterrupt),
    ):
        reconcile.run(ctx, logs.for_tick(None))
    assert db.running_runs(conn, "epic_runs") == []

    live_task(canopy_env)
    [dead] = db.running_runs(conn, "task_runs")
    os.close(lock.take(procs.lifelock(Path(dead.log_path))))
    with mock.patch.object(treehouse, "return_slot", autospec=True, side_effect=fails_for_it):
        reconciled = reconcile.run(ctx, logs.for_tick(None))
    assert db.running_runs(conn, "task_runs") == []
    assert {slot.lease_id for slots in reconciled.kept.values() for slot in slots} == stuck


def test_stale_canopy_lease_is_returned_and_others_are_not(
    canopy_env: CanopyEnv,
    treehouse_state: Path,
    agent_log: Path,
    conn: sqlite3.Connection,
) -> None:
    with overseer_does():
        slots = [
            {"name": "1", "path": "/pool/1/repo", "status": "leased", "lease_id": "a", "lease_holder": "canopy:P-1"},
            {"name": "2", "path": "/pool/2/repo", "status": "leased", "lease_id": "b", "lease_holder": "someone-else"},
            {"name": "3", "path": "/pool/3/repo", "status": "leased", "lease_id": "c", "lease_holder": "operator:P-2"},
        ]
        treehouse_state.write_text(pool_state(canopy_env.repo, slots))
        assert main(["tick", "--dry-run"]) == 0
        # The operator's desk (DESIGN §18) holds its slot as long as they do.
        assert [s["status"] for s in pool(treehouse_state)] == ["available", "leased", "leased"]
        log = (canopy_env.state_dir / "canopy.log").read_text()
        assert "canopy lease with no running worker; returned" in log


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        ("crashed", "crashed"),
        ("unpushed", "unpushed"),
        ("unknown", "unknown_result"),
        ("timeout", "unknown_result"),
        ("failed", "worker_failed"),
        ("done", None),
        ("blocked", None),
    ],
)
def test_attention_from_the_latest_run(
    canopy_env: CanopyEnv,
    treehouse_state: Path,
    conn: sqlite3.Connection,
    status: str,
    reason: str | None,
) -> None:
    run_id = add_run(conn, "PROJ-1", lease(canopy_env, "PROJ-1"), pid=DEAD_PID, status=status)
    items = attention.from_runs(conn)
    if reason is None:
        assert items == []
        return
    [item] = items
    assert (item.ticket_key, item.reason) == ("PROJ-1", reason)
    assert item.detail == f"run:{run_id} (implement, agent/PROJ-1-work) ended {status}: gave up; log /state/runs/1.log"


def test_attention_clears_with_a_newer_run_or_when_done(
    canopy_env: CanopyEnv,
    treehouse_state: Path,
    conn: sqlite3.Connection,
) -> None:
    add_run(conn, "PROJ-1", lease(canopy_env, "PROJ-1"), pid=DEAD_PID, status="crashed")
    add_run(conn, "PROJ-2", lease(canopy_env, "PROJ-2"), pid=DEAD_PID, status="crashed")
    assert [i.ticket_key for i in attention.from_runs(conn)] == ["PROJ-1", "PROJ-2"]
    add_run(conn, "PROJ-1", lease(canopy_env, "PROJ-1"), pid=os.getpid())
    db.set_ticket(conn, "PROJ-2", "repo", done=True)
    assert attention.from_runs(conn) == []


def test_a_stopped_ticket_raises_no_attention_until_started_again(
    canopy_env: CanopyEnv,
    treehouse_state: Path,
    conn: sqlite3.Connection,
) -> None:
    add_run(conn, "PROJ-1", lease(canopy_env, "PROJ-1"), pid=DEAD_PID, status="crashed")
    with db.transaction(conn):
        db.set_start(conn, db.SUBJECT_TICKET, "PROJ-1", status=StartStatus.STARTED, channel="cli")
        db.set_start(conn, db.SUBJECT_TICKET, "PROJ-1", status=StartStatus.STOPPED, channel="cli")
    # Nothing dispatches a stopped ticket, so no reply could answer the item.
    assert attention.from_runs(conn) == []
    with db.transaction(conn):
        db.set_start(conn, db.SUBJECT_TICKET, "PROJ-1", status=StartStatus.STARTED, channel="cli")
    assert [(i.ticket_key, i.reason) for i in attention.from_runs(conn)] == [("PROJ-1", "crashed")]


def test_treehouse_return_failure_stops_the_tick(
    canopy_env: CanopyEnv,
    treehouse_state: Path,
    agent_log: Path,
    conn: sqlite3.Connection,
    tmp_path: Path,
) -> None:
    add_run(conn, "PROJ-1", lease(canopy_env, "PROJ-1"), pid=DEAD_PID)
    broken = tmp_path / "bin"
    broken.mkdir()
    works = shutil.which("treehouse")
    executable(broken / "treehouse", f'#!/bin/sh\n[ "$1" != return ] && exec {works} "$@"\necho boom >&2; exit 2\n')
    with mock.patch.dict(os.environ, {"PATH": f"{broken}{os.pathsep}{os.environ['PATH']}"}):
        assert main(["tick"]) == 1
        tick = last_tick(conn)
        assert tick.status == TickStatus.RECONCILE_FAILED
        assert "boom" in str(tick.summary)
        assert not agent_log.exists()


def test_live_tick_takes_a_ticket_to_a_pushed_branch(
    canopy_env: CanopyEnv,
    git_pool: GitPool,
    treehouse_state: Path,
    github_state: Path,
    agent_log: Path,
    conn: sqlite3.Connection,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """M2 acceptance, against the fakes: label to pushed branch, slot returned, a correct `runs` row."""
    check_fails(github_state)
    tracker_holds(conn)
    with (
        overseer_does(dispatches(slug="add-login")),
        # A PR the `vcs` source reads, its check failed, so the next tick lists the ticket to the overseer (DESIGN §39).
        worker_does(
            *commit_and_push("agent/PROJ-1-add-login"),
            result=json.dumps(json.loads(WORKER_DONE) | {"prs": {"repo": READ_PR}}),
        ),
    ):
        assert main(["tick"]) == 0
    assert capsys.readouterr().out.startswith("tick 1: ok: 2 decisions: dispatch:implement=1, queried=1")

    run = wait_for_run(conn, 1)
    assert run.status == "done", Path(run.log_path).read_text()
    assert (run.tick_id, run.ticket_key, run.kind) == (1, "PROJ-1", "implement")
    assert run.branch == "agent/PROJ-1-add-login"
    assert run.pid is not None
    assert run.ended_at is not None
    assert json.loads(present(run.result_json))["prs"] == {"repo": READ_PR}
    assert git_pool.remote_head("agent/PROJ-1-add-login") is not None
    assert all(s["status"] == "available" for s in pool(treehouse_state))

    # The next tick sees nothing running and nothing to return, and tells the overseer how the run ended.
    with overseer_does(*waits("PROJ-1")):
        assert main(["tick"]) == 0
    calls = json.loads(treehouse_state.read_text())["calls"]
    # The fake's slots are no worktrees of git's, so the shadow disagrees with it and reads its pool a second time.
    assert [c[0] for c in calls] == ["status", "status", "get", "return", "status", "status"]
    prompt = agent_runs(agent_log)[-1]["argv"][-1]
    assert '"last_run":{"run_id":1,' in prompt
    assert '"status":"done"' in prompt


def test_killed_worker_is_detected_on_the_next_tick(
    canopy_env: CanopyEnv,
    git_pool: GitPool,
    treehouse_state: Path,
    agent_log: Path,
    conn: sqlite3.Connection,
) -> None:
    """M2 acceptance, against the fakes: a killed worker is found by the next tick and its slot returned."""
    tracker_holds(conn)
    with (
        worker_does(sleep=60),
        in_tick(conn, ends_ok=True),
    ):
        said = overseer_calls(dispatches())
        assert not said.error, said.text
        tick_starts()

    # Wait for both, in either order. `_run` records the worker's pid only after starting it, so the agent log can come
    # first. The log is written after the fake's stdout chatter: killing `_run` before then would break the worker's
    # pipe and kill it too.
    deadline = time.monotonic() + 30
    run = db.get_run(conn, 1)
    while (run is None or run.worker_pid is None or not agent_log.exists()) and time.monotonic() < deadline:
        time.sleep(0.05)
        run = db.get_run(conn, 1)
    assert agent_log.exists(), "the worker never started"
    assert run is not None
    assert run.worker_pid is not None, "`_run` never recorded the worker's pid"
    pid, worker_pid = present(run.pid), present(run.worker_pid)
    # `kill -9` of `_run` alone: the worker leads its own process group and is left running, orphaned.
    os.kill(pid, signal.SIGKILL)
    while procs.alive(pid) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not procs.alive(pid)
    assert procs.alive(worker_pid)
    assert pool(treehouse_state)[0]["status"] == "leased"

    with overseer_does(*waits("PROJ-1")):
        assert main(["tick"]) == 0
    crashed = present(db.get_run(conn, 1))
    assert crashed.status == "crashed"
    while procs.alive(worker_pid) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not procs.alive(worker_pid)  # stopped before its slot went back to the pool
    assert all(s["status"] == "available" for s in pool(treehouse_state))
    assert [(k, a) for k, a, _ in last_tick_decisions(conn)] == [
        ("PROJ-1", "attention:crashed"),
        (None, "queried"),
        ("PROJ-1", "wait"),
    ]
    assert [(i.ticket_key, i.reason) for i in attention.current(conn)] == [("PROJ-1", "crashed")]
