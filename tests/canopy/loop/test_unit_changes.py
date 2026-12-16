"""A ticket's branch is counted from where it left its base to the PR's last head, once the PR ends (DESIGN §45)."""

import json
import os
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Final
from unittest import mock

import pytest

from canopy.core import config, db, records, workspace
from canopy.core.context import Context
from canopy.core.vocab import PrState
from canopy.infra import procs
from canopy.loop import unit_changes
from canopy.runs import checkpoint
from tests.canopy.conftest import Ws
from tests.canopy.helpers import ended_tick, waits
from tests.canopy.scenario_helpers import Scenario
from tests.conftest import CanopyEnv, git

KEY: Final = "PROJ-1"
BRANCH: Final = "canopy/PROJ-1-sizes"
URL: Final = "https://github.com/acme/api/pull/1"


@pytest.fixture
def ctx(ws: Ws, canopy_env: CanopyEnv) -> Context:
    """The context `canopy` builds in `ws`, over its journal."""
    cfg = config.load(ws.root, canopy_env.user_file)
    return Context(config=cfg, conn=ws.journal(), runner=procs.SubprocessRunner(), ws=workspace.load(ws.root))


def commit(clone: Path, name: str, lines: int) -> str:
    """Commit a file `name` of `lines` lines in `clone`.

    Returns:
        The commit.
    """
    (clone / name).write_text("".join(f"{name} {n}\n" for n in range(lines)))
    git("add", name, cwd=clone)
    git("commit", "--quiet", "-m", name, cwd=clone)
    return git("rev-parse", "HEAD", cwd=clone)


def branch_pushed(ws: Ws) -> tuple[str, str]:
    """Push `BRANCH` to api's origin, two files of 3 and 2 lines, after main moved on with a file of its own.

    Returns:
        Where the branch left main, and its head.
    """
    clone = ws.clone("api")
    fork = git("rev-parse", "HEAD", cwd=clone)
    git("checkout", "--quiet", "-b", BRANCH, cwd=clone)
    commit(clone, "a.txt", 3)
    head = commit(clone, "b.txt", 2)
    git("push", "--quiet", "origin", BRANCH, cwd=clone)
    git("checkout", "--quiet", "main", cwd=clone)
    commit(clone, "other.txt", 7)
    git("push", "--quiet", "origin", "main", cwd=clone)
    return fork, head


def pr_ended(
    conn: sqlite3.Connection,
    head: str | None,
    state: PrState = PrState.MERGED,
    *,
    key: str = KEY,
    repo: str = "api",
    url: str = URL,
    merged_at: datetime | None = None,
) -> None:
    """`key`'s unit in `repo` has the PR `url`, which the reader last saw `state` at `head`, merged at `merged_at`."""
    db.touch_ticket(conn, key, "acme")
    records.insert(records.TicketUnit, ticket_key=key, repo=repo, branch=BRANCH, pr_url=url).or_replace().run(conn)
    records.insert(
        records.ObservedPr,
        url=url,
        repository=f"acme/{repo}",
        number=int(url.rsplit("/", 1)[-1]),
        head_sha=head,
        base_ref="main",
        state=state,
        draft=False,
        observed_at=db.now(),
        merged_at=None if merged_at is None else db.format_time(merged_at),
    ).or_replace().run(conn)


def elsewhere(ws: Ws, tmp_path: Path) -> Path:
    """Another clone of api's origin, where someone else pushes.

    Returns:
        The clone.
    """
    other = tmp_path / "elsewhere"
    git("clone", "--quiet", str(ws.origins["api"]), str(other), cwd=tmp_path)
    return other


def run_left_base(conn: sqlite3.Connection, fork: str) -> None:
    """A run of `KEY` in api that recorded `fork` as where its branch left the base."""
    cursor = conn.execute(
        "INSERT INTO runs (tick_id, ticket_key, kind, branch, started_at, ended_at, status, log_path) "
        "VALUES (?, ?, 'implement', ?, ?, ?, 'done', '/nowhere/run.log')",
        (ended_tick(conn, db.now()), KEY, BRANCH, db.now(), db.now()),
    )
    records.insert(
        records.RunChange,
        run_id=cursor.lastrowid,
        repo="api",
        merge_base_sha=fork,
        start_on_base=False,
        change_kept=False,
        branch_kept=False,
    ).run(conn)


def recorded(conn: sqlite3.Connection) -> list[records.UnitChange]:
    """Every unit's recorded change."""
    return records.select(records.UnitChange).order_by("pr_url").all(conn)


