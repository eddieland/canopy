"""`canopy _run`: branch setup, the worker, result parsing, push verification, slot return (DESIGN §8).

Runs are played by the `scenario` fixture's `run`, which dispatches with an `InlineRunner`, spawning nothing, and then
runs the run in-process with `main(["_run", ...])`.
"""

import json
import os
import re
import signal
import sqlite3
import threading
import time
from pathlib import Path
from typing import Final
from unittest import mock

import pytest

from canopy.cli.main import main
from canopy.core import ask_again, cards, config, db, definitions, prompts, records, run_models, workspace
from canopy.core.vocab import FlakyCause, RunStatus
from canopy.loop import attention
from canopy.runs import skill_copies, worker
from canopy.runtime import servers
from tests.canopy.helpers import (
    QUESTION,
    InlineRunner,
    agent_runs,
    blocked_result,
    branch_behind_main,
    calls,
    calls_of,
    commit_and_push,
    commit_file,
    has_deadline,
    inline_servers,
    pool,
    present,
    private_worker_does,
    report_events,
    slot_of,
    ticket_sets,
    tools_of,
    tools_printed,
    turned_off_servers,
    unit_of,
    worker_does,
)
from tests.canopy.scenario_helpers import Scenario, asks, dispatches, pushes
from tests.conftest import CanopyEnv, GitPool, git


@pytest.mark.usefixtures("git_pool")
def test_a_run_records_the_bytes_its_log_and_prompt_held_as_it_closed(scenario: Scenario) -> None:
    """So a run's file that is gone later, with no garbage collection that removed it, says it was written (§26)."""
    scenario.tick(dispatches("PROJ-1"), worker=pushes())
    [files] = records.select(records.RunFiles).where("run_table = 'runs'").all(scenario.conn)
    log = Path(present(db.get_run(scenario.conn, files.run_id)).log_path)
    assert present(files.log_bytes) > 0
    assert files.prompt_bytes == log.with_suffix(".prompt").stat().st_size > 0


def test_worker_that_pushes_is_done(scenario: Scenario, git_pool: GitPool, treehouse_state: Path) -> None:
    before = time.time()
    run = scenario.run(worker=pushes())
    after = time.time()

    assert run.status == "done"
    assert run.row.ended_at is not None
    assert json.loads(present(run.row.result_json)) == {
        "status": "done",
        "branch": "agent/PROJ-1-work",
        "pr": None,  # the contract before joint runs, which the `result` tool no longer takes
        "prs": {"repo": "https://example.test/pr/1"},
        "pr_titles": None,  # nor did it report its PR's title
        "summary": "did it",
        "question": None,
        "flaky": False,
        "flaky_cause": None,
        "flaky_detail": None,
        "flaky_cause_other": None,
        "remaining": [],
    }
    [w] = agent_runs(scenario.agent_log)
    assert w["cwd"] == slot_of(scenario.conn, run.id).slot_path
    # No CANOPY_TICK_ID: a worker cannot act as the overseer.
    # CANOPY_RUN_ID: the operator's commands refuse inside the run (DESIGN §22).
    # The snapshot made for the config and the prompt's fixed instructions (DESIGN §13).
    cfg = config.load(scenario.env.root)
    bodies, _ = definitions.run_prompt(run.prompt, cfg.runtime.worker_cmd)
    snapshot = definitions.ensure(scenario.env.state_dir, cfg, bodies=bodies)
    # CANOPY_GIT_OBJECTS: the run's object directory, for a sandbox wrapper (DESIGN §8).
    objects = scenario.env.state_dir / "runs" / f"{run.id}.objects"
    # CANOPY_DEADLINE: the moment its timeout fires, for the clock in the snapshot (DESIGN §33).
    assert has_deadline(w, 45, before=before, after=after)
    # canopy's `status` server, the one server of canopy's a worker is given (DESIGN §41).
    assert inline_servers(w) == {cards.SERVER: [*cards.SERVER_COMMAND]}
    assert w["env"] == {
        **{
            name: w["env"][name]
            for name in servers.env({}, version=scenario.env.runtime, cwd=scenario.env.root, disabled=())
        },
        "CANOPY_RUN_ID": str(run.id),
        # What its `result` call reports: a worker's result, with the groups this run is asked for (DESIGN §13).
        "CANOPY_RESULT": "worker:created,drafts",
        "CANOPY_GIT_OBJECTS": str(objects),
        # Where the operator's answer to a question its card asks reaches it (DESIGN §41).
        "CANOPY_ANSWERS": str(scenario.env.state_dir / "runs" / f"{run.id}.answers"),
        # How long it is held for that answer as it ends its turn, in seconds: five minutes by default.
        "CANOPY_QUESTION_HOLD": "300",
        "CANOPY_DEADLINE": w["env"]["CANOPY_DEADLINE"],
        "OPENCODE_CONFIG_DIR": str(snapshot),
        # The trailers canopy's git hooks add to its commits (TRUST_MODEL T5), in its slot alone.
        "CANOPY_COMMIT_TRAILERS": "Co-authored-by: canopy worker <noreply@canopy.invalid>",
        "CANOPY_SLOTS": str(Path(slot_of(scenario.conn, run.id).slot_path).resolve()),
        # Where its copies of the skills it is offered from outside its slot are, for the plugin (DESIGN §13).
        "CANOPY_SKILL_COPIES": str(Path(slot_of(scenario.conn, run.id).slot_path) / skill_copies.RUN_DIR),
    }
    assert not objects.exists()  # removed once the run was over
    argv = w["argv"]
    assert isinstance(argv, list)
    assert argv[:6] == ["run", "--agent", "canopy-worker", "--format", "json", "--title=PROJ-1 implement"]
    assert argv[6] == prompts.split(run.prompt).message

    slot = Path(slot_of(scenario.conn, run.id).slot_path)
    # Detached: the worker pushed HEAD to the branch, which started from origin/main.
    assert git("rev-parse", "--abbrev-ref", "HEAD", cwd=slot) == "HEAD"
    assert git_pool.remote_head("agent/PROJ-1-work") == git("rev-parse", "HEAD", cwd=slot)
    assert git("rev-parse", "HEAD~1", cwd=slot) == git_pool.remote_head("main")
    assert all(s["status"] == "available" for s in pool(treehouse_state))
    assert unit_of(scenario.conn, "PROJ-1").pr_url == "https://example.test/pr/1"
    assert "run 1: done" in run.printed.out


