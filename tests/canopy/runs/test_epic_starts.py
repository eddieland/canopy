"""An epic's plan run, started by the tick in code and kept only when canopy can read its plan (DESIGN §43)."""

import json
import os
import stat
from pathlib import Path
from typing import Final
from unittest import mock

import pytest
from syrupy.assertion import SnapshotAssertion

from canopy.cli.main import main
from canopy.core import config, db, epics, plans, prompts, records
from canopy.core.context import Context
from canopy.core.vocab import PlanStatus, RunStatus
from canopy.infra import logs, procs
from canopy.loop import attention
from canopy.runs import ending, epic_runs, epic_starts, reconcile, tidy
from tests.canopy.helpers import (
    AS_AN_AGENT,
    EDITORS_TERMINAL,
    PRINTS_ENV,
    Called,
    InlineRunner,
    agent_runs,
    commands_run,
    edits_plan,
    epic_planning,
    granted_meanwhile,
    in_run,
    in_tick,
    inline_context,
    messages,
    operator,
    planner_does,
    pool_statuses,
    present,
    running_run,
    saw,
)
from tests.canopy.helpers import proposed as ticket_proposed
from tests.canopy.scenario_helpers import Scenario, dispatches
from tests.conftest import CanopyEnv, GitPool, git

GOAL: Final = "Move sessions to the new store."
#: The planner's report of a plan it says is done, refused while canopy cannot read it.
REPORTS_DONE: Final = Called("canopy_run_result", {"status": "done"})
IN_NO_REPOSITORY: Final = (
    "B1 names no repository, and an entry is a ticket that changes code in at least one; work that changes none, such "
    "as an investigation, is part of the entry that needs it: the epic's are repo"
)
PLAN: Final = """\
# Epic: sessions in the new store

## Goal

Sessions survive a restart.

## Requirements

- **R1.** Sessions survive a restart of the API.

## Contracts

None.

## Breakdown

### B1. Move the store

- Covers: R1
- Provides: none
- Uses: none
- Repositories: repo
- After: none
- Trivial: no

The store moves.

## Decisions

## Out of scope
"""


@pytest.fixture
def inline(canopy_env: CanopyEnv, git_pool: GitPool) -> Context:
    """The workspace's context over real git slots, whose runner starts no detached process: a test runs it."""
    assert git_pool.slots
    return inline_context(canopy_env)


def start(ctx: Context) -> list[epic_starts.Started]:
    """Start the plan runs epics are due, as a live tick does, in a tick of its own."""
    with in_tick(ctx.conn) as tick_id:
        return epic_starts.start_due(ctx, tick_id, logs.for_tick(tick_id))


def run_plan(run_id: int) -> None:
    """Do plan run `run_id` in this process, as its detached `canopy _epic` would."""
    assert main(["_epic", str(run_id)], runner=InlineRunner()) == 0


def test_a_submitted_epic_is_planned_once_and_its_plan_proposed(
    capsys: pytest.CaptureFixture[str],
    inline: Context,
    treehouse_state: Path,
    agent_log: Path,
) -> None:
    """The tick starts one plan run, the planner writes the plan, and canopy keeps it `proposed`, its slot returned."""
    assert operator("epic", "submit", GOAL) == 0
    [started] = start(inline)
    assert start(inline) == []  # one plan run of an epic at a time
    assert "leased" in pool_statuses(treehouse_state)
    with planner_does(plan=PLAN):
        run_plan(started.run_id)
    run = present(epic_runs.get_run(inline.conn, started.run_id))
    assert run.status is RunStatus.DONE
    plan = present(epics.current_plan(inline.conn, 1))
    assert (plan.status, plan.run_id) == (PlanStatus.PROPOSED, run.id)
    path = epics.plan_path(inline.state_dir, 1, run.id)
    assert path.read_text() == PLAN
    assert plan.sha256 == plans.read(path).sha256
    assert set(pool_statuses(treehouse_state)) == {"available"}
    assert not Path(run.desk_path).exists()
    # Its planner was the read-only planner, given the goal, in its desk of links.
    [planner] = agent_runs(agent_log)
    assert "canopy-planner" in " ".join(planner["argv"])
    assert GOAL in (planner["stdin"] or "") + " ".join(planner["argv"])
    assert Path(planner["cwd"]).name == "epic:1"
    # A done run is not started again until the operator replies.
    assert start(inline) == []
    assert operator("show", "epic:1") == 0
    shown = capsys.readouterr().out
    assert f"  {run.id}  done" in shown
    assert "Plan: proposed, written" in shown