def test_a_squashed_branch_is_counted_from_where_it_left_its_base(ws: Ws, ctx: Context) -> None:
    fork, head = branch_pushed(ws)
    clone = ws.clone("api")
    git("merge", "--quiet", "--squash", BRANCH, cwd=clone)
    git("commit", "--quiet", "-m", "squashed", cwd=clone)
    git("push", "--quiet", "origin", "main", cwd=clone)
    pr_ended(ctx.conn, head)

    assert unit_changes.fill(ctx) == 1

    [row] = recorded(ctx.conn)
    assert (row.ticket_key, row.repo, row.pr_url, row.state, row.base_ref) == (KEY, "api", URL, PrState.MERGED, "main")
    assert (row.merge_base_sha, row.head_sha) == (fork, head)
    assert (row.files_changed, row.lines_added, row.lines_removed, row.missing) == (2, 5, 0, None)
    assert (row.hand_added, row.hand_removed) == (5, 0)
    assert unit_changes.fill(ctx) == 0


def test_the_lines_of_a_lockfile_and_a_generated_file_are_not_counted_as_written_by_hand(ws: Ws, ctx: Context) -> None:
    clone = ws.clone("api")
    git("checkout", "--quiet", "-b", BRANCH, cwd=clone)
    commit(clone, "a.txt", 3)
    commit(clone, "uv.lock", 10)
    (clone / ".gitattributes").write_text("client.ts linguist-generated\n")
    git("add", ".gitattributes", cwd=clone)
    head = commit(clone, "client.ts", 6)
    git("push", "--quiet", "origin", BRANCH, cwd=clone)
    pr_ended(ctx.conn, head, PrState.CLOSED)

    unit_changes.fill(ctx)

    [row] = recorded(ctx.conn)
    assert (row.files_changed, row.lines_added, row.hand_added, row.hand_removed) == (4, 20, 4, 0)


def test_a_branch_merged_with_a_merge_commit_is_counted_from_where_it_left_the_mainline(ws: Ws, ctx: Context) -> None:
    fork, head = branch_pushed(ws)
    clone = ws.clone("api")
    git("merge", "--quiet", "--no-ff", "-m", "merge", BRANCH, cwd=clone)
    git("push", "--quiet", "origin", "main", cwd=clone)
    git("fetch", "--quiet", "origin", cwd=clone)
    pr_ended(ctx.conn, head)

    unit_changes.fill(ctx)

    [row] = recorded(ctx.conn)
    assert (row.merge_base_sha, row.files_changed, row.lines_added, row.missing) == (fork, 2, 5, None)


def test_a_rebased_branch_holds_none_of_what_its_base_brought(ws: Ws, ctx: Context) -> None:
    branch_pushed(ws)
    clone = ws.clone("api")
    git("checkout", "--quiet", BRANCH, cwd=clone)
    git("rebase", "--quiet", "main", cwd=clone)
    head = git("rev-parse", "HEAD", cwd=clone)
    git("push", "--quiet", "--force", "origin", BRANCH, cwd=clone)
    pr_ended(ctx.conn, head, PrState.CLOSED)

    unit_changes.fill(ctx)

    [row] = recorded(ctx.conn)
    assert row.merge_base_sha == git("rev-parse", "main", cwd=clone)
    assert (row.state, row.files_changed, row.lines_added) == (PrState.CLOSED, 2, 5)


def test_a_head_the_clone_never_fetched_is_recorded_as_why_and_not_tried_again(ws: Ws, ctx: Context) -> None:
    branch_pushed(ws)
    pr_ended(ctx.conn, "0" * 40)

    assert unit_changes.fill(ctx) == 1
    assert unit_changes.fill(ctx) == 0

    [row] = recorded(ctx.conn)
    assert (row.files_changed, row.lines_added, row.lines_removed, row.merge_base_sha) == (None, None, None, None)
    assert row.missing == "its head 000000000000 is not in the primary clone"


def test_a_pr_seen_closed_and_then_merged_is_counted_again(ws: Ws, ctx: Context) -> None:
    _, head = branch_pushed(ws)
    pr_ended(ctx.conn, "0" * 40, PrState.CLOSED)
    unit_changes.fill(ctx)

    pr_ended(ctx.conn, head, PrState.MERGED)

    assert unit_changes.fill(ctx) == 1
    [row] = recorded(ctx.conn)
    assert (row.state, row.head_sha, row.files_changed, row.missing) == (PrState.MERGED, head, 2, None)


def test_an_open_pr_and_a_repository_with_no_clone_or_none_in_the_map_wait(ws: Ws, ctx: Context) -> None:
    _, head = branch_pushed(ws)
    pr_ended(ctx.conn, head, PrState.OPEN)
    pr_ended(ctx.conn, head, key="PROJ-2", repo="web", url="https://github.com/acme/web/pull/2")
    pr_ended(ctx.conn, head, key="PROJ-3", repo="gone", url="https://github.com/acme/gone/pull/3")
    (ws.clone("web") / ".git").rename(ws.root / "web.git")

    assert unit_changes.fill(ctx) == 0
    assert recorded(ctx.conn) == []


def test_a_tick_counts_at_most_its_limit(ws: Ws, ctx: Context) -> None:
    _, head = branch_pushed(ws)
    for n in range(1, 4):
        pr_ended(ctx.conn, head, key=f"PROJ-{n}", url=f"https://github.com/acme/api/pull/{n}")

    assert unit_changes.fill(ctx, limit=0) == 0
    assert unit_changes.fill(ctx, limit=2) == 2
    assert unit_changes.fill(ctx, limit=2) == 1
    assert len(recorded(ctx.conn)) == 3


