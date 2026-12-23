"""One-off tasks (DESIGN §36, ROADMAP M61): submitted by the operator, started by a tick, run in a slot, replied to."""

import io
import json
import os
import sqlite3
import sys
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Final, override
from unittest import mock

import pytest
from syrupy.assertion import SnapshotAssertion

from canopy.cli.main import main
from canopy.core import (
    cards,
    checklist_answers,
    checklists,
    config,
    conversation,
    db,
    prompts,
    records,
    run_inbox,
    run_models,
    spend,
    sql,
)
from canopy.core.context import Context
from canopy.core.items import Item
from canopy.core.vocab import Decider, ItemAnswer, RunStatus
from canopy.infra import logs, procs
from canopy.loop import attention
from canopy.notify import message
from canopy.runs import ending, reconcile, task_run, task_starts, task_tickets, tasks, tidy
from tests.canopy.helpers import (
    AS_AN_AGENT,
    DEAD_PID,
    EDITORS_TERMINAL,
    KEY,
    PRINTS_ENV,
    InlineRunner,
    agent_runs,
    calls,
    checklists_dir,
    commit_and_push,
    has_deadline,
    in_run,
    in_tick,
    inline_context,
    json_block,
    listed,
    messages,
    model_list,
    operator,
    pool_statuses,
    present,
    private_worker_does,
    running_run,
    saw,
    told,
    tools_of,
    trailers_on,
    untimed,
    waits,
    with_events,
    with_rebase,
)
from tests.canopy.scenario_helpers import Scenario
from tests.conftest import CanopyEnv, GitPool, git

#: The branch task 1 works on, under the test operator's `agent/` prefix.
BRANCH: Final = "agent/task/1"
TEXT: Final = "Find out why the build is slow, and push a fix if one is small."
DONE: Final[dict[str, object]] = {"status": "done", "summary": "found it", "branch": BRANCH, "prs": []}
#: The task's repository's checklist, of two items, as the operator writes it (DESIGN §42).
CHECKLIST: Final = (
    "## general-types\npaths: src/\n\nA parameter takes the most general type its body needs.\n\n"
    "## newspaper\n\nPublic names first.\n"
)
#: What the fake worker runs to show the list it was handed, where canopy's `pre-push` reads it.
SHOW_LIST: Final = ["sh", "-c", f'cat "${cards.ANSWERS_ENV}/{checklists.DIR}/repo{checklists.SUFFIX}"']
#: What a task's run writes nothing to: every table a ticket's work is recorded in.
TICKETS_WORK: Final = (
    sql.select("count(*)").from_("tickets"),
    sql.select("count(*)").from_("runs"),
    sql.select("count(*)").from_("run_slots"),
    sql.select("count(*)").from_("ticket_units"),
    sql.select("count(*)").from_("messages").where("subject_kind != 'task'"),
    sql.select("count(*)").from_("messages").where("run_id IS NOT NULL"),
    sql.select("count(*)").from_("starts"),
    sql.select("count(*)").from_("follow_ups"),
    sql.select("count(*)").from_("decisions").where("ticket_key IS NOT NULL"),
)


@dataclass
class DeadOnSpawn(InlineRunner):
    """Starts nothing, as `InlineRunner` does, and reports a pid no process has: a `_task` that died at once."""

    @override
    def spawn(self, args: Sequence[str], *, cwd: Path, log_path: Path) -> int:
        super().spawn(args, cwd=cwd, log_path=log_path)
        return DEAD_PID


@pytest.fixture
def inline(canopy_env: CanopyEnv, git_pool: GitPool) -> Context:
    """The workspace's context over real git slots, whose runner starts no detached process: a test runs `_task`."""
    assert git_pool.slots
    return inline_context(canopy_env)


def submit(text: str = TEXT, *args: str, code: int = 0) -> None:
    assert operator("task", "submit", text, *args) == code


def start(ctx: Context) -> list[task_starts.Started]:
    """Start the queued tasks as a live tick does, in a tick of its own."""
    with in_tick(ctx.conn) as tick_id:
        return task_starts.start_queued(ctx, tick_id, logs.for_tick(tick_id))


def run_task(ctx: Context, run_id: int) -> records.TaskRun:
    """Do task run `run_id` in this process, as its detached `canopy _task` would, and return it closed."""
    assert main(["_task", str(run_id)], runner=InlineRunner()) == 0
    return present(tasks.get_run(ctx.conn, run_id))


def every_run(conn: sqlite3.Connection) -> list[records.TaskRun]:
    return records.fetch_all(conn, records.TaskRun, sql.select("*").from_("task_runs").order_by("id"))


