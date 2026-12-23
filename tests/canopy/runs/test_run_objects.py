"""The per-run object directory and how a run's slots are tidied (DESIGN §8, §24).

A sandboxed worker cannot write the git directory its slot shares, so its new objects go to the run's own directory,
which a sandbox wrapper names to git. These tests play that wrapper in the fake worker's commands: they set git's
variables from `CANOPY_GIT_OBJECTS`, as `canopy-sandbox` does (`test_sandbox_wrapper.py`).
"""

import os
import sqlite3
from pathlib import Path
from typing import Final
from unittest import mock

import pytest

from canopy.core import cards, db, hostgit, treehouse
from canopy.core.vocab import TickStatus
from canopy.infra import lock, logs, procs
from canopy.infra.procs import SubprocessRunner
from canopy.runs import reconcile, tidy
from tests.canopy.helpers import (
    BRANCH,
    DEAD_PID,
    InlineRunner,
    in_tick,
    inline_context,
    overseer_calls,
    pool,
    present,
    slot_of,
    tick_starts,
    tracker_holds,
    waits,
    worker_does,
)
from tests.canopy.scenario_helpers import Scenario, dispatches
from tests.conftest import CanopyEnv, GitPool, git

#: What a sandbox wrapper does before git runs: new objects to the run's directory, the slot's shared ones read through.
SANDBOXED: Final = (
    'export GIT_OBJECT_DIRECTORY="$CANOPY_GIT_OBJECTS" '
    'GIT_ALTERNATE_OBJECT_DIRECTORIES="$(git rev-parse --path-format=absolute --git-common-dir)/objects"; '
)
#: A worker that commits, leaves a ref of the worktree's own and a FETCH_HEAD naming its objects, and pushes nothing.
WORKER: Final = (
    SANDBOXED + "git -c core.hooksPath=/dev/null commit --quiet --allow-empty -m 'PROJ-1: work' && "
    "git update-ref refs/worktree/mine HEAD && git fetch --quiet --refmap= origin main"
)


def dispatch(conn: sqlite3.Connection, runner: InlineRunner) -> int:
    tracker_holds(conn)
    with in_tick(conn) as tick_id:
        said = overseer_calls(dispatches(slug="work"), runner=runner)
        assert not said.error, said.text
        tick_starts(runner)
        db.finish_tick(conn, tick_id, TickStatus.OK, "test")
        return int(conn.execute("SELECT max(id) FROM runs").fetchone()[0])


def objects_of(canopy_env: CanopyEnv, run_id: int) -> Path:
    return canopy_env.state_dir / "runs" / f"{run_id}.objects"


def assert_healthy(slot: Path, primary: Path) -> None:
    """`git` works in the slot and the primary clone, and names no missing object, now the run's objects are gone."""
    for args, cwd in (
        (("status", "--porcelain"), slot),
        (("for-each-ref",), slot),
        (("fsck", "--no-progress"), slot),
        (("gc", "--quiet"), primary),
        (("fsck", "--no-progress"), primary),
    ):
        git(*args, cwd=cwd)


def test_a_sandboxed_workers_commits_are_pushed_from_the_run_directory_and_the_slot_is_tidied(
    scenario: Scenario,
    git_pool: GitPool,
    worktree_pool: tuple[Path, list[Path]],
    treehouse_state: Path,
) -> None:
    primary, _ = worktree_pool
    run = scenario.run(dispatches(slug="work"), worker=worker_does(["sh", "-c", WORKER]))

    assert run.status == "done"
    pushed = git_pool.remote_head(BRANCH)
    assert pushed is not None  # `_run`'s own push read the commit from the run's directory
    # The commit was only ever in the run's directory: the shared one never had it.
    assert not SubprocessRunner().run(["git", "cat-file", "-e", pushed], cwd=primary).ok
    slot = Path(slot_of(scenario.conn, run.id).slot_path)
    assert git("rev-parse", "HEAD", cwd=slot) == git_pool.remote_head("main")  # back on origin/main
    assert git("for-each-ref", "refs/worktree", cwd=slot) == ""
    assert not objects_of(scenario.env, run.id).exists()
    assert_healthy(slot, primary)
    assert all(s["status"] == "available" for s in pool(treehouse_state))