def test_a_planner_runs_with_no_prompt_and_none_of_the_operators_editor_or_terminal(
    inline: Context,
    agent_log: Path,
) -> None:
    assert operator("epic", "submit", GOAL) == 0
    [started] = start(inline)
    with mock.patch.dict(os.environ, EDITORS_TERMINAL), planner_does(PRINTS_ENV, plan=PLAN):
        run_plan(started.run_id)
    [planner] = agent_runs(agent_log)
    *_, printed = planner["commands"]
    assert saw(printed["stdout"]) == AS_AN_AGENT


def test_an_epic_plan_refuses_a_workspace_that_a_git_checkout_encloses(inline: Context, agent_log: Path) -> None:
    """The runtime would take the workspace's checkout as the planner's project, all of it open (#2792)."""
    git("init", "-q", cwd=inline.workspace.root)
    assert operator("epic", "submit", GOAL) == 0
    [started] = start(inline)
    with planner_does(plan=PLAN):
        run_plan(started.run_id)
    run = present(epic_runs.get_run(inline.conn, started.run_id))
    assert f"{inline.workspace.root} is a git checkout enclosing" in json.loads(present(run.result_json))["harness"]
    assert not agent_log.exists()  # the planner never started
    assert epics.plans_of(inline.conn, 1) == []


@pytest.mark.parametrize(
    ("plan", "problem"),
    [
        (PLAN.replace("## Contracts", "## Interfaces"), "the plan has no `## Contracts` section"),
        (
            PLAN.replace("Repositories: repo", "Repositories: web"),
            "B1 names web, which is not the epic's repository: the epic's are repo",
        ),
        (PLAN.replace("Repositories: repo", "Repositories: none"), IN_NO_REPOSITORY),
    ],
    ids=["an outline canopy cannot read", "a repository not the epic's", "an entry in no repository"],
)
def test_a_plan_canopy_cannot_read_is_refused_and_not_recorded(
    inline: Context,
    agent_log: Path,
    plan: str,
    problem: str,
) -> None:
    """#2782: `done` is refused, saying why, while the planner runs; one that never puts it right is `unknown`."""
    assert operator("epic", "submit", GOAL) == 0
    [started] = start(inline)
    with planner_does(plan=plan, then_tools=[REPORTS_DONE]):
        run_plan(started.run_id)
    [refused] = agent_runs(agent_log)[0]["tools"]
    said = f"your plan's ids or breakdown cannot be read: {problem}. Fix .canopy-new-plan.md, then call this again"
    assert (refused["error"], refused["text"]) == (True, f"result refused: {said}")
    run = present(epic_runs.get_run(inline.conn, started.run_id))
    assert run.status is RunStatus.UNKNOWN
    kept = inline.state_dir / "epics" / "1" / f"{run.id}.unread.md"
    note = f"the planner reported no result; its plan's ids or breakdown cannot be read: {problem}; what it wrote is"
    assert json.loads(present(run.result_json)) == {"harness": f"{note} kept in {kept}"}
    assert (kept.read_text(), stat.S_IMODE(kept.stat().st_mode)) == (plan, 0o600)
    assert epics.plans_of(inline.conn, 1) == []


def test_a_plan_run_that_ends_with_no_plan_waits_on_the_operator(inline: Context, canopy_env: CanopyEnv) -> None:
    """#2782: it raises `epic_plan_failed`, until a reply asks for the next run, or a grant once none is left."""
    assert operator("epic", "submit", GOAL) == 0
    [started] = start(inline)
    with planner_does(plan=PLAN.replace("Repositories: repo", "Repositories: none")):
        run_plan(started.run_id)
    [item] = attention.listed(inline)
    assert (item.ticket_key, item.reason) == ("epic:1", "epic_plan_failed")
    said = "epic:1's plan run 1 ended unknown and recorded no plan: `canopy show epic:1` says what"
    assert item.detail == f"{said}; `canopy reply epic:1` asks for another"
    assert operator("reply", "epic:1", "Name the repository.") == 0
    assert attention.listed(inline) == []
    # With no run left, the reply starts none, so it waits on a grant.
    canopy_env.configure(canopy_env.user_file, {"policy": {"max_plan_attempts": 1}})
    limited = inline_context(canopy_env)
    [item] = attention.listed(limited)
    assert "the 1 plan runs `policy.max_plan_attempts` and your grants allow" in item.detail
    assert operator("grant", "epic:1", "plan") == 0
    assert attention.listed(limited) == []