def wait_for_task_run(conn: sqlite3.Connection, run_id: int, timeout: float = 30) -> records.TaskRun:
    """Wait for a detached task run to close its row."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        run = present(tasks.get_run(conn, run_id))
        if run.status is not RunStatus.RUNNING:
            return run
        time.sleep(0.05)
    raise AssertionError(f"task run {run_id} still running after {timeout}s")


# Submitting


@pytest.mark.usefixtures("canopy_env")
def test_a_task_is_submitted_queued_and_listed(capsys: pytest.CaptureFixture[str], conn: sqlite3.Connection) -> None:
    submit(TEXT, "--project", "PROJ")
    [task] = tasks.every(conn)
    assert (task.text, task.repo, task.project, task.channel, task.stopped_at) == (TEXT, "repo", "PROJ", "cli", None)
    assert tasks.queued(conn) == [task]
    assert "Submitted task:1, to run in repo on agent/task/1; the next tick starts it." in capsys.readouterr().out
    assert operator("task", "list") == 0
    assert "task:1  queued  repo" in capsys.readouterr().out


@pytest.mark.usefixtures("canopy_env")
def test_a_dash_reads_the_text_from_stdin(conn: sqlite3.Connection) -> None:
    with mock.patch.object(sys, "stdin", io.StringIO("Plan the tickets for the new importer.\n")):
        submit("-")
    assert [t.text for t in tasks.every(conn)] == ["Plan the tickets for the new importer."]


@pytest.mark.usefixtures("canopy_env")
@pytest.mark.parametrize("args", [["-"], []], ids=["a dash", "no text"])
def test_a_reply_reads_its_text_from_stdin_with_a_dash_or_none(conn: sqlite3.Connection, args: Iterable[str]) -> None:
    submit()
    with mock.patch.object(sys, "stdin", io.StringIO("Cache the dependencies.\n")):
        assert operator("reply", "task:1", *args) == 0
    replies = records.select(records.Message).where("subject_kind = 'task' AND kind = 'reply'").all(conn)
    assert [m.body for m in replies] == ["Cache the dependencies."]


@pytest.mark.usefixtures("canopy_env")
@pytest.mark.parametrize(
    ("args", "said"),
    [
        (("   ",), "task submit refused (bad_body): the task's text is empty"),
        (("x" * (tasks.MAX_TEXT + 1),), "task submit refused (bad_body)"),
        (("look", "--repo", "web"), "task submit refused (unknown_repo): 'web' is not a repository"),
        (("look", "--project", "a b"), "task submit refused (bad_project)"),
    ],
)
def test_a_submission_canopy_cannot_use_is_refused(
    capsys: pytest.CaptureFixture[str],
    conn: sqlite3.Connection,
    args: Iterable[str],
    said: str,
) -> None:
    submit(*args, code=1)
    assert said in capsys.readouterr().err
    assert tasks.every(conn) == []


@pytest.mark.parametrize("variable", ["CANOPY_RUN_ID", "CANOPY_TICK_ID"])
def test_a_submission_inside_a_run_or_a_tick_is_refused(
    capsys: pytest.CaptureFixture[str],
    ctx: Context,
    variable: str,
) -> None:
    with mock.patch.dict("os.environ", {variable: "7"}):
        assert main(["task", "submit", "push to main"]) == 1
        with pytest.raises(conversation.Refused, match="inside_run"):
            tasks.submit(ctx.conn, ctx.workspace, "push to main", repo=None, project=None, channel="cli")
    assert "task submit refused (inside_run)" in capsys.readouterr().err
    assert tasks.every(ctx.conn) == []


def test_a_workspace_file_may_lower_max_tasks_but_not_raise_it(canopy_env: CanopyEnv) -> None:
    canopy_env.configure(canopy_env.shared_file, {"capacity": {"max_tasks": 3}})
    assert config.load(canopy_env.root, canopy_env.user_file).capacity.max_tasks == 1
    canopy_env.configure(canopy_env.shared_file, {"capacity": {"max_tasks": 0}})
    assert config.load(canopy_env.root, canopy_env.user_file).capacity.max_tasks == 0


# Starting


def test_a_queued_task_starts_on_the_next_live_tick_and_not_a_dry_one(scenario: Scenario, git_pool: GitPool) -> None:
    submit()
    scenario.tick(dry_run=True)
    assert every_run(scenario.conn) == []
    with private_worker_does(*commit_and_push(BRANCH), result=DONE):
        # A ticket left to the overseer, so it runs, and plans around the task's slot.
        scenario.tick(*waits(KEY))
        [run] = every_run(scenario.conn)
        run = wait_for_task_run(scenario.conn, run.id)
    assert (run.status, run.branch, run.head) == (RunStatus.DONE, BRANCH, git_pool.remote_head(BRANCH))
    # The overseer planned around the slot the task's run held, and saw nothing else of it.
    *_, overseer = [r for r in agent_runs(scenario.agent_log) if "canopy-overseer" in r["argv"]]
    block = json_block(overseer["argv"][-1])
    assert block["capacity"]["running"] == 1
    assert not [s for r in block["repositories"] for s in r["leased_slots"] if "task" in s["lease_holder"]]
    assert TEXT not in overseer["argv"][-1]


def test_a_task_waits_for_max_tasks_and_starts_once_a_slot_frees(inline: Context) -> None:
    submit("first")
    submit("second")
    [first] = start(inline)
    assert start(inline) == []
    assert [t.text for t in tasks.queued(inline.conn)] == ["second"]
    with private_worker_does(result={"status": "done", "summary": "nothing to change"}):
        run_task(inline, first.run_id)
    [second] = start(inline)
    assert second.task_id == 2


@pytest.mark.usefixtures("git_pool")
def test_a_task_waits_for_max_workers_counting_workers_and_starts_once_one_ends(canopy_env: CanopyEnv) -> None:
    canopy_env.configure(canopy_env.user_file, {"capacity": {"max_workers": 1}})
    ctx = inline_context(canopy_env)
    worker = running_run(ctx, "PROJ-1")
    submit()
    assert start(ctx) == []
    db.finish_run(ctx.conn, "runs", worker, RunStatus.DONE, "{}")
    assert [s.task_id for s in start(ctx)] == [1]


def test_a_task_stopped_before_its_tick_never_starts(capsys: pytest.CaptureFixture[str], inline: Context) -> None:
    submit()
    assert operator("stop", "task:1") == 0
    assert "task:1 is stopped; it had not started, and nothing starts it now." in capsys.readouterr().out
    assert start(inline) == []
    [task] = tasks.every(inline.conn)
    assert task.stopped_at is not None
    assert operator("show", "task:1") == 0
    assert "task:1: stopped, in repo" in capsys.readouterr().out


# The run


def test_the_worker_is_the_private_one_and_its_prompt_carries_the_text(inline: Context, agent_log: Path) -> None:
    submit()
    [started] = start(inline)
    before = time.time()
    with private_worker_does(result=DONE):
        run_task(inline, started.run_id)
    after = time.time()
    [worker] = agent_runs(agent_log)
    assert worker["argv"][:3] == ["run", "--agent", "canopy-worker-private"]
    # CANOPY_DEADLINE: the moment its timeout fires, for the clock in the snapshot (DESIGN §33).
    assert has_deadline(worker, inline.config.runtime.worker_timeout_minutes, before=before, after=after)
    prompt = told(worker)
    assert TEXT in prompt
    assert f"your branch is `{BRANCH}`" in prompt
    assert "Push only to your branch" in prompt
    assert worker["env"]["CANOPY_RUN_ID"] == f"task-{started.run_id}"
    assert "`Co-authored-by: canopy worker <noreply@canopy.invalid>`" in prompt


def test_a_tasks_worker_runs_with_no_prompt_and_none_of_the_operators_editor_or_terminal(
    inline: Context,
    agent_log: Path,
) -> None:
    submit()
    [started] = start(inline)
    with mock.patch.dict(os.environ, EDITORS_TERMINAL), private_worker_does(PRINTS_ENV, result=DONE):
        run_task(inline, started.run_id)
    [worker] = agent_runs(agent_log)
    [printed] = worker["commands"]
    assert saw(printed["stdout"]) == AS_AN_AGENT


def test_two_tasks_in_one_project_share_their_workers_body_and_are_sent_only_their_own(
    inline: Context,
    agent_log: Path,
) -> None:
    for text in (TEXT, "Find the flaky test."):
        submit(text, "--project", "PROJ")
        [started] = start(inline)
        with private_worker_does(result=DONE):
            run_task(inline, started.run_id)
    first, second = agent_runs(agent_log)
    # One snapshot, whose definition holds the instructions: each worker is sent only its own run (DESIGN §13).
    assert first["env"]["OPENCODE_CONFIG_DIR"] == second["env"]["OPENCODE_CONFIG_DIR"]
    for worker, text in ((first, TEXT), (second, "Find the flaky test.")):
        assert worker["argv"][-1].startswith("## Run\n\nYou are working on task ")
        assert text in worker["argv"][-1]
        assert "## Obligations" in told(worker)
        assert "## Obligations" not in worker["argv"][-1]


def test_the_commit_trailer_names_the_private_workers_chosen_model(
    canopy_env: CanopyEnv,
    agent_log: Path,
    git_pool: GitPool,
    opencode_state: Path,
) -> None:
    """A task's run is the private worker's, on the model `runtime.models.worker` chooses (DESIGN §13).

    git adds the trailer that names it to the task's commits (TRUST_MODEL T5).
    """
    listed(opencode_state, "provider/model-a")
    canopy_env.configure(canopy_env.user_file, {"runtime": {"models": {"worker": "provider/model-a"}}})
    ctx = inline_context(canopy_env)
    submit()
    [started] = start(ctx)
    with private_worker_does(*commit_and_push(BRANCH, "task 1: the fix"), result=DONE):
        run = run_task(ctx, started.run_id)
    [worker] = agent_runs(agent_log)
    trailer = "Co-authored-by: provider/model-a (canopy worker) <noreply@canopy.invalid>"
    assert f"`{trailer}`" in told(worker)
    assert trailers_on(git_pool.origin, BRANCH) == [[trailer]]
    assert run.status == RunStatus.DONE
    # The run records the model it asked for, as a worker run does.
    assert run.model == "provider/model-a"
    assert "harness" not in json.loads(present(run.result_json))


@pytest.mark.parametrize(
    ("state", "guard", "why"),
    [
        (
            {"models": ["provider/model-b"]},
            "model_missing",
            (
                "OpenCode does not list the model provider/model-a chosen in runtime.models, so a run on it would "
                "fail before its first call; nothing ran on another model. Choose a model it lists, or set up its "
                "provider"
            ),
        ),
        (
            {"exit": 1, "stderr": "Error: something broke\n"},
            "model_list_failed",
            (
                "could not look up the model provider/model-a chosen in runtime.models: {list}, the last of 3 "
                "attempts, which took N, N and N seconds. Nothing ran on another model; the work resumes once the "
                "list can be read"
            ),
        ),
    ],
    ids=["missing", "list-failed"],
)
def test_tasks_wait_while_the_private_workers_model_cannot_be_used(
    canopy_env: CanopyEnv,
    agent_log: Path,
    git_pool: GitPool,
    treehouse_state: Path,
    opencode_state: Path,
    state: dict[str, object],
    guard: str,
    why: str,
) -> None:
    """A task's run is looked up before it starts, as a worker's dispatch is, and never falls back (DESIGN §13).

    Every task waits, its slot unleased, and the tick raises the item about the workspace, since config chose the model.
    """
    del git_pool
    opencode_state.write_text(json.dumps(state))
    canopy_env.configure(canopy_env.user_file, {"runtime": {"models": {"worker": "provider/model-a"}}})
    ctx = inline_context(canopy_env)
    submit()
    with in_tick(ctx.conn, ends_ok=True) as tick_id:
        assert task_starts.start_queued(ctx, tick_id, logs.for_tick(tick_id)) == []
    raised = [
        (d.ticket_key, d.action, untimed(d.rationale), d.decider) for d in db.decisions_for_tick(ctx.conn, tick_id)
    ]
    why = why.replace("{list}", model_list(canopy_env.runtime)[1])
    assert raised == [(None, f"attention:{guard}", f"queued tasks wait: {why}", Decider.HARNESS)]
    assert every_run(ctx.conn) == []
    assert set(pool_statuses(treehouse_state)) == {"available"}
    assert [(i.ticket_key, i.reason) for i in attention.current(ctx.conn)] == [(None, guard)]
    # The overseer never records an item about no ticket, so it is not shown this one as its own.
    assert attention.for_overseer(ctx.conn) == []
    # Once the runtime lists the model, the task starts on it.
    listed(opencode_state, "provider/model-a")
    assert [s.task_id for s in start(ctx)] == [1]
    assert agent_runs(agent_log) == []


def test_a_pushed_branch_is_recorded_with_its_head_and_the_slot_returned(
    capsys: pytest.CaptureFixture[str],
    inline: Context,
    git_pool: GitPool,
    treehouse_state: Path,
) -> None:
    submit()
    [started] = start(inline)
    assert "leased" in pool_statuses(treehouse_state)
    with private_worker_does(*commit_and_push(BRANCH, "task 1: the fix"), result=DONE):
        run = run_task(inline, started.run_id)
    assert (run.status, run.head) == (RunStatus.DONE, git_pool.remote_head(BRANCH))
    assert set(pool_statuses(treehouse_state)) == {"available"}
    assert operator("show", "task:1") == 0
    out = capsys.readouterr().out
    assert f"run {run.id}  done" in out
    assert f"{BRANCH}  head {present(run.head)[:12]}" in out
    assert f"message 1, run {run.id}'s report" in out
    assert "    found it" in out


def test_a_task_run_s_models_and_tool_calls_are_recorded_as_it_ends(
    canopy_env: CanopyEnv,
    inline: Context,
    opencode_state: Path,
) -> None:
    """As every agent run's are (DESIGN §13), and counted under tasks by `canopy spend`."""
    opencode_state.write_text(json.dumps({"sessions": {"ses_t1": [["anthropic", "claude-x", 0.25]]}}))
    with_events(canopy_env, "canopy-worker-private")
    submit()
    [started] = start(inline)
    with private_worker_does(["echo", "read it"], result=DONE, session="ses_t1"):
        run = run_task(inline, started.run_id)
    assert run.session_id == "ses_t1"
    assert [(m.model, m.replies) for m in run_models.of_run(inline.conn, "task_runs", run.id)] == [
        ("anthropic/claude-x", 1),
    ]
    # Its `result` call is one of its tool calls.
    [reporting, *ran] = tools_of(inline.conn, "task_runs", run.id)
    assert reporting[:3] == ("canopy_run_result", 1, 0)
    assert ran == [("bash", 1, 0, len("read it\n"))]
    # And what its log and prompt held as it closed (DESIGN §26).
    [files] = records.select(records.RunFiles).where("run_table = 'task_runs' AND run_id = ?", run.id).all(inline.conn)
    prompt = Path(run.log_path).with_suffix(".prompt")
    # Run in this process, it wrote no log: its detached process's output is what fills one.
    assert (files.log_bytes, files.prompt_bytes) == (None, prompt.stat().st_size)
    assert present(files.prompt_bytes) > 0
    spent = spend.breakdown(inline.conn, datetime.now(UTC), 1, state_dir=inline.state_dir)
    assert [(m.model, m.runs, m.cost_usd) for m in spent.models if m.kind == "tasks"] == [
        ("anthropic/claude-x", 1, 0.25),
    ]
    assert [(t.tool, t.runs, t.calls) for t in spent.tools if t.kind == "tasks"] == [
        ("canopy_run_result", 1, 1),
        ("bash", 1, 1),
    ]


