"""The per-run object directory and how a run's slots are tidied (DESIGN §8, §24).

A sandboxed worker cannot write the git directory its slot shares, so its new objects go to the run's own directory,
which a sandbox wrapper names to git. These tests play that wrapper in the fake worker's commands: they set git's
variables from `CANOPY_GIT_OBJECTS`, as `canopy-sandbox` does (`test_sandbox_wrapper.py`).
"""

import json
import os
import shutil
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Final, Literal, override
from unittest import mock

import pytest

from canopy.core import cards, db, hostgit, pools, treehouse
from canopy.core.items import Item
from canopy.core.vocab import RunStatus, TickStatus
from canopy.infra import lock, logs, procs
from canopy.infra.procs import SubprocessRunner
from canopy.loop import attention
from canopy.runs import checkpoint, reconcile, tidy
from tests.canopy.conftest import Ws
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

#: The same worker killed inside a git command, whose lock on the index then fails every checkout in the slot.
LOCKED: Final = WORKER + ' && touch "$(git rev-parse --absolute-git-dir)/index.lock"'


def own_dir(slot: Path) -> Path:
    """The slot's own git directory, by the link in it."""
    return present(hostgit.own_git_dir(slot, present(hostgit.read_link(slot))))


def leases(treehouse_state: Path, ws: Ws, repo: str) -> list[str]:
    """The id of each lease the fake pool of `repo`, in the workspace of two, still holds."""
    slots = json.loads(treehouse_state.read_text())["pools"][str(ws.clone(repo))]["slots"]
    return [s["lease_id"] for s in slots if s.get("lease_id")]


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


@dataclass
class CutShort(InlineRunner):
    """canopy's own push lands, and that is all: git is ended at its timeout, or the process that ran it is killed."""

    how: Literal["timed out", "killed"] = "timed out"

    @override
    def run(self, args: Sequence[str], **kwargs: Any) -> procs.Result:
        ran = super().run(args, **kwargs)
        if "push" not in args:
            return ran
        assert ran.ok, ran.stderr
        if self.how == "killed":
            raise SystemExit(self.how)
        return replace(ran, returncode=-9, timed_out=True)


def assert_no_ref_on_lost_objects(git_pool: GitPool, slot: Path, primary: Path) -> None:
    """The pool holds nothing of what was pushed from a run's own objects, now gone, until a fetch brings it."""
    pushed = present(git_pool.remote_head(BRANCH))
    assert not SubprocessRunner().run(["git", "cat-file", "-e", pushed], cwd=primary).ok
    assert_healthy(slot, primary)
    git("fetch", "--quiet", "origin", cwd=primary)
    assert git("rev-parse", f"refs/remotes/origin/{BRANCH}", cwd=slot) == pushed


def test_a_push_from_the_run_s_objects_that_times_out_leaves_no_ref_on_them(
    scenario: Scenario,
    git_pool: GitPool,
    worktree_pool: tuple[Path, list[Path]],
) -> None:
    primary, _ = worktree_pool
    run = scenario.run(dispatches(slug="work"), worker=worker_does(["sh", "-c", WORKER]), runner=CutShort())
    assert not objects_of(scenario.env, run.id).exists()
    assert_no_ref_on_lost_objects(git_pool, Path(slot_of(scenario.conn, run.id).slot_path), primary)


def test_a_run_killed_as_canopy_pushes_for_it_leaves_no_ref_on_its_objects(
    scenario: Scenario,
    git_pool: GitPool,
    worktree_pool: tuple[Path, list[Path]],
) -> None:
    primary, _ = worktree_pool
    run_id = dispatch(scenario.conn, InlineRunner())
    slot = Path(slot_of(scenario.conn, run_id).slot_path)
    sandboxed_worker_then_kill(scenario.env, scenario.conn, run_id, slot)
    dies = CutShort(how="killed")
    env = tidy.reading(dies, slot, objects_of(scenario.env, run_id))
    with pytest.raises(SystemExit):
        checkpoint.push_kick(checkpoint.Git(dies, slot, env=env), BRANCH, "")

    scenario.tick(*waits("PROJ-1"))
    assert not objects_of(scenario.env, run_id).exists()
    assert_no_ref_on_lost_objects(git_pool, slot, primary)