def test_an_unsandboxed_run_leaves_the_directory_empty_and_its_slot_alone(
    scenario: Scenario,
    git_pool: GitPool,
    worktree_pool: tuple[Path, list[Path]],
) -> None:
    commits = worker_does(hostgit.argv("commit", "--quiet", "--allow-empty", "-m", "PROJ-1: work"))
    run = scenario.run(dispatches(slug="work"), worker=commits)

    slot = Path(slot_of(scenario.conn, run.id).slot_path)
    # Not tidied: HEAD stays on the worker's commit, which `_run` pushed, as before the object directory.
    assert git("rev-parse", "HEAD", cwd=slot) == git_pool.remote_head(BRANCH)
    assert not objects_of(scenario.env, run.id).exists()


def sandboxed_worker_then_kill(canopy_env: CanopyEnv, conn: sqlite3.Connection, run_id: int, slot: Path) -> None:
    """What `_run` and a sandboxed worker leave when `_run` is killed with SIGKILL after the worker committed."""
    db.set_slot_link(conn, run_id, "repo", hostgit.read_link(slot))
    git("fetch", "--quiet", "origin", cwd=slot)
    git("checkout", "--quiet", "--detach", "refs/remotes/origin/main", cwd=slot)
    objects = objects_of(canopy_env, run_id)
    objects.mkdir(mode=0o700)
    cards.make_answers(cards.answers_dir(canopy_env.state_dir, str(run_id)))
    done = SubprocessRunner().run(["sh", "-c", WORKER], cwd=slot, env={"CANOPY_GIT_OBJECTS": str(objects)})
    assert done.ok, done.stderr
    conn.execute("UPDATE runs SET pid = ? WHERE id = ?", (DEAD_PID, run_id))


@pytest.mark.parametrize("rewrites", [None, ".git", "commondir"])
def test_reconcile_tidies_the_slots_of_a_killed_run(
    rewrites: str | None,
    scenario: Scenario,
    git_pool: GitPool,
    worktree_pool: tuple[Path, list[Path]],
    treehouse_state: Path,
) -> None:
    primary, _ = worktree_pool
    conn = scenario.conn
    run_id = dispatch(conn, InlineRunner())
    slot = Path(slot_of(conn, run_id).slot_path)
    link = (slot / ".git").read_bytes()
    own = present(hostgit.own_git_dir(slot, link))
    sandboxed_worker_then_kill(scenario.env, conn, run_id, slot)
    if rewrites == ".git":
        (slot / ".git").write_text("gitdir: /somewhere/else\n")
    elif rewrites == "commondir":
        (own / "commondir").write_text("/somewhere/else\n")

    scenario.tick(*waits("PROJ-1"))

    run = present(db.get_run(conn, run_id))
    assert run.status == "crashed"
    assert (slot / ".git").read_bytes() == link  # put back, from what `_run` recorded, before any git ran there
    assert (own / "commondir").read_bytes() == hostgit.COMMONDIR_CONTENT
    assert git("rev-parse", "HEAD", cwd=slot) == git_pool.remote_head("main")
    assert not objects_of(scenario.env, run_id).exists()
    assert not cards.answers_dir(scenario.env.state_dir, str(run_id)).exists()
    assert_healthy(slot, primary)
    assert all(s["status"] == "available" for s in pool(treehouse_state))


def reconciles(canopy_env: CanopyEnv) -> None:
    """Reconcile as a tick does, in this process, so a patch can end it part way."""
    ctx = inline_context(canopy_env)
    with in_tick(ctx.conn) as tick_id:
        reconcile.run(ctx, logs.for_tick(tick_id))


def let_go_of_lifelock(canopy_env: CanopyEnv, run_id: int) -> Path:
    """Leave the file of the lifelock run `run_id`'s killed process held, which the inline runner makes none of."""
    path = procs.lifelock(canopy_env.state_dir / "runs" / f"{run_id}.log")
    os.close(lock.take(path))
    return path