def test_a_merged_pr_waits_for_a_fetch_of_its_base_since_the_merge(ws: Ws, ctx: Context, tmp_path: Path) -> None:
    branch_pushed(ws)
    other = elsewhere(ws, tmp_path)
    merged = datetime.now(UTC) + timedelta(hours=1)
    # Someone else moves main on, rebases the branch onto it, and squashes it in, as the PR merges.
    with mock.patch.dict(os.environ, {"GIT_COMMITTER_DATE": merged.isoformat()}):
        newer = commit(other, "newer.txt", 4)
        git("push", "--quiet", "origin", "main", cwd=other)
        git("checkout", "--quiet", BRANCH, cwd=other)
        git("rebase", "--quiet", "main", cwd=other)
        head = git("rev-parse", "HEAD", cwd=other)
        git("push", "--quiet", "--force", "origin", BRANCH, cwd=other)
        git("checkout", "--quiet", "main", cwd=other)
        git("merge", "--quiet", "--squash", BRANCH, cwd=other)
        git("commit", "--quiet", "-m", "squashed", cwd=other)
        git("push", "--quiet", "origin", "main", cwd=other)
    clone = ws.clone("api")
    git("fetch", "--quiet", "origin", BRANCH, cwd=clone)
    pr_ended(ctx.conn, head, merged_at=merged)

    assert unit_changes.fill(ctx) == 0
    git("fetch", "--quiet", "origin", cwd=clone)
    assert unit_changes.fill(ctx) == 1

    [row] = recorded(ctx.conn)
    assert (row.merge_base_sha, row.files_changed, row.lines_added, row.missing) == (newer, 2, 5, None)


def test_a_base_never_fetched_since_the_merge_is_recorded_as_why_after_a_week(ws: Ws, ctx: Context) -> None:
    _, head = branch_pushed(ws)
    merged = datetime.now(UTC) + timedelta(hours=1)
    pr_ended(ctx.conn, head, merged_at=merged)

    assert unit_changes.fill(ctx, now=merged + timedelta(days=6)) == 0
    assert unit_changes.fill(ctx, now=merged + timedelta(days=8)) == 1

    [row] = recorded(ctx.conn)
    assert (row.files_changed, row.missing) == (None, "main was not fetched in the primary clone since the PR merged")


def test_a_fast_forwarded_branch_is_counted_from_where_its_last_run_left_the_base(ws: Ws, ctx: Context) -> None:
    fork, head = branch_pushed(ws)
    clone = ws.clone("api")
    git("push", "--quiet", "--force", "origin", f"{BRANCH}:main", cwd=clone)
    git("fetch", "--quiet", "origin", cwd=clone)
    pr_ended(ctx.conn, head)
    run_left_base(ctx.conn, fork)

    unit_changes.fill(ctx)

    [row] = recorded(ctx.conn)
    assert (row.merge_base_sha, row.files_changed, row.lines_added, row.missing) == (fork, 2, 5, None)


def test_a_pr_reopened_and_closed_again_at_a_new_head_is_counted_again(ws: Ws, ctx: Context) -> None:
    _, head = branch_pushed(ws)
    pr_ended(ctx.conn, "0" * 40, PrState.CLOSED)
    unit_changes.fill(ctx)

    pr_ended(ctx.conn, head, PrState.CLOSED)

    assert unit_changes.fill(ctx) == 1
    [row] = recorded(ctx.conn)
    assert (row.head_sha, row.files_changed, row.missing) == (head, 2, None)


def test_a_git_that_times_out_is_tried_again_on_a_later_tick(ws: Ws, ctx: Context) -> None:
    _, head = branch_pushed(ws)
    pr_ended(ctx.conn, head)

    with (
        mock.patch.object(checkpoint.Git, "result", autospec=True, side_effect=checkpoint.SetupError("timed out")),
        pytest.raises(checkpoint.SetupError, match="timed out"),
    ):
        unit_changes.fill(ctx)
    assert recorded(ctx.conn) == []

    assert unit_changes.fill(ctx) == 1
    assert recorded(ctx.conn)[0].files_changed == 2


def test_a_live_tick_counts_the_branch_of_a_pr_that_ended_and_a_dry_one_does_not(
    ws: Ws,
    ws_scenario: Scenario,
    github_state: Path,
) -> None:
    _, head = branch_pushed(ws)
    github_state.write_text(json.dumps({"prs": {URL: {"pr": {"head_sha": head, "state": "merged"}}}}))
    pr_ended(ws_scenario.conn, head)

    ws_scenario.tick(*waits(KEY), dry_run=True)
    assert recorded(ws_scenario.conn) == []

    ws_scenario.tick(*waits(KEY))
    [row] = recorded(ws_scenario.conn)
    assert (row.pr_url, row.head_sha, row.files_changed, row.lines_added) == (URL, head, 2, 5)