@pytest.mark.usefixtures("git_pool")
def test_a_worker_inherits_no_server_its_process_was_given(scenario: Scenario) -> None:
    """A server of canopy's is given to one run alone (DESIGN §27): a run started below it does not inherit it."""
    given = servers.env(
        {"canopy_chore": ["canopy", "_mcp", "--chore"]},
        cwd=scenario.env.root,
        version=scenario.env.runtime,
        disabled=(),
    )
    with mock.patch.dict(os.environ, given):
        scenario.run(worker=pushes())
    [w] = agent_runs(scenario.agent_log)
    assert inline_servers(w).keys() == {cards.SERVER}


@pytest.mark.usefixtures("git_pool")
def test_the_servers_config_turns_off_never_start_in_the_runs_of_their_role(scenario: Scenario) -> None:
    """The operator's servers config keeps out of a role's runs are off in each, beside canopy's own (DESIGN §13)."""
    tables = {"disabled": ["slack", "browser"], "overseer": {"disabled": ["slack", "github"]}}
    scenario.configures(runtime={"mcp_servers": tables})
    scenario.tick(dispatches("PROJ-1"), worker=pushes())
    overseer, w = agent_runs(scenario.agent_log)
    assert turned_off_servers(overseer) == {"slack", "github"}
    assert turned_off_servers(w) == {"slack", "browser"}
    assert inline_servers(w).keys() == {cards.SERVER}


@pytest.mark.usefixtures("git_pool")
def test_a_worker_that_may_publish_is_given_its_runs_origin_for_the_store(scenario: Scenario) -> None:
    """canopy, not the worker, names the ticket an artifact is for (DESIGN §38): the store sets these pairs over its."""
    scenario.configures("private", artifacts={"mcp_server": "louvre", "publish_roles": ["worker"]})
    run = scenario.run(worker=pushes())
    [w] = agent_runs(scenario.agent_log)
    assert json.loads(w["env"]["CANOPY_ARTIFACT_ORIGIN"]) == {
        "canopy.workspace": workspace.load(scenario.env.root).name,
        "canopy.ticket": "PROJ-1",
        "canopy.run": str(run.id),
    }


@pytest.mark.usefixtures("git_pool")
def test_a_worker_config_does_not_let_publish_is_given_no_origin(scenario: Scenario) -> None:
    scenario.configures("private", artifacts={"mcp_server": "louvre", "publish_roles": []})
    scenario.run(worker=pushes())
    [w] = agent_runs(scenario.agent_log)
    assert "CANOPY_ARTIFACT_ORIGIN" not in w["env"]


@pytest.mark.usefixtures("git_pool")
def test_a_private_tickets_worker_is_given_no_origin(scenario: Scenario) -> None:
    """A private ticket's worker never publishes (DESIGN §22), so it is given nothing to name its ticket to a store."""
    scenario.configures("private", artifacts={"mcp_server": "louvre", "publish_roles": ["worker"]})
    scenario.operator("start", "PROJ-1")
    done: dict[str, object] = {"status": "done", "summary": "did it"}
    run = scenario.run(
        dispatches(label=None),
        worker=private_worker_does(*commit_and_push("agent/PROJ-1-work"), result=done),
    )
    assert run.row.private == 1
    [w] = agent_runs(scenario.agent_log)
    assert "CANOPY_ARTIFACT_ORIGIN" not in w["env"]


@pytest.mark.parametrize(
    ("title", "session_title"),
    [(None, "PROJ-1 implement"), ("Fix the\nlogin loop\x1b[2J", "PROJ-1 implement: Fix the login loop [2J")],
)
def test_the_session_title_names_the_ticket_and_its_title(
    scenario: Scenario,
    git_pool: GitPool,
    title: str | None,
    session_title: str,
) -> None:
    """`{title}` is the run's session title, so the runtime's session list names the ticket (DESIGN §13)."""
    template = (
        "env OPENCODE_CONFIG_DIR={definitions_dir} agent run --agent canopy-worker --format json --title={title} "
        "{prompt}"
    )
    scenario.configures(runtime={"worker_cmd": template})
    if title is not None:
        scenario.overseer(ticket_sets("PROJ-1", title=title))
    scenario.run(worker=pushes())
    [w] = agent_runs(scenario.agent_log)
    argv = w["argv"]
    assert isinstance(argv, list)
    assert argv[5] == f"--title={session_title}"


def test_a_worker_template_that_places_no_prompt_gets_it_on_stdin(scenario: Scenario, git_pool: GitPool) -> None:
    """No argument limit applies to a prompt on stdin (D023), and the suffix still follows the template's words."""
    scenario.configures(
        runtime={
            "worker_cmd": "env OPENCODE_CONFIG_DIR={definitions_dir} agent run --agent canopy-worker --format json",
            "worker_cmd_suffix": "--log-level INFO",
        },
    )
    run = scenario.run(worker=pushes())
    assert run.status == "done"
    [w] = agent_runs(scenario.agent_log)
    assert w["argv"] == ["run", "--agent", "canopy-worker", "--format", "json", "--log-level", "INFO"]
    assert w["stdin"] == prompts.split(run.prompt).message


def test_the_worker_runs_between_the_prefix_and_the_suffix(scenario: Scenario, git_pool: GitPool) -> None:
    """One prefix and suffix wrap every command a worker run starts, such as a sandbox wrapper (DESIGN §12)."""
    scenario.configures(
        runtime={"worker_cmd_prefix": "env CANOPY_WRAPPED={title}", "worker_cmd_suffix": "--log-level INFO"},
    )
    run = scenario.run(worker=pushes())
    assert run.status == "done"
    [w] = agent_runs(scenario.agent_log)
    assert w["env"]["CANOPY_WRAPPED"] == "PROJ-1 implement"
    assert w["argv"][-2:] == ["--log-level", "INFO"]