def test_a_task_run_keeps_its_workers_progress_but_never_a_question(
    capsys: pytest.CaptureFixture[str],
    canopy_env: CanopyEnv,
    inline: Context,
    agent_log: Path,
) -> None:
    """Its worker posts its progress through canopy's `status` tool, as a worker does, and asks nothing (DESIGN §41)."""
    with_events(canopy_env, "canopy-worker-private")
    progress = {"summary": "Timed the build; the cache is cold.", "now": "warming the cache", "next": ["push"]}
    question = {"ask": "Which cache?", "options": ["local", "remote"], "recommend": "B"}
    status = cards.tool_name()
    submit()
    [started] = start(inline)
    with private_worker_does(
        ["true"],
        result=DONE,
        tools=[calls(status, **progress), calls(status, **progress, question=question)],
    ):
        run = run_task(inline, started.run_id)
    # The server refused the question: the first update is recorded, and counted since are both calls, the command,
    # and the call that reported its result.
    [made] = [[(t["name"], t["error"]) for t in r["tools"]] for r in agent_runs(agent_log)]
    assert made == [(status, False), (status, True)]
    standing = cards.of(run)
    assert (standing.card, standing.calls_since, run.card_asked_at) == (cards.Card.model_validate(progress), 3, None)
    capsys.readouterr()
    assert operator("show", "task:1") == 0
    shown = capsys.readouterr().out
    assert "\n    last progress, updated " in shown
    assert "\n      now: warming the cache\n      next: push\n" in shown


@pytest.mark.parametrize("fetches", [True, False], ids=["fetched", "never-fetched"])
def test_a_reply_to_a_running_task_reaches_its_run_and_one_it_fetched_and_reported_on_queues_no_run(
    canopy_env: CanopyEnv,
    inline: Context,
    agent_log: Path,
    capsys: pytest.CaptureFixture[str],
    fetches: bool,  # noqa: FBT001  (a parameter)
) -> None:
    """A reply while the task's run runs reaches that run as a message to it, sent before its directory was made too."""
    with_events(canopy_env, "canopy-worker-private")
    submit()
    [started] = start(inline)
    capsys.readouterr()
    assert operator("reply", "task:1", "Time the warm build too.") == 0
    # Its directory is made as the run starts, so this one is written there then, and its agent not told of it now.
    assert capsys.readouterr().out.endswith(
        f"Its run {started.run_id} is still working; the first tick after it ends starts the next run.\n",
    )
    reads = [calls(run_inbox.tool_name())] if fetches else []
    with private_worker_does(["true"], result=DONE, tools=reads):
        run = run_task(inline, started.run_id)
    [ran] = agent_runs(agent_log)
    assert ran["env"][cards.ANSWERS_ENV] == str(task_starts.answers_dir(Path(run.log_path)))
    [message] = run_inbox.sent_to(inline.conn, "task_runs", run.id)
    assert (message.fetched_at is not None) is fetches
    if fetches:
        assert "> Time the warm build too." in ran["tools"][0]["text"]
    # One its run fetched and reported on is answered; one it never fetched asks for the task's next run.
    assert [t.id for t in tasks.queued(inline.conn)] == ([] if fetches else [1])