def test_a_planner_that_is_blocked_asks_the_operator_its_question(inline: Context) -> None:
    """Its question is on the attention list as the run that asked it, never its words: an epic is private (§36)."""
    assert operator("epic", "submit", GOAL) == 0
    [started] = start(inline)
    with planner_does(plan=None, result={"status": "blocked", "summary": "stuck", "question": "A or B?"}):
        run_plan(started.run_id)
    [item] = attention.listed(inline)
    assert item.detail.startswith("epic:1's plan run 1 asks you a question: `canopy show epic:1` says what")
    assert "A or B" not in item.detail
    assert operator("stop", "epic:1") == 0
    assert attention.listed(inline) == []


def test_a_planner_puts_right_the_plan_its_report_was_refused_for(inline: Context, agent_log: Path) -> None:
    """#2782: a refused `done` ends nothing, so the plan its planner then puts right is the one recorded."""
    assert operator("epic", "submit", GOAL) == 0
    [started] = start(inline)
    # Reported before the plan is written, then once it is.
    with planner_does(plan=PLAN, tools=[REPORTS_DONE]):
        run_plan(started.run_id)
    [refused] = agent_runs(agent_log)[0]["tools"]
    assert (refused["error"], "your .canopy-new-plan.md is missing" in refused["text"]) == (True, True)
    assert present(epic_runs.get_run(inline.conn, started.run_id)).status is RunStatus.DONE
    assert present(epics.current_plan(inline.conn, 1)).run_id == started.run_id


def test_a_planner_that_ends_without_a_result_is_asked_once_more_in_its_session(
    inline: Context,
    agent_log: Path,
) -> None:
    """As a worker's run is (DESIGN §13): what it reports when asked again is the run's result."""
    assert operator("epic", "submit", GOAL) == 0
    [started] = start(inline)
    blocked = json.dumps({"status": "blocked", "summary": "stuck", "question": "A or B?"})
    with planner_does(plan=None, result={"status": "finished"}, resent=blocked, session="ses_epic"):
        run_plan(started.run_id)
    run = present(epic_runs.get_run(inline.conn, started.run_id))
    assert run.status is RunStatus.BLOCKED
    assert json.loads(present(run.result_json))["question"] == "A or B?"
    first, again = agent_runs(agent_log)
    assert again["argv"][:-2] == first["argv"][:-1]
    assert again["argv"][-1] == "--session=ses_epic"


def test_a_revision_starts_as_the_plan_it_replaces_and_is_refused_left_so(inline: Context, agent_log: Path) -> None:
    """#2099: an epic's revision starts with its file as the plan it replaces; left so after a reply, it is no plan."""
    assert operator("epic", "submit", GOAL) == 0
    [started] = start(inline)
    with planner_does(plan=PLAN):
        run_plan(started.run_id)
    assert operator("reply", "epic:1", "Say where the store moves.") == 0
    [untouched] = start(inline)
    with planner_does(["cat", plans.WRITTEN], plan=None):
        run_plan(untouched.run_id)
    run = present(epic_runs.get_run(inline.conn, untouched.run_id))
    assert run.status is RunStatus.UNKNOWN
    assert plans.UNREVISED in json.loads(present(run.result_json))["harness"]
    [*_, [cat]] = commands_run(agent_log)
    assert cat["stdout"] == PLAN
    assert [p.run_id for p in epics.plans_of(inline.conn, 1)] == [started.run_id]
    # Edited, it is the new plan, and what its planner did not edit is the plan it replaces.
    assert operator("reply", "epic:1", "Say where the store moves, please.") == 0
    [edited] = start(inline)
    with planner_does(edits_plan("The store moves.", "The store moves to Redis."), plan=None):
        run_plan(edited.run_id)
    plan = present(epics.current_plan(inline.conn, 1))
    assert plan.run_id == edited.run_id
    path = epics.plan_path(inline.state_dir, 1, edited.run_id)
    assert path.read_text() == PLAN.replace("The store moves.", "The store moves to Redis.")