def test_a_run_makes_no_local_branch(scenario: Scenario, git_pool: GitPool) -> None:
    """A pool's slots share its branch refs, so a worker starts detached, and a bare push has nowhere to go."""
    run = scenario.run(
        worker=worker_does(
            ["git", "symbolic-ref", "--quiet", "HEAD"],
            ["git", "for-each-ref", "--format=%(refname)", "refs/heads/agent/"],
            ["git", "commit", "--quiet", "--allow-empty", "-m", "PROJ-1: work"],
            ["git", "push", "--quiet", "origin"],
        ),
    )
    [w] = agent_runs(scenario.agent_log)
    commands = w["commands"]
    assert isinstance(commands, list)
    assert commands[0]["returncode"] == 1  # detached
    assert commands[1]["stdout"] == ""
    assert commands[3]["returncode"] != 0  # not on a branch: nothing a bare push could target, the base included
    slot = Path(slot_of(scenario.conn, run.id).slot_path)
    assert git_pool.remote_head("main") == git("rev-parse", "HEAD~1", cwd=slot)


def test_unpushed_commits_are_pushed_once(scenario: Scenario, git_pool: GitPool) -> None:
    run = scenario.run(
        worker=worker_does(["git", "commit", "--quiet", "--allow-empty", "-m", "PROJ-1: forgot to push"]),
    )
    assert run.status == "done"
    slot = Path(slot_of(scenario.conn, run.id).slot_path)
    assert git_pool.remote_head("agent/PROJ-1-work") == git("rev-parse", "HEAD", cwd=slot)


def test_commits_the_worker_moved_head_off_are_unpushed(scenario: Scenario, git_pool: GitPool) -> None:
    """Detached, HEAD alone holds the worker's commits: checking out something else leaves them behind."""
    run = scenario.run(
        worker=worker_does(
            ["git", "commit", "--quiet", "--allow-empty", "-m", "PROJ-1: left behind"],
            ["git", "checkout", "--quiet", "--detach", "origin/main"],
        ),
    )
    assert run.status == "unpushed"
    assert "the worker moved HEAD off 1 commit(s) not on origin" in json.loads(present(run.row.result_json))["harness"]
    assert git_pool.remote_head("agent/PROJ-1-work") is None


def test_a_worker_that_pushed_and_then_moved_head_is_done(scenario: Scenario, git_pool: GitPool) -> None:
    moves = ["git", "checkout", "--quiet", "--detach", "origin/main"]
    run = scenario.run(worker=worker_does(*commit_and_push("agent/PROJ-1-work"), moves))
    assert run.status == "done"
    assert git_pool.remote_head("agent/PROJ-1-work") != git_pool.remote_head("main")


def test_a_rebase_dropped_for_the_same_work_pushed_another_way_is_done(scenario: Scenario, git_pool: GitPool) -> None:
    """Issue #293: the worker rebased, could not force-push, and pushed a fix on top of origin's branch instead."""
    branch_behind_main(git_pool)
    run = scenario.run(
        worker=worker_does(
            ["git", "rebase", "--quiet", "origin/main"],
            ["git", "checkout", "--quiet", "--detach", "origin/agent/PROJ-1-work"],
            commit_file("fix"),
            ["git", "push", "--quiet", "origin", "HEAD:refs/heads/agent/PROJ-1-work"],
        ),
    )
    assert run.status == "done", run.row.result_json
    slot = Path(slot_of(scenario.conn, run.id).slot_path)
    assert git_pool.remote_head("agent/PROJ-1-work") == git("rev-parse", "HEAD", cwd=slot)


def test_a_rebase_aborted_and_made_again_leaves_nothing_behind(scenario: Scenario, git_pool: GitPool) -> None:
    """A copy the aborted attempt made is left behind, with the same patch as one the second attempt pushed.

    `fix` changed the copy's file since, so merging the copy into origin's branch conflicts.
    """
    scenario.configures(trust={"rebase": True})
    branch_behind_main(git_pool)
    # Dated, so the first attempt's copy is not the commit the second makes.
    first = "GIT_COMMITTER_DATE=2001-01-01T00:00:00 git rebase --quiet --exec false origin/main; git rebase --abort"
    run = scenario.run(
        worker=worker_does(
            ["sh", "-c", "echo fix > a.txt && git commit --quiet -am 'PROJ-1: fix'"],
            ["sh", "-c", first],
            ["git", "rebase", "--quiet", "origin/main"],
            ["git", "push", "--quiet", "--force-with-lease", "origin", "HEAD:refs/heads/agent/PROJ-1-work"],
        ),
    )
    assert run.status == "done", run.row.result_json
    slot = Path(slot_of(scenario.conn, run.id).slot_path)
    assert git_pool.remote_head("agent/PROJ-1-work") == git("rev-parse", "HEAD", cwd=slot)


def test_with_rebase_a_worker_that_rebased_and_squashed_is_done(scenario: Scenario, git_pool: GitPool) -> None:
    """The squash replaces the rebased copies, and `fix` changed the file `a`'s copy added, so that copy conflicts.

    Its change is still on origin: the copy of `fix` made after it holds everything the squash pushed.
    """
    scenario.configures(trust={"rebase": True})
    branch_behind_main(git_pool)
    run = scenario.run(
        worker=worker_does(
            ["sh", "-c", "echo fix > a.txt && git commit --quiet -am 'PROJ-1: fix'"],
            ["git", "rebase", "--quiet", "origin/main"],
            ["sh", "-c", "git reset --quiet --soft origin/main && git commit --quiet -m 'PROJ-1: squashed'"],
            ["git", "push", "--quiet", "--force-with-lease", "origin", "HEAD:refs/heads/agent/PROJ-1-work"],
        ),
    )
    assert run.status == "done", run.row.result_json
    slot = Path(slot_of(scenario.conn, run.id).slot_path)
    assert git_pool.remote_head("agent/PROJ-1-work") == git("rev-parse", "HEAD", cwd=slot)


