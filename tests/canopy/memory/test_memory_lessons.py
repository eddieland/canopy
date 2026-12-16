"""Proposals and lessons (DESIGN §28, ROADMAP M50 stage 2): workers propose, and only the operator makes a lesson."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Final

import pydantic
import pytest

from canopy.cli.main import main
from canopy.core import db, memory, memory_manage, prompts, records
from canopy.core.config import load
from canopy.core.vocab import MemoryCited, MemoryMode, MemoryScope, MemoryStatus, ResumeReason, RunKind, RunStatus
from canopy.infra import logs, resources
from canopy.loop import attention
from canopy.memory import attention as memory_attention
from canopy.memory import reconcile as memory_reconcile
from canopy.runs import worker
from tests.canopy.helpers import (
    BRANCH,
    KEY,
    PROMPT_VALUES,
    context,
    in_run,
    in_tick,
    memories,
    planner_does,
    present,
    waits,
    with_memory,
)
from tests.canopy.scenario_helpers import (
    ALICES_COMMENT,
    FEEDBACK_PLANNED,
    FEEDBACK_TEXT,
    Scenario,
    dispatches,
    github_shows,
    pushes,
    with_a_pr,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

    from tests.conftest import CanopyEnv, GitPool

#: The overseer dispatches KEY's implement on its `work` branch.
WORK: Final = dispatches(slug="work")
#: The overseer dispatches a resume of KEY to fix CI.
FIX_CI: Final = dispatches(kind=RunKind.RESUME, reasons=[ResumeReason.CI])
LESSON: Final = "Run the API's tests with `make test-api`; plain `pytest` misses its fixtures."
HEADING: Final = "## Lessons from the operator"
#: What the run's note says when its `result` tool took no result.
NO_RESULT: Final = "the worker reported no result"
VALUES: Final = {
    **PROMPT_VALUES,
    "AUTHORIZATION": prompts.plan_authorization(["agent-ready-alice"], private=False),
    "PLAN_FILE": ".canopy-plan.md",
    "PLAN_OUT": ".canopy-new-plan.md",
    "MAX_PLAN_CHARS": "100,000",
    "CONVERSATION": "No messages yet.",
}
PROMPTS: Final = [(str(k), False) for k in prompts.WORKER] + [(str(k), True) for k in prompts.WORKER_PRIVATE]


def memory_modes(ticket_notes: str = "off", proposals: str = "off") -> dict[str, str]:
    """Agent memory's tiers (DESIGN §28), for the workspace's private file."""
    return {"ticket_notes": ticket_notes, "proposals": proposals}


def proposed(
    conn: sqlite3.Connection,
    text: str = LESSON,
    *,
    key: str = "api-tests",
    repo: str | None = None,
    ticket: str = KEY,
) -> int:
    """A pending proposal from a run of `ticket`, written to the journal as `_run` would."""
    with in_tick(conn) as tick_id:
        db.touch_ticket(conn, ticket, "repo")
        run_id = db.insert_run(
            conn,
            tick_id=tick_id,
            key=ticket,
            kind=RunKind.IMPLEMENT,
            branch=BRANCH,
            slots=(),
            runs_dir=Path("/runs"),
        )
        cur = conn.execute(
            "INSERT INTO memories (scope, ticket_key, repo, key, body, status, author, run_id, tick_id, created_at) "
            "VALUES ('proposal', ?, ?, ?, ?, 'pending', 'worker', ?, ?, ?)",
            (ticket, repo, key, text, run_id, tick_id, db.now()),
        )
        conn.execute("UPDATE runs SET status = 'done', ended_at = ? WHERE id = ?", (db.now(), run_id))
    return int(cur.lastrowid or 0)


def noted(conn: sqlite3.Connection, text: str = LESSON, *, status: str = "active", private: bool = False) -> int:
    """A ticket note of KEY's, `lint`, from an ended run, written to the journal as `_run` would."""
    with in_tick(conn) as tick_id:
        db.touch_ticket(conn, KEY, "repo")
        run_id = db.insert_run(
            conn,
            tick_id=tick_id,
            key=KEY,
            kind=RunKind.IMPLEMENT,
            branch=BRANCH,
            slots=(),
            runs_dir=Path("/runs"),
        )
        cur = conn.execute(
            "INSERT INTO memories (scope, ticket_key, key, body, status, author, run_id, tick_id, created_at) "
            "VALUES ('ticket', ?, 'lint', ?, ?, 'worker', ?, ?, ?)",
            (KEY, text, status, run_id, tick_id, db.now()),
        )
        conn.execute(
            "UPDATE runs SET status = 'done', ended_at = ?, private = ? WHERE id = ?",
            (db.now(), private, run_id),
        )
    return int(cur.lastrowid or 0)


def promoted(
    conn: sqlite3.Connection,
    canopy_env: CanopyEnv,
    text: str = LESSON,
    *,
    key: str = "api-tests",
    repo: str | None = None,
    ticket: str = KEY,
) -> records.Memory:
    """Promote a fresh proposal of `text`, from a run of `ticket`, as the operator does."""
    cfg = load(canopy_env.root, canopy_env.user_file)
    return memory_manage.promote(conn, cfg, proposed(conn, text, key=key, repo=repo, ticket=ticket)).lesson


def test_with_proposals_off_a_proposal_is_stored_nowhere(scenario: Scenario, git_pool: GitPool) -> None:
    scenario.configures("private", memory=memory_modes(ticket_notes="record"))
    run = scenario.run(WORK, worker=pushes(proposals=[{"key": "api-tests", "text": LESSON}]))
    # The run is asked for notes alone, so its tool refuses a result that proposes.
    assert (run.status, json.loads(present(run.row.result_json))["harness"]) == (RunStatus.UNKNOWN, NO_RESULT)
    assert memories(scenario.conn) == []