def test_a_plan_run_reads_the_work_its_epic_was_begun_from(inline: Context, agent_log: Path) -> None:
    """Its members' branches, PRs, and plans, and the branches and merged PRs it was begun from, as data (§43)."""
    pr = "https://github.com/acme/repo/pull/7"
    ticket_proposed(inline.conn, inline.state_dir, "# Plan: PROJ-2\n", key="PROJ-2")
    db.set_unit(inline.conn, "PROJ-2", "/ws", "repo", phase="merged", pr_url=f"{pr}0")
    records.update(records.TicketUnit).set(branch="proj-2").where("ticket_key = ?", "PROJ-2").run(inline.conn)
    begun = ("--member", "PROJ-2", "--member", "PROJ-3", "--branch", "sessions", "--pr", pr)
    assert operator("epic", "submit", GOAL, *begun) == 0
    [started] = start(inline)
    prompt = epic_starts.prompt_file(Path(present(epic_runs.get_run(inline.conn, started.run_id)).log_path)).read_text()
    member = (
        f"- PROJ-2; branch `origin/proj-2` in `repo`; PR {pr}0, merged; its plan in `.canopy-member-plans/PROJ-2.md`"
    )
    assert member in prompt
    assert "- PROJ-3: no branch, PR, or plan yet" in prompt
    assert "## Work already begun" in prompt
    assert f"- branch `origin/sessions` in `repo`\n- merged PR {pr}\n" in prompt
    with planner_does(["cat", epics.member_plan_file("PROJ-2")], plan=PLAN):
        run_plan(started.run_id)
    [*_, [_, cat]] = commands_run(agent_log)
    assert cat["stdout"] == "# Plan: PROJ-2\n"


def test_a_plan_run_of_an_epic_begun_from_nothing_has_no_such_section(inline: Context) -> None:
    """An epic submitted from its goal alone leaves both sections out of its planner's prompt."""
    assert operator("epic", "submit", GOAL) == 0
    [started] = start(inline)
    prompt = epic_starts.prompt_file(Path(present(epic_runs.get_run(inline.conn, started.run_id)).log_path)).read_text()
    assert "## Its tickets" not in prompt
    assert "## The tracker epic" not in prompt
    assert "## Work already begun" not in prompt


def test_a_plan_run_reads_its_tracker_epics_text(inline: Context, agent_log: Path) -> None:
    """#2771: the epic in the operator's tracker, as a source last read it, is a file its planner reads as data."""
    assert operator("epic", "submit", GOAL, "--tracker-epic", "PROJ-9") == 0
    epics.keep_tracker_epic(inline.conn, inline.state_dir, "PROJ-9", "Old title", "Old.")
    epics.keep_tracker_epic(inline.conn, inline.state_dir, "PROJ-9", "Sessions", "Move them, then drop the table.")
    [started] = start(inline)
    prompt = epic_starts.prompt_file(Path(present(epic_runs.get_run(inline.conn, started.run_id)).log_path)).read_text()
    assert "## The tracker epic" in prompt
    assert f"`PROJ-9`, its title and description in `{epics.TRACKER_COPY}`." in prompt
    assert "drop the table" not in prompt
    with planner_does(["cat", epics.TRACKER_COPY], plan=PLAN):
        run_plan(started.run_id)
    [*_, [*_, cat]] = commands_run(agent_log)
    assert cat["stdout"] == "# PROJ-9: Sessions\n\nMove them, then drop the table.\n"


def test_a_plan_run_goes_ahead_without_a_tracker_epic_canopy_could_not_read(inline: Context) -> None:
    """With no `tracker` source, or one that could not read it, the planner is told so and plans from the goal."""
    assert operator("epic", "submit", GOAL, "--tracker-epic", "PROJ-9") == 0
    [started] = start(inline)
    prompt = epic_starts.prompt_file(Path(present(epic_runs.get_run(inline.conn, started.run_id)).log_path)).read_text()
    assert "`PROJ-9`, which canopy could not read: plan from the goal" in prompt
    with planner_does(plan=PLAN):
        run_plan(started.run_id)
    assert present(epic_runs.get_run(inline.conn, started.run_id)).status is RunStatus.DONE


def test_a_blocked_planner_records_its_question_and_no_plan(inline: Context) -> None:
    """A planner that cannot plan without a human decision is `blocked`; its question is kept on the run."""
    assert operator("epic", "submit", GOAL) == 0
    [started] = start(inline)
    with planner_does(plan=None, result={"status": "blocked", "summary": "stuck", "question": "A or B?"}):
        run_plan(started.run_id)
    run = present(epic_runs.get_run(inline.conn, started.run_id))
    assert run.status is RunStatus.BLOCKED
    assert json.loads(present(run.result_json))["question"] == "A or B?"
    assert epics.plans_of(inline.conn, 1) == []


