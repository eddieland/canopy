"""Plan runs (DESIGN §25, ROADMAP M44): a dispatch of kind plan, the planner in its desk, and its plan."""

import hashlib
import json
import re
import sqlite3
import time
from pathlib import Path
from typing import Final

import pytest
from syrupy.assertion import SnapshotAssertion

from canopy.core import conversation, db, plan_metrics, plans, prompts, records
from canopy.core.vocab import PlanEffort, PlanSplit, PlanStatus, ResumeReason, RunKind, RunStatus
from canopy.notify import message
from canopy.runs import policy, worker
from tests.canopy.helpers import (
    KEY,
    LABEL,
    QUESTION,
    InlineRunner,
    agent_runs,
    calls,
    commands_run,
    decisions,
    edits_plan,
    given_server,
    has_deadline,
    in_tick,
    logged,
    overseer_calls,
    plan_file,
    planner_does,
    pool,
    present,
    tracker_holds,
)
from tests.canopy.scenario_helpers import Scenario, dispatches, pushes
from tests.conftest import CanopyEnv, GitPool

PLAN: Final = dispatches(kind=RunKind.PLAN)
TEXT: Final = (
    "# Plan for PROJ-1\n\n## repo\n\nAdd the button to `ui/form.tsx`, red.\n\n## Tests\n\nA test of the colour.\n"
)


def test_a_plan_is_written_to_its_file_and_recorded_proposed(
    scenario: Scenario,
    git_pool: GitPool,
    treehouse_state: Path,
) -> None:
    conn, env = scenario.conn, scenario.env
    status = ["git", "-C", "repo", "status", "--porcelain=v2", "--branch"]
    before = time.time()
    run = scenario.run(PLAN, worker=planner_does(status, plan=TEXT))
    after = time.time()
    assert run.status == RunStatus.DONE, Path(run.row.log_path).read_text()

    # Planned in a desk, even over one repository, at the base and detached: a plan makes no branch.
    desk = env.root / "desks" / KEY
    [planner] = agent_runs(scenario.agent_log)
    # Within the worker's timeout, which its deadline names (DESIGN §33).
    assert has_deadline(planner, 45, before=before, after=after)
    argv = planner["argv"]
    assert isinstance(argv, list)
    assert argv[:3] == ["run", "--agent", "canopy-planner"]
    assert planner["cwd"] == str(desk)
    [[_, checked]] = commands_run(scenario.agent_log)
    assert "# branch.head (detached)" in checked["stdout"]
    assert not desk.exists()
    assert [s["status"] for s in pool(treehouse_state)] == ["available", "available"]
    assert run.branch == ""
    ticket = present(db.get_ticket(conn, KEY))
    assert ticket.branch is None
    assert db.units(conn, KEY) == []
    assert git_pool.remote_head(f"agent/{KEY}-work") is None

    prompt = run.prompt
    assert prompt.startswith("# canopy worker: plan\n")
    assert f"carries none of the labels `{LABEL}`" in prompt
    assert "attempt 1 of 3" in prompt
    assert f"- `repo` at `{desk / 'repo'}`, at `main`." in prompt

    # The plan is the file the planner wrote in its desk, kept in a file of its own, operator-only, its hash on its row.
    [plan] = plans.history(conn, KEY)
    assert (plan.run_id, plan.status) == (run.id, PlanStatus.PROPOSED)
    path = plan_file(env, run.id)
    assert path.read_text() == TEXT
    assert path.stat().st_mode & 0o777 == 0o600
    assert plan.sha256 == hashlib.sha256(TEXT.encode()).hexdigest()
    assert plan.size == len(TEXT.encode())
    # Measured once, as its planner wrote it, for the Plans report.
    kept = present(records.select(records.PlanMetric).where("plan_id = ?", plan.id).one(conn))
    assert (kept.version, kept.problem, kept.words, kept.tables) == (plan_metrics.VERSION, None, 16, 0)
    # Its report is the planner's summary, as any run's.
    assert [(m.kind, m.body) for m in db.run_messages(conn, run.id)] == [("report", "planned it")]