@pytest.mark.parametrize(
    ("module", "dies_at"),
    [(cards, "remove_answers"), (tidy, "tidy"), (treehouse, "return_slot"), (tidy, "remove_objects")],
)
def test_a_close_cut_short_after_the_row_closed_is_finished_by_the_next_reconcile(
    module: object,
    dies_at: str,
    canopy_env: CanopyEnv,
    git_pool: GitPool,
    worktree_pool: tuple[Path, list[Path]],
    treehouse_state: Path,
    conn: sqlite3.Connection,
) -> None:
    """The tick that closed a killed run died in turn: nothing is left of it, and its slot goes back tidied."""
    primary, _ = worktree_pool
    run_id = dispatch(conn, InlineRunner())
    slot = Path(slot_of(conn, run_id).slot_path)
    link = (slot / ".git").read_bytes()
    sandboxed_worker_then_kill(canopy_env, conn, run_id, slot)
    lifelock = let_go_of_lifelock(canopy_env, run_id)
    (slot / ".git").write_text("gitdir: /somewhere/else\n")
    with (
        mock.patch.object(module, dies_at, autospec=True, side_effect=KeyboardInterrupt),
        pytest.raises(KeyboardInterrupt),
    ):
        reconciles(canopy_env)
    assert present(db.get_run(conn, run_id)).status == "crashed"

    reconciles(canopy_env)

    assert not cards.answers_dir(canopy_env.state_dir, str(run_id)).exists()
    assert not objects_of(canopy_env, run_id).exists()
    assert not lifelock.exists()
    assert (slot / ".git").read_bytes() == link
    assert git("rev-parse", "HEAD", cwd=slot) == git_pool.remote_head("main")
    assert_healthy(slot, primary)
    assert all(s["status"] == "available" for s in pool(treehouse_state))


def test_objects_kept_with_a_slot_that_could_not_be_tidied_stay(
    canopy_env: CanopyEnv,
    worktree_pool: tuple[Path, list[Path]],
    conn: sqlite3.Connection,
) -> None:
    """The close that kept them was not cut short, so no later reconcile takes them for something left behind."""
    assert worktree_pool
    run_id = dispatch(conn, InlineRunner())
    sandboxed_worker_then_kill(canopy_env, conn, run_id, Path(slot_of(conn, run_id).slot_path))
    lifelock = let_go_of_lifelock(canopy_env, run_id)
    with mock.patch.object(tidy, "tidy", autospec=True, return_value=False):
        reconciles(canopy_env)
    assert not lifelock.exists()
    kept = sorted(objects_of(canopy_env, run_id).rglob("*"))
    assert kept

    for _ in range(2):
        reconciles(canopy_env)
    assert sorted(objects_of(canopy_env, run_id).rglob("*")) == kept


def test_a_slot_leased_again_since_a_close_was_cut_short_is_left_alone(
    canopy_env: CanopyEnv,
    worktree_pool: tuple[Path, list[Path]],
    conn: sqlite3.Connection,
) -> None:
    """The dead close returned the slot, and another run works in it: only what lies beside the log is removed."""
    assert worktree_pool
    run_id = dispatch(conn, InlineRunner())
    row = slot_of(conn, run_id)
    sandboxed_worker_then_kill(canopy_env, conn, run_id, Path(row.slot_path))
    lifelock = let_go_of_lifelock(canopy_env, run_id)
    with (
        mock.patch.object(tidy, "remove_objects", autospec=True, side_effect=KeyboardInterrupt),
        pytest.raises(KeyboardInterrupt),
    ):
        reconciles(canopy_env)
    again = inline_context(canopy_env).pool("repo").lease_as("operator:PROJ-2")
    assert str(again.path) == row.slot_path

    with mock.patch.object(tidy, "tidy", autospec=True) as tidied:
        reconciles(canopy_env)
    tidied.assert_not_called()
    assert not objects_of(canopy_env, run_id).exists()
    assert not lifelock.exists()


def test_without_tidying_the_run_directory_cannot_go(
    canopy_env: CanopyEnv,
    worktree_pool: tuple[Path, list[Path]],
    agent_log: Path,
    conn: sqlite3.Connection,
) -> None:
    """The control for the tests above: deleting the run's objects as they are breaks `gc` in the primary clone."""
    primary, _ = worktree_pool
    run_id = dispatch(conn, InlineRunner())
    slot = Path(slot_of(conn, run_id).slot_path)
    sandboxed_worker_then_kill(canopy_env, conn, run_id, slot)
    for path in sorted(objects_of(canopy_env, run_id).rglob("*"), reverse=True):
        path.unlink() if path.is_file() else path.rmdir()
    assert not SubprocessRunner().run(["git", "gc", "--quiet"], cwd=primary).ok