def test_plan_runs_wait_for_max_workers_and_a_dry_tick_starts_none(canopy_env: CanopyEnv, git_pool: GitPool) -> None:
    """Every run holding a slot counts toward `max_workers`; a dry tick starts no plan run (D036)."""
    assert git_pool.slots
    canopy_env.configure(canopy_env.user_file, {"capacity": {"max_workers": 1}})
    ctx = inline_context(canopy_env)
    assert operator("epic", "submit", GOAL) == 0
    assert operator("epic", "submit", "Another goal.") == 0
    assert main(["tick", "--dry-run"], runner=InlineRunner()) in (0, 1)
    assert epic_runs.runs_of(ctx.conn, 1) == []
    [started] = start(ctx)
    assert started.epic_id == 1
    assert db.busy_workers(ctx.conn) == 1


def test_plan_runs_stop_at_max_plan_attempts(canopy_env: CanopyEnv, git_pool: GitPool) -> None:
    """An epic has at most `policy.max_plan_attempts` plan runs, never reset (D030)."""
    assert git_pool.slots
    canopy_env.configure(canopy_env.user_file, {"policy": {"max_plan_attempts": 1}})
    ctx = inline_context(canopy_env)
    assert operator("epic", "submit", GOAL) == 0
    assert epic_runs.due(ctx.conn, 1) != []
    [started] = start(ctx)
    with planner_does(plan=None, result={"status": "failed", "summary": "no"}):
        run_plan(started.run_id)
    assert epic_runs.due(ctx.conn, 1) == []


def test_a_grant_lets_an_epic_at_its_limit_be_planned_again_and_every_run_still_counts(
    capsys: pytest.CaptureFixture[str],
    canopy_env: CanopyEnv,
    git_pool: GitPool,
) -> None:
    """`canopy grant epic:N plan` raises one epic's limit; the run it allows starts for a reply none has read (§43)."""
    assert git_pool.slots
    canopy_env.configure(canopy_env.user_file, {"policy": {"max_plan_attempts": 1}})
    ctx = inline_context(canopy_env)
    assert operator("epic", "submit", GOAL) == 0
    [first] = start(ctx)
    assert operator("grant", "epic:1", "plan") == 0
    assert "a reply newer than it starts the next once it ends" in capsys.readouterr().out
    fails = {"status": "failed", "summary": "no"}
    with planner_does(plan=None, result=fails):
        run_plan(first.run_id)
    # A failed run is retried by no grant alone: it follows the operator's word.
    assert start(ctx) == []
    assert operator("reply", "epic:1", "Try again.") == 0
    assert "The next tick starts its next plan run, which reads your reply." in capsys.readouterr().out
    [second] = start(ctx)
    with planner_does(plan=None, result=fails):
        run_plan(second.run_id)

    # The granted run counted like any other: the epic is at its raised limit, and a reply waits for the next grant.
    assert operator("reply", "epic:1", "And again.") == 0
    out = capsys.readouterr().out
    assert "It has had 2 plan runs, its limit; none starts for this reply until you allow another with" in out
    assert "`canopy grant epic:1 plan`" in out
    assert start(ctx) == []
    since = "2000-01-01T00:00:00Z"
    ctx.conn.execute("UPDATE epic_grants SET granted_at = '1999-01-01T00:00:00Z'")
    assert not db.granted_after(ctx.conn, since)
    assert operator("grant", "epic:1", "plan", "--runs", "2") == 0
    out = capsys.readouterr().out
    assert "epic:1 has had 2 plan runs, and may now have 4.\nThe next tick starts its next plan run." in out
    # It ends the loop's wait, as a ticket's does (DESIGN §22).
    assert db.granted_after(ctx.conn, since)
    assert operator("show", "epic:1") == 0
    assert "Plan runs (2 of at most 4):" in capsys.readouterr().out
    assert len(start(ctx)) == 1
    # Another epic keeps the policy's limit.
    assert operator("epic", "submit", "Another goal.") == 0
    assert epic_runs.limit(ctx.conn, ctx.config, 2) == 1


def test_an_epics_grant_reports_the_limit_of_its_own_transaction(inline: Context) -> None:
    """No other grant commits between this one and the read of its limit, so two never report the same (#341)."""
    assert operator("epic", "submit", GOAL) == 0
    other = "INSERT INTO epic_grants (epic_id, runs, granted_at) VALUES (1, 1, ?)"
    with granted_meanwhile(inline.conn, epic_runs, "limit", other, db.now()) as tried:
        granted = epic_runs.grant(inline.conn, inline.config, 1, runs=1)
    assert tried == ["locked"]
    assert (granted.runs, granted.limit) == (0, 4)


