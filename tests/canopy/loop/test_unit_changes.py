"""A ticket's branch is counted from where it left its base to the PR's last head, once the PR ends (DESIGN §45)."""

import sqlite3
from pathlib import Path
from typing import Final

import pytest

from canopy.core import config, db, records, workspace
from canopy.core.context import Context
from canopy.core.vocab import PrState
from canopy.infra import procs
from canopy.loop import unit_changes
from tests.canopy.conftest import Ws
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
) -> None:
    """`key`'s unit in `repo` has the PR `url`, which the reader last saw `state` at `head`."""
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
    ).or_replace().run(conn)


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
    assert unit_changes.fill(ctx) == 0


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

    assert unit_changes.fill(ctx, limit=2) == 2
    assert unit_changes.fill(ctx, limit=2) == 1
    assert len(recorded(ctx.conn)) == 3