def test_a_push_from_the_run_s_objects_goes_where_origin_s_own_settings_say(
    scenario: Scenario,
    git_pool: GitPool,
    worktree_pool: tuple[Path, list[Path]],
    tmp_path: Path,
) -> None:
    """With a `pushurl`, and entries of the operator's own in git's variables, which stay."""
    primary, _ = worktree_pool
    fork = tmp_path / "fork.git"
    git("clone", "--quiet", "--bare", str(git_pool.origin), str(fork), cwd=tmp_path)
    git("config", "remote.origin.pushurl", "fork:", cwd=primary)
    operators = {
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": f"url.{fork}.insteadOf",
        "GIT_CONFIG_VALUE_0": "fork:",
    }
    with mock.patch.dict(os.environ, operators):
        scenario.run(dispatches(slug="work"), worker=worker_does(["sh", "-c", WORKER]))
    assert git("log", "-1", "--format=%s", BRANCH, cwd=fork) == "PROJ-1: work"
    assert git_pool.remote_head(BRANCH) is None


def kept_items(scenario: Scenario) -> list[Item]:
    """The open items about slots canopy could not tidy."""
    return [i for i in attention.current(scenario.conn) if i.reason == attention.SLOT_KEPT]


def test_a_slot_run_could_not_tidy_stays_leased_until_it_can_be(
    scenario: Scenario,
    git_pool: GitPool,
    worktree_pool: tuple[Path, list[Path]],
    treehouse_state: Path,
) -> None:
    """A forced return would run git in it on objects only the run's directory holds: each tick leaves it instead."""
    primary, _ = worktree_pool
    run = scenario.run(dispatches(slug="work"), worker=worker_does(["sh", "-c", LOCKED]))
    slot = slot_of(scenario.conn, run.id)
    path = Path(slot.slot_path)
    left = (own_dir(path) / "HEAD").read_text()

    for _ in range(2):
        scenario.tick(*waits("PROJ-1"))
        assert [s["lease_id"] for s in pool(treehouse_state) if s["status"] == "leased"] == [slot.lease_id]
        assert tidy.used(objects_of(scenario.env, run.id))  # the slot's HEAD still names a commit only it holds
        assert (own_dir(path) / "HEAD").read_text() == left
        [item] = kept_items(scenario)
        assert (item.repo, item.ticket_key) == ("repo", None)
        assert f"no run can use them: 1 ({path})." in item.detail
        assert "`canopy workspace release repo 1`" in item.detail

    (own_dir(path) / "index.lock").unlink()
    scenario.tick(*waits("PROJ-1"))
    assert kept_items(scenario) == []
    assert all(s["status"] == "available" for s in pool(treehouse_state))
    assert git("rev-parse", "HEAD", cwd=path) == git_pool.remote_head("main")
    assert not objects_of(scenario.env, run.id).exists()
    assert_healthy(path, primary)


def test_the_tick_that_closes_a_dead_run_raises_the_slot_it_could_not_tidy(
    scenario: Scenario,
    worktree_pool: tuple[Path, list[Path]],
) -> None:
    """The operator hears of it from that tick, not from one that tries it again."""
    assert worktree_pool
    run_id = dispatch(scenario.conn, InlineRunner())
    slot = Path(slot_of(scenario.conn, run_id).slot_path)
    sandboxed_worker_then_kill(scenario.env, scenario.conn, run_id, slot)
    (own_dir(slot) / "index.lock").touch()

    scenario.tick(*waits("PROJ-1"))
    assert present(db.get_run(scenario.conn, run_id)).status is RunStatus.CRASHED
    [item] = kept_items(scenario)
    assert str(slot) in item.detail