def test_epic_grant_refusals(capsys: pytest.CaptureFixture[str], inline: Context) -> None:
    """Only the operator grants, only plan runs, in no repository, and only an epic that may be planned again."""
    assert operator("epic", "submit", GOAL) == 0
    for args, refusal in (
        (("epic:1", "implement"), "(bad_kind): epic:1 is an epic, which takes only `plan`"),
        (("epic:1", "plan", "--repo", "repo"), "(bad_repo): an epic's plan limit is its own; leave out --repo"),
        (("epic:9", "plan"), "(unknown_epic): canopy has no epic:9"),
    ):
        assert operator("grant", *args) == 1
        assert f"grant refused {refusal}" in capsys.readouterr().err
    for inside in (in_tick(inline.conn, ends_ok=True), in_run(1)):
        with inside:
            assert main(["grant", "epic:1", "plan"]) == 1
        assert "grant refused (inside_run)" in capsys.readouterr().err
    assert operator("stop", "epic:1") == 0
    assert operator("grant", "epic:1", "plan") == 1
    assert "grant refused (stopped): epic:1 is stopped, and nothing plans it again" in capsys.readouterr().err
    assert records.select(records.EpicGrant).count(inline.conn) == 0


def test_a_running_plan_run_takes_worker_capacity(scenario: Scenario, git_pool: GitPool) -> None:
    """While a plan run holds the one worker `max_workers` allows, a dispatch is refused for capacity."""
    assert git_pool.slots
    scenario.configures(capacity={"max_workers": 1})
    epic_planning(scenario.env)
    assert scenario.refuses(dispatches()) == [("refused:capacity", "1 of 1 workers are running")]


# Stopping


def test_a_stop_while_the_plan_run_works_lets_it_finish_and_starts_no_more(
    capsys: pytest.CaptureFixture[str],
    inline: Context,
) -> None:
    """The plan run at work finishes and its plan is kept; no tick starts another, and the epic shows it stopped."""
    assert operator("epic", "submit", GOAL) == 0
    [started] = start(inline)
    assert operator("stop", "epic:1") == 0
    out = capsys.readouterr().out
    assert "epic:1 is stopped; no plan run of it starts again." in out
    assert f"Its plan run {started.run_id} is still working and will finish; --now ends it." in out
    assert present(epic_runs.get_run(inline.conn, started.run_id)).status is RunStatus.RUNNING
    with planner_does(plan=PLAN):
        run_plan(started.run_id)
    assert present(epic_runs.get_run(inline.conn, started.run_id)).status is RunStatus.DONE
    assert present(epics.current_plan(inline.conn, 1)).status is PlanStatus.PROPOSED
    assert epic_runs.due(inline.conn, 3) == []
    assert start(inline) == []
    assert operator("show", "epic:1") == 0
    shown = capsys.readouterr().out
    assert "ago: no plan run of it starts again" in shown
    assert "`canopy reply epic:1` asks" not in shown


def test_stop_now_ends_the_plan_run_and_returns_its_slots(
    capsys: pytest.CaptureFixture[str],
    inline: Context,
    treehouse_state: Path,
) -> None:
    """`--now` kills the plan run, closes it `stopped`, returns its slot, and removes its desk."""
    assert operator("epic", "submit", GOAL) == 0
    [started] = start(inline)
    # Its `canopy _epic`'s process group, which the stop kills: a pid no process here holds.
    process = 4_000_000
    records.update(records.EpicRun).set(pid=process).where("id = ?", started.run_id).run(inline.conn)
    with mock.patch.object(procs, "kill_group", autospec=True, return_value=True) as killed:
        assert operator("stop", "epic:1", "--now") == 0
    killed.assert_called_once_with(process)
    assert f"Its plan run {started.run_id} was ended and its slots returned." in capsys.readouterr().out
    run = present(epic_runs.get_run(inline.conn, started.run_id))
    assert run.status is RunStatus.STOPPED
    assert json.loads(present(run.result_json))["harness"] == epic_runs.STOP_NOTE
    assert set(pool_statuses(treehouse_state)) == {"available"}
    assert not Path(run.desk_path).exists()
    assert start(inline) == []
    # A second stop finds the epic stopped and no run at work.
    assert operator("stop", "epic:1", "--now") == 0
    out = capsys.readouterr().out
    assert "epic:1 was already stopped." in out
    assert "plan run" not in out