def test_at_record_a_proposal_waits_and_a_promoted_lesson_reaches_no_prompt(
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    conn, canopy_env = scenario.conn, scenario.env
    scenario.configures("private", memory=memory_modes(proposals="record"))
    first = scenario.run(WORK, worker=pushes(proposals=[{"key": "api-tests", "text": LESSON, "repo": "repo"}]))
    [proposal] = memories(conn)
    assert (proposal.scope, proposal.status, proposal.repo, proposal.run_id) == (
        "proposal",
        MemoryStatus.PENDING,
        "repo",
        first.id,
    )
    assert first.status == RunStatus.DONE
    promoted = scenario.operator("memory", "promote", str(proposal.id))
    assert "It is recorded, not served: memory.proposals is record" in promoted.out
    lesson = memories(conn)[-1]
    assert (lesson.scope, lesson.author, lesson.promoted_from, lesson.body) == (
        "lesson",
        "operator",
        proposal.id,
        LESSON,
    )
    assert memories(conn)[0].status is MemoryStatus.SUPERSEDED
    text = scenario.run(FIX_CI, worker=pushes()).prompt
    assert LESSON not in text
    assert HEADING not in text
    # Long past its review date, it raises nothing while no run can read it.
    conn.execute("UPDATE memories SET review_at = '2000-01-01T00:00:00.000Z' WHERE id = ?", (lesson.id,))
    assert memory_attention.items(conn, load(canopy_env.root, canopy_env.user_file)) == []


@pytest.mark.parametrize(("kind", "private"), PROMPTS)
def test_at_use_a_lesson_reaches_every_worker_prompt(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    kind: str,
    *,
    private: bool,
) -> None:
    with_memory(canopy_env, proposals="use")
    # For the run's repository, so a plan hears it too (#2503).
    lesson = promoted(conn, canopy_env, repo="repo")
    proposed(conn, "A pending proposal that no prompt carries.", key="pending")
    cfg = load(canopy_env.root, canopy_env.user_file)
    rendered = memory.render(conn, cfg, key=KEY, kind=kind, repos=("repo",))
    assert rendered is not None
    assert rendered.ids == (lesson.id,)
    text = prompts.render_worker(cfg, kind, {**VALUES, **rendered.values}, private=private, required=rendered.required)
    assert f"\n\n{HEADING}\n\nLessons the operator promoted" in text
    assert f"Lesson {lesson.id}, `api-tests`, for `repo`:\n> {LESSON}" in text
    assert "A pending proposal that no prompt carries." not in text
    # Every run served lessons may cite them; only one that pushes may propose more (DESIGN §28).
    writes = kind in memory.NOTE_KINDS
    contract = worker.WORKER if writes else worker.CONTRACTS[kind]
    asked = contract.input(memory.asked_groups(rendered.modes, writes=writes)).model_fields
    assert {"memory_used", "memory_wrong"} <= set(asked)
    assert ("proposals" in asked) is writes
    assert "notes" not in asked


def test_the_reviewers_prompt_has_no_place_for_lessons() -> None:
    assert "{{WORKSPACE_LESSONS}}" not in (resources.prompts_dir() / prompts.REVIEWER).read_text()


def test_a_lesson_for_one_repository_stays_out_of_anothers_runs(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
) -> None:
    with_memory(canopy_env, proposals="use")
    every = promoted(conn, canopy_env, "Commit messages name the ticket.", key="ticket-key")
    api = promoted(conn, canopy_env, LESSON, repo="api")
    assert memory.lessons_digest(conn, ("api",), cite=True).ids == (api.id, every.id)
    assert memory.lessons_digest(conn, ("web",), cite=True).ids == (every.id,)


def test_a_plan_hears_only_the_lessons_for_its_repositories(canopy_env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """Planners rarely cite a lesson for every repository, so a plan is served only its repositories' ones (#2503)."""
    with_memory(canopy_env, proposals="use")
    cfg = load(canopy_env.root, canopy_env.user_file)
    every = promoted(conn, canopy_env, "Commit messages name the ticket.", key="ticket-key")
    plan = memory.render(conn, cfg, key=KEY, kind=RunKind.PLAN, repos=("api",))
    # No lesson names `api`: no section, but the prompt still carries the placeholder.
    assert plan is not None
    assert (plan.ids, plan.values[memory.WORKSPACE_LESSONS], plan.lessons_left_out) == ((), "", 0)
    assert memory.WORKSPACE_LESSONS in plan.required
    api = promoted(conn, canopy_env, LESSON, repo="api")
    promoted(conn, canopy_env, "Build the web app with `npm run build`.", key="web-build", repo="web")
    for kind in memory.REPO_LESSON_KINDS:
        rendered = present(memory.render(conn, cfg, key=KEY, kind=kind, repos=("api",)))
        assert rendered.ids == (api.id,)
        assert (
            "Lessons the operator promoted for the repositories this plan covers"
            in (rendered.values[memory.WORKSPACE_LESSONS])
        )
    implement = present(memory.render(conn, cfg, key=KEY, kind=RunKind.IMPLEMENT, repos=("api",)))
    assert implement.ids == (api.id, every.id)


def test_the_lessons_digest_keeps_those_last_vouched_for_in_key_order(
    conn: sqlite3.Connection,
    canopy_env: CanopyEnv,
) -> None:
    with_memory(canopy_env, proposals="use")
    # Enough lessons of 500 characters that the cap leaves some out, whatever it is.
    count = memory.MAX_LESSONS_DIGEST // 500 + 2
    ids = [promoted(conn, canopy_env, f"lesson {i} " + "z" * 500, key=f"k{i:02}").id for i in range(count)]
    # Promoted, renewed, or used: the review date says which was last. The odd keys were last, then the even ones.
    soon = datetime.now(UTC) + timedelta(days=90)
    order = ids[1::2] + ids[::2]
    conn.executemany(
        "UPDATE memories SET review_at = ? WHERE id = ?",
        [(db.format_time(soon - timedelta(days=n)), i) for n, i in enumerate(order)],
    )
    digest = memory.lessons_digest(conn, None, cite=False)
    assert 0 < len(digest.ids) < count
    assert digest.ids == tuple(sorted(order[: len(digest.ids)]))
    assert digest.left_out == count - len(digest.ids)
    left_out = f"[{digest.left_out} more lessons are left out of this prompt; `{memory.SEARCH_COMMAND}` finds them.]"
    assert left_out in digest.text


def test_a_run_journals_how_many_lessons_the_digests_cap_left_out_of_its_prompt(
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    """`run_memory.lessons_left_out` is the digest's count as the run's prompt was rendered (#2227)."""
    conn = scenario.conn
    scenario.configures("private", memory=memory_modes(ticket_notes="use", proposals="use"))
    count = memory.MAX_LESSONS_DIGEST // 500 + 2
    for i in range(count):
        promoted(conn, scenario.env, f"lesson {i} " + "z" * 500, key=f"k{i:02}")
    run = scenario.run(WORK, worker=pushes())
    served = len(memory.read_by(conn, run.id))
    assert 0 < served < count
    rendered = present(memory.run_memory(conn, run.id))
    # The ticket has no note, so its digest left none out.
    assert (rendered.notes_left_out, rendered.lessons_left_out) == (0, count - served)


def test_with_notes_in_use_and_lessons_recording_a_cited_lesson_changes_nothing(
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    conn = scenario.conn
    scenario.configures("private", memory=memory_modes(ticket_notes="use", proposals="record"))
    lesson = promoted(conn, scenario.env)
    # Shown its ticket's notes, the run may cite what it was shown, and a lesson is not among it.
    run = scenario.run(WORK, worker=pushes(memory_used=[lesson.id], memory_wrong=[lesson.id]))
    assert run.status == RunStatus.DONE
    assert HEADING not in run.prompt
    assert memory.get(conn, lesson.id) == lesson


def test_a_plan_cites_the_lessons_it_relied_on_or_found_wrong_and_proposes_none(
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    """A plan's citations renew a lesson and report one wrong, as a worker's do; its tool takes no proposal."""
    conn, canopy_env = scenario.conn, scenario.env
    scenario.configures("private", memory=memory_modes(ticket_notes="use", proposals="use"))
    # From another ticket's run: a started ticket is not planned.
    used = promoted(conn, canopy_env, ticket="PROJ-2", repo="repo")
    wrong = promoted(conn, canopy_env, "Never run the linter.", key="lint", ticket="PROJ-2", repo="repo")
    sent = {"memory_used": [used.id, wrong.id], "memory_wrong": [wrong.id]}
    planner = planner_does(plan="# Plan\n\nDo it.\n", result={"status": "done", "summary": "planned it", **sent})
    run = scenario.run(dispatches(kind=RunKind.PLAN), worker=planner)
    assert "relied on in `memory_used`, and of any you found wrong in `memory_wrong`" in run.prompt
    assert "proposals" not in run.prompt
    asked = worker.PLAN.input(memory.asked_groups(memory.Modes(MemoryMode.USE, MemoryMode.USE), writes=False))
    asked.model_validate({"status": "done", **sent})
    with pytest.raises(pydantic.ValidationError, match="proposals"):
        asked.model_validate({"status": "done", "proposals": [{"key": "more", "text": "More."}]})
    assert memory.citations(conn, run.id) == {used.id: MemoryCited.USED, wrong.id: MemoryCited.WRONG}
    after = present(memory.get(conn, used.id))
    assert after.use_count == 1
    assert after.review_at is not None
    assert after.review_at > db.format_time(datetime.now(UTC) + timedelta(days=89))
    assert present(memory.get(conn, wrong.id)).wrong_run_id == run.id
    [item] = memory_attention.items(conn, load(canopy_env.root, canopy_env.user_file))
    assert item.reason == "lesson_wrong"
    assert [m.id for m in memories(conn) if m.status is MemoryStatus.PENDING] == []
    assert present(memory.run_memory(conn, run.id)).refused == "[]"


def test_a_feedback_plan_cites_the_lessons_it_relied_on(
    scenario: Scenario,
    git_pool: GitPool,
    github_state: Path,
) -> None:
    conn = scenario.conn
    with_a_pr(scenario)
    scenario.configures("private", memory=memory_modes(proposals="use"))
    lesson = promoted(conn, scenario.env, repo="repo")
    github_shows(github_state, ALICES_COMMENT)
    planner = planner_does(plan=FEEDBACK_TEXT, result={**FEEDBACK_PLANNED, "memory_used": [lesson.id]})
    run = scenario.run(dispatches(kind=RunKind.FEEDBACK_PLAN), worker=planner)
    assert memory.citations(conn, run.id) == {lesson.id: MemoryCited.USED}
    assert present(memory.get(conn, lesson.id)).use_count == 1


def test_while_lessons_record_a_plan_is_asked_for_no_memory_and_its_tool_refuses_what_it_cites(
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    conn = scenario.conn
    scenario.configures("private", memory=memory_modes(proposals="record"))
    lesson = promoted(conn, scenario.env, ticket="PROJ-2")
    sent = {"memory_used": [lesson.id]}
    planner = planner_does(plan="# Plan\n\nDo it.\n", result={"status": "done", "summary": "planned it", **sent})
    run = scenario.run(dispatches(kind=RunKind.PLAN), worker=planner)
    assert (run.status, json.loads(present(run.row.result_json))["harness"]) == (
        RunStatus.UNKNOWN,
        "the planner reported no result",
    )
    assert HEADING not in run.prompt
    assert memory.get(conn, lesson.id) == lesson
    assert [m.id for m in memories(conn) if m.status is MemoryStatus.PENDING] == []


def test_a_feedback_plan_hears_lessons_as_the_resume_it_plans_does(
    scenario: Scenario,
    git_pool: GitPool,
    github_state: Path,
) -> None:
    """A feedback plan's prompt carries the lessons, so it plans its resume knowing what the operator told every run."""
    conn = scenario.conn
    with_a_pr(scenario)
    scenario.configures("private", memory=memory_modes(proposals="use"))
    lesson = promoted(conn, scenario.env, repo="repo")
    github_shows(github_state, ALICES_COMMENT)
    planner = planner_does(plan=FEEDBACK_TEXT, result=FEEDBACK_PLANNED)
    run = scenario.run(dispatches(kind=RunKind.FEEDBACK_PLAN), worker=planner)
    assert f"{HEADING}\n\nLessons the operator promoted" in run.prompt
    assert f"Lesson {lesson.id}, `api-tests`, for `repo`:\n> {LESSON}" in run.prompt
    assert [m.id for m in memory.read_by(conn, run.id)] == [lesson.id]


def test_a_used_lesson_is_pushed_back_from_review_and_a_wrong_one_raises_lesson_wrong(
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    conn, canopy_env = scenario.conn, scenario.env
    scenario.configures("private", memory=memory_modes(proposals="use"))
    used = promoted(conn, canopy_env)
    wrong = promoted(conn, canopy_env, "Never run the linter.", key="lint")
    soon = db.format_time(datetime.now(UTC) + timedelta(days=1))
    conn.execute("UPDATE memories SET review_at = ? WHERE scope = 'lesson'", (soon,))
    run = scenario.run(WORK, worker=pushes(memory_used=[used.id, wrong.id], memory_wrong=[wrong.id]))
    after_used, after_wrong = memory.get(conn, used.id), memory.get(conn, wrong.id)
    assert after_used is not None
    assert after_wrong is not None
    assert after_used.review_at is not None
    assert after_used.review_at > db.format_time(datetime.now(UTC) + timedelta(days=89))
    # The operator's word: reported wrong, not retired, and not counted as used.
    assert (after_wrong.status, after_wrong.wrong_run_id, after_wrong.use_count) == (
        MemoryStatus.ACTIVE,
        run.id,
        0,
    )
    cfg = load(canopy_env.root, canopy_env.user_file)
    [item] = memory_attention.items(conn, cfg)
    assert (item.ticket_key, item.reason) == (None, "lesson_wrong")
    assert f"lesson {wrong.id} (run {run.id}) wrong" in item.detail
    scenario.operator("memory", "renew", str(wrong.id))
    assert memory_attention.items(conn, cfg) == []


def test_memory_lessons_counts_the_runs_that_read_a_lesson_apart_from_those_that_cited_it(
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    conn, canopy_env = scenario.conn, scenario.env
    scenario.configures("private", memory=memory_modes(proposals="use"))
    lesson = promoted(conn, canopy_env)
    scenario.run(WORK, worker=pushes(memory_used=[lesson.id]))
    vouched = present(memory.get(conn, lesson.id)).review_at
    # Served to another ticket's run that said nothing of it: a read, not a citation, so it is not pushed back from
    # review, or a lesson every run reads would never come up for it.
    quiet = scenario.run(dispatches("PROJ-2", slug="work"), worker=pushes())
    cited = present(memory.get(conn, lesson.id))
    assert cited.review_at == vouched
    started = present(db.get_run(conn, quiet.id)).started_at
    out = scenario.operator("memory", "lessons").out
    assert f"read by 2 runs (last at {started}), cited by 1 (last at {cited.last_used_at})" in out
    [found] = json.loads(scenario.operator("memory", "lessons", "--json").out)["lessons"]
    assert (found["read_count"], found["last_read_at"], found["use_count"]) == (2, started, 1)


def test_memory_lessons_all_lists_replaced_and_forgotten_lessons_with_their_reads_and_citations(
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    """`--all` lists each lesson out of force too, a forgotten one as a tombstone, each with its reads and citations."""
    conn, canopy_env = scenario.conn, scenario.env
    scenario.configures("private", memory=memory_modes(proposals="use"))
    old = promoted(conn, canopy_env)
    gone = promoted(conn, canopy_env, "Lint first.", key="lint", ticket="PROJ-2")
    ran = scenario.run(WORK, worker=pushes(memory_used=[old.id]))
    started = present(db.get_run(conn, ran.id)).started_at
    cited = present(memory.get(conn, old.id)).last_used_at
    scenario.operator("memory", "edit", str(old.id), "--text", "Newer words.")
    scenario.operator("memory", "forget", str(gone.id))
    [new] = memory.active_lessons(conn)
    assert [m["id"] for m in json.loads(scenario.operator("memory", "lessons", "--json").out)["lessons"]] == [new.id]
    in_force = (
        f"\n  {new.id}  `api-tests`; edited from lesson {old.id} at {new.approved_at} from proposal "
        f"{old.promoted_from}; review at {new.review_at}; read by no run\n      Newer words.\n"
    )
    shown = scenario.operator("memory", "lessons").out
    assert in_force in shown
    assert f"\n  {old.id}  " not in shown
    assert "`lint`" not in shown
    out = scenario.operator("memory", "lessons", "--all").out
    # The lesson in force first, its line as the listing without --all prints it, then the version it replaced.
    assert in_force in out
    assert (
        f"\n  {old.id}  `api-tests`  superseded, edited into lesson {new.id}; promoted at {old.approved_at} from "
        f"proposal {old.promoted_from}; read by 1 run (last at {started}), cited by 1 (last at {cited})\n"
    ) in out
    assert f"\n  {gone.id}  `lint`  invalid, forgotten; promoted at {gone.approved_at} from proposal " in out
    assert f"read by 1 run (last at {started}), cited by none\n      (text deleted)\n" in out
    listed = json.loads(scenario.operator("memory", "lessons", "--all", "--json").out)["lessons"]
    fields = ("id", "status", "why", "read_count", "use_count", "text")
    assert [{k: m[k] for k in fields} for m in listed] == [
        {"id": new.id, "status": "active", "why": None, "read_count": 0, "use_count": 0, "text": "Newer words."},
        {
            "id": old.id,
            "status": "superseded",
            "why": f"edited into lesson {new.id}",
            "read_count": 1,
            "use_count": 1,
            "text": LESSON,
        },
        {"id": gone.id, "status": "invalid", "why": "forgotten", "read_count": 1, "use_count": 0, "text": None},
    ]
    refused = scenario.operator("memory", "lessons", "--all", "--digest", code=2)
    assert "--all lists lessons: give it without --digest" in refused.err


def test_review_dates_raise_one_lesson_review_once_lessons_are_in_use(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
) -> None:
    with_memory(canopy_env, proposals="record")
    old = [promoted(conn, canopy_env, f"Old lesson {i}.", key=f"old-{i}").id for i in range(3)]
    fresh = promoted(conn, canopy_env, "A fresh lesson.", key="fresh")
    long_ago = db.format_time(datetime.now(UTC) - timedelta(days=200))
    conn.executemany(
        "UPDATE memories SET approved_at = ?, review_at = ? WHERE id = ?",
        [(long_ago, db.format_time(datetime.now(UTC) - timedelta(days=110)), i) for i in old],
    )
    assert memory_attention.items(conn, load(canopy_env.root, canopy_env.user_file)) == []
    with_memory(canopy_env, proposals="use")
    [item] = memory_attention.items(conn, load(canopy_env.root, canopy_env.user_file))
    assert item.reason == "lesson_review"
    assert f"lessons {', '.join(map(str, old))} are due for review" in item.detail
    assert str(fresh.id) not in item.detail.split(" are due")[0]


@pytest.mark.parametrize(
    "args",
    [
        ["promote", "1"],
        ["reject", "1"],
        ["renew", "1"],
        ["pin", "1"],
        ["unpin", "1"],
        ["edit", "1", "--text", "x"],
        ["edit", "1", "--key", "x"],
    ],
)
def test_promote_reject_renew_pin_and_edit_refuse_inside_a_run(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    args: Iterable[str],
) -> None:
    with_memory(canopy_env, proposals="use")
    proposed(conn)
    with in_run(7):
        assert main(["memory", *args]) == 1
    assert memories(conn)[0].status is MemoryStatus.PENDING


def test_promote_refuses_while_proposals_are_off(canopy_env: CanopyEnv, conn: sqlite3.Connection) -> None:
    proposal = proposed(conn)
    with pytest.raises(Exception, match=r"memory\.proposals is off"):
        memory_manage.promote(conn, load(canopy_env.root, canopy_env.user_file), proposal)


def test_promote_takes_the_operators_words_and_supersedes_the_lesson_under_its_key(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
) -> None:
    with_memory(canopy_env, proposals="use")
    first = promoted(conn, canopy_env)
    cfg = load(canopy_env.root, canopy_env.user_file)
    again = memory_manage.promote(conn, cfg, proposed(conn, "Different words."), text="  Use `make test-api`. ")
    assert again.superseded == first.id
    assert (again.lesson.body, again.served) == ("Use `make test-api`.", True)
    old = present(memory.get(conn, first.id))
    assert (old.status, old.why) == (MemoryStatus.SUPERSEDED, f"superseded by lesson {again.lesson.id}")
    with pytest.raises(Exception, match="hides text"):
        memory_manage.promote(conn, cfg, proposed(conn, "Third."), text="bad\u202etext")


def test_promote_makes_a_note_a_lesson_and_leaves_the_note_its_tickets(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with_memory(canopy_env, proposals="record")
    # Its ticket marked done invalidated it, and what it taught may still be worth keeping.
    note = noted(conn, status="invalid")
    assert main(["memory", "promote", str(note), "--repo", "repo"]) == 0
    lesson = memories(conn)[-1]
    assert capsys.readouterr().out.startswith(
        f"Note {note} is lesson {lesson.id} (`lint`) for repo, due for review at {lesson.review_at}.\n",
    )
    assert (lesson.scope, lesson.author, lesson.promoted_from, lesson.repo, lesson.ticket_key, lesson.body) == (
        "lesson",
        "operator",
        note,
        "repo",
        None,
        LESSON,
    )
    assert (memories(conn)[0].status, memories(conn)[0].why) == (MemoryStatus.INVALID, None)
    assert main(["memory", "lessons"]) == 0
    assert f"from note {note} of {KEY};" in capsys.readouterr().out
    # Without --repo, a note's lesson is every repository's.
    again = memory_manage.promote(
        conn,
        load(canopy_env.root, canopy_env.user_file),
        noted(conn, "Run `make lint` twice."),
    )
    assert (again.lesson.repo, again.superseded) == (None, lesson.id)


def test_promote_refuses_a_lesson_a_forgotten_note_and_a_repository_not_in_the_map(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with_memory(canopy_env, proposals="record")
    cfg = load(canopy_env.root, canopy_env.user_file)
    lesson = promoted(conn, canopy_env)
    with pytest.raises(Exception, match=f"no proposal or note has id {lesson.id}"):
        memory_manage.promote(conn, cfg, lesson.id)
    note = noted(conn, "Run `make lint` twice.")
    capsys.readouterr()
    assert main(["memory", "promote", str(note), "--repo", "nowhere"]) == 1
    assert "'nowhere' is not a repository in this workspace (repo)" in capsys.readouterr().err
    memory_manage.forget(conn, note)
    with pytest.raises(Exception, match=f"note {note}'s text is gone: forgotten"):
        memory_manage.promote(conn, cfg, note)
    assert [m.scope for m in memories(conn)].count(MemoryScope.LESSON) == 1


def test_promoting_a_private_tickets_note_in_its_own_words_warns(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with_memory(canopy_env, proposals="use")
    note = noted(conn, private=True)
    assert main(["memory", "promote", str(note)]) == 0
    out = capsys.readouterr().out
    assert "Warning: its text is from a private ticket's run" in out
    assert "Every run dispatched from now on reads it." in out
    assert main(["memory", "promote", str(note), "--text", "Run `make lint` twice."]) == 0
    assert "Warning" not in capsys.readouterr().out


def test_edit_writes_a_new_version_and_keeps_the_old_one_as_the_lessons_history(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with_memory(canopy_env, proposals="use")
    first = promoted(conn, canopy_env)
    # A run reported it wrong: the edit is the operator's answer, so the new version carries no report.
    reporter = present(memory.get(conn, present(first.promoted_from))).run_id
    conn.execute("UPDATE memories SET wrong_at = ?, wrong_run_id = ? WHERE id = ?", (db.now(), reporter, first.id))
    words = "Run the API's tests with `make test-api`, which loads its fixtures."
    assert main(["memory", "edit", str(first.id), "--text", f"  {words} "]) == 0
    lesson = memories(conn)[-1]
    assert capsys.readouterr().out == (
        f"Lesson {first.id} is edited into lesson {lesson.id} (`api-tests`), version 2, due for review at "
        f"{lesson.review_at}. Lesson {first.id} stays in its history.\n"
        "Every run dispatched from now on reads the new version.\n"
    )
    assert (lesson.key, lesson.body, lesson.status, lesson.author) == ("api-tests", words, "active", "operator")
    assert (lesson.supersedes, lesson.promoted_from, lesson.wrong_at, lesson.use_count) == (first.id, first.id, None, 0)
    assert memory.edited(lesson)
    assert not memory.edited(first)
    old = present(memory.get(conn, first.id))
    assert (old.status, old.why, old.body) == (MemoryStatus.SUPERSEDED, f"edited into lesson {lesson.id}", LESSON)
    # Runs are served the new words alone.
    assert memory.lessons_digest(conn, None, cite=True).ids == (lesson.id,)
    # The lesson still names the proposal it was promoted from, past the edit.
    proposal = present(memory.origin(conn, lesson))
    assert (proposal.scope, proposal.id) == (MemoryScope.PROPOSAL, first.promoted_from)
    assert main(["memory", "lessons"]) == 0
    assert f"edited from lesson {first.id} at {lesson.approved_at} from proposal {proposal.id};" in (
        capsys.readouterr().out
    )
    assert main(["memory", "history", str(first.id)]) == 0
    out = capsys.readouterr().out
    assert out.startswith("Lesson `api-tests`: 2 versions, newest first.\n")
    assert out.index(f"v2  {lesson.id}  active;") < out.index(f"v1  {first.id}  superseded, edited into lesson")
    assert f"v1  {first.id}  superseded, edited into lesson {lesson.id}; promoted at" in out
    assert out.count("  <-") == 1


def test_edit_moves_a_lesson_between_repositories_and_a_promote_over_it_is_its_next_version(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
) -> None:
    with_memory(canopy_env, proposals="record")
    cfg = load(canopy_env.root, canopy_env.user_file)
    first = promoted(conn, canopy_env)
    narrowed = memory_manage.edit(conn, cfg, first.id, repo="repo", repos=["repo"])
    assert (narrowed.lesson.repo, narrowed.lesson.body, narrowed.version, narrowed.served) == ("repo", LESSON, 2, False)
    widened = memory_manage.edit(conn, cfg, narrowed.lesson.id, every_repo=True)
    assert (widened.lesson.repo, widened.version) == (None, 3)
    again = memory_manage.promote(conn, cfg, proposed(conn, "Different words."))
    assert again.superseded == widened.lesson.id
    assert not memory.edited(again.lesson)
    versions = memory.history(conn, narrowed.lesson.id)
    assert [m.id for m in versions] == [again.lesson.id, widened.lesson.id, narrowed.lesson.id, first.id]
    assert [memory.version(conn, m) for m in versions] == [4, 3, 2, 1]
    # A lesson forgotten ends its history: one promoted under its key after starts another.
    memory_manage.forget(conn, again.lesson.id)
    fresh = memory_manage.promote(conn, cfg, proposed(conn, "Third words.")).lesson
    assert [m.id for m in memory.history(conn, fresh.id)] == [fresh.id]
    assert len(memory.history(conn, first.id)) == 4


def test_a_rename_keeps_the_lessons_words_review_report_and_counts_and_its_old_key_leads_to_it(
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    conn = scenario.conn
    scenario.configures("private", memory=memory_modes(proposals="use"))
    first = promoted(conn, scenario.env, key="remove-foo-from-image")
    scenario.run(WORK, worker=pushes(memory_used=[first.id]))
    reporter = present(memory.get(conn, present(first.promoted_from))).run_id
    conn.execute("UPDATE memories SET wrong_at = ?, wrong_run_id = ? WHERE id = ?", (db.now(), reporter, first.id))
    before = present(memory.get(conn, first.id))
    counted = scenario.operator("memory", "lessons").out
    use = counted[counted.index("read by") : counted.index("; run")]
    out = scenario.operator("memory", "edit", str(first.id), "--key", "remove-tool-from-image").out
    lesson = memories(conn)[-1]
    assert out == (
        f"Lesson {first.id} (`remove-foo-from-image`) is renamed into lesson {lesson.id} (`remove-tool-from-image`), "
        f"version 2, due for review at {before.review_at}. Lesson {first.id} stays in its history.\n"
        "Its words are the same, so it keeps its review date, any report that it is wrong, reads, and citations.\n"
        "Every run dispatched from now on reads the new version.\n"
    )
    assert (lesson.key, lesson.body, lesson.supersedes, lesson.promoted_from) == (
        "remove-tool-from-image",
        LESSON,
        first.id,
        first.id,
    )
    assert (lesson.review_at, lesson.wrong_at, lesson.wrong_run_id, lesson.use_count, lesson.last_used_at) == (
        before.review_at,
        before.wrong_at,
        before.wrong_run_id,
        before.use_count,
        before.last_used_at,
    )
    assert present(memory.renamed_from(conn, lesson)).id == first.id
    old = present(memory.get(conn, first.id))
    assert (old.key, old.status, old.why) == (
        "remove-foo-from-image",
        MemoryStatus.SUPERSEDED,
        f"renamed into lesson {lesson.id}",
    )
    listed = scenario.operator("memory", "lessons").out
    assert f"renamed from `remove-foo-from-image` (lesson {first.id}) at {lesson.approved_at} from proposal" in listed
    assert use in listed
    history = scenario.operator("memory", "history", str(lesson.id)).out
    assert history.startswith("Lesson `remove-tool-from-image` (formerly `remove-foo-from-image`): 2 versions")
    assert f"v2  {lesson.id} `remove-tool-from-image`  active;" in history
    assert f"v1  {first.id} `remove-foo-from-image`  superseded, renamed into lesson {lesson.id};" in history
    found = scenario.operator("memory", "search", "remove-foo-from-image").out
    assert f"Lesson {first.id}, `remove-foo-from-image`, superseded (renamed into lesson {lesson.id}), " in found
    assert f"now lesson {lesson.id} `remove-tool-from-image`:" in found


def test_a_run_that_read_a_lesson_renamed_since_cites_the_lesson_in_force(
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    conn = scenario.conn
    scenario.configures("private", memory=memory_modes(proposals="use"))
    first = promoted(conn, scenario.env)
    wrong = promoted(conn, scenario.env, "Never run the linter.", key="lint")
    working = scenario.starts(WORK, worker=pushes(memory_used=[first.id], memory_wrong=[wrong.id]))
    scenario.operator("memory", "edit", str(first.id), "--key", "api-test-fixtures")
    scenario.operator("memory", "edit", str(wrong.id), "--key", "skip-the-linter")
    run = working.finishes()
    lesson, reported = memories(conn)[-2:]
    assert (lesson.use_count, reported.wrong_run_id) == (1, run.id)
    # The citation stays on the read, which names the version the run was shown.
    assert memory.citations(conn, run.id) == {first.id: "used", wrong.id: "wrong"}
    assert memory.reads(conn, [lesson.id])[lesson.id].count == 1


def test_a_rename_with_new_words_is_an_edit_and_the_old_key_is_free_for_another_lesson(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with_memory(canopy_env, proposals="record")
    cfg = load(canopy_env.root, canopy_env.user_file)
    first = promoted(conn, canopy_env)
    other = promoted(conn, canopy_env, "Run `make lint` twice.", key="lint")
    soon = db.format_time(datetime.now(UTC) + timedelta(days=1))
    conn.execute("UPDATE memories SET review_at = ?, use_count = 3 WHERE id = ?", (soon, first.id))
    with pytest.raises(Exception, match=f"lesson {other.id} is in force under `lint`"):
        memory_manage.edit(conn, cfg, first.id, key="lint")
    edited = memory_manage.edit(conn, cfg, first.id, key="api-test-fixtures", text="Newer words.")
    lesson = edited.lesson
    assert not edited.renamed_alone
    assert memory.renamed_from(conn, lesson) is None
    assert (lesson.key, lesson.use_count) == ("api-test-fixtures", 0)
    assert present(lesson.review_at) > soon
    assert present(memory.get(conn, first.id)).why == f"renamed and edited into lesson {lesson.id}"
    assert main(["memory", "lessons"]) == 0
    assert f"renamed from `api-tests` and edited (lesson {first.id}) at" in capsys.readouterr().out
    # The old key is free: a lesson promoted under it is a lesson of its own, which replaces nothing.
    again = memory_manage.promote(conn, cfg, proposed(conn, "Different words."))
    assert (again.lesson.key, again.superseded) == ("api-tests", None)
    assert [m.id for m in memory.history(conn, again.lesson.id)] == [again.lesson.id]


@pytest.mark.parametrize(
    ("args", "refusal"),
    [
        (["--text", f" {LESSON}"], "(unchanged): lesson {id} already says that, to every run"),
        (["--every-repo"], "(unchanged): lesson {id} already says that, to every run"),
        (["--repo", "nowhere"], "(unknown_repo): 'nowhere' is not a repository in this workspace (repo)"),
        (["--text", "x" * 601], "(bad_text): the lesson's its text is 601 characters, over 600"),
        (["--text", "bad\u202etext"], "(bad_text): the lesson's its text holds U+202E"),
        (["--key", "api-tests"], "(unchanged): lesson {id} already says that, to every run, as `api-tests`"),
        (["--key", "API tests"], "(bad_key): the lesson's its key is not lowercase words joined by hyphens"),
    ],
)
def test_edit_refuses_what_changes_nothing_or_breaks_the_bounds(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    capsys: pytest.CaptureFixture[str],
    args: Iterable[str],
    refusal: str,
) -> None:
    with_memory(canopy_env, proposals="record")
    lesson = promoted(conn, canopy_env)
    capsys.readouterr()
    assert main(["memory", "edit", str(lesson.id), *args]) == 1
    assert f"edit refused {refusal.format(id=lesson.id)}" in capsys.readouterr().err
    assert [m.id for m in memory.history(conn, lesson.id)] == [lesson.id]


def test_edit_takes_only_a_lesson_in_force_and_needs_proposals_on(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with_memory(canopy_env, proposals="record")
    first = promoted(conn, canopy_env)
    assert main(["memory", "edit", str(first.id)]) == 2
    assert "name what changes: --text, --key, --repo, or --every-repo" in capsys.readouterr().err
    assert main(["memory", "edit", str(first.id), "--repo", "repo", "--every-repo"]) == 2
    capsys.readouterr()
    assert main(["memory", "edit", str(first.id), "--text", "Newer words."]) == 0
    capsys.readouterr()
    # The old version is history now: an edit names the version in force.
    assert main(["memory", "edit", str(first.id), "--text", "Newest words."]) == 1
    assert (
        f"edit refused (unknown): no lesson in force has id {first.id}: superseded, edited into lesson"
        in capsys.readouterr().err
    )
    assert main(["memory", "edit", str(first.promoted_from), "--text", "A proposal."]) == 1
    assert f"no lesson in force has id {first.promoted_from}" in capsys.readouterr().err
    with_memory(canopy_env, ticket_notes="use")
    assert main(["memory", "edit", str(memories(conn)[-1].id), "--text", "Off."]) == 1
    assert "edit refused (off): memory.proposals is off" in capsys.readouterr().err


def test_forgetting_a_lesson_names_the_versions_that_keep_their_text(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with_memory(canopy_env, proposals="record")
    cfg = load(canopy_env.root, canopy_env.user_file)
    first = promoted(conn, canopy_env)
    lesson = memory_manage.edit(conn, cfg, first.id, text="Newer words.").lesson
    assert main(["memory", "forget", str(lesson.id)]) == 0
    assert (
        f"Its other versions keep their text ({first.id}): forget each too if the words must go. "
        f"`canopy memory history {lesson.id}` shows them.\n"
    ) in capsys.readouterr().out
    assert main(["memory", "forget", str(first.id)]) == 0
    assert "other versions" not in capsys.readouterr().out
    assert [m.body for m in memory.history(conn, lesson.id)] == [None, None]


def test_a_notes_history_is_each_note_under_its_key(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with_memory(canopy_env, ticket_notes="use")
    first = noted(conn, "The lint step fails on a stale cache.", status="superseded")
    with in_tick(conn) as tick_id:
        cur = conn.execute(
            "INSERT INTO memories (scope, ticket_key, key, body, status, author, run_id, tick_id, supersedes, "
            "created_at) VALUES ('ticket', ?, 'lint', 'Clearing the cache fixed lint.', 'active', 'worker', "
            "(SELECT run_id FROM memories WHERE id = ?), ?, ?, ?)",
            (KEY, first, tick_id, first, db.now()),
        )
    second = int(cur.lastrowid or 0)
    assert [m.id for m in memory.history(conn, first)] == [second, first]
    assert main(["memory", "history", str(second)]) == 0
    out = capsys.readouterr().out
    assert out.startswith(f"Note `lint` of {KEY}: 2 versions, newest first.\n")
    assert f"v2  {second}  active; by run" in out
    assert main(["memory", "history", "999"]) == 1
    assert "no memory has id 999" in capsys.readouterr().err


def test_reject_ends_a_proposal(canopy_env: CanopyEnv, conn: sqlite3.Connection) -> None:
    with_memory(canopy_env, proposals="record")
    proposal = proposed(conn)
    assert main(["memory", "reject", str(proposal)]) == 0
    assert (memories(conn)[0].status, memories(conn)[0].why) == (MemoryStatus.INVALID, "rejected")
    assert main(["memory", "promote", str(proposal)]) == 1


def test_proposals_past_the_bounds_are_refused(scenario: Scenario, git_pool: GitPool) -> None:
    conn = scenario.conn
    scenario.configures("private", memory=memory_modes(proposals="record"))
    promoted(conn, scenario.env)
    run = scenario.run(
        WORK,
        worker=pushes(
            proposals=[
                {"key": "elsewhere", "text": "About a repository this run never leased.", "repo": "web"},
                {"key": "repeat", "text": LESSON.lower()},
                {"key": "fine", "text": "Fine."},
                {"key": "fourth", "text": "Past the cap."},
            ],
        ),
    )
    assert [m.key for m in memory.pending_proposals(conn)] == ["fine"]
    rendered = present(memory.run_memory(conn, run.id))
    assert [(r.key, r.why) for r in memory.refused_of(rendered)] == [
        ("elsewhere", "its repository is not one the run worked in"),
        ("repeat", f"it repeats lesson {memories(conn)[1].id}"),
        ("fourth", "past the 3 proposals a run may make"),
    ]


def test_the_queue_refuses_the_twenty_first_pending_proposal(scenario: Scenario, git_pool: GitPool) -> None:
    conn = scenario.conn
    scenario.configures("private", memory=memory_modes(proposals="record"))
    for i in range(memory.MAX_PENDING):
        proposed(conn, f"Proposal {i}.", key=f"p{i}")
    run = scenario.run(WORK, worker=pushes(proposals=[{"key": "one-more", "text": "The twenty-first."}]))
    assert len(memory.pending_proposals(conn)) == memory.MAX_PENDING
    rendered = present(memory.run_memory(conn, run.id))
    assert [r.why for r in memory.refused_of(rendered)] == ["20 proposals already wait on the operator"]


#: The overseer dispatches PROJ-2's implement, a ticket other than KEY's.
OTHER: Final = "PROJ-2"
WORK_OTHER: Final = dispatches(OTHER, slug="work")


def seconds_of(conn: sqlite3.Connection, proposal: int) -> list[tuple[str, int]]:
    """The tickets that seconded `proposal`, each with the run that did."""
    return [(s.ticket_key, s.run_id) for s in memory.seconds(conn, [proposal]).get(proposal, [])]


def test_a_proposal_made_again_by_another_tickets_run_is_a_second_not_a_row(
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    conn = scenario.conn
    scenario.configures("private", memory=memory_modes(proposals="record"))
    proposal = proposed(conn, key="api-tests", repo="repo")
    again = {"key": "api-tests", "text": "The API's tests need `make test-api`.", "repo": "repo"}
    first = scenario.run(WORK_OTHER, worker=pushes(proposals=[again]))
    assert [m.id for m in memory.pending_proposals(conn)] == [proposal]
    assert seconds_of(conn, proposal) == [(OTHER, first.id)]
    assert memory.refused_of(present(memory.run_memory(conn, first.id))) == []
    # One ticket's runs count once, and the proposal's own ticket never seconds it.
    later = scenario.run(WORK_OTHER, worker=pushes(proposals=[again]))
    own = scenario.run(WORK, worker=pushes(proposals=[again]))
    assert seconds_of(conn, proposal) == [(OTHER, first.id)]
    assert [m.id for m in memory.pending_proposals(conn)] == [proposal]
    assert [r.why for r in memory.refused_of(present(memory.run_memory(conn, later.id)))] == [
        f"its ticket seconded proposal {proposal} already, in run {first.id}",
    ]
    assert [r.why for r in memory.refused_of(present(memory.run_memory(conn, own.id)))] == [
        f"its ticket made proposal {proposal} already",
    ]


def test_a_proposal_in_a_pending_ones_words_seconds_it_but_another_repository_is_a_new_proposal(
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    conn = scenario.conn
    scenario.configures("private", memory=memory_modes(proposals="record"))
    proposal = proposed(conn, key="api-tests")
    run = scenario.run(
        WORK_OTHER,
        worker=pushes(
            proposals=[
                {"key": "testing", "text": LESSON.upper()},
                {"key": "api-tests", "text": "About this repository alone.", "repo": "repo"},
            ],
        ),
    )
    assert seconds_of(conn, proposal) == [(OTHER, run.id)]
    assert [(m.key, m.repo, m.ticket_key) for m in memory.pending_proposals(conn)] == [
        ("api-tests", None, KEY),
        ("api-tests", "repo", OTHER),
    ]


def test_a_second_takes_no_place_in_the_full_queue(scenario: Scenario, git_pool: GitPool) -> None:
    conn = scenario.conn
    scenario.configures("private", memory=memory_modes(proposals="record"))
    first, *_ = [proposed(conn, f"Proposal {i}.", key=f"p{i}") for i in range(memory.MAX_PENDING)]
    run = scenario.run(WORK_OTHER, worker=pushes(proposals=[{"key": "p0", "text": "Proposal zero, again."}]))
    assert memory.refused_of(present(memory.run_memory(conn, run.id))) == []
    assert seconds_of(conn, first) == [(OTHER, run.id)]
    assert len(memory.pending_proposals(conn)) == memory.MAX_PENDING


def test_memory_proposals_lists_the_most_seconded_first_with_who_seconded_it(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with_memory(canopy_env, proposals="record")
    older = proposed(conn, key="older")
    seconded = proposed(conn, "A lesson two tickets reached.", key="seconded", repo="repo")
    others = [proposed(conn, "Another ticket's.", key="other", ticket=t) for t in ("PROJ-2", "PROJ-3")]
    rows = [
        (seconded, t, present(memory.get(conn, p)).run_id) for t, p in zip(("PROJ-2", "PROJ-3"), others, strict=True)
    ]
    with db.transaction(conn):
        records.insert_rows(records.ProposalSecond, ("memory_id", "ticket_key", "run_id")).many(conn, rows)
    assert [m.id for m in memory.pending_proposals(conn)][:2] == [seconded, older]
    assert main(["memory", "proposals"]) == 0
    out = capsys.readouterr().out
    assert out.index(f"  {seconded}  `seconded`") < out.index(f"  {older}  `older`")
    assert f"seconded by 2 tickets: PROJ-2 (run {rows[0][2]}), PROJ-3 (run {rows[1][2]})\n" in out
    assert main(["memory", "proposals", "--json"]) == 0
    listed = json.loads(capsys.readouterr().out)["proposals"]
    assert [(p["id"], p["seconds"]) for p in listed][:2] == [
        (seconded, [{"ticket": "PROJ-2", "run_id": rows[0][2]}, {"ticket": "PROJ-3", "run_id": rows[1][2]}]),
        (older, []),
    ]


def test_a_proposal_nobody_reviews_expires_after_fourteen_days(canopy_env: CanopyEnv, conn: sqlite3.Connection) -> None:
    old, new = proposed(conn, key="old"), proposed(conn, "A newer one.", key="new")
    conn.execute(
        "UPDATE memories SET created_at = ? WHERE id = ?",
        (db.format_time(datetime.now(UTC) - timedelta(days=15)), old),
    )
    ctx = context(canopy_env)
    with in_tick(conn) as tick_id:
        assert memory_reconcile.run(ctx, logs.for_tick(tick_id)) == 1
    by_id = {m.id: m for m in memories(conn)}
    assert (by_id[old].status, by_id[old].why) == (MemoryStatus.INVALID, "expired")
    assert by_id[new].status is MemoryStatus.PENDING


def test_a_done_tickets_pending_proposals_raise_memory_proposal_for_the_operator_alone(scenario: Scenario) -> None:
    conn = scenario.conn
    scenario.configures("private", memory=memory_modes(proposals="record"))
    ids = [proposed(conn, key="api-tests"), proposed(conn, "Another one.", key="other")]
    cfg = load(scenario.env.root, scenario.env.user_file)
    assert memory_attention.items(conn, cfg) == []
    db.set_ticket(conn, KEY, "repo", done=True)
    [item] = memory_attention.items(conn, cfg)
    assert (item.ticket_key, item.reason) == (KEY, "memory_proposal")
    assert item.detail.startswith(f"proposals {ids[0]}, {ids[1]} from {KEY}'s runs wait on you")
    # Another ticket left to the overseer, so it runs; KEY, done, is not listed to it.
    scenario.tick(*waits("PROJ-2"))
    assert scenario.attention() == [(KEY, "memory_proposal")]
    assert "memory_proposal" not in str(scenario.state())
    assert attention.for_overseer(conn) == []


def test_memory_proposals_lists_each_with_its_provenance_and_warns_of_a_private_ticket(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with_memory(canopy_env, proposals="record")
    proposal = proposed(conn, "Use `make test-api`\u200b.", repo="repo")
    conn.execute("UPDATE runs SET private = 1, status = 'done'")
    assert main(["memory", "proposals"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("ticket notes: Off.")
    assert "lessons: Recording only. Workers propose lessons and you may promote them; no run reads them.\n" in out
    assert (
        f"  {proposal}  `api-tests` for repo; from {KEY}, private, run 1 (implement, done), its ticket not yet done"
        in out
    )
    assert "Use `make test-api`<U+200B>." in out
    assert "Warning: from a private ticket's run" in out


def test_the_memory_listings_print_json_for_an_agent_to_read(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with_memory(canopy_env, ticket_notes="record", proposals="record")
    note = noted(conn, "Run `make lint`\u200b first.", private=True)
    proposal = proposed(conn, repo="repo")
    lesson = promoted(conn, canopy_env, "Use `make test-api`.", key="test-api")
    assert main(["memory", "list", "--json"]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert listed["modes"] == {"ticket_notes": "record", "proposals": "record"}
    [entry] = listed["notes"]
    assert {k: entry[k] for k in ("id", "ticket", "key", "status", "run_id", "use_count", "text")} == {
        "id": note,
        "ticket": KEY,
        "key": "lint",
        "status": "active",
        "run_id": 1,
        "use_count": 0,
        # A character that hides text is named, as the text listing names it.
        "text": "Run `make lint`<U+200B> first.",
    }
    assert main(["memory", "proposals", "--json"]) == 0
    [waiting] = json.loads(capsys.readouterr().out)["proposals"]
    assert {k: v for k, v in waiting.items() if k != "created_at"} == {
        "id": proposal,
        "key": "api-tests",
        "repo": "repo",
        "ticket": KEY,
        "run_id": 2,
        "run_kind": "implement",
        "run_status": "done",
        "private": False,
        "ticket_done": False,
        "seconds": [],
        "text": LESSON,
    }
    assert main(["memory", "lessons", "--json"]) == 0
    [served] = json.loads(capsys.readouterr().out)["lessons"]
    assert {k: served[k] for k in ("id", "key", "repo", "made", "from", "use_count", "wrong_at", "text")} == {
        "id": lesson.id,
        "key": "test-api",
        "repo": None,
        "made": "promoted",
        "from": {"scope": "proposal", "id": lesson.promoted_from, "ticket": KEY, "run_id": 3},
        "use_count": 0,
        "wrong_at": None,
        "text": "Use `make test-api`.",
    }
    assert served["review_at"] == lesson.review_at


@pytest.mark.parametrize(
    "args",
    [
        ["memory", "list", KEY, "--digest", "--json"],
        ["memory", "list", "--run", "1", "--json"],
        ["memory", "lessons", "--digest", "--json"],
    ],
)
def test_json_is_for_the_listings_not_a_digest_or_a_run(canopy_env: CanopyEnv, args: list[str]) -> None:
    assert main(args) == 2


def test_with_proposals_at_use_the_cli_says_lessons_are_served(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with_memory(canopy_env, proposals="use")
    lesson = promoted(conn, canopy_env)
    assert main(["memory", "lessons", "--digest"]) == 0
    out = capsys.readouterr().out
    assert "The lessons, served to every run:" in out
    assert f"Lesson {lesson.id}, `api-tests`:\n> {LESSON}" in out


def read_by_runs(
    conn: sqlite3.Connection,
    lesson_id: int,
    count: int,
    *,
    cited: MemoryCited | None = None,
    at: datetime | None = None,
) -> None:
    """`count` runs of KEY, started at `at` or now, whose prompts carried lesson `lesson_id`; the first says `cited`."""
    started = db.format_time(at or datetime.now(UTC))
    with in_tick(conn) as tick_id:
        db.touch_ticket(conn, KEY, "repo")
        for n in range(count):
            run_id = db.insert_run(
                conn,
                tick_id=tick_id,
                key=KEY,
                kind=RunKind.IMPLEMENT,
                branch=BRANCH,
                slots=(),
                runs_dir=Path("/runs"),
            )
            conn.execute("UPDATE runs SET started_at = ? WHERE id = ?", (started, run_id))
            records.insert(records.MemoryRead, run_id=run_id, memory_id=lesson_id, cited=None if n else cited).run(
                conn,
            )


def test_a_lesson_many_runs_read_and_none_cited_comes_up_for_review_before_its_date(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
) -> None:
    """Reads against citations, not the calendar alone (#2231)."""
    with_memory(canopy_env, proposals="use")
    cfg = load(canopy_env.root, canopy_env.user_file)
    lesson = promoted(conn, canopy_env)
    read_by_runs(conn, lesson.id, memory.UNCITED_READS - 1)
    assert memory_attention.items(conn, cfg) == []
    read_by_runs(conn, lesson.id, 1)
    [item] = memory_attention.items(conn, cfg)
    assert item.reason == "lesson_review"
    assert item.detail.startswith(
        f"lesson {lesson.id} was read by {memory.UNCITED_READS} runs or more since last renewed or cited, and cited by "
        "none: renew each with `canopy memory renew ID`",
    )
    # Renewed, it starts over: the reads before count no more.
    an_hour_ago = db.format_time(datetime.now(UTC) - timedelta(hours=1))
    conn.execute("UPDATE runs SET started_at = ?", (an_hour_ago,))
    memory_manage.renew(conn, cfg, lesson.id)
    assert memory_attention.items(conn, cfg) == []


def test_a_citation_or_a_report_by_any_reader_and_a_pin_keep_a_lesson_from_looking_unrelied_on(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
) -> None:
    with_memory(canopy_env, proposals="use")
    used = promoted(conn, canopy_env, "Used once.", key="used")
    wrong = promoted(conn, canopy_env, "Reported once.", key="wrong")
    pinned = promoted(conn, canopy_env, "Pinned.", key="pinned")
    older = promoted(conn, canopy_env, "Read before it was last vouched for.", key="older")
    unrelied = promoted(conn, canopy_env, "Read and never cited.", key="unrelied")
    conn.execute("UPDATE memories SET pinned_at = ?, review_at = NULL WHERE id = ?", (db.now(), pinned.id))
    read_by_runs(conn, used.id, memory.UNCITED_READS, cited=MemoryCited.USED)
    read_by_runs(conn, wrong.id, memory.UNCITED_READS, cited=MemoryCited.WRONG)
    read_by_runs(conn, pinned.id, memory.UNCITED_READS)
    read_by_runs(conn, older.id, memory.UNCITED_READS, at=datetime.now(UTC) - timedelta(days=1))
    read_by_runs(conn, unrelied.id, memory.UNCITED_READS)
    lessons = [used, wrong, pinned, older, unrelied]
    assert memory.uncited(conn, [present(memory.get(conn, m.id)) for m in lessons]) == {unrelied.id}


def test_the_digests_cap_leaves_out_a_lesson_no_run_relies_on_before_older_ones(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
) -> None:
    with_memory(canopy_env, proposals="use")
    # Enough lessons of 500 characters that the cap leaves some out, whatever it is.
    count = memory.MAX_LESSONS_DIGEST // 500 + 2
    ids = [promoted(conn, canopy_env, f"lesson {i} " + "z" * 500, key=f"k{i:02}").id for i in range(count)]
    # The last promoted is the most recently vouched for, so the cap keeps it, until no run relies on it.
    assert ids[-1] in memory.lessons_digest(conn, None, cite=False).ids
    read_by_runs(conn, ids[-1], memory.UNCITED_READS)
    digest = memory.lessons_digest(conn, None, cite=False)
    assert ids[-1] not in digest.ids
    assert digest.left_out == count - len(digest.ids)


def test_many_lessons_due_raise_one_short_item_naming_the_longest_overdue(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
) -> None:
    with_memory(canopy_env, proposals="use")
    ids = [promoted(conn, canopy_env, f"Lesson number {i}.", key=f"lesson-{i}").id for i in range(25)]
    # The later a lesson was promoted here, the longer it has been due.
    now = datetime.now(UTC)
    conn.executemany(
        "UPDATE memories SET review_at = ? WHERE id = ?",
        [(db.format_time(now - timedelta(days=n + 1)), i) for n, i in enumerate(ids)],
    )
    [item] = memory_attention.items(conn, load(canopy_env.root, canopy_env.user_file))
    named = ", ".join(map(str, ids[::-1][: memory_attention.MAX_NAMED]))
    assert item.detail.startswith(f"lessons {named}, and 15 more are due for review")


def test_a_pinned_lesson_is_never_due_and_the_digest_serves_it_before_the_rest(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with_memory(canopy_env, proposals="use")
    # Enough lessons of 500 characters that the cap leaves some out, whatever it is.
    count = memory.MAX_LESSONS_DIGEST // 500 + 2
    ids = [promoted(conn, canopy_env, f"lesson {i} " + "z" * 500, key=f"k{i:02}").id for i in range(count)]
    # The last key was vouched for longest ago and is overdue: the cap leaves it out first.
    now = datetime.now(UTC)
    conn.executemany(
        "UPDATE memories SET review_at = ? WHERE id = ?",
        [(db.format_time(now + timedelta(days=90 - n)), i) for n, i in enumerate(ids[:-1])],
    )
    conn.execute("UPDATE memories SET review_at = ? WHERE id = ?", (db.format_time(now - timedelta(days=1)), ids[-1]))
    assert ids[-1] not in memory.lessons_digest(conn, None, cite=False).ids
    cfg = load(canopy_env.root, canopy_env.user_file)
    assert [i.reason for i in memory_attention.items(conn, cfg)] == ["lesson_review"]
    capsys.readouterr()
    assert main(["memory", "pin", str(ids[-1])]) == 0
    assert capsys.readouterr().out == (
        f"Lesson {ids[-1]} is pinned: never due for review, and served before every lesson not pinned.\n"
    )
    pinned = present(memory.get(conn, ids[-1]))
    assert pinned.review_at is None
    assert pinned.pinned_at is not None
    assert memory_attention.items(conn, cfg) == []
    digest = memory.lessons_digest(conn, None, cite=False)
    # Kept past the cap, and rendered before the lessons not pinned, which keep their key order.
    assert digest.ids[0] == ids[-1]
    assert list(digest.ids[1:]) == sorted(digest.ids[1:])
    assert digest.text.index(f"Lesson {ids[-1]},") < digest.text.index(f"Lesson {ids[0]},")
    assert main(["memory", "lessons"]) == 0
    assert f"  {ids[-1]}  `k{count - 1:02}`; promoted at {pinned.approved_at} from proposal" in capsys.readouterr().out
    assert main(["memory", "lessons", "--json"]) == 0
    found = {m["id"]: m for m in json.loads(capsys.readouterr().out)["lessons"]}
    assert (found[ids[-1]]["pinned_at"], found[ids[-1]]["review_at"]) == (pinned.pinned_at, None)
    assert found[ids[0]]["pinned_at"] is None
    assert main(["memory", "pin", str(ids[-1])]) == 1
    assert f"pin refused (pinned): lesson {ids[-1]} is pinned already" in capsys.readouterr().err
    assert main(["memory", "unpin", str(ids[-1])]) == 0
    unpinned = present(memory.get(conn, ids[-1]))
    assert unpinned.pinned_at is None
    assert unpinned.review_at is not None
    assert unpinned.review_at > db.format_time(now + timedelta(days=89))
    assert capsys.readouterr().out == f"Lesson {ids[-1]} is unpinned: due for review at {unpinned.review_at}.\n"
    assert main(["memory", "unpin", str(ids[-1])]) == 1
    assert f"unpin refused (not_pinned): lesson {ids[-1]} is not pinned" in capsys.readouterr().err


def test_pin_takes_only_a_lesson_in_force_and_needs_proposals_on(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with_memory(canopy_env, proposals="record")
    lesson = promoted(conn, canopy_env)
    capsys.readouterr()
    assert main(["memory", "pin", str(lesson.promoted_from)]) == 1
    assert f"pin refused (unknown): no lesson in force has id {lesson.promoted_from}" in capsys.readouterr().err
    with_memory(canopy_env, ticket_notes="use")
    assert main(["memory", "pin", str(lesson.id)]) == 1
    assert "pin refused (off): memory.proposals is off" in capsys.readouterr().err
    assert present(memory.get(conn, lesson.id)).pinned_at is None


def test_a_pin_stays_through_an_edit_and_a_promote_under_its_key(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with_memory(canopy_env, proposals="use")
    cfg = load(canopy_env.root, canopy_env.user_file)
    first = promoted(conn, canopy_env)
    stamp = memory_manage.pin(conn, cfg, first.id)
    capsys.readouterr()
    assert main(["memory", "edit", str(first.id), "--text", "Newer words."]) == 0
    edited = memories(conn)[-1]
    assert (edited.pinned_at, edited.review_at) == (stamp, None)
    assert f"version 2, pinned, never due for review. Lesson {first.id} stays" in capsys.readouterr().out
    again = memory_manage.promote(conn, cfg, proposed(conn, "Different words."))
    assert again.superseded == edited.id
    assert (again.lesson.pinned_at, again.lesson.review_at) == (stamp, None)
    # A lesson under another key is not pinned by it.
    other = promoted(conn, canopy_env, "Another lesson.", key="other")
    assert other.pinned_at is None
    assert other.review_at is not None


def test_a_pinned_lesson_a_run_uses_keeps_no_review_date_and_one_reported_wrong_still_asks(
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    conn, canopy_env = scenario.conn, scenario.env
    scenario.configures("private", memory=memory_modes(proposals="use"))
    used = promoted(conn, canopy_env)
    wrong = promoted(conn, canopy_env, "Never run the linter.", key="lint")
    cfg = load(canopy_env.root, canopy_env.user_file)
    memory_manage.pin(conn, cfg, used.id)
    memory_manage.pin(conn, cfg, wrong.id)
    scenario.run(WORK, worker=pushes(memory_used=[used.id], memory_wrong=[wrong.id]))
    after_used = present(memory.get(conn, used.id))
    assert (after_used.use_count, after_used.review_at) == (1, None)
    [item] = memory_attention.items(conn, cfg)
    assert item.reason == "lesson_wrong"
    out = scenario.operator("memory", "renew", str(wrong.id)).out
    assert out == f"Lesson {wrong.id} is renewed: any report that it is wrong is cleared. Pinned, it is never due.\n"
    after_wrong = present(memory.get(conn, wrong.id))
    assert (after_wrong.wrong_at, after_wrong.review_at) == (None, None)
    assert after_wrong.pinned_at is not None
    assert memory_attention.items(conn, cfg) == []