def test_reconcile_tidies_the_slot_of_a_run_closed_before_its_slot_was(
    scenario: Scenario,
    git_pool: GitPool,
    worktree_pool: tuple[Path, list[Path]],
    treehouse_state: Path,
) -> None:
    """A tick or a stop killed between closing a dead run's row and tidying its slot leaves a lease of an ended run."""
    primary, _ = worktree_pool
    conn = scenario.conn
    run_id = dispatch(conn, InlineRunner())
    slot = Path(slot_of(conn, run_id).slot_path)
    link = (slot / ".git").read_bytes()
    sandboxed_worker_then_kill(scenario.env, conn, run_id, slot)
    (slot / ".git").write_text("gitdir: /somewhere/else\n")
    assert db.finish_run(conn, "runs", run_id, RunStatus.CRASHED, "{}")

    scenario.tick(*waits("PROJ-1"))

    assert (slot / ".git").read_bytes() == link
    assert git("rev-parse", "HEAD", cwd=slot) == git_pool.remote_head("main")
    assert not objects_of(scenario.env, run_id).exists()
    assert_healthy(slot, primary)
    assert all(s["status"] == "available" for s in pool(treehouse_state))


def test_a_kept_slot_whose_directory_is_gone_goes_back(
    scenario: Scenario,
    worktree_pool: tuple[Path, list[Path]],
    treehouse_state: Path,
) -> None:
    """Nothing is left in it to protect, and git's own directory for it goes with the objects it names."""
    primary, _ = worktree_pool
    run = scenario.run(dispatches(slug="work"), worker=worker_does(["sh", "-c", LOCKED]))
    path = Path(slot_of(scenario.conn, run.id).slot_path)
    own = own_dir(path)
    kept = next(s for s in pool(treehouse_state) if s["status"] == "leased")
    refused = scenario.operator("workspace", "release", "repo", str(kept["name"]), code=1)
    clone = scenario.env.root / "repos" / "repo"
    assert f"delete {path} and run `git worktree prune` in {clone}, and treehouse forgets it" in refused.err

    shutil.rmtree(path)
    scenario.tick(*waits("PROJ-1"))
    assert all(s["status"] == "available" for s in pool(treehouse_state))
    assert not objects_of(scenario.env, run.id).exists()
    assert not own.exists()
    git("gc", "--quiet", cwd=primary)


def test_a_kept_slot_whose_pool_is_not_there_now_is_kept(
    scenario: Scenario,
    worktree_pool: tuple[Path, list[Path]],
    treehouse_state: Path,
) -> None:
    """A pool on a volume not mounted for a moment: what is left of the slot may be all that holds its commits."""
    assert worktree_pool
    run = scenario.run(dispatches(slug="work"), worker=worker_does(["sh", "-c", LOCKED]))
    slot = slot_of(scenario.conn, run.id)
    path = Path(slot.slot_path)
    own = own_dir(path)
    away = path.parent.with_name("away")
    path.parent.rename(away)
    scenario.tick(*waits("PROJ-1"))
    assert [s["lease_id"] for s in pool(treehouse_state) if s["status"] == "leased"] == [slot.lease_id]
    assert own.is_dir()
    assert objects_of(scenario.env, run.id).is_dir()
    assert len(kept_items(scenario)) == 1

    away.rename(path.parent)
    (own / "index.lock").unlink()
    scenario.tick(*waits("PROJ-1"))
    assert all(s["status"] == "available" for s in pool(treehouse_state))


def test_a_tidied_slot_whose_return_fails_is_raised_while_it_stays_leased(
    scenario: Scenario,
    worktree_pool: tuple[Path, list[Path]],
) -> None:
    """As one a process of the run's that outlived its signals is still at work in."""
    assert worktree_pool
    run = scenario.run(dispatches(slug="work"), worker=worker_does(["sh", "-c", LOCKED]))
    path = Path(slot_of(scenario.conn, run.id).slot_path)
    (own_dir(path) / "index.lock").unlink()
    with mock.patch.object(treehouse, "return_slot", autospec=True, return_value=pools.ReturnOutcome.FAILED):
        for _ in range(2):
            scenario.tick(*waits("PROJ-1"))
            [item] = kept_items(scenario)
            assert str(path) in item.detail
    scenario.tick(*waits("PROJ-1"))
    assert kept_items(scenario) == []