def test_a_stop_now_that_dies_at_the_kill_leaves_reconcile_to_close_the_run_stopped(
    inline: Context,
    treehouse_state: Path,
) -> None:
    """The stop records that it was asked before it kills: the run it killed but never closed is no crash."""
    assert operator("epic", "submit", GOAL) == 0
    [started] = start(inline)
    records.update(records.EpicRun).set(pid=4_000_000).where("id = ?", started.run_id).run(inline.conn)
    epics.stop(inline.conn, 1)
    run = present(epic_runs.get_run(inline.conn, started.run_id))
    with (
        mock.patch.object(procs, "kill_group", autospec=True, side_effect=KeyboardInterrupt),
        pytest.raises(KeyboardInterrupt),
    ):
        epic_runs.stop_now(inline, run, logs.for_tick(None))
    assert present(epic_runs.get_run(inline.conn, started.run_id)).status is RunStatus.RUNNING

    reconcile.run(inline, logs.for_tick(None))
    run = present(epic_runs.get_run(inline.conn, started.run_id))
    assert run.status is RunStatus.STOPPED
    assert json.loads(present(run.result_json))["harness"] == epic_runs.STOP_NOTE
    assert set(pool_statuses(treehouse_state)) == {"available"}


def test_stop_now_says_a_slot_it_could_not_tidy_was_not_returned(
    capsys: pytest.CaptureFixture[str],
    inline: Context,
    treehouse_state: Path,
) -> None:
    """The run is closed `stopped` all the same; its slot stays leased, and the stop never says it was returned."""
    assert operator("epic", "submit", GOAL) == 0
    [started] = start(inline)
    with mock.patch.object(tidy, "tidy", autospec=True, return_value=False):
        assert operator("stop", "epic:1", "--now") == 0
    out = capsys.readouterr().out
    assert f"Its plan run {started.run_id} was ended, but a slot it held was not returned; {ending.KEPT_NOTE}" in out
    assert "slots returned" not in out
    assert present(epic_runs.get_run(inline.conn, started.run_id)).status is RunStatus.STOPPED
    assert "leased" in pool_statuses(treehouse_state)


def test_reconcile_keeps_a_plan_run_s_slot_until_it_can_be_tidied(inline: Context, treehouse_state: Path) -> None:
    assert operator("epic", "submit", GOAL) == 0
    [started] = start(inline)
    run = present(epic_runs.get_run(inline.conn, started.run_id))
    objects = epic_runs.objects_dir(Path(run.log_path))
    tidy.make_objects(objects)
    with mock.patch.object(tidy, "tidy", autospec=True, return_value=False):
        assert operator("stop", "epic:1", "--now") == 0
        reconcile.run(inline, logs.for_tick(None))
        assert "leased" in pool_statuses(treehouse_state)
        assert objects.is_dir()
    reconcile.run(inline, logs.for_tick(None))
    assert set(pool_statuses(treehouse_state)) == {"available"}
    assert not objects.exists()


def test_a_stop_after_the_tick_read_the_epic_due_starts_nothing(inline: Context, treehouse_state: Path) -> None:
    """A stop that commits between the tick's read and its insert wins: no run, and the slot it leased goes back."""
    assert operator("epic", "submit", GOAL) == 0
    read = epic_runs.due(inline.conn, 3)
    assert operator("stop", "epic:1") == 0
    with mock.patch.object(epic_runs, "due", autospec=True, return_value=read):
        assert start(inline) == []
    assert epic_runs.runs_of(inline.conn, 1) == []
    assert set(pool_statuses(treehouse_state)) == {"available"}


def test_stopping_an_epic_stops_no_member_s_run(inline: Context) -> None:
    """`--now` ends the plan run alone: membership never authorized work, so stopping the epic ends no member's."""
    assert operator("epic", "submit", GOAL) == 0
    assert operator("epic", "add", "epic:1", "PROJ-2") == 0
    [started] = start(inline)
    worker = running_run(inline, "PROJ-2")
    assert operator("stop", "epic:1", "--now") == 0
    assert present(epic_runs.get_run(inline.conn, started.run_id)).status is RunStatus.STOPPED
    assert present(records.select(records.Run).where("id = ?", worker).one(inline.conn)).status is RunStatus.RUNNING
    assert [m.ticket_key for m in epics.members_of(inline.conn, 1)] == ["PROJ-2"]


# Waiting on the operator


def plan_reviews(ctx: Context) -> list[tuple[str | None, str]]:
    """The epics' `plan_review` items on the attention list, as subject and reason."""
    return [(i.ticket_key, i.reason) for i in attention.listed(ctx) if (i.ticket_key or "").startswith("epic:")]