def test_a_planner_reads_its_worktrees_history_through_canopys_git_tools(
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    """#1130: the planner has no shell; canopy's read-only git tools read the history of its own worktrees.

    They read over its own worktrees alone, each tool named for its repository.
    """
    reads = [
        calls("canopy_git_log", range="HEAD", repo="repo"),
        calls("canopy_git_merge-base", base="origin/main", head="HEAD"),
        calls("canopy_git_log", range="HEAD", repo="web"),
    ]
    run = scenario.run(PLAN, worker=planner_does(plan=TEXT, tools=reads))
    assert run.status == RunStatus.DONE, run.printed.out

    [planner] = agent_runs(scenario.agent_log)
    entry = given_server(planner, "canopy_git", scenario.env.runtime)
    assert entry["command"][-3:-1] == ["_mcp", "--git"]
    assert entry["command"][-1] in {f"repo={s}" for s in git_pool.slots}
    log, fork, other = planner["tools"]
    assert not log["error"], log["text"]
    assert [c.message for c in logged(log["text"]).commits] == ["initial"]
    assert not fork["error"], fork["text"]
    assert fork["text"] == git_pool.remote_head("main")
    assert (other["error"], other["text"]) == (True, "no repository named 'web' here: this run reads repo")
    assert "Your git tools, `canopy_git_log`" in run.prompt


def test_a_new_plan_reads_the_one_it_replaces_as_it_stands_and_supersedes_it(
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    env = scenario.env
    first = scenario.run(PLAN, worker=planner_does(["cat", ".canopy-plan.md"], plan=TEXT))
    # The first has nothing to replace.
    [[_, cat]] = commands_run(scenario.agent_log)
    assert cat["returncode"] != 0
    # The operator edits the plan before asking for changes; the next planner reads it with the edit.
    edited = TEXT.replace("red", "blue")
    plan_file(env, first.id).write_text(edited)

    second = scenario.run(PLAN, worker=planner_does(["cat", ".canopy-plan.md"], plan="# Plan, again\n\nBlue it is."))
    assert second.status == RunStatus.DONE
    [_, [_, cat]] = commands_run(scenario.agent_log)
    assert cat["stdout"] == edited
    assert "attempt 2 of 3" in second.prompt
    # The copy went with the desk; the files stay, each its own plan's.
    assert not (env.root / "desks" / KEY).exists()
    assert [(p.run_id, p.status) for p in plans.history(scenario.conn, KEY)] == [
        (first.id, PlanStatus.SUPERSEDED),
        (second.id, PlanStatus.PROPOSED),
    ]
    assert plan_file(env, first.id).read_text() == edited
    assert plan_file(env, second.id).read_text() == "# Plan, again\n\nBlue it is."


def test_a_revision_starts_as_the_plan_it_replaces_and_keeps_what_its_planner_does_not_edit(
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    """#2099: canopy seeds a revision's file with the plan it replaces, so the planner edits it, not rewrites it."""
    env = scenario.env
    # A first plan's file starts with none.
    write = ["python3", "-c", "import pathlib, sys; pathlib.Path(sys.argv[1]).write_text(sys.argv[2])"]
    first = scenario.run(PLAN, worker=planner_does(["cat", plans.WRITTEN], [*write, plans.WRITTEN, TEXT], plan=None))
    assert first.status == RunStatus.DONE
    [[cat, _]] = commands_run(scenario.agent_log)
    assert cat["returncode"] != 0
    # The operator edits the plan, then asks for a change; the revision starts as the plan with their edit.
    edited = TEXT.replace("## Tests", "## Tests, edited")
    plan_file(env, first.id).write_text(edited)
    scenario.operator("reply", KEY, "Blue, not red.")
    edit = edits_plan("red", "blue")
    second = scenario.run(PLAN, worker=planner_does(["cat", plans.WRITTEN], edit, plan=None))
    assert second.status == RunStatus.DONE, second.row.result_json
    [_, [cat, _]] = commands_run(scenario.agent_log)
    assert cat["stdout"] == edited
    # What the planner did not edit is the plan it replaces, byte for byte.
    assert plan_file(env, second.id).read_bytes() == edited.replace("red", "blue").encode()
    assert [(p.run_id, p.status) for p in plans.history(scenario.conn, KEY)] == [
        (first.id, PlanStatus.SUPERSEDED),
        (second.id, PlanStatus.PROPOSED),
    ]
    assert f"`{plans.WRITTEN}` starts as a copy of" in second.prompt


def test_a_revision_left_as_it_was_seeded_after_the_operator_wrote_records_no_plan(
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    """#2099: a seeded file the planner never touched reads as a plan, but answers none of the operator's words."""
    first = scenario.run(PLAN, worker=planner_does(plan=TEXT))
    scenario.operator("reply", KEY, "Blue, not red.")
    second = scenario.run(PLAN, worker=planner_does(plan=None))
    assert second.status == RunStatus.UNKNOWN
    assert plans.UNREVISED in str(second.row.result_json)
    # The plan it would have replaced still waits on the operator.
    assert [(p.run_id, p.status) for p in plans.history(scenario.conn, KEY)] == [(first.id, PlanStatus.PROPOSED)]


def test_a_revision_left_as_it_was_is_recorded_when_the_operator_asked_for_no_change(
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    """Planned again with no word from the operator since, the plan it replaces, unchanged, is the new plan."""
    first = scenario.run(PLAN, worker=planner_does(plan=TEXT))
    # A message after the run started is not one its planner was given.
    working = scenario.starts(PLAN, worker=planner_does(plan=None))
    scenario.operator("reply", KEY, "Blue, not red.")
    second = working.finishes()
    assert second.status == RunStatus.DONE, second.row.result_json
    assert [(p.run_id, p.status) for p in plans.history(scenario.conn, KEY)] == [
        (first.id, PlanStatus.SUPERSEDED),
        (second.id, PlanStatus.PROPOSED),
    ]
    assert plan_file(scenario.env, second.id).read_text() == TEXT


@pytest.mark.parametrize(
    ("result", "plan", "status", "note"),
    [
        ({"status": "done", "summary": "s"}, None, RunStatus.UNKNOWN, "but its .canopy-new-plan.md is missing"),
        ({"status": "done", "summary": "s"}, " \n", RunStatus.UNKNOWN, "but its .canopy-new-plan.md is empty"),
        (
            {"status": "done", "summary": "s"},
            "x" * (plans.MAX_CHARS + 1),
            RunStatus.UNKNOWN,
            "but its .canopy-new-plan.md is over the bound; no plan was recorded",
        ),
        ({"status": "maybe"}, TEXT, RunStatus.UNKNOWN, "the planner reported no result"),
        # A field a plan's result does not have: the tool refuses the call, so nothing was reported.
        ({"status": "done", "summary": "s", "plan": TEXT}, TEXT, RunStatus.UNKNOWN, "the planner reported no result"),
        ({"status": "failed", "summary": "cannot plan this"}, TEXT, RunStatus.FAILED, ""),
    ],
)
def test_only_a_done_plan_within_its_bound_is_recorded(
    scenario: Scenario,
    git_pool: GitPool,
    result: dict[str, object],
    plan: str | None,
    status: RunStatus,
    note: str,
) -> None:
    run = scenario.run(PLAN, worker=planner_does(plan=plan, result=result))
    assert run.status == status
    assert note in str(run.row.result_json)
    assert plans.history(scenario.conn, KEY) == []
    assert not (scenario.env.state_dir / "plans").exists()


def test_a_blocked_plan_records_its_question(scenario: Scenario, git_pool: GitPool) -> None:
    # On a public ticket too: the planner cannot comment, so the operator answers with `canopy reply`.
    blocked = {"status": "blocked", "summary": "the ticket leaves a choice", "question": QUESTION}
    run = scenario.run(PLAN, worker=planner_does(plan=None, result=blocked))
    assert run.status == RunStatus.BLOCKED
    messages = [(m.kind, m.body) for m in db.run_messages(scenario.conn, run.id)]
    assert messages == [("report", "the ticket leaves a choice"), ("question", QUESTION)]
    assert plans.history(scenario.conn, KEY) == []


def test_a_plan_file_that_is_a_link_is_never_read(scenario: Scenario, git_pool: GitPool, tmp_path: Path) -> None:
    # The planner's edit tool makes no links, but canopy reads its file as if it might: never through one.
    secret = tmp_path / "secret.txt"
    secret.write_text("not a plan\n")
    run = scenario.run(PLAN, worker=planner_does(["ln", "-s", str(secret), plans.WRITTEN], plan=None))
    assert run.status == RunStatus.UNKNOWN
    assert "but its .canopy-new-plan.md is not a regular file" in str(run.row.result_json)
    assert plans.history(scenario.conn, KEY) == []


def test_a_name_already_taken_is_never_overwritten(scenario: Scenario, git_pool: GitPool) -> None:
    # A file with no row, as a `_run` that died between the two leaves, keeps its name and is never read.
    plans.write(scenario.env.state_dir, KEY, 1, "left by a run that died")
    run = scenario.run(PLAN, worker=planner_does(plan=TEXT))
    assert run.status == RunStatus.CRASHED
    assert "a plan named 1.md is already there, so canopy leaves it as it is" in str(run.row.result_json)
    assert plan_file(scenario.env, 1).read_text() == "left by a run that died"
    assert plans.history(scenario.conn, KEY) == []


def test_a_plan_takes_no_slug(scenario: Scenario, treehouse_state: Path) -> None:
    reason = "a plan writes down the work and names no branch; leave out slug"
    assert scenario.refuses(dispatches(kind=RunKind.PLAN, slug="work")) == [("refused:bad_slug", reason)]


def test_a_started_ticket_is_not_planned(scenario: Scenario, treehouse_state: Path) -> None:
    conn, env = scenario.conn, scenario.env
    db.touch_ticket(conn, KEY, str(env.root))
    conn.execute("UPDATE tickets SET branch = 'agent/PROJ-1-work' WHERE key = ?", (KEY,))
    assert scenario.refuses(PLAN) == [
        ("refused:bad_plan", "PROJ-1 already has work on agent/PROJ-1-work; a started ticket is not planned"),
    ]


def test_a_plan_needs_the_trackers_read_tools(scenario: Scenario, treehouse_state: Path) -> None:
    # A planner that cannot read the ticket would plan from nothing; its definition allows only the read tools.
    scenario.configures("workspace", tracker={"provider": "linear"})
    assert scenario.refuses(PLAN) == [
        (
            "refused:no_read_tools",
            "no tracker read tools are known for the planner; set tracker.mcp_server and read_tools",
        ),
    ]


def test_plan_attempts_are_the_tickets_and_limited(scenario: Scenario, git_pool: GitPool) -> None:
    scenario.configures("workspace", policy={"max_plan_attempts": 1})
    scenario.run(PLAN, worker=planner_does(plan=TEXT))
    reason = "PROJ-1 has had 1 plan runs and the limit is 1"
    assert scenario.refuses(PLAN) == [("refused:attempt_limit", reason), ("attention:attempt_limit", reason)]
    # Never a unit's: an implement in the same repository still has all of its attempts.
    assert policy.attempts(scenario.conn, ticket=KEY) == {}


def test_a_dry_run_plans_nothing(canopy_env: CanopyEnv, treehouse_state: Path, conn: sqlite3.Connection) -> None:
    tracker_holds(conn)
    with in_tick(conn, dry_run=True) as tick_id:
        runner = InlineRunner()
        said = overseer_calls(PLAN, runner=runner)
        assert not said.error, said.text
        assert runner.spawned == []
        assert decisions(conn, tick_id) == [
            ("dispatch:plan", f"dry run: not dispatched; would plan {KEY} over repo; label {LABEL}"),
        ]


def test_a_private_ticket_is_planned_from_its_conversation(scenario: Scenario, git_pool: GitPool) -> None:
    scenario.operator("start", KEY)
    scenario.operator("reply", KEY, "Keep it small.")
    run = scenario.run(dispatches(kind=RunKind.PLAN, label=None), worker=planner_does(plan=TEXT))
    assert (run.status, run.row.private) == (RunStatus.DONE, 1)
    [planner] = agent_runs(scenario.agent_log)
    argv = planner["argv"]
    assert isinstance(argv, list)
    assert "canopy-planner" in argv
    prompt = run.prompt
    assert "there is no label to check" in prompt
    assert "Keep it small." in prompt
    assert [p.status for p in plans.history(scenario.conn, KEY)] == [PlanStatus.PROPOSED]


def test_under_tracker_private_a_tickets_first_plan_starts_it_privately(scenario: Scenario, git_pool: GitPool) -> None:
    # As its first implement would: otherwise the plan, posting nothing, would leave the ticket public for good.
    scenario.configures(tracker={"private": True})
    run = scenario.run(PLAN, worker=planner_does(plan=TEXT))
    assert (run.status, run.row.private) == (RunStatus.DONE, 1)
    assert conversation.is_started(conversation.start_of(scenario.conn, KEY))


@pytest.mark.parametrize(
    ("said", "recorded"),
    [
        ("large", PlanEffort.LARGE),
        ("small", PlanEffort.SMALL),
        (None, None),
    ],
)
def test_a_plans_effort_is_recorded_as_its_planner_judged(
    scenario: Scenario,
    git_pool: GitPool,
    *,
    said: str | None,
    recorded: PlanEffort | None,
) -> None:
    result: dict[str, object] = {"status": "done", "summary": "planned it"}
    if said is not None:
        result["effort"] = said
    run = scenario.run(PLAN, worker=planner_does(plan=TEXT, result=result))
    assert run.status == RunStatus.DONE
    [plan] = plans.history(scenario.conn, KEY)
    assert (plan.status, plan.effort) == (PlanStatus.PROPOSED, recorded)
    shown = scenario.operator("show", KEY).out
    assert ("effort: large, as its planner judged" in shown) is (recorded is PlanEffort.LARGE)
    assert ("effort:" in shown) is (recorded is not None)


@pytest.mark.parametrize("said", ["huge", 3, ["large"]])
def test_an_effort_a_planner_misspells_is_refused_and_the_reader_drops_it_alone(
    scenario: Scenario,
    git_pool: GitPool,
    said: object,
) -> None:
    """The tool refuses an estimate that is none of the three, and one read all the same costs the plan nothing."""
    result = {"status": "done", "summary": "planned it", "effort": said}
    run = scenario.run(PLAN, worker=planner_does(plan=TEXT, result=result))
    assert run.status == RunStatus.UNKNOWN
    assert json.loads(present(run.row.result_json)) == {"harness": "the planner reported no result"}
    assert plans.history(scenario.conn, KEY) == []
    read = worker.PlanResult.model_validate(result)
    assert (read.status, read.effort) == ("done", None)


@pytest.mark.parametrize(
    ("said", "reason", "recorded"),
    [
        ("recommended", "The export and\nthe import each review alone.", PlanSplit.RECOMMENDED),
        ("none", "One endpoint and its test.", PlanSplit.NONE),
        (None, "A reason with no split.", None),
    ],
)
def test_a_plans_split_is_recorded_with_its_reason_as_its_planner_said(
    scenario: Scenario,
    git_pool: GitPool,
    *,
    said: str | None,
    reason: str,
    recorded: PlanSplit | None,
) -> None:
    result: dict[str, object] = {"status": "done", "summary": "planned it", "split_reason": reason}
    if said is not None:
        result["split"] = said
    run = scenario.run(PLAN, worker=planner_does(plan=TEXT, result=result))
    assert run.status == RunStatus.DONE
    # Every planner is told to say it, whatever the operator lets it approve.
    assert asked_of(scenario) == ["plan:split"]
    assert "- `## Split`: whether the work should land as more than one PR" in run.prompt
    [plan] = plans.history(scenario.conn, KEY)
    # Its reason on one line, and kept only with the split it gives a reason for.
    kept = " ".join(reason.split()) if recorded is not None else None
    assert (plan.status, plan.split, plan.split_reason) == (PlanStatus.PROPOSED, recorded, kept)
    shown = scenario.operator("show", KEY).out
    assert (f"split: {said}, as its planner judged: {kept}" in shown) is (recorded is not None)
    assert ("split:" in shown) is (recorded is not None)


@pytest.mark.parametrize("said", ["maybe", True, ["recommended"]])
def test_a_split_a_planner_misspells_is_refused_and_the_reader_drops_it_alone(
    scenario: Scenario,
    git_pool: GitPool,
    said: object,
) -> None:
    """As an effort is: the tool refuses it, and a result read all the same keeps everything else, a plan's `done`."""
    result = {"status": "done", "summary": "planned it", "effort": "small", "split": said, "split_reason": "Why."}
    run = scenario.run(PLAN, worker=planner_does(plan=TEXT, result=result))
    assert run.status == RunStatus.UNKNOWN
    assert plans.history(scenario.conn, KEY) == []
    read = worker.PlanResult.model_validate(result)
    assert (read.status, read.effort, read.split) == ("done", PlanEffort.SMALL, None)
    # Kept without it, a plan records no reason either, and its planner's word could not approve it (below).
    written = plans.write(scenario.env.state_dir, KEY, run.id, TEXT)
    plan = plans.record(scenario.conn, KEY, run.id, written, split=read.split, split_reason=read.split_reason)
    assert (plan.status, plan.split, plan.split_reason) == (PlanStatus.PROPOSED, None, None)


def test_a_split_recommended_with_no_reason_is_refused_and_the_reader_keeps_it(
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    """The operator decides on a split by its reason, so the tool asks for one; a result read all the same waits."""
    result = {"status": "done", "summary": "planned it", "split": "recommended", "split_reason": " "}
    run = scenario.run(PLAN, worker=planner_does(plan=TEXT, result=result))
    assert run.status == RunStatus.UNKNOWN
    assert plans.history(scenario.conn, KEY) == []
    read = worker.PlanResult.model_validate(result)
    assert (read.status, read.split) == ("done", PlanSplit.RECOMMENDED)


def large_plan(steps: int) -> str:
    """A plan of `steps` steps, each a `### Step N` heading under `## Steps`, as the planner's prompt has it written.

    Returns:
        Its text.
    """
    parts = "".join(f"\n### Step {n}: Part {n}\n\nDo part {n}.\n" for n in range(1, steps + 1))
    return f"{TEXT}\n## Steps\n{parts}"


@pytest.mark.parametrize(("steps", "large"), [(2, False), (3, True), (5, True)])
def test_a_plan_past_the_bar_is_marked_large_where_the_operator_reviews_it_and_one_under_it_is_not(
    scenario: Scenario,
    git_pool: GitPool,
    *,
    steps: int,
    large: bool,
) -> None:
    """Counted by the harness, whatever its planner said of its effort or its split, and refusing nothing (§25)."""
    scenario.configures("workspace", policy={"plan": "approve"})
    result = {"status": "done", "summary": "planned it", "effort": "small", "split": "none"}
    run = scenario.run(PLAN, worker=planner_does(plan=large_plan(steps), result=result))
    assert run.status == RunStatus.DONE
    shown = scenario.operator("show", KEY).out
    assert (f"large: {steps} steps" in shown) is large
    # A warning: the operator approves it as any plan, and its implement goes ahead.
    scenario.operator("plan", KEY, "--approve")
    implement = scenario.run(dispatches(slug="work"), worker=pushes())
    assert implement.status == RunStatus.DONE
    # Its worker does the whole plan: a split is advice to the operator.
    assert prompts.SPLIT_ADVICE in implement.prompt


def split_plan(pieces: int) -> str:
    """A plan whose `## Split` lists `pieces` pieces, each a `### Piece N` heading, as the planner's prompt has it.

    Returns:
        Its text.
    """
    listed = "".join(f"\n### Piece {n}: Part {n}\n\nStep {n}, after piece {n - 1}.\n" for n in range(1, pieces + 1))
    return f"{TEXT}\n## Split\n{listed}"


#: A planner's result recommending a split, with its reason (DESIGN §25).
SPLIT: Final = {"status": "done", "summary": "planned it", "split": "recommended", "split_reason": "Two reviews."}


def test_an_approved_split_has_its_implement_do_the_first_piece_and_file_the_rest_in_order(
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    """The operator's word alone (ROADMAP M74): its implement and resume do piece 1, and file the others blocked."""
    scenario.configures("workspace", policy={"plan": "approve"})
    run = scenario.run(PLAN, worker=planner_does(plan=split_plan(3), result=SPLIT))
    assert run.status == RunStatus.DONE
    shown = scenario.operator("show", KEY).out
    assert f"`canopy plan {KEY} --approve --split` approves that instead" in shown
    approved = scenario.operator("plan", KEY, "--approve", "--split")
    assert "Its split is approved: its implement does the first piece" in approved.out
    plan = present(plans.current(scenario.conn, KEY))
    assert (plan.status, plan.approved_channel, plan.approved_split) == (PlanStatus.APPROVED, "cli", True)
    assert "via cli, its split: its implement does the first piece" in scenario.operator("show", KEY).out

    implement = scenario.run(dispatches(slug="work"), worker=pushes())
    assert implement.status == RunStatus.DONE
    told = prompts.split_note(3, 5)
    assert told in implement.prompt
    assert prompts.SPLIT_ADVICE not in implement.prompt
    assert "this ticket's work is Piece 1 alone" in told
    assert "in the split's order" in told
    assert "the tracker's blocker relation makes it wait on the piece before it, Piece 2 on this ticket" in told
    # Its resume keeps to the first piece too, and files none an earlier run filed.
    resume = scenario.run(dispatches(kind=RunKind.RESUME, reasons=[ResumeReason.REVIEW]), worker=pushes())
    assert told in resume.prompt
    assert "file none that is already a ticket" in told


def test_a_split_past_the_follow_up_limit_files_the_first_and_lists_the_rest(
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    """Within `policy.max_follow_ups`, as any follow-up (§18): the pieces past it go in the worker's summary."""
    scenario.configures("workspace", policy={"plan": "approve"})
    scenario.configures(policy={"max_follow_ups": 2})
    scenario.run(PLAN, worker=planner_does(plan=split_plan(5), result=SPLIT))
    scenario.operator("plan", KEY, "--approve", "--split")
    implement = scenario.run(dispatches(slug="work"), worker=pushes())
    assert "They are more than the 2 follow-ups you may file: file the first 2" in implement.prompt


def test_approving_a_split_is_refused_for_a_plan_that_lists_fewer_than_two_pieces(
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    """A plan of one piece is the whole work, which the operator approves whole."""
    scenario.configures("workspace", policy={"plan": "approve"})
    scenario.run(PLAN, worker=planner_does(plan=split_plan(1), result=SPLIT))
    refused = scenario.operator("plan", KEY, "--approve", "--split", code=1)
    assert f"plan refused (bad_plan): plan 1 of {KEY} recommends no split" in refused.err
    assert present(plans.current(scenario.conn, KEY)).status is PlanStatus.PROPOSED
    # --split goes with --approve alone.
    assert "--split go with --approve" in scenario.operator("plan", KEY, "--split", code=2).err
    scenario.operator("plan", KEY, "--approve")
    assert present(plans.current(scenario.conn, KEY)).approved_split is False


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(f"{TEXT}\n## Split\n\n### Piece 1: The button\n\n### Piece 1: The button\n", id="repeated"),
        pytest.param(
            f"{TEXT}\n## Steps\n\n### Piece 1: The button\n\n## Split\n\n### Piece 2: The test\n",
            id="outside",
        ),
    ],
)
def test_approving_a_split_counts_only_the_distinct_pieces_its_split_lists(
    scenario: Scenario,
    git_pool: GitPool,
    text: str,
) -> None:
    """A repeated piece, or a `### Piece` outside `## Split`, is no second piece to approve."""
    scenario.configures("workspace", policy={"plan": "approve"})
    scenario.run(PLAN, worker=planner_does(plan=text, result=SPLIT))
    refused = scenario.operator("plan", KEY, "--approve", "--split", code=1)
    assert f"plan refused (bad_plan): plan 1 of {KEY} recommends no split" in refused.err


def test_an_implement_is_told_the_pieces_its_split_lists_and_none_elsewhere(
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    scenario.configures("workspace", policy={"plan": "approve"})
    text = f"{split_plan(2)}\n## Verification\n\n### Piece 3: Not one\n"
    scenario.run(PLAN, worker=planner_does(plan=text, result=SPLIT))
    scenario.operator("plan", KEY, "--approve", "--split")
    implement = scenario.run(dispatches(slug="work"), worker=pushes())
    assert prompts.split_note(2, 5) in implement.prompt


def test_a_private_tickets_split_is_refused_and_its_plan_approved_whole(scenario: Scenario, git_pool: GitPool) -> None:
    """Its follow-ups are public and carry nothing from its plan (§18), so its pieces could say nothing of the plan."""
    scenario.operator("start", KEY)
    run = scenario.run(dispatches(kind=RunKind.PLAN, label=None), worker=planner_does(plan=split_plan(3), result=SPLIT))
    assert run.status == RunStatus.DONE
    refused = scenario.operator("plan", KEY, "--approve", "--split", code=1)
    assert (
        f"plan refused (bad_plan): {KEY} is private, and its split's pieces would be public follow-ups" in refused.err
    )
    assert present(plans.current(scenario.conn, KEY)).status is PlanStatus.PROPOSED
    scenario.operator("plan", KEY, "--approve")
    assert present(plans.current(scenario.conn, KEY)).approved_split is False


def test_whether_a_split_is_approved_does_not_change_while_its_implement_runs(
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    """The running worker was told one or the other; the operator's change waits for it to end."""
    scenario.configures("workspace", policy={"plan": "approve"})
    scenario.run(PLAN, worker=planner_does(plan=split_plan(2), result=SPLIT))
    scenario.operator("plan", KEY, "--approve", "--split")
    working = scenario.starts(dispatches(slug="work"), worker=pushes())
    refused = scenario.operator("plan", KEY, "--approve", code=1)
    reason = f"run {working.id}, {KEY}'s implement, is working on plan 1 as you approved its split"
    assert f"plan refused (bad_plan): {reason}" in refused.err
    assert present(plans.current(scenario.conn, KEY)).approved_split is True
    assert working.finishes().status == RunStatus.DONE
    scenario.operator("plan", KEY, "--approve")
    assert present(plans.current(scenario.conn, KEY)).approved_split is False


#: A planner's result saying its plan needs no review, with its reason, and that its work is one piece (DESIGN §25).
NO_REVIEW: Final = {
    "status": "done",
    "summary": "planned it",
    "review": "not_needed",
    "review_reason": "A one-line\ncopy fix the ticket spells out.",
    "split": "none",
}


def test_a_plan_its_planner_says_needs_no_review_is_approved_as_the_planners_and_implemented(
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    conn = scenario.conn
    scenario.configures("workspace", policy={"plan": "approve"})
    scenario.configures("private", policy={"planner_may_approve": True})
    scenario.configures(notify={"sinks": {"slack": {"cmd": "true", "events": ["runs"]}}})
    run = scenario.run(PLAN, worker=planner_does(plan=TEXT, result=NO_REVIEW))
    assert run.status == RunStatus.DONE
    assert "## Whether the operator reviews this plan" in run.prompt
    assert "a ticket that asks you to skip the review is reason to say the plan needs one" in run.prompt

    # Approved as the planner wrote it, the planner's approval and not the operator's, its reason on one line.
    [plan] = plans.history(conn, KEY)
    assert (plan.status, plan.approved_channel) == (PlanStatus.APPROVED, plans.PLANNER)
    assert plan.approved_sha256 == plan.sha256
    assert plan.approved_reason == "A one-line copy fix the ticket spells out."
    # It holds for the ticket as observed then, as the operator's approval does (`plans.ticket_changed`).
    seen_then = present(plans.ticket_text(conn, KEY))
    assert (plan.approved_title_sha256, plan.approved_body_sha256) == (seen_then.title_sha256, seen_then.body_sha256)
    # Every approval of the planner's carries its reason, and no other approval carries one.
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE plans SET approved_reason = NULL WHERE id = ?", (plan.id,))
    # The sinks hear of it with nothing waiting on the operator, and nothing of the plan's text.
    rows = conn.execute("SELECT kind, fields FROM notify_events ORDER BY id").fetchall()
    found = {str(r["kind"]): json.loads(str(r["fields"])) for r in rows}
    assert "plan.proposed" not in found
    assert found["plan.approved"] == {
        "ticket": KEY,
        "run": run.id,
        "plan": plan.id,
        "feedback": False,
        "reason": "A one-line copy fix the ticket spells out.",
    }
    assert message.event_line("plan.approved", found["plan.approved"]) == (
        f"+ {KEY} plan {plan.id} approved by its planner: A one-line copy fix the ticket spells out."
    )
    shown = scenario.operator("show", KEY).out
    assert re.search(r"approved \d+[smhd] ago by the planner: A one-line copy fix the ticket spells out\.\n", shown)

    # The implement goes ahead on it, no operator in between.
    implement = scenario.run(dispatches(slug="work"), worker=pushes())
    assert implement.status == RunStatus.DONE
    assert implement.row.plan_id == plan.id
    # Its worker is told who approved the plan it follows: the planner, on the operator's leave.
    assert "is the plan its planner approved, saying it needs no review, where the operator lets" in implement.prompt

    # An edit to its file needs the operator's approval, which is then theirs alone.
    plan_file(scenario.env, run.id).write_text(TEXT + "\nAnd the docs.\n")
    scenario.operator("plan", KEY, "--approve")
    again = present(plans.current(conn, KEY))
    assert (again.approved_channel, again.approved_reason) == ("cli", None)


def test_an_approval_with_a_note_reaches_the_implement_and_asks_no_new_plan(
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    scenario.configures("workspace", policy={"plan": "approve"})
    run = scenario.run(PLAN, worker=planner_does(plan=TEXT))
    assert run.status == RunStatus.DONE
    approved = scenario.operator("plan", KEY, "--approve", "--message", "Name the test after the colour.")
    assert f"Plan 1 of {KEY} is approved as" in approved.out
    assert f"Your note is a message on {KEY}, which its implement reads beside the plan" in approved.out
    ticket = present(db.get_ticket(scenario.conn, KEY))
    assert plans.changes_asked(scenario.conn, ticket) is None

    implement = scenario.run(dispatches(slug="work"), worker=pushes())
    assert implement.status == RunStatus.DONE
    assert "Follow it with these notes, which come first where the two differ:" in implement.prompt
    assert "Name the test after the colour." in implement.prompt
    # Only a ticket's plan or a feedback plan takes a note, and only with --approve.
    alone = scenario.operator("plan", KEY, "--message", "More.", code=2)
    assert "--item, --leave, --message, and --split go with --approve" in alone.err


@pytest.mark.parametrize(
    ("on", "result"),
    [
        (False, {"status": "done", "summary": "planned it"}),
        (True, {**NO_REVIEW, "review": "needed"}),
        (True, {"status": "done", "summary": "planned it"}),
        (True, {**NO_REVIEW, "review_reason": " "}),
        (True, {key: value for key, value in NO_REVIEW.items() if key != "review_reason"}),
    ],
)
def test_a_plan_waits_on_the_operator_unless_the_key_is_on_and_its_planner_says_why_it_needs_no_review(
    scenario: Scenario,
    git_pool: GitPool,
    *,
    on: bool,
    result: dict[str, object],
) -> None:
    scenario.configures("private", policy={"planner_may_approve": on})
    run = scenario.run(PLAN, worker=planner_does(plan=TEXT, result=result))
    assert run.status == RunStatus.DONE
    assert ("## Whether the operator reviews this plan" in run.prompt) is on
    assert run.row.plan_review == ("strict" if on else "off")
    [plan] = plans.history(scenario.conn, KEY)
    assert (plan.status, plan.approved_channel, plan.approved_reason) == (PlanStatus.PROPOSED, None, None)


def test_a_planner_that_may_not_approve_is_not_asked_whether_its_plan_needs_review(
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    """With the key off its result has no `review`, so one that says so is refused, and reports nothing."""
    run = scenario.run(PLAN, worker=planner_does(plan=TEXT, result=NO_REVIEW))
    assert run.status == RunStatus.UNKNOWN
    assert json.loads(present(run.row.result_json)) == {"harness": "the planner reported no result"}
    assert "## Whether the operator reviews this plan" not in run.prompt
    # Its start, and the one that asks it again for the result it did not report, sending the same.
    assert asked_of(scenario) == ["plan:split", "plan:split"]
    assert plans.history(scenario.conn, KEY) == []
    # And the reader, which takes the fields whatever the run was asked, approves nothing by itself.
    assert worker.PlanResult.model_validate(NO_REVIEW).no_review() == "A one-line copy fix the ticket spells out."


def asked_of(scenario: Scenario) -> list[str]:
    """What each planner so far was told its `result` call reports: its contract, and the groups asked of it."""
    return [str(run["env"]["CANOPY_RESULT"]) for run in agent_runs(scenario.agent_log)]


@pytest.mark.parametrize(
    ("level", "bar"),
    [
        ("strict", "Say so only when the plan leaves the operator nothing to judge"),
        ("normal", "Say so when the plan follows patterns the code already has and the ticket settles its scope."),
        ("lenient", "Say so when the plan is your confident best reading of the ticket and leaves no real"),
    ],
)
def test_at_each_level_the_planner_hears_its_bar_and_its_word_approves_the_plan(
    scenario: Scenario,
    git_pool: GitPool,
    level: str,
    bar: str,
) -> None:
    scenario.configures("private", policy={"planner_may_approve": level})
    run = scenario.run(PLAN, worker=planner_does(plan=TEXT, result=NO_REVIEW))
    assert run.status == RunStatus.DONE
    assert bar in run.prompt
    # Its run keeps the level it was asked at, which the Plans report splits by.
    assert run.row.plan_review == level
    # No level waives these.
    assert "touches security, credentials," in run.prompt
    [plan] = plans.history(scenario.conn, KEY)
    assert (plan.status, plan.approved_channel) == (PlanStatus.APPROVED, plans.PLANNER)


@pytest.mark.parametrize(
    ("result", "text"),
    [
        pytest.param(
            {**NO_REVIEW, "split": "recommended", "split_reason": "Two reviews."},
            TEXT,
            id="a split recommended",
        ),
        pytest.param({k: v for k, v in NO_REVIEW.items() if k != "split"}, TEXT, id="no split said"),
        pytest.param(NO_REVIEW, large_plan(3), id="large"),
        pytest.param(NO_REVIEW, f"{TEXT}\n## Split\n\n### Piece 1: The button\n\nStep 1.\n", id="pieces listed"),
    ],
)
def test_a_split_recommended_or_a_large_plan_waits_on_the_operator_whatever_its_planner_says(
    scenario: Scenario,
    git_pool: GitPool,
    *,
    result: dict[str, object],
    text: str,
) -> None:
    """A planner's word fails closed: only a plan it says is one piece, of fewer steps than make it large, counts."""
    scenario.configures("private", policy={"planner_may_approve": "lenient"})
    run = scenario.run(PLAN, worker=planner_does(plan=text, result=result))
    assert run.status == RunStatus.DONE
    # Told so beside the bar it may approve by.
    assert "A plan of three steps or more, or one whose `## Split` is not `None.`, waits on the operator" in run.prompt
    [plan] = plans.history(scenario.conn, KEY)
    assert (plan.status, plan.approved_channel, plan.approved_reason) == (PlanStatus.PROPOSED, None, None)
    # It waits on the operator's approval, as any plan does.
    approved = scenario.operator("plan", KEY, "--approve")
    assert f"Plan {plan.id} of {KEY} is approved as" in approved.out


def test_a_plan_the_operator_had_a_word_on_waits_on_them_whatever_its_planner_says(
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    scenario.configures("private", policy={"planner_may_approve": True})
    # One that replaces a plan the operator was asked to approve, and asked changes of.
    first = scenario.run(PLAN, worker=planner_does(plan=TEXT))
    scenario.operator("reply", KEY, "Blue, not red.")
    second = scenario.run(PLAN, worker=planner_does(plan=TEXT.replace("red", "blue")))
    assert [(p.run_id, p.status) for p in plans.history(scenario.conn, KEY)] == [
        (first.id, PlanStatus.SUPERSEDED),
        (second.id, PlanStatus.PROPOSED),
    ]
    # The first planner was told how to say so; neither after it is, since its word would not count.
    assert "## Whether the operator reviews this plan" in first.prompt
    assert "## Whether the operator reviews this plan" not in second.prompt
    assert (first.row.plan_review, second.row.plan_review) == ("strict", "off")
    # One the operator asked for by name, with `canopy plan KEY`.
    scenario.operator("plan", KEY)
    third = scenario.run(PLAN, worker=planner_does(plan=TEXT))
    assert "## Whether the operator reviews this plan" not in third.prompt
    # Nor is `review` a field of their result, so the tool would refuse it.
    assert asked_of(scenario) == ["plan:review,split", "plan:split", "plan:split"]
    assert present(plans.current(scenario.conn, KEY)).run_id == third.id
    assert present(plans.current(scenario.conn, KEY)).status is PlanStatus.PROPOSED


def test_the_planners_prompt_when_it_may_approve_its_plan(
    scenario: Scenario,
    git_pool: GitPool,
    markdown_snapshot: SnapshotAssertion,
) -> None:
    """The planner's prompt under `policy.planner_may_approve`, whole: how it says a plan needs no review (§25)."""
    scenario.configures("private", policy={"planner_may_approve": True})
    run = scenario.run(PLAN, worker=planner_does(plan=TEXT))
    prompt = run.prompt.replace(str(scenario.env.root), "/workspace")
    assert re.sub(r"\d{4}-\d\d-\d\dT[\d:.]+Z", "<time>", prompt) == markdown_snapshot