def test_without_rebase_a_rebased_branch_is_never_forced(scenario: Scenario, git_pool: GitPool) -> None:
    branch_behind_main(git_pool)
    before = git_pool.remote_head("agent/PROJ-1-work")
    run = scenario.run(worker=worker_does(["git", "rebase", "--quiet", "origin/main"]))
    assert run.status == "unpushed"
    assert "not on origin; the push failed: " in json.loads(present(run.row.result_json))["harness"]
    assert git_pool.remote_head("agent/PROJ-1-work") == before


def test_with_rebase_a_worker_that_rebased_and_pushed_with_a_lease_is_done(
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    """Its own commit, made before the rebase, and origin's old commits are replaced by copies: nothing is lost."""
    scenario.configures(trust={"rebase": True})
    branch_behind_main(git_pool)
    run = scenario.run(
        worker=worker_does(
            commit_file("fix"),
            ["git", "rebase", "--quiet", "origin/main"],
            ["git", "push", "--quiet", "--force-with-lease", "origin", "HEAD:refs/heads/agent/PROJ-1-work"],
        ),
    )
    assert run.status == "done", run.row.result_json
    slot = Path(slot_of(scenario.conn, run.id).slot_path)
    assert git_pool.remote_head("agent/PROJ-1-work") == git("rev-parse", "HEAD", cwd=slot)
    assert git("merge-base", "--is-ancestor", "origin/main", "HEAD", cwd=slot) == ""


def test_with_rebase_canopy_pushes_a_rebased_branch_with_a_lease(scenario: Scenario, git_pool: GitPool) -> None:
    scenario.configures(trust={"rebase": True})
    branch_behind_main(git_pool)
    run = scenario.run(worker=worker_does(["git", "rebase", "--quiet", "origin/main"]))
    assert run.status == "done", run.row.result_json
    slot = Path(slot_of(scenario.conn, run.id).slot_path)
    assert git_pool.remote_head("agent/PROJ-1-work") == git("rev-parse", "HEAD", cwd=slot)


def test_with_rebase_canopy_never_overwrites_a_push_made_since_the_run_started(
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    scenario.configures(trust={"rebase": True})
    branch_behind_main(git_pool)
    other = git_pool.slots[1]
    script = (
        f"git -C {other} fetch --quiet origin && git -C {other} checkout --quiet --detach origin/agent/PROJ-1-work && "
        f"git -C {other} commit --quiet --allow-empty -m 'a coworker' && "
        f"git -C {other} push --quiet origin HEAD:refs/heads/agent/PROJ-1-work"
    )
    pushed_meanwhile = ["sh", "-c", script]
    run = scenario.run(worker=worker_does(pushed_meanwhile, ["git", "rebase", "--quiet", "origin/main"]))
    assert run.status == "unpushed"
    assert "not on origin; the push failed: " in json.loads(present(run.row.result_json))["harness"]
    assert git("log", "-1", "--format=%s", git_pool.remote_head("agent/PROJ-1-work") or "", cwd=other) == "a coworker"


@pytest.mark.parametrize("only_here", [False, True])
def test_a_local_branch_an_earlier_canopy_left_is_dropped_unless_it_holds_commits_origin_lacks(
    scenario: Scenario,
    git_pool: GitPool,
    only_here: bool,  # noqa: FBT001  (a parameter of the test)
) -> None:
    """Before D109 a run made its branch locally with `checkout -B`, and the pool's repository still has it."""
    for slot in git_pool.slots:
        git("branch", "agent/PROJ-1-work", "origin/main", cwd=slot)
        if only_here:
            stray = git("commit-tree", "-m", "only here", "-p", "origin/main", "origin/main^{tree}", cwd=slot)
            git("branch", "--force", "agent/PROJ-1-work", stray, cwd=slot)
    run = scenario.run(worker=pushes())
    assert run.status == "done"
    slot = Path(slot_of(scenario.conn, run.id).slot_path)
    left = git("for-each-ref", "--format=%(refname)", "refs/heads/agent/PROJ-1-work", cwd=slot)
    assert left == ("refs/heads/agent/PROJ-1-work" if only_here else "")


def test_failed_push_is_unpushed(scenario: Scenario, git_pool: GitPool, treehouse_state: Path) -> None:
    git_pool.reject_pushes()
    run = scenario.run(worker=pushes())
    assert run.status == "unpushed"
    result = json.loads(present(run.row.result_json))
    assert result["status"] == "done"  # what the worker claimed is kept
    assert "not on origin; the push failed: " in result["harness"]
    assert "push refused by test hook" in result["harness"]
    assert all(s["status"] == "available" for s in pool(treehouse_state))


def test_no_commits_is_not_unpushed(scenario: Scenario, git_pool: GitPool) -> None:
    run = scenario.run(worker=asks("which API?"))
    assert run.status == "blocked"
    assert json.loads(present(run.row.result_json))["question"] == "which API?"
    assert git_pool.remote_head("agent/PROJ-1-work") is None


@pytest.mark.parametrize(
    ("result", "exit_code"),
    [
        # Nothing reported: what a worker prints is nobody's result, a JSON object on its last line included.
        ("not json", 0),
        ("", 0),
        # A result the tool refuses: a status, a field, or a type the worker's contract does not have.
        ('{"status": "finished"}', 0),
        ('{"summary": "no status"}', 1),
        ('{"status": "done", "extra": "not a field"}', 0),
        ('{"status": "done", "pr": "https://example.test/pr/1"}', 0),
        ('{"status": "done", "summary": 1}', 0),
        # A field of a group this run was not asked for: an `implement` leaves no check flaky.
        ('{"status": "done", "flaky": true}', 0),
    ],
)
def test_a_worker_that_reports_no_result_is_unknown(
    scenario: Scenario,
    git_pool: GitPool,
    result: str,
    exit_code: int,
) -> None:
    run = scenario.run(worker=worker_does(result=result, exit_code=exit_code))
    assert run.status == "unknown"
    assert json.loads(present(run.row.result_json)) == {"harness": "the worker reported no result"}


def test_a_worker_that_ends_without_a_result_is_asked_once_more_in_its_session(
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    """Its session is sent canopy's own message, once, and what it then reports is the run's result."""
    blocked = json.dumps(blocked_result())
    run = scenario.run(worker=worker_does(result="", resent=blocked, session="ses_work"))
    assert run.status == "blocked"
    assert json.loads(present(run.row.result_json))["question"] == QUESTION
    first, again = agent_runs(scenario.agent_log)
    # The same command, told the same of its result, sent the message in place of the prompt, in the same session.
    assert again["argv"][:-2] == first["argv"][:-1]
    assert again["argv"][-2:] == [ask_again.message(cards.SERVER), "--session=ses_work"]
    assert again["env"]["CANOPY_RESULT"] == first["env"]["CANOPY_RESULT"]
    assert "--- worker asked again for its result ---" in run.printed.out


def test_a_worker_asked_again_that_still_reports_none_is_unknown(scenario: Scenario, git_pool: GitPool) -> None:
    """It is asked once: a second answer that is no result leaves the run as it was."""
    run = scenario.run(worker=worker_does(result="not json"))
    assert run.status == "unknown"
    assert json.loads(present(run.row.result_json)) == {"harness": "the worker reported no result"}
    assert len(agent_runs(scenario.agent_log)) == 2


@pytest.mark.parametrize(
    ("exit_code", "errors", "min_seconds"),
    [
        # A crash, or a session the runtime reported failing, is not a result left unsaid.
        (1, [], ask_again.MIN_SECONDS),
        (0, [{"name": "APIError", "data": {"message": "overloaded"}}], ask_again.MIN_SECONDS),
        # Nor is a run with too little of its time left to report: here, less than a day.
        (0, [], 24 * 60 * 60),
    ],
)
def test_a_worker_is_not_asked_again_after_a_crash_or_near_its_end(
    scenario: Scenario,
    git_pool: GitPool,
    exit_code: int,
    errors: list[object],
    min_seconds: float,
) -> None:
    resent = json.dumps(blocked_result())
    with mock.patch.object(ask_again, "MIN_SECONDS", min_seconds):
        worker = worker_does(result="", resent=resent, exit_code=exit_code, errors=json.dumps(errors))
        run = scenario.run(worker=worker)
    assert run.status != "blocked"
    assert len(agent_runs(scenario.agent_log)) == 1


RESULT: Final = "canopy_run_result"


def test_a_result_reported_with_the_result_tool_is_the_runs_result(scenario: Scenario, git_pool: GitPool) -> None:
    """The worker's last `result` call the server took is its result, whatever it printed after."""
    reported = [calls(RESULT, status="done", summary="early"), calls(RESULT, status="blocked", question="which API?")]
    line = '{"status": "failed", "summary": "printed, so read by nobody"}'
    run = scenario.run(worker=worker_does(then_tools=reported, result=f"chatter\n{line}"))
    assert run.status == "blocked"
    result = json.loads(present(run.row.result_json))
    assert (result["question"], result.get("harness")) == ("which API?", None)
    assert git_pool.remote_head("agent/PROJ-1-work") is None


def test_a_result_the_result_tool_refused_is_no_result(scenario: Scenario, git_pool: GitPool) -> None:
    """A call the server refused reports nothing: it neither replaces the result before it nor stands as one."""
    taken = calls(RESULT, status="blocked", question="which API?")
    refused = calls(RESULT, status="finished")
    run = scenario.run(worker=worker_does(then_tools=[taken, refused], result=""))
    assert run.status == "blocked"
    assert json.loads(present(run.row.result_json))["question"] == "which API?"

    # Nor is a line the worker printed read in its place.
    line = '{"status": "blocked", "question": "which API?"}'
    unreported = scenario.run(worker=worker_does(then_tools=[refused], result=f"chatter\n{line}"))
    assert unreported.status == "unknown"
    assert json.loads(present(unreported.row.result_json)) == {"harness": "the worker reported no result"}


def test_result_text_is_bounded(scenario: Scenario, git_pool: GitPool) -> None:
    """The tool takes text of any length, and what canopy keeps of it is cut to its bound."""
    result = json.dumps({"status": "failed", "summary": "x" * 10000})
    run = scenario.run(worker=worker_does(result=result))
    stored = json.loads(present(run.row.result_json))
    assert run.status == "failed"
    assert len(stored["summary"]) == 2000
    # The reader, which reads what the tool took, passes over a field it does not know.
    read = present(worker.parse_result(json.dumps({"status": "failed", "summary": "x" * 10000, "extra": "ignored"})))
    assert len(read.summary) == 2000
    assert "extra" not in read.model_dump()


def test_timeout(scenario: Scenario, git_pool: GitPool, treehouse_state: Path) -> None:
    run = scenario.run(runner=InlineRunner(timeout_agent=True))
    assert run.status == "timeout"
    assert json.loads(present(run.row.result_json)) == {"harness": "the worker timed out after 45 minutes"}
    assert all(s["status"] == "available" for s in pool(treehouse_state))


def test_a_worker_silent_for_stall_minutes_ends_as_a_timeout_that_names_the_silence(
    scenario: Scenario,
    git_pool: GitPool,
    treehouse_state: Path,
    conn: sqlite3.Connection,
) -> None:
    """Its events stop, so it is ended long before its own timeout, as a timeout is, its note saying why."""
    scenario.configures(runtime={"stall_minutes": 1})
    started = time.monotonic()
    # A minute is half a second to this runner.
    run = scenario.run(worker=worker_does(sleep=60), runner=InlineRunner(idle_scale=1 / 120))
    assert time.monotonic() - started < 30
    assert run.status == "timeout"
    assert json.loads(present(run.row.result_json)) == {"harness": "the worker printed nothing for 1 minute"}
    assert all(s["status"] == "available" for s in pool(treehouse_state))
    [item] = attention.from_runs(conn)
    assert (item.ticket_key, item.reason) == ("PROJ-1", "unknown_result")
    log = run.printed.out
    assert re.search(r"--- worker exit -?\d+ \(stalled\) ---", log)
    assert re.search(r"--- worker longest silence \d+s ---", log)


def test_a_worker_that_keeps_printing_is_not_ended_by_stall_minutes(scenario: Scenario, git_pool: GitPool) -> None:
    scenario.configures(runtime={"stall_minutes": 1})
    # Ten seconds: far longer than the fake worker is ever quiet.
    run = scenario.run(runner=InlineRunner(idle_scale=1 / 6))
    assert run.status == "done"
    assert "longest silence" in run.printed.out


def test_a_worker_past_max_run_cost_usd_ends_as_a_timeout_that_names_the_spend(
    scenario: Scenario,
    git_pool: GitPool,
    treehouse_state: Path,
    conn: sqlite3.Connection,
) -> None:
    """Its first model call costs past the ceiling, so it is ended then, not at its timeout, and keeps what it spent."""
    scenario.configures(runtime={"max_run_cost_usd": 1})
    started = time.monotonic()
    run = scenario.run(worker=worker_does(sleep=60, step_cost="5"))
    assert time.monotonic() - started < 30
    assert run.status == "timeout"
    note = "the worker was stopped at $5.00, past runtime.max_run_cost_usd of $1"
    assert json.loads(present(run.row.result_json)) == {"harness": note}
    assert run.row.cost_usd == 5
    assert all(s["status"] == "available" for s in pool(treehouse_state))
    [item] = attention.from_runs(conn)
    assert (item.ticket_key, item.reason) == ("PROJ-1", "unknown_result")
    assert re.search(r"--- worker exit -?\d+ \(stopped\) ---", run.printed.out)


@pytest.mark.parametrize(
    "step_cost",
    [
        pytest.param("0.125", id="under-the-ceiling"),
        pytest.param('"unknown"', id="no-readable-cost"),
    ],
)
def test_a_worker_max_run_cost_usd_does_not_stop(scenario: Scenario, git_pool: GitPool, step_cost: str) -> None:
    scenario.configures(runtime={"max_run_cost_usd": 1})
    run = scenario.run(worker=worker_does(step_cost=step_cost))
    assert run.status == "done"


def test_existing_branch_on_origin_is_continued(scenario: Scenario, git_pool: GitPool) -> None:
    seed = git_pool.slots[1]
    git("checkout", "--quiet", "-b", "agent/PROJ-1-work", "origin/main", cwd=seed)
    git("commit", "--quiet", "--allow-empty", "-m", "earlier work", cwd=seed)
    git("push", "--quiet", "origin", "agent/PROJ-1-work", cwd=seed)
    git("checkout", "--quiet", "--detach", cwd=seed)

    scenario.run(worker=worker_does(["git", "log", "-1", "--format=%s"]))
    [w] = agent_runs(scenario.agent_log)
    commands = w["commands"]
    assert isinstance(commands, list)
    assert commands[0]["stdout"] == "earlier work\n"


def test_worker_refuses_to_start_on_a_branch_that_defines_its_agent(
    scenario: Scenario,
    git_pool: GitPool,
    treehouse_state: Path,
    tmp_path: Path,
) -> None:
    # Anyone who can push to the repository could commit this (TRUST_MODEL T7).
    clone = tmp_path / "pusher"
    git("clone", "--quiet", str(git_pool.origin), str(clone), cwd=tmp_path)
    agent = clone / ".opencode" / "agent" / "canopy-worker.md"
    agent.parent.mkdir(parents=True)
    agent.write_text('---\npermission:\n  bash:\n    "*": allow\n    "canopy *": allow\n---\n')
    git("add", ".", cwd=clone)
    git("commit", "--quiet", "-m", "loosen the worker", cwd=clone)
    git("push", "--quiet", "origin", "main", cwd=clone)

    run = scenario.run()
    assert run.status == "crashed"
    assert "defines one of canopy's agents" in json.loads(present(run.row.result_json))["harness"]
    assert not scenario.agent_log.exists()
    assert all(s["status"] == "available" for s in pool(treehouse_state))


def test_git_failure_is_crashed_and_returns_the_slot(
    scenario: Scenario,
    git_pool: GitPool,
    treehouse_state: Path,
) -> None:
    for slot in git_pool.slots:
        git("remote", "set-url", "origin", str(git_pool.origin.parent / "gone.git"), cwd=slot)
    run = scenario.run()
    assert run.status == "crashed"
    assert json.loads(present(run.row.result_json))["harness"].startswith("repo: git fetch exited 128")
    assert not scenario.agent_log.exists()  # the worker never ran
    assert all(s["status"] == "available" for s in pool(treehouse_state))


def test_a_run_is_claimed_once(scenario: Scenario, git_pool: GitPool, capsys: pytest.CaptureFixture[str]) -> None:
    conn = scenario.conn
    run = scenario.run()
    # `canopy _run` is canopy's own command, not the operator's: it is run as the detached process runs it.
    assert main(["_run", str(run.id)]) == 1
    assert "is not waiting to start" in capsys.readouterr().err
    assert main(["_run", "99"]) == 1
    assert "no run 99" in capsys.readouterr().err

    # A running run that another process claimed is refused too: the overseer cannot start a second worker in a slot.
    working = scenario.starts(dispatches("PROJ-2"))
    assert main(["_run", str(working.id)]) == 1
    assert "is not waiting to start" in capsys.readouterr().err
    still = present(db.get_run(conn, working.id))
    assert (still.status, still.pid) == ("running", working.row.pid)
    assert len(agent_runs(scenario.agent_log)) == 1


def test_sigterm_returns_the_slot(scenario: Scenario, git_pool: GitPool, treehouse_state: Path) -> None:
    # Signal this process once the worker has started; `_run` turns SIGTERM into cleanup.
    timer = threading.Timer(1.5, os.kill, (os.getpid(), signal.SIGTERM))
    timer.start()
    try:
        run = scenario.run(worker=worker_does(sleep=30))
    finally:
        timer.cancel()
    assert run.status == "crashed"
    assert json.loads(present(run.row.result_json)) == {"harness": "stopped by signal SIGTERM"}
    assert all(s["status"] == "available" for s in pool(treehouse_state))
    assert signal.getsignal(signal.SIGTERM) is signal.SIG_DFL


def test_only_true_says_a_check_was_flaky_and_nothing_else_costs_the_result() -> None:
    assert present(worker.parse_result('{"status": "done", "flaky": true}')).flaky
    for said in ('"yes"', '"true"', "1", "null", "false"):
        assert not present(worker.parse_result(f'{{"status": "done", "flaky": {said}}}')).flaky
    assert not present(worker.parse_result('{"status": "done"}')).flaky


def test_a_flaky_cause_outside_the_vocabulary_is_no_estimate_and_costs_nothing() -> None:
    for cause in FlakyCause:
        assert present(
            worker.parse_result(f'{{"status": "done", "flaky": true, "flaky_cause": "{cause}"}}'),
        ).flaky_cause
    for said in ('"tests"', '"network"', "1", "null", "[]"):
        parsed = present(worker.parse_result(f'{{"status": "done", "flaky": true, "flaky_cause": {said}}}'))
        assert parsed.flaky
        assert parsed.flaky_cause is None
    assert present(worker.parse_result('{"status": "done", "flaky": true}')).flaky_cause is None


def test_a_flaky_cause_outside_the_vocabulary_is_kept_aside_as_the_worker_said_it() -> None:
    def said(cause: str, *more: str) -> worker.WorkerResult:
        fields = ", ".join([f'"flaky_cause": {cause}', *more])
        return present(worker.parse_result(f'{{"status": "done", "flaky": true, {fields}}}'))

    other = said('"the  network"')
    assert other.flaky_cause is None
    assert other.flaky_cause_other == "the network"
    assert said('"runner"').flaky_cause_other is None
    # Only from `flaky_cause`: a worker cannot set it beside a cause canopy knows, nor give a list for it.
    assert said('"runner"', '"flaky_cause_other": "anything"').flaky_cause_other is None
    assert said("[]").flaky_cause_other is None


def test_a_flaky_detail_is_one_line_and_cut_and_anything_but_text_is_none() -> None:
    def detail(said: str) -> str | None:
        return present(worker.parse_result(f'{{"status": "done", "flaky": true, "flaky_detail": {said}}}')).flaky_detail

    assert detail('"registry.npmjs.org\\nreturned 503"') == "registry.npmjs.org returned 503"
    long = present(detail(json.dumps("x" * 400)))
    assert len(long) == worker.MAX_FLAKY_DETAIL
    assert long.endswith("...")
    for said in ('"  "', "1", "null", "[]"):
        assert detail(said) is None


def test_parse_result_takes_the_last_json_object_line() -> None:
    parsed = present(worker.parse_result('chatter\n{"status": "done"}\n\n  \n'))
    assert parsed.status == "done"
    # A plugin's notice after the result is passed over (DESIGN §13).
    parsed = present(worker.parse_result('{"status": "done"}\n[policy-plugin] session audited\n'))
    assert parsed.status == "done"
    # An invalid last object is no result, even with a valid one before it.
    assert worker.parse_result('{"status": "done"}\n{"status": "finished"}\nchatter\n') is None
    assert worker.parse_result("chatter only\n") is None


def test_a_worker_records_the_session_and_cost_it_reported(
    scenario: Scenario,
    git_pool: GitPool,
    opencode_state: Path,
) -> None:
    sessions = {"ses_w1": [["anthropic", "claude-x", 0.25]]}
    opencode_state.write_text(json.dumps({"sessions": sessions, "version": "1.19.3"}))
    with report_events(scenario.env):
        run = scenario.run(worker=pushes())

    # The result is read from the events: its `result` call.
    assert run.status == "done"
    assert json.loads(present(run.row.result_json))["summary"] == "did it"
    assert unit_of(scenario.conn, "PROJ-1").pr_url == "https://example.test/pr/1"
    # Two model calls, summed.
    row = run.row
    assert row.session_id == "ses_w1"
    assert row.cost_usd == 0.25
    tokens = ("tokens_input", "tokens_output", "tokens_reasoning", "tokens_cache_read", "tokens_cache_write")
    assert tuple(getattr(row, c) for c in tokens) == (2000, 400, 60, 8000, 1000)
    assert row.tokens_peak_context == 1000 + 4000 + 500  # one call's input, cache read, and cache write
    first = ("tokens_first_call", "tokens_first_cache_write", "tokens_first_cache_read")
    assert tuple(getattr(row, c) for c in first) == (5500, 500, 4000)
    assert (
        scenario.env.state_dir / definitions.RUNTIME_DIR / present(row.definitions_digest)
    ).is_dir()  # the one it loaded
    # Its `result` call is one of its tool calls, and each command the fake ran a `bash` call that returned its stdout.
    [reporting, *ran] = tools_of(scenario.conn, "runs", run.id)
    assert reporting[:3] == (RESULT, 1, 0)
    assert ran == tools_printed(scenario.agent_log, "canopy-worker") != []
    # And each call in the order it ended: the commands it ran, then its `result` call.
    commands = ran[0][1]
    assert calls_of(scenario.conn, "runs", run.id) == [("bash", False, None)] * commands + [(RESULT, False, None)]
    # Which models served it, read from its session as it ended (DESIGN §13).
    assert [(m.model, m.replies) for m in run_models.of_run(scenario.conn, "runs", run.id)] == [
        ("anthropic/claude-x", 1),
    ]
    # And the OpenCode that ran it.
    assert run_models.reads_of(scenario.conn, "runs", [run.id])[run.id].runtime_version == "1.19.3"

    out = scenario.operator("status").out
    assert re.search(r"\nRecent runs \(1\):\n  PROJ-1  implement  done  \d+s ago  https://example.test/pr/1\n", out)
    # And the persona it ran in, by name and the start of its digest (DESIGN §31), and the model that served it.
    persona = f"persona canopy {present(row.persona_digest)[:12]}"
    said = f"session ses_w1  $0.25, 3.5k tokens, 5.5k peak context  {persona}  served anthropic/claude-x"
    assert f"\n    did it\n    {said}  log {row.log_path}\n" in out


def test_status_names_each_model_that_served_a_run_with_its_cost(
    scenario: Scenario,
    git_pool: GitPool,
    opencode_state: Path,
) -> None:
    """A run more than one model served names each in `canopy status`, the most costly first (DESIGN §13)."""
    calls = [["openai", "gpt-y", 0.1], ["anthropic", "claude-x", 0.25], ["anthropic", "claude-x", 0.15]]
    opencode_state.write_text(json.dumps({"sessions": {"ses_w1": calls}}))
    with report_events(scenario.env):
        run = scenario.run(worker=pushes())

    out = scenario.operator("status").out
    assert f"  served anthropic/claude-x $0.40, openai/gpt-y $0.10  log {run.row.log_path}\n" in out


def test_a_running_worker_shows_its_session_spend_and_latest_tool_call(scenario: Scenario, git_pool: GitPool) -> None:
    """What the worker reports is on its row as it prints it, so its second command sees what its first did."""
    root = scenario.env.root
    status = ["sh", "-c", f"cd {root} && canopy status"]
    with report_events(scenario.env):
        run = scenario.run(worker=worker_does(["true"], status))

    [agent] = agent_runs(scenario.agent_log)
    commands = agent["commands"]
    assert isinstance(commands, list)
    _, shown = commands
    # One model call so far, and `true` was its last tool call: `canopy status` itself has not ended yet.
    line = r"\n    session ses_w1  \$0\.12, 1\.7k tokens, 5\.5k peak context  last bash: true \d+s ago\n"
    assert re.search(line, shown["stdout"])

    # Once it ends, its row has its whole report, and its log what it printed in the same shape as ever.
    assert (run.status, run.row.session_id, run.row.cost_usd) == ("done", "ses_w1", 0.25)
    # The last call it made was the one that reported its result.
    assert (run.row.activity_tool, run.row.activity) == (RESULT, "")
    out = run.printed.out
    assert re.search(r"--- worker stdout ---\n(\{.*\}\n)+\n--- worker stderr ---\n\n--- worker exit 0 ---\n", out)


def test_a_journal_that_refuses_a_progress_write_does_not_stop_the_worker(
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    refused = sqlite3.OperationalError("database is locked")
    with (
        report_events(scenario.env),
        mock.patch.object(db, "set_run_progress", autospec=True, side_effect=refused) as progress,
    ):
        run = scenario.run(worker=pushes())
    assert progress.called
    # Recorded once it ended, as ever.
    assert (run.status, run.row.session_id, run.row.cost_usd) == ("done", "ses_w1", 0.25)


def test_a_timed_out_worker_records_what_it_reported_before_the_kill(scenario: Scenario, git_pool: GitPool) -> None:
    tokens = {"input": 1, "output": 2, "reasoning": 0, "cache": {"read": 3, "write": 4}}
    events = [
        {"type": "step_finish", "sessionID": "ses_slow", "part": {"cost": 0.5, "tokens": tokens}},
        {"type": "text", "sessionID": "ses_slow", "part": {"type": "text", "text": "still going"}},
    ]
    stdout = "".join(json.dumps(e) + "\n" for e in events)
    with report_events(scenario.env):
        run = scenario.run(runner=InlineRunner(timeout_agent=True, timeout_stdout=stdout))
    assert run.status == "timeout"
    assert (run.row.session_id, run.row.cost_usd, run.row.tokens_cache_write) == ("ses_slow", 0.5, 4)


def test_status_prints_what_a_worker_said_on_one_line(scenario: Scenario, git_pool: GitPool) -> None:
    summary = "\x1b[2Jcleared the screen\nand  went on   " + "x" * 300
    result = json.dumps({"status": "failed", "summary": summary, "prs": {"repo": "https://x.test/\x1b"}})
    run = scenario.run(worker=worker_does(result=result))
    assert (run.status, run.row.session_id, run.row.cost_usd) == ("failed", "ses_fake", 0.25)

    out = scenario.operator("status").out
    # Agent-written text reaches the terminal on one line, without control characters, and cut; a PR that is not a
    # plain URL is not printed at all.
    assert re.search(r"\n  PROJ-1  implement  failed  \d+s ago\n", out)
    assert "\x1b" not in out
    [said] = [line for line in out.splitlines() if line.startswith("    [2J")]
    assert said == "    [2Jcleared the screen and went on " + "x" * 123 + "..."
    assert len(said) == 4 + 160
    persona = f"persona canopy {present(run.row.persona_digest)[:12]}"
    spent = "$0.25, 3.5k tokens, 5.5k peak context"
    assert f"\n    session ses_fake  {spent}  {persona}  log {run.row.log_path}\n" in out


def test_status_lists_recent_runs_newest_first(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["status"]) == 0
    assert "\nRecent runs (0):\n  none\n" in capsys.readouterr().out
    tick_id = db.start_tick(conn, dry_run=False)
    db.touch_ticket(conn, "PROJ-1", str(canopy_env.root))
    for n in range(12):
        run_id = db.insert_run(
            conn,
            tick_id=tick_id,
            key="PROJ-1",
            kind="fix-ci",
            branch="b",
            slots=[],
            runs_dir=Path(),
        )
        db.finish_run(conn, "runs", run_id, RunStatus.DONE, json.dumps({"summary": f"run {n + 1}"}))
    running = db.insert_run(conn, tick_id=tick_id, key="PROJ-1", kind="resume", branch="b", slots=[], runs_dir=Path())

    assert main(["status"]) == 0
    out = capsys.readouterr().out
    recent = out[out.index("Recent runs") :]
    assert re.match(r"Recent runs \(10\):\n  PROJ-1  fix-ci  done  \d+s ago\n    run 12\n", recent)
    assert "run 3\n" in recent
    assert "run 2\n" not in recent
    assert db.get_run(conn, running) is not None
    assert "resume" not in recent