def proposed(ctx: Context) -> int:
    """Submit an epic and have its first plan run propose its plan, as the operator then finds it.

    Returns:
        The plan run's id.
    """
    assert operator("epic", "submit", GOAL) == 0
    [started] = start(ctx)
    # A plan run at work waits on no one: its plan is not written yet.
    assert plan_reviews(ctx) == []
    with planner_does(plan=PLAN):
        run_plan(started.run_id)
    return started.run_id


def test_a_proposed_plan_is_on_attention_naming_the_epic_never_its_text(notified: Path, inline: Context) -> None:
    """The item is `plan_review` about `epic:1`, kept from the overseer, and a sink hears of it without its text.

    `notified` comes first, so the context reads the sink it configures.
    """
    run_id = proposed(inline)
    [item] = [i for i in attention.listed(inline) if i.ticket_key == "epic:1"]
    plan = present(epics.current_plan(inline.conn, 1))
    assert (item.reason, item.since) == ("plan_review", plan.created_at)
    assert item.detail.startswith(f"epic:1's plan {plan.id}, from run {run_id}, waits on your approval")
    assert "`canopy plan epic:1 --approve`" in item.detail
    assert "`canopy reply epic:1`" in item.detail
    # An epic never reaches the overseer (DESIGN §43), and its goal and plan stay in canopy: a sink's audience may not
    # be the operator's.
    assert attention.for_overseer(inline.conn) == []
    attention.publish(inline, logs.for_tick(None))
    [sent] = messages(notified)
    assert "+ epic:1 plan_review: epic:1's plan" in sent
    assert GOAL not in sent
    assert "Sessions survive a restart" not in sent


def test_approving_the_plan_clears_its_item(inline: Context) -> None:
    """Once approved, the plan waits on no one."""
    proposed(inline)
    assert plan_reviews(inline) == [("epic:1", "plan_review")]
    assert operator("plan", "epic:1", "--approve") == 0
    assert plan_reviews(inline) == []


def test_a_reply_clears_the_item_until_the_next_plan(inline: Context) -> None:
    """A reply asks for another plan: nothing waits on the operator until the plan run it starts proposes one."""
    proposed(inline)
    assert operator("reply", "epic:1", "Say where the store moves.") == 0
    assert plan_reviews(inline) == []
    [again] = start(inline)
    assert plan_reviews(inline) == []
    with planner_does(edits_plan("The store moves.", "The store moves to Redis."), plan=None):
        run_plan(again.run_id)
    assert plan_reviews(inline) == [("epic:1", "plan_review")]
    [item] = [i for i in attention.listed(inline) if i.ticket_key == "epic:1"]
    assert f"from run {again.run_id}" in item.detail


def test_stopping_the_epic_clears_its_item(inline: Context) -> None:
    """A stopped epic waits on no one, though its plan may still be approved."""
    proposed(inline)
    assert operator("stop", "epic:1") == 0
    assert plan_reviews(inline) == []
    assert present(epics.current_plan(inline.conn, 1)).status is PlanStatus.PROPOSED


def test_the_epic_planner_prompt(canopy_env: CanopyEnv, markdown_snapshot: SnapshotAssertion) -> None:
    """The prompt an epic's planner gets, its placeholders filled as a start fills them (DESIGN §43)."""
    cfg = config.load(canopy_env.root, canopy_env.user_file)
    values = {
        "EPIC_ID": "1",
        "GOAL": GOAL,
        "TRACKER_EPIC": f"`PROJ-1`, its title and description in `{epics.TRACKER_COPY}`.",
        "DESK": "/ws/desks/epic:1",
        "REPOSITORIES": "- `api`: `/ws/desks/epic:1/api`\n- `web`: `/ws/desks/epic:1/web`",
        "MEMBERS": "- PROJ-2; branch `origin/proj-2` in `api`; its plan in `.canopy-member-plans/PROJ-2.md`",
        "BEGUN": "- merged PR https://github.com/acme/api/pull/7",
        "MAP": None,
        "OPERATOR_MESSAGES": None,
        "PLAN_OUT": plans.WRITTEN,
        "PLAN_FILE": plans.REPLACED,
        "MAX_PLAN_CHARS": str(plans.MAX_CHARS),
        "TIMEOUT_MINUTES": "45",
    }
    assert prompts.render_epic_plan(cfg, values) == markdown_snapshot
