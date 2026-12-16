"""An epic's close-out review, started by the tick once the operator asks, its findings kept in canopy (DESIGN §43)."""

import json
import sqlite3
from pathlib import Path
from typing import Final

import pytest
from syrupy.assertion import SnapshotAssertion

from canopy.cli.main import main
from canopy.core import config, db, epic_reviews, prompts, records
from canopy.core.context import Context
from canopy.core.vocab import EpicRunKind, PrState, RunStatus
from canopy.infra import logs
from canopy.runs import epic_review_run, epic_runs, epic_starts
from tests.canopy.helpers import (
    InlineRunner,
    agent_runs,
    epic_approved,
    in_tick,
    inline_context,
    operator,
    pool_statuses,
    present,
)
from tests.canopy.review_helpers import reviewer_reports
from tests.conftest import CanopyEnv, GitPool

URL: Final = "https://example.test/pr/"
#: A close-out review with one finding, as its reviewer reports it.
FINDINGS: Final = {
    "status": "done",
    "verdict": "findings",
    "summary": "The store and its caller disagree on a missing session.",
    "findings": [
        {
            "severity": "major",
            "title": "The API reads a missing session as an error",
            "location": "repo/api.py:3",
            "detail": "PROJ-1's store returns None; PROJ-2's caller expects KeyError.",
        },
    ],
}


@pytest.fixture
def inline(canopy_env: CanopyEnv, git_pool: GitPool) -> Context:
    """The workspace's context over real git slots, whose runner starts no detached process: a test runs it."""
    assert git_pool.slots
    return inline_context(canopy_env)


def merged(conn: sqlite3.Connection, key: str, pr: int) -> None:
    """Record ticket `key`, a member of epic:1, with its unit's PR `pr` merged, as the harness saw it end."""
    now = db.now()
    records.insert(records.Ticket, key=key, repo="repo", first_seen_at=now, last_seen_at=now).run(conn)
    assert operator("epic", "add", "epic:1", key) == 0
    records.insert(records.TicketUnit, ticket_key=key, repo="repo", pr_url=f"{URL}{pr}").run(conn)
    records.insert(
        records.UnitChange,
        ticket_key=key,
        repo="repo",
        pr_url=f"{URL}{pr}",
        state=PrState.MERGED,
        base_ref="main",
        merge_base_sha="a" * 40,
        head_sha="b" * 40,
        missing="not counted",
        recorded_at=now,
    ).run(conn)


def start(ctx: Context) -> list[epic_starts.Started]:
    """Start the epics' runs that are due, as a live tick does, in a tick of its own."""
    with in_tick(ctx.conn) as tick_id:
        return epic_starts.start_due(ctx, tick_id, logs.for_tick(tick_id))


def test_an_asked_review_runs_as_the_reviewer_and_its_findings_are_shown(
    capsys: pytest.CaptureFixture[str],
    canopy_env: CanopyEnv,
    inline: Context,
    treehouse_state: Path,
    agent_log: Path,
) -> None:
    """The tick starts the review the operator asked for; its findings stay on its row, and `show` prints them."""
    epic_approved(canopy_env)
    merged(inline.conn, "PROJ-1", 1)
    merged(inline.conn, "PROJ-2", 2)
    assert operator("epic", "review", "epic:1", "--notes", "Check the session contract.") == 0
    [started] = start(inline)
    assert started.kind is EpicRunKind.REVIEW
    assert start(inline) == []  # one run of an epic at a time
    asked = epic_reviews.requests_of(inline.conn, 1)[0]
    assert asked.run_id == started.run_id
    assert epic_reviews.open_request(inline.conn, 1) is None
    with reviewer_reports(FINDINGS):
        assert main(["_epic", str(started.run_id)], runner=InlineRunner()) == 0
    run = present(epic_runs.get_run(inline.conn, started.run_id))
    assert (run.kind, run.status) == (EpicRunKind.REVIEW, RunStatus.DONE)
    assert present(epic_review_run.stored(run.result_json)).verdict == "findings"
    assert set(pool_statuses(treehouse_state)) == {"available"}
    # The reviewer read the approved plan's copy in its desk, and was told the PRs and the operator's notes.
    [reviewer] = agent_runs(agent_log)
    assert "canopy-reviewer" in " ".join(reviewer["argv"])
    told = (reviewer["stdin"] or "") + " ".join(reviewer["argv"])
    assert f"{URL}1" in told
    assert "Check the session contract." in told
    # A review is no plan run: it counts toward no attempt, and the epic is due no plan.
    assert run not in epic_runs.runs_of(inline.conn, 1)
    assert list(epic_runs.due(inline.conn, inline.config.policy.max_plan_attempts)) == []
    capsys.readouterr()
    assert operator("show", "epic:1") == 0
    shown = capsys.readouterr().out
    assert f"  run {run.id}  done" in shown
    assert "  Verdict: findings" in shown
    assert "  - major: The API reads a missing session as an error (repo/api.py:3)" in shown
    assert "      PROJ-1's store returns None; PROJ-2's caller expects KeyError." in shown


def test_a_review_whose_reviewer_reports_nothing_is_unknown(canopy_env: CanopyEnv, inline: Context) -> None:
    """A reviewer that reports no valid result leaves its run `unknown`, with why in the harness's note."""
    epic_approved(canopy_env)
    merged(inline.conn, "PROJ-1", 1)
    assert operator("epic", "review", "epic:1") == 0
    [started] = start(inline)
    with reviewer_reports({"status": "done", "verdict": "findings", "summary": "none listed"}):
        assert main(["_epic", str(started.run_id)], runner=InlineRunner()) == 0
    run = present(epic_runs.get_run(inline.conn, started.run_id))
    assert run.status is RunStatus.UNKNOWN
    assert "reviewer" in json.loads(present(run.result_json))["harness"]


def test_a_withdrawn_review_starts_nothing(canopy_env: CanopyEnv, inline: Context) -> None:
    """The operator's withdrawal before the tick leaves nothing due, and no slot leased."""
    epic_approved(canopy_env)
    merged(inline.conn, "PROJ-1", 1)
    assert operator("epic", "review", "epic:1") == 0
    assert operator("epic", "review", "epic:1", "--withdraw") == 0
    assert epic_reviews.due(inline.conn) == []
    assert start(inline) == []


def test_the_epic_close_out_prompt(canopy_env: CanopyEnv, markdown_snapshot: SnapshotAssertion) -> None:
    """The prompt an epic's close-out reviewer gets, its placeholders filled as a start fills them (DESIGN §43)."""
    cfg = config.load(canopy_env.root, canopy_env.user_file)
    values = {
        "EPIC_ID": "1",
        "DESK": "/ws/desks/epic:1",
        "PRS": (
            f"- PROJ-1 in `api`: {URL}1, merged into `main`; its diff is `{'a' * 7}`..`{'b' * 7}`\n"
            f"- PROJ-2 in `web`: {URL}2, merged into `main`"
        ),
        "REPOSITORIES": "- `api`: `/ws/desks/epic:1/api`\n- `web`: `/ws/desks/epic:1/web`",
        "PLAN_COPY": epic_review_run.PLAN_COPY,
        "NOTES": "Check the session contract.",
        "TIMEOUT_MINUTES": "30",
    }
    assert prompts.render_epic_review(cfg, values) == markdown_snapshot