def test_a_reply_its_running_task_run_hears_of_says_so_and_the_tasks_show_lists_it(
    canopy_env: CanopyEnv,
    inline: Context,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Its agent is told of it, so it may answer it, and `show task:N` says whether it fetched it (DESIGN §44)."""
    with_events(canopy_env, "canopy-worker-private")
    submit()
    [started] = start(inline)
    [running] = tasks.runs_of(inline.conn, 1)
    cards.make_answers(task_starts.answers_dir(Path(running.log_path)))
    capsys.readouterr()
    assert operator("reply", "task:1", "Time the warm build too.") == 0
    [message] = run_inbox.sent_to(inline.conn, "task_runs", running.id)
    assert capsys.readouterr().out == (
        f"Recorded message {message.id} on task:1.\n"
        f"Its run {running.id} is still working, and its agent hears that the reply waits on its next tool call. If it "
        "reads it and then reports, that run has answered it; if not, the first tick after it ends starts the next "
        "run.\n"
    )
    assert operator("show", "task:1") == 0
    listed = (
        f"    your messages to it (1):\n      #{message.id}  sent {message.at}, %s\n        Time the warm build too.\n"
    )
    assert listed % "not fetched yet" in capsys.readouterr().out
    with private_worker_does(["true"], result=DONE, tools=[calls(run_inbox.tool_name())]):
        run = run_task(inline, started.run_id)
    [message] = run_inbox.sent_to(inline.conn, "task_runs", run.id)
    assert operator("show", "task:1") == 0
    assert listed % f"fetched {message.fetched_at}" in capsys.readouterr().out


def test_commits_the_worker_left_unpushed_are_pushed_once(inline: Context, git_pool: GitPool) -> None:
    submit()
    [started] = start(inline)
    commit = ["git", "commit", "--quiet", "--allow-empty", "-m", "task 1: not pushed"]
    with private_worker_does(commit, result=DONE):
        run = run_task(inline, started.run_id)
    assert run.status is RunStatus.DONE
    assert run.head is not None
    assert run.head == git_pool.remote_head(BRANCH)


def test_work_that_cannot_be_pushed_is_unpushed(inline: Context, git_pool: GitPool) -> None:
    submit()
    [started] = start(inline)
    git_pool.reject_pushes()
    commit = ["git", "commit", "--quiet", "--allow-empty", "-m", "task 1: refused"]
    with private_worker_does(commit, result=DONE):
        run = run_task(inline, started.run_id)
    assert run.status is RunStatus.UNPUSHED
    assert run.head is None
    assert "the push failed" in json.loads(present(run.result_json))["harness"]


def test_a_rewritten_branch_is_never_pushed_with_force_even_under_rebase(
    canopy_env: CanopyEnv,
    git_pool: GitPool,
    tmp_path: Path,
) -> None:
    with_rebase(canopy_env)
    ctx = inline_context(canopy_env)
    # The task's branch is on origin from an earlier run, a commit past main.
    earlier = tmp_path / "earlier"
    git("clone", "--quiet", str(git_pool.origin), str(earlier), cwd=tmp_path)
    git("commit", "--quiet", "--allow-empty", "-m", "earlier run", cwd=earlier)
    git("push", "--quiet", "origin", f"HEAD:refs/heads/{BRANCH}", cwd=earlier)
    pushed = git_pool.remote_head(BRANCH)
    submit()
    [started] = start(ctx)
    # The worker rewrites the branch: it drops the earlier commit for another on main, and leaves it to canopy to push.
    rewrite = [
        ["git", "reset", "--quiet", "--hard", "origin/main"],
        ["git", "commit", "--quiet", "--allow-empty", "-m", "rewritten"],
    ]
    with private_worker_does(*rewrite, result=DONE):
        run = run_task(ctx, started.run_id)
    assert run.status is RunStatus.UNPUSHED
    assert git_pool.remote_head(BRANCH) == pushed
    assert run.head == pushed


def test_a_branch_the_worker_pushed_with_force_is_named_in_its_note(
    canopy_env: CanopyEnv,
    git_pool: GitPool,
    tmp_path: Path,
) -> None:
    with_rebase(canopy_env)
    ctx = inline_context(canopy_env)
    earlier = tmp_path / "earlier"
    git("clone", "--quiet", str(git_pool.origin), str(earlier), cwd=tmp_path)
    git("commit", "--quiet", "--allow-empty", "-m", "earlier run", cwd=earlier)
    git("push", "--quiet", "origin", f"HEAD:refs/heads/{BRANCH}", cwd=earlier)
    pushed = present(git_pool.remote_head(BRANCH))
    submit()
    [started] = start(ctx)
    # The push `trust.rebase` lets the private worker's definition make, which a task's prompt forbids.
    forced = [
        ["git", "reset", "--quiet", "--hard", "origin/main"],
        ["git", "commit", "--quiet", "--allow-empty", "-m", "rewritten"],
        ["git", "push", "--quiet", "--force-with-lease", "origin", f"HEAD:refs/heads/{BRANCH}"],
    ]
    with private_worker_does(*forced, result=DONE):
        run = run_task(ctx, started.run_id)
    assert run.status is RunStatus.DONE
    assert run.head == git_pool.remote_head(BRANCH) != pushed
    note = json.loads(present(run.result_json))["harness"]
    assert note.startswith(f"{BRANCH} no longer holds {pushed[:12]}, its head when the run started: pushed with force")


def test_a_result_canopy_cannot_read_is_unknown(inline: Context) -> None:
    submit()
    [started] = start(inline)
    with private_worker_does(result={"status": "finished"}):
        run = run_task(inline, started.run_id)
    assert run.status is RunStatus.UNKNOWN


def test_no_row_a_task_writes_names_a_ticket(inline: Context) -> None:
    submit(TEXT, "--project", "PROJ")
    [started] = start(inline)
    with private_worker_does(*commit_and_push(BRANCH), result=DONE):
        run_task(inline, started.run_id)
    assert [sql.execute(inline.conn, query).fetchone()[0] for query in TICKETS_WORK] == [0] * len(TICKETS_WORK)


# The checklist (DESIGN §42)


@pytest.fixture
def checking(canopy_env: CanopyEnv, git_pool: GitPool) -> Context:
    """`inline`, made once `paths.checklists` is set, so a tick that starts a task reads the operator's lists."""
    assert git_pool.slots
    checklists_dir(canopy_env)
    return inline_context(canopy_env)


def test_a_task_hears_its_repositorys_checklist_and_its_answers_are_recorded_shown_and_counted(
    capsys: pytest.CaptureFixture[str],
    canopy_env: CanopyEnv,
    checking: Context,
    agent_log: Path,
) -> None:
    (checklists_dir(canopy_env) / "repo.md").write_text(CHECKLIST)
    submit()
    [started] = start(checking)
    held = {"answer": "held", "reason": "The helper\u202e stays where it is."}
    answered = {"repo": {"general-types": "fixed", "newspaper": held, "made-up": "pass"}}
    with private_worker_does(SHOW_LIST, result={**DONE, "checklist": answered}):
        run = run_task(checking, started.run_id)
    [worker] = agent_runs(agent_log)
    assert "The operator keeps a checklist for `repo`" in told(worker)
    # Where canopy's `pre-push` reads it, beside the run's log, gone with the run.
    [shown] = worker["commands"]
    assert shown["stdout"] == CHECKLIST
    assert worker["env"]["CANOPY_ANSWERS"] == str(task_starts.answers_dir(Path(run.log_path)))
    assert not task_starts.answers_dir(Path(run.log_path)).exists()
    # An answer to an item its list does not hold is dropped, and the run's result kept.
    assert run.status is RunStatus.DONE
    assert checklist_answers.of_run(checking.conn, run.id, table="task_runs") == [
        records.ChecklistAnswer(None, "repo", "general-types", ItemAnswer.FIXED, None, run.id),
        records.ChecklistAnswer(
            None,
            "repo",
            "newspaper",
            ItemAnswer.HELD,
            "The helper\u202e stays where it is.",
            run.id,
        ),
    ]
    assert checklist_answers.of_run(checking.conn, run.id) == []
    note = json.loads(present(run.result_json))["harness"]
    assert note == "checklist answers dropped: repo 'made-up': not an item of its list"
    capsys.readouterr()
    assert operator("show", "task:1") == 0
    # The reason is the worker's text: printed under its item, made printable as a message is.
    shown_task = capsys.readouterr().out
    assert (
        "\n    checklist:\n      repo  general-types  fixed\n      repo  newspaper  held\n        The helper  stays"
        in (shown_task)
    )
    # Counted with the worker runs' answers, by when the task's run started.
    assert operator("checklist", "--json") == 0
    counted = json.loads(capsys.readouterr().out)["items"]
    assert [(c["item"], c["reminded"], c["fixed"], c["held"]) for c in counted] == [
        ("general-types", 1, 1, 0),
        ("newspaper", 1, 0, 1),
    ]


def test_a_tasks_first_push_is_held_for_its_checklist_and_the_next_goes_through(
    canopy_env: CanopyEnv,
    checking: Context,
    git_pool: GitPool,
    agent_log: Path,
) -> None:
    (checklists_dir(canopy_env) / "repo.md").write_text(CHECKLIST)
    submit()
    [started] = start(checking)
    commit, push = commit_and_push(BRANCH, "task 1: the change")
    fix = ["sh", "-c", "echo fixed >fix.txt && git add fix.txt && git commit -q -m 'task 1: the fix'"]
    with private_worker_does(commit, push, fix, push, result=DONE):
        run = run_task(checking, started.run_id)
    [worker] = agent_runs(agent_log)
    _, held, _, sent = worker["commands"]
    assert held["returncode"] != 0
    assert str(held["stderr"]).startswith("[canopy] Push held, not rejected: nothing was sent.")
    # Its commits change nothing under `src/`, so it is asked the item about every path alone.
    assert "This push changes none of the paths of general-types, so only the items below" in str(held["stderr"])
    assert "\n\n## newspaper\n\nPublic names first.\nerror: " in str(held["stderr"])
    assert sent["returncode"] == 0
    assert (run.status, run.head) == (RunStatus.DONE, git_pool.remote_head(BRANCH))
    assert run.head is not None
    # What it pushed after the list was shown, kept as a worker's run keeps it.
    shown = git("rev-parse", f"{run.head}^", cwd=git_pool.origin)
    assert checklist_answers.pushes_of(checking.conn, run.id, table="task_runs") == [
        records.ChecklistPush(None, run.id, "repo", shown, run.head),
    ]
    assert "+fixed\n" in checklist_answers.diff_path(run.log_path, "repo", shown).read_text()
    # A result that answers nothing is never refused: its push is made, and each item asked counted unanswered, the
    # one never asked unasked.
    assert [(a.item, a.answer) for a in checklist_answers.of_run(checking.conn, run.id, table="task_runs")] == [
        ("general-types", ItemAnswer.UNASKED),
        ("newspaper", ItemAnswer.UNANSWERED),
    ]


def test_a_task_in_a_repository_without_a_list_hears_none_and_is_not_held(
    canopy_env: CanopyEnv,
    checking: Context,
    agent_log: Path,
) -> None:
    (checklists_dir(canopy_env) / "other.md").write_text(CHECKLIST)
    submit()
    [started] = start(checking)
    with private_worker_does(*commit_and_push(BRANCH), result=DONE):
        run = run_task(checking, started.run_id)
    [worker] = agent_runs(agent_log)
    assert "keeps a checklist" not in told(worker)
    # It still has an answers directory, where the operator's messages reach it (DESIGN §44), but no list in it.
    answers = Path(worker["env"]["CANOPY_ANSWERS"])
    assert not checklists.file_of(answers, "repo").exists()
    assert all(c["returncode"] == 0 for c in worker["commands"])
    assert run.status is RunStatus.DONE
    assert checklist_answers.of_run(checking.conn, run.id, table="task_runs") == []


def test_a_task_whose_checklist_canopy_cannot_use_never_runs_without_it(
    canopy_env: CanopyEnv,
    checking: Context,
    agent_log: Path,
    treehouse_state: Path,
) -> None:
    path = checklists_dir(canopy_env) / "repo.md"
    path.write_text("Our rules.\n\n" + CHECKLIST)
    reason = f"the checklist of repo at {path}: line 1: each item opens with a '## <id>' heading"
    submit()
    # Refused as its prompt is rendered: the run is closed `crashed`, saying why, and its slot given back.
    assert start(checking) == []
    [refused] = every_run(checking.conn)
    assert refused.status is RunStatus.CRASHED
    assert json.loads(present(refused.result_json))["harness"] == f"could not start the task's worker: {reason}"
    assert set(pool_statuses(treehouse_state)) == {"available"}
    # A list spoiled after the tick read it stops the run as it starts, before its worker.
    path.write_text(CHECKLIST)
    assert operator("reply", "task:1", "Try again.") == 0
    [started] = start(checking)
    path.write_text("Our rules.\n\n" + CHECKLIST)
    with private_worker_does(result=DONE):
        run = run_task(checking, started.run_id)
    assert run.status is RunStatus.CRASHED
    assert json.loads(present(run.result_json))["harness"] == reason
    assert agent_runs(agent_log) == []
    assert checklist_answers.of_run(checking.conn, run.id, table="task_runs") == []


# Stopping, and a run whose process died


def test_stop_now_ends_a_running_task_and_returns_its_slot(
    capsys: pytest.CaptureFixture[str],
    inline: Context,
    treehouse_state: Path,
) -> None:
    submit()
    [started] = start(inline)
    assert operator("stop", "task:1") == 0
    out = capsys.readouterr().out
    assert f"Its run {started.run_id} is still working and will finish; --now ends it." in out
    assert present(tasks.get_run(inline.conn, started.run_id)).status is RunStatus.RUNNING
    assert operator("stop", "task:1", "--now") == 0
    assert f"Its run {started.run_id} was ended and its slot returned." in capsys.readouterr().out
    run = present(tasks.get_run(inline.conn, started.run_id))
    assert run.status is RunStatus.STOPPED
    assert set(pool_statuses(treehouse_state)) == {"available"}
    assert start(inline) == []


def test_a_stop_now_that_dies_at_the_kill_leaves_reconcile_to_close_the_run_stopped(
    inline: Context,
    treehouse_state: Path,
) -> None:
    """The stop records that it was asked before it kills: the run it killed but never closed is no crash."""
    submit()
    [started] = start(inline)
    records.update(records.TaskRun).set(pid=4_000_000).where("id = ?", started.run_id).run(inline.conn)
    tasks.stop(inline.conn, 1)
    run = present(tasks.get_run(inline.conn, started.run_id))
    with (
        mock.patch.object(procs, "kill_group", autospec=True, side_effect=KeyboardInterrupt),
        pytest.raises(KeyboardInterrupt),
    ):
        task_run.stop_now(inline, run, logs.for_tick(None))
    assert present(tasks.get_run(inline.conn, started.run_id)).status is RunStatus.RUNNING

    reconcile.run(inline, logs.for_tick(None))
    run = present(tasks.get_run(inline.conn, started.run_id))
    assert run.status is RunStatus.STOPPED
    assert json.loads(present(run.result_json))["harness"] == task_run.STOP_NOTE
    assert set(pool_statuses(treehouse_state)) == {"available"}


def test_stop_now_says_a_slot_it_could_not_tidy_was_not_returned(
    capsys: pytest.CaptureFixture[str],
    inline: Context,
    treehouse_state: Path,
) -> None:
    """The run is closed `stopped` all the same; its slot stays leased, and the stop never says it was returned."""
    submit()
    [started] = start(inline)
    with mock.patch.object(tidy, "tidy", autospec=True, return_value=False):
        assert operator("stop", "task:1", "--now") == 0
    out = capsys.readouterr().out
    assert f"Its run {started.run_id} was ended, but its slot was not returned; {ending.KEPT_NOTE}" in out
    assert "slot returned" not in out
    assert present(tasks.get_run(inline.conn, started.run_id)).status is RunStatus.STOPPED
    assert "leased" in pool_statuses(treehouse_state)


def test_reconcile_keeps_a_task_s_slot_until_it_can_be_tidied(inline: Context, treehouse_state: Path) -> None:
    submit()
    [started] = start(inline)
    run = present(tasks.get_run(inline.conn, started.run_id))
    objects = task_starts.objects_dir(Path(run.log_path))
    tidy.make_objects(objects)
    with mock.patch.object(tidy, "tidy", autospec=True, return_value=False):
        assert operator("stop", "task:1", "--now") == 0
        reconcile.run(inline, logs.for_tick(None))
        assert "leased" in pool_statuses(treehouse_state)
        assert objects.is_dir()
    reconcile.run(inline, logs.for_tick(None))
    assert set(pool_statuses(treehouse_state)) == {"available"}
    assert not objects.exists()


def test_a_stop_inside_a_run_is_refused(capsys: pytest.CaptureFixture[str], inline: Context) -> None:
    submit()
    with in_run(7):
        assert main(["stop", "task:1"]) == 1
    assert "stop refused (inside_run)" in capsys.readouterr().err
    assert [t.stopped_at for t in tasks.every(inline.conn)] == [None]


def test_reconcile_closes_a_task_run_whose_process_is_gone_and_returns_its_slot(
    canopy_env: CanopyEnv,
    inline: Context,
    treehouse_state: Path,
) -> None:
    submit()
    [started] = start(inline_context(canopy_env, DeadOnSpawn()))
    with in_tick(inline.conn) as tick_id:
        reconciled = reconcile.run(inline, logs.for_tick(tick_id))
    run = present(tasks.get_run(inline.conn, started.run_id))
    assert run.status is RunStatus.CRASHED
    assert json.loads(present(run.result_json)) == {"harness": "the task's process is gone"}
    assert set(pool_statuses(treehouse_state)) == {"available"}
    assert reconciled.capacity.running == 0
    # Its report is the harness's note, a message naming the run, as the run's own close records one.
    [report] = tasks.messages_of(inline.conn, 1)
    assert (report.kind, report.task_run_id, report.body) == ("report", run.id, "the task's process is gone")


def test_a_running_task_holds_its_slot_through_reconcile(inline: Context, treehouse_state: Path) -> None:
    submit()
    start(inline)
    with in_tick(inline.conn) as tick_id:
        reconciled = reconcile.run(inline, logs.for_tick(tick_id))
    assert reconciled.capacity.running == 1
    assert "leased" in pool_statuses(treehouse_state)


# The prompt


def test_the_task_prompt(canopy_env: CanopyEnv, markdown_snapshot: SnapshotAssertion) -> None:
    cfg = config.load(canopy_env.root, canopy_env.user_file)
    tickets = prompts.task_tickets(
        "PROJ",
        cfg.policy.max_follow_ups,
        needs_human=cfg.tracker.needs_human_label,
        labels=cfg.tracker.labels,
    )
    values = {
        "TASK_ID": "1",
        "TASK": TEXT,
        "REPO": "repo",
        "SLOT": "/pool/1/repo",
        "BRANCH": BRANCH,
        "BASE": "main",
        "TIMEOUT_MINUTES": "45",
        "CONVERSATION": None,
        "REPORT": tasks.REPORT,
        "TICKETS": tickets,
    }
    assert prompts.render_task(cfg, values) == markdown_snapshot


def test_a_later_run_s_prompt_carries_the_conversation(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    markdown_snapshot: SnapshotAssertion,
) -> None:
    """A run a reply started, its task's conversation written by hand: run 1's report and question, then the reply."""
    submit()
    said = [
        ("worker", "report", "run", 1, None, "Two ways to fix it: cache the dependencies, or split the job."),
        ("worker", "question", "run", 1, None, QUESTION),
        ("operator", "reply", "cli", None, 2, "Cache the dependencies.\nLeave the job as it is."),
    ]
    with db.transaction(conn):
        run = records.insert(
            records.TaskRun,
            task_id=1,
            tick_id=db.start_tick(conn, dry_run=False),
            branch=BRANCH,
            repo="repo",
            slot_path="/pool/1/repo",
            lease_id="l1",
            lease_holder="canopy:task:1",
            base_branch="main",
            pool="treehouse",
            started_at="2026-10-21T12:00:00.000Z",
            ended_at="2026-10-21T12:30:00.000Z",
            status="blocked",
            log_path="1.log",
        )
        run.run(conn)
        for n, (source, kind, channel, run_id, answers, body) in enumerate(said):
            message = records.insert(
                records.Message,
                subject_kind="task",
                subject_id="1",
                at=f"2026-10-21T12:3{n}:00.000Z",
                source=source,
                kind=kind,
                channel=channel,
                task_run_id=run_id,
                answers=answers,
                body=body,
            )
            message.run(conn)
    values = {
        "TASK_ID": "1",
        "TASK": TEXT,
        "REPO": "repo",
        "SLOT": "/pool/1/repo",
        "BRANCH": BRANCH,
        "BASE": "main",
        "TIMEOUT_MINUTES": "45",
        "CONVERSATION": conversation.prompt_task_conversation(conn, 1, 3),
        "REPORT": tasks.REPORT,
        "TICKETS": prompts.no_task_tickets("the operator submitted this task with no tracker project for its tickets"),
    }
    cfg = config.load(canopy_env.root, canopy_env.user_file)
    assert prompts.render_task(cfg, values) == markdown_snapshot


# The conversation

QUESTION: Final = "Cache the dependencies, or split the job in two?"
BLOCKED: Final[dict[str, object]] = {
    "status": "blocked",
    "summary": "two ways to fix it",
    "question": QUESTION,
    "branch": BRANCH,
    "prs": [],
}

FAILED: Final[dict[str, object]] = {**DONE, "status": "failed", "summary": "the network was down"}


def waiting_items(ctx: Context) -> list[Item]:
    return [i for i in attention.listed(ctx) if i.reason == "awaiting_reply"]


def test_a_reply_starts_the_next_run_on_the_branch_with_the_conversation(
    capsys: pytest.CaptureFixture[str],
    inline: Context,
    git_pool: GitPool,
    agent_log: Path,
) -> None:
    submit()
    [first] = start(inline)
    with private_worker_does(*commit_and_push(BRANCH, "task 1: first"), result=BLOCKED):
        run_task(inline, first.run_id)
    pushed = present(git_pool.remote_head(BRANCH))
    # A run follows the operator's word: nothing starts the task again until they answer.
    assert start(inline) == []
    capsys.readouterr()
    assert operator("reply", "task:1", "Cache the dependencies.") == 0
    out = capsys.readouterr().out
    assert "Recorded message 3 on task:1, answering message 2." in out
    assert "The next tick starts its next run, on its branch." in out
    [second] = start(inline)
    with private_worker_does(*commit_and_push(BRANCH, "task 1: second"), result=DONE):
        run = run_task(inline, second.run_id)
    assert run.status is RunStatus.DONE
    # It built on what the first run pushed, and never with force.
    assert git("rev-parse", f"{run.head}^", cwd=git_pool.origin) == pushed
    first_worker, second_worker = agent_runs(agent_log)
    assert "The conversation so far" not in told(first_worker)
    prompt = told(second_worker)
    assert TEXT in prompt
    assert f"Message 1, an earlier worker's report, run {first.run_id}," in prompt
    assert "> two ways to fix it" in prompt
    assert f"Message 2, an earlier worker's question, run {first.run_id}," in prompt
    assert f"> {QUESTION}" in prompt
    assert "Message 3, the operator's reply to message 2," in prompt
    assert "> Cache the dependencies." in prompt
    # The reply was taken: the task is not started a third time.
    assert start(inline) == []
    assert operator("show", "task:1") == 0
    shown = capsys.readouterr().out
    assert "task:1: done, in repo" in shown
    assert f"message 2, run {first.run_id}'s question" in shown
    assert "message 3, your reply to message 2 via cli" in shown


def test_a_task_run_s_prompt_carries_every_reply_no_run_reported_on(inline: Context, agent_log: Path) -> None:
    """A reply starts one run, so one the prompt's bound left out would reach no run at all."""
    submit()
    [first] = start(inline)
    with private_worker_does(result=BLOCKED):
        run_task(inline, first.run_id)
    replies = [f"Instruction {n:02}." for n in range(1, conversation.PROMPT_MESSAGES + 3)]
    for reply in replies:
        assert operator("reply", "task:1", reply) == 0
    # A run that ends without a report said nothing of what it did with them, so the next one hears them all again.
    for reply, result in (("Go.", FAILED), ("Try again.", DONE), ("One more.", DONE)):
        assert operator("reply", "task:1", reply) == 0
        [run] = start(inline)
        with private_worker_does(result=result):
            run_task(inline, run.run_id)
    _, failed, done, last = [told(ran) for ran in agent_runs(agent_log)]
    assert [r for r in replies if r not in failed] == []
    assert [r for r in [*replies, "Go."] if r not in done] == []
    # Once a run reported on them they are bounded as the rest is.
    assert "One more." in last
    assert replies[0] not in last
    assert "other messages are left out" in last
    assert start(inline) == []


def test_a_blocked_run_raises_awaiting_reply_naming_the_task_until_a_reply(inline: Context) -> None:
    submit()
    [started] = start(inline)
    with private_worker_does(result=BLOCKED):
        run_task(inline, started.run_id)
    [item] = waiting_items(inline)
    assert (item.ticket_key, item.reason) == ("task:1", "awaiting_reply")
    # The item names the task and where to read the question, never the question: the operator reads it in canopy.
    assert QUESTION not in item.detail
    assert "`canopy show task:1`" in item.detail
    assert "`canopy reply task:1`" in item.detail
    assert attention.for_overseer(inline.conn) == []
    assert operator("reply", "task:1", "Split the job.") == 0
    assert waiting_items(inline) == []


def test_stopping_a_blocked_task_clears_its_item_and_drops_a_reply_s_run(
    capsys: pytest.CaptureFixture[str],
    inline: Context,
) -> None:
    submit()
    [started] = start(inline)
    with private_worker_does(result=BLOCKED):
        run_task(inline, started.run_id)
    assert operator("reply", "task:1", "Split the job.") == 0
    assert operator("stop", "task:1") == 0
    assert "task:1 is stopped; it had not started, and nothing starts it now." in capsys.readouterr().out
    assert start(inline) == []
    assert waiting_items(inline) == []
    assert operator("reply", "task:1", "On second thought, cache them.") == 1
    assert "reply refused (stopped)" in capsys.readouterr().err


def test_a_reply_while_a_run_works_starts_the_next_run_once_it_ends(
    capsys: pytest.CaptureFixture[str],
    inline: Context,
) -> None:
    submit()
    [first] = start(inline)
    assert operator("reply", "task:1", "Also look at the test job.") == 0
    assert f"Its run {first.run_id} is still working" in capsys.readouterr().out
    # One run per task at a time.
    assert start(inline) == []
    with private_worker_does(result=DONE):
        run_task(inline, first.run_id)
    [second] = start(inline)
    assert second.task_id == 1


def test_a_reply_to_an_unknown_task_is_refused(capsys: pytest.CaptureFixture[str], inline: Context) -> None:
    submit()
    assert operator("reply", "task:9", "go on") == 1
    assert "reply refused (unknown): canopy has no task:9" in capsys.readouterr().err
    assert tasks.messages_of(inline.conn, 9) == []


def test_a_reply_inside_a_run_is_refused(capsys: pytest.CaptureFixture[str], inline: Context) -> None:
    submit()
    with in_run(7):
        assert main(["reply", "task:1", "go on"]) == 1
        with pytest.raises(conversation.Refused, match="inside_run"):
            conversation.reply(inline.conn, conversation.parse_ref("task:1"), "go on", channel="cli")
    assert "reply refused (inside_run)" in capsys.readouterr().err
    assert tasks.messages_of(inline.conn, 1) == []


def test_a_reply_ends_the_loop_s_wait(inline: Context) -> None:
    submit()
    since = db.now()
    assert not tasks.moved_after(inline.conn, since)
    assert operator("reply", "task:1", "Look at the cache first.") == 0
    assert tasks.moved_after(inline.conn, since)


def test_task_ended_reaches_only_a_sink_that_lists_tasks(
    scenario: Scenario,
    git_pool: GitPool,
    sink_script: Path,
    tmp_path: Path,
) -> None:
    told, deaf = tmp_path / "told.txt", tmp_path / "deaf.txt"
    sinks = {
        "told": {"cmd": f"{sink_script} {told}", "events": ["tasks"]},
        "deaf": {"cmd": f"{sink_script} {deaf}", "events": ["attention", "loop", "runs", "chores", "reviews"]},
    }
    scenario.configures(notify={"sinks": sinks})
    scenario.tick()  # each sink's first publish: from here on it hears every event of its groups
    submit()
    with private_worker_does(*commit_and_push(BRANCH), result=BLOCKED):
        scenario.tick()
        [run] = every_run(scenario.conn)
        run = wait_for_task_run(scenario.conn, run.id)
    scenario.tick()
    [message] = [json.loads(m) for m in messages(told)]
    [event] = message["events"]
    assert {k: event[k] for k in ("kind", "task", "run", "status", "summary", "question", "branch", "head", "pr")} == {
        "kind": "task.ended",
        "task": 1,
        "run": run.id,
        "status": "blocked",
        "summary": "two ways to fix it",
        "question": QUESTION,
        "branch": BRANCH,
        "head": git_pool.remote_head(BRANCH),
        "pr": None,
    }
    assert event["line"].startswith(f"< task:1 run {run.id} ended blocked: two ways to fix it question: {QUESTION}")
    # Nothing of the task's run reached the other sink, though it hears that the task waits on a reply.
    sent = messages(deaf)
    assert not [m for m in sent if "task.ended" in m or QUESTION in m]
    assert [m for m in sent if "task:1" in m]


def test_no_event_is_recorded_while_no_sink_takes_tasks(inline: Context) -> None:
    submit()
    [started] = start(inline)
    with private_worker_does(result=DONE):
        run_task(inline, started.run_id)
    assert sql.execute(inline.conn, sql.select("count(*)").from_("notify_events")).fetchone()[0] == 0


def test_no_row_a_replied_task_writes_names_a_ticket(inline: Context) -> None:
    submit(TEXT, "--project", "PROJ")
    [first] = start(inline)
    with private_worker_does(*commit_and_push(BRANCH), result=BLOCKED):
        run_task(inline, first.run_id)
    assert operator("reply", "task:1", "Cache the dependencies.") == 0
    with in_tick(inline.conn) as tick_id:
        reconcile.run(inline, logs.for_tick(tick_id))
    [second] = start(inline)
    with private_worker_does(result=DONE):
        run_task(inline, second.run_id)
    assert [sql.execute(inline.conn, query).fetchone()[0] for query in TICKETS_WORK] == [0] * len(TICKETS_WORK)
    assert {(m.subject_kind, m.subject_id) for m in tasks.messages_of(inline.conn, 1)} == {("task", "1")}


# What a task leaves: its report and its tickets

REPORT_TEXT: Final = "# The slow build\n\nThe dependencies are fetched on every job.\n"


def writes_report(text: str, *, append: bool = False) -> list[str]:
    """The command a task's worker runs to write `text` to its report, or to add it to the end."""
    return ["sh", "-c", f'printf "%s" "$1" {">>" if append else ">"} {tasks.REPORT}', "sh", text]


def unrecorded_items(ctx: Context) -> list[Item]:
    return [i for i in attention.listed(ctx) if i.reason == task_tickets.REASON]


def test_the_report_is_kept_shown_and_copied_into_the_next_run(
    capsys: pytest.CaptureFixture[str],
    inline: Context,
    git_pool: GitPool,
) -> None:
    submit()
    [first] = start(inline)
    # `git add -A` leaves the report out: git in the slot ignores it.
    work = [writes_report(REPORT_TEXT), ["git", "add", "-A"], *commit_and_push(BRANCH, "task 1: first")]
    with private_worker_does(*work, result=BLOCKED):
        run = run_task(inline, first.run_id)
    kept = tasks.report_path(inline.state_dir, 1, run.id)
    assert kept.read_text() == REPORT_TEXT
    assert kept.stat().st_mode & 0o777 == 0o600
    assert run.report_sha256 is not None
    assert not (Path(run.slot_path) / tasks.REPORT).exists()
    assert git("ls-tree", "--name-only", present(run.head), "--", tasks.REPORT, cwd=git_pool.origin) == ""
    assert operator("show", "task:1") == 0
    out = capsys.readouterr().out
    assert f"    report {kept}\n" in out
    assert f"Report, as run {run.id} left it: {kept}\n" in out
    assert "    The dependencies are fetched on every job." in out
    # The next run starts with a copy, and the report it leaves is kept as its own.
    assert operator("reply", "task:1", "Cache them.") == 0
    [second] = start(inline)
    with private_worker_does(writes_report("Cached.\n", append=True), result=DONE):
        later = run_task(inline, second.run_id)
    assert tasks.report_path(inline.state_dir, 1, later.id).read_text() == f"{REPORT_TEXT}Cached.\n"
    assert kept.read_text() == REPORT_TEXT
    capsys.readouterr()
    assert operator("show", "task:1") == 0
    assert f"Report, as run {later.id} left it:" in capsys.readouterr().out


def test_a_report_the_operator_edited_is_shown_as_edited(capsys: pytest.CaptureFixture[str], inline: Context) -> None:
    submit()
    [started] = start(inline)
    with private_worker_does(writes_report(REPORT_TEXT), result=DONE):
        run = run_task(inline, started.run_id)
    kept = tasks.report_path(inline.state_dir, 1, run.id)
    kept.write_text("# Mine now\n")
    assert operator("show", "task:1") == 0
    out = capsys.readouterr().out
    assert f"Report, as run {run.id} left it: {kept}: edited since its run left it" in out
    assert "    # Mine now" in out


def test_a_run_that_leaves_no_report_keeps_none(capsys: pytest.CaptureFixture[str], inline: Context) -> None:
    submit()
    [started] = start(inline)
    with private_worker_does(result=DONE):
        run = run_task(inline, started.run_id)
    assert run.report_sha256 is None
    assert not tasks.report_path(inline.state_dir, 1, run.id).exists()
    assert operator("show", "task:1") == 0
    assert "Report" not in capsys.readouterr().out


def test_created_keys_are_recorded_against_the_task_and_capped(
    capsys: pytest.CaptureFixture[str],
    canopy_env: CanopyEnv,
    git_pool: GitPool,
    agent_log: Path,
) -> None:
    assert git_pool.slots
    canopy_env.configure(canopy_env.user_file, {"policy": {"max_follow_ups": 2}})
    ctx = inline_context(canopy_env)
    submit("Plan the tickets for the new importer.", "--project", "PROJ")
    [started] = start(ctx)
    with private_worker_does(result={**DONE, "created": ["PROJ-7", "PROJ-8", "PROJ-7", "PROJ-9"]}):
        run = run_task(ctx, started.run_id)
    assert run.status is RunStatus.DONE
    assert [(t.key, t.task_run_id) for t in task_tickets.of_task(ctx.conn, 1)] == [
        ("PROJ-7", run.id),
        ("PROJ-8", run.id),
    ]
    note = json.loads(present(run.result_json))["harness"]
    assert note == "tickets not recorded against the task: PROJ-9: past policy.max_follow_ups, 2 from one run"
    [item] = unrecorded_items(ctx)
    assert (item.ticket_key, item.reason) == ("task:1", "task_ticket_unrecorded")
    assert f"task:1's run {run.id} reported 1 ticket that canopy did not record" in item.detail
    assert "PROJ-9" not in item.detail
    # Its prompt let it file them in its project alone, at most the bound.
    [worker] = agent_runs(agent_log)
    assert "You may file tickets in the tracker's project `PROJ`, and only there" in told(worker)
    assert "File at most 2" in told(worker)
    assert operator("show", "task:1") == 0
    out = capsys.readouterr().out
    assert "Tickets (2), unlabeled" in out
    assert f"  PROJ-7  reported by run {run.id}" in out
    assert "PROJ-9: past policy.max_follow_ups" in out


def test_a_key_outside_the_project_is_unrecorded_and_raises_its_item_until_a_reply(inline: Context) -> None:
    submit(TEXT, "--project", "PROJ")
    [started] = start(inline)
    with private_worker_does(result={**DONE, "created": ["OTHER-3", "PROJ-4", "not a key"]}):
        run = run_task(inline, started.run_id)
    assert [t.key for t in task_tickets.of_task(inline.conn, 1)] == ["PROJ-4"]
    stored = json.loads(present(run.result_json))
    assert stored["tickets_unrecorded"] == {"keys": ["OTHER-3"], "others": 1}
    assert "OTHER-3: not in the task's project, PROJ" in stored["harness"]
    [item] = unrecorded_items(inline)
    assert "reported 2 tickets" in item.detail
    # The item is the harness's: the overseer never sees it.
    assert attention.for_overseer(inline.conn) == []
    assert operator("reply", "task:1", "Close OTHER-3; it belongs elsewhere.") == 0
    assert unrecorded_items(inline) == []


def test_a_task_with_no_project_is_not_asked_for_the_tickets_it_filed_and_records_no_key(
    inline: Context,
    agent_log: Path,
) -> None:
    """Its result has no `created`, so the tool refuses one that names a ticket, and the run reports nothing."""
    submit()
    [started] = start(inline)
    with private_worker_does(result={**DONE, "created": ["PROJ-1"]}):
        run = run_task(inline, started.run_id)
    assert run.status is RunStatus.UNKNOWN
    assert json.loads(present(run.result_json)) == {"harness": "the worker reported no result"}
    assert task_tickets.of_task(inline.conn, 1) == []
    # Its start, and the one that asks it again for the result it did not report.
    worker, _ = agent_runs(agent_log)
    assert "File no tickets in the tracker: the operator submitted this task with no tracker project" in (told(worker))
    assert worker["env"]["CANOPY_RESULT"] == "task"


def test_a_task_that_ends_without_a_result_is_asked_once_more_in_its_session(inline: Context, agent_log: Path) -> None:
    """As a worker's run is (DESIGN §13): what it reports when asked again is the task's result."""
    submit()
    [started] = start(inline)
    with private_worker_does(result={"status": "finished"}, resent=json.dumps(DONE), session="ses_task"):
        run = run_task(inline, started.run_id)
    assert run.status is RunStatus.DONE
    assert json.loads(present(run.result_json))["summary"] == "found it"
    first, again = agent_runs(agent_log)
    assert again["argv"][:-2] == first["argv"][:-1]
    assert again["argv"][-1] == "--session=ses_task"


def test_no_row_a_task_that_files_tickets_writes_names_a_ticket(inline: Context) -> None:
    submit(TEXT, "--project", "PROJ")
    [started] = start(inline)
    with private_worker_does(writes_report(REPORT_TEXT), result={**DONE, "created": ["PROJ-4", "OTHER-1"]}):
        run_task(inline, started.run_id)
    assert [t.key for t in task_tickets.of_task(inline.conn, 1)] == ["PROJ-4"]
    assert [sql.execute(inline.conn, query).fetchone()[0] for query in TICKETS_WORK] == [0] * len(TICKETS_WORK)


def test_task_ended_names_the_keys_its_run_recorded(
    canopy_env: CanopyEnv,
    git_pool: GitPool,
    sink_script: Path,
    tmp_path: Path,
) -> None:
    assert git_pool.slots
    sinks = {"told": {"cmd": f"{sink_script} {tmp_path / 'told.txt'}", "events": ["tasks"]}}
    canopy_env.configure(canopy_env.user_file, {"notify": {"sinks": sinks}})
    ctx = inline_context(canopy_env)
    submit(TEXT, "--project", "PROJ")
    [started] = start(ctx)
    with private_worker_does(result={**DONE, "created": ["PROJ-4", "OTHER-1", "PROJ-5"]}):
        run_task(ctx, started.run_id)
    [(kind, fields)] = sql.execute(ctx.conn, sql.select("kind, fields").from_("notify_events")).fetchall()
    event = json.loads(fields)
    assert (kind, event["tickets"]) == ("task.ended", ["PROJ-4", "PROJ-5"])
    assert "filed PROJ-4, PROJ-5" in message.event_line(kind, event)


@pytest.mark.parametrize(
    ("created", "project", "limit", "recorded", "refused"),
    [
        (None, "PROJ", 5, [], []),
        ({"PROJ-1": None}, "PROJ", 5, [], [(None, "`created` is not a list of ticket keys")]),
        (["PROJ-1", 7, "a b"], "PROJ", 5, ["PROJ-1"], [(None, "not a ticket key"), (None, "not a ticket key")]),
        # A key whose shape shows no project is in any, as far as its text shows (D003).
        (["42", "MY-PROJ-3"], "MY-PROJ", 5, ["42", "MY-PROJ-3"], []),
        (["PROJ-1"], "PROJ", 0, [], [("PROJ-1", "policy.max_follow_ups is 0")]),
        (["PROJ-1"], None, 5, [], [("PROJ-1", "the task names no project, so it files no tickets")]),
    ],
)
def test_each_created_entry_is_checked_alone_on_its_text(
    created: object,
    project: str | None,
    limit: int,
    recorded: list[str],
    refused: list[tuple[str | None, str]],
) -> None:
    checked = task_tickets.check(created, project=project, limit=limit)
    assert list(checked.recorded) == recorded
    assert [(r.key, r.why) for r in checked.refused] == refused