def test_a_joint_run_s_objects_stay_while_one_of_its_slots_is_kept(
    ws: Ws,
    ws_scenario: Scenario,
    treehouse_state: Path,
) -> None:
    """The slots of a joint run share its object directory, so it goes with the last of them."""
    locks_web = 'touch "$CANOPY_GIT_OBJECTS/left" "$(git -C web rev-parse --absolute-git-dir)/index.lock"'
    run = ws_scenario.run(dispatches(repo=("api", "web")), worker=worker_does(["sh", "-c", locks_web]))
    api, web = db.run_slots(ws_scenario.conn, run.id)
    lock = Path(web.slot_path) / ".git" / "index.lock"
    assert [leases(treehouse_state, ws, name) for name in ("api", "web")] == [[], [web.lease_id]]

    ws_scenario.tick(*waits("PROJ-1"))
    assert leases(treehouse_state, ws, "web") == [web.lease_id]
    assert objects_of(ws_scenario.env, run.id).is_dir()

    # Its other slot, left leased by an end cut short, goes back alone: the objects are still the kept slot's.
    state = json.loads(treehouse_state.read_text())
    [again] = state["pools"][str(ws.clone("api"))]["slots"]
    again |= {"status": "leased", "lease_id": api.lease_id, "lease_holder": api.lease_holder}
    treehouse_state.write_text(json.dumps(state))
    ws_scenario.tick(*waits("PROJ-1"))
    assert [leases(treehouse_state, ws, name) for name in ("api", "web")] == [[], [web.lease_id]]
    assert objects_of(ws_scenario.env, run.id).is_dir()

    lock.unlink()
    ws_scenario.tick(*waits("PROJ-1"))
    assert leases(treehouse_state, ws, "web") == []
    assert not objects_of(ws_scenario.env, run.id).exists()


def test_a_joint_run_s_objects_stay_while_one_of_its_slots_is_another_s(
    ws: Ws,
    ws_scenario: Scenario,
    treehouse_state: Path,
) -> None:
    """The last slot still the run's own goes back tidied, but the other may need the objects."""
    locks_web = 'touch "$CANOPY_GIT_OBJECTS/left" "$(git -C web rev-parse --absolute-git-dir)/index.lock"'
    run = ws_scenario.run(dispatches(repo=("api", "web")), worker=worker_does(["sh", "-c", locks_web]))
    api, web = db.run_slots(ws_scenario.conn, run.id)
    theirs = inline_context(ws_scenario.env).pool("api").lease_as("operator:PROJ-2")
    assert str(theirs.path) == api.slot_path

    (Path(web.slot_path) / ".git" / "index.lock").unlink()
    ws_scenario.tick(*waits("PROJ-1"))
    assert [leases(treehouse_state, ws, name) for name in ("api", "web")] == [[theirs.lease_id], []]
    assert (objects_of(ws_scenario.env, run.id) / "left").exists()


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
    # Once it can be tidied they go with it.
    reconciles(canopy_env)
    assert not objects_of(canopy_env, run_id).exists()


def test_the_objects_of_a_slot_treehouse_forgot_stay_after_a_close_cut_short(
    canopy_env: CanopyEnv,
    worktree_pool: tuple[Path, list[Path]],
    treehouse_state: Path,
    conn: sqlite3.Connection,
) -> None:
    """Moved away or on a volume not mounted, it may hold the only commits that name them: it did not go back."""
    assert worktree_pool
    run_id = dispatch(conn, InlineRunner())
    sandboxed_worker_then_kill(canopy_env, conn, run_id, Path(slot_of(conn, run_id).slot_path))
    lifelock = let_go_of_lifelock(canopy_env, run_id)
    assert db.finish_run(conn, "runs", run_id, RunStatus.CRASHED, "{}")
    state = json.loads(treehouse_state.read_text())
    for listed in state["pools"].values():
        listed["slots"] = []
    treehouse_state.write_text(json.dumps(state))

    reconciles(canopy_env)
    assert tidy.used(objects_of(canopy_env, run_id))
    assert not lifelock.exists()


def test_a_slot_leased_again_since_a_close_was_cut_short_is_left_alone(
    canopy_env: CanopyEnv,
    worktree_pool: tuple[Path, list[Path]],
    conn: sqlite3.Connection,
) -> None:
    """The dead close returned the slot, and another run works in it.

    Nothing says it was tidied first, so the objects stay with it.
    """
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
    assert tidy.used(objects_of(canopy_env, run_id))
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
