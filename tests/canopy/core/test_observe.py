"""Validating and bounding what a connector prints (DESIGN §30), before anything is written."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, Final
from unittest import mock

import pytest

from canopy.core import db, item_numbers, observe, records, sql
from canopy.core.config import Source
from canopy.core.vocab import ConnectorRunStatus, NumberedItem
from canopy.infra import logs, resources
from tests.canopy.helpers import context

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from canopy.core.context import Context
    from tests.conftest import CanopyEnv

PR: Final = "https://github.com/acme/api/pull/7"
VCS: Final = Source(kind="vcs", cmd="connector github")
ASKED: Final = observe.Request(prs=[PR], repositories=[observe.Repository("repo")], branch_prefix="agent/")
#: Every observed review item.
REVIEWS: Final = "SELECT * FROM observed_reviews"


def prints(state: Path, *lines: dict[str, Any] | str, **more: object) -> None:
    """Have the fake connector, as `github`, print `lines`, then the `end` line `more` gives, or one of all asked."""
    state.write_text(json.dumps({"github": {"lines": list(lines), **more}}))


def run(ctx: Context, request: observe.Request = ASKED) -> observe.Observed:
    """Run the `vcs` source for `request`."""
    return observe.observe(ctx.conn, ctx.config, ctx.runner, VCS, request, log=logs.for_tick(None))


def branches(ctx: Context) -> list[tuple[str, str]]:
    """Each observed branch, as (repository, name)."""
    found = records.fetch_all(
        ctx.conn,
        records.ObservedBranch,
        sql.frag("SELECT * FROM observed_branches ORDER BY name"),
    )
    return [(b.repository, b.name) for b in found]


def branch(name: str, sha: str = "abc1234") -> dict[str, Any]:
    """A `branch` line in the repository `repo`."""
    return {"kind": "branch", "repository": "repo", "name": name, "head_sha": sha}


def test_a_branch_outside_the_prefix_is_refused_and_its_repository_keeps_its_rows(
    ctx: Context,
    connector_state: Path,
) -> None:
    prints(connector_state, branch("agent/one"))
    assert run(ctx).status is ConnectorRunStatus.OK
    prints(connector_state, branch("agent/two"), branch("main"))
    found = run(ctx)
    assert (found.status, found.refused) == (ConnectorRunStatus.PARTIAL, {"branch": 1})
    assert found.missed == "did not read 1 repository (repo) whole"
    assert branches(ctx) == [("repo", "agent/one")]

    prints(connector_state, branch("agent/two"))
    run(ctx)
    assert branches(ctx) == [("repo", "agent/two")], "a branch gone from the source is gone from the journal"


def test_a_line_whose_subject_cannot_be_read_leaves_no_subject_of_its_kind_whole(
    ctx: Context,
    connector_state: Path,
) -> None:
    prints(connector_state, branch("agent/one"), {"kind": "check", "status": "completed"}, "not json")
    found = run(ctx)
    assert found.whole.prs == frozenset()
    assert found.whole.repositories == {"repo"}
    assert found.missed == f"did not read 1 PR ({PR}) whole"


def test_a_line_over_its_bound_is_refused_unread_and_leaves_nothing_whole(ctx: Context, connector_state: Path) -> None:
    prints(connector_state, branch("agent/" + "x" * 150))
    with mock.patch.object(observe, "MAX_LINE", 150):
        found = run(ctx)
    assert (found.status, found.refused, found.whole) == (ConnectorRunStatus.PARTIAL, {"unread": 1}, observe.Whole())
    assert branches(ctx) == []


def test_output_past_its_bound_is_cut_off_and_records_nothing(ctx: Context, connector_state: Path) -> None:
    prints(connector_state, *[branch(f"agent/b{n}") for n in range(20)])
    with mock.patch.object(observe, "MAX_OUTPUT", 500):
        found = run(ctx)
    assert found.status is ConnectorRunStatus.FAILED
    assert (found.missed or "").startswith("it printed more than")
    assert branches(ctx) == []


def test_a_review_comment_without_its_thread_is_refused(ctx: Context, connector_state: Path) -> None:
    review = {"kind": "review", "pr": PR, "item": "comment", "id": 5, "body": "no thread"}
    prints(connector_state, review)
    found = run(ctx)
    assert (found.refused, found.whole.prs) == ({"review": 1}, frozenset())


def test_a_comment_on_the_prs_conversation_is_numbered_as_its_own_kind_and_on_no_thread(
    ctx: Context,
    connector_state: Path,
) -> None:
    """GitHub numbers a PR's conversation comments apart from its review comments, so the same id is two items."""
    pr = {"kind": "pr", "url": PR, "repository": "acme/api", "number": 7}
    said = {"kind": "review", "pr": PR, "item": "pr_comment", "id": 5, "author": "carol", "body": "Why a retry?"}
    thread = {"id": "PRRT_1", "path": "a.py", "line": 1}
    on_a_line = {"kind": "review", "pr": PR, "item": "comment", "id": 5, "body": "Rename this.", "thread": thread}
    prints(connector_state, pr, said, on_a_line)
    assert run(ctx).status is ConnectorRunStatus.OK
    found = records.fetch_all(ctx.conn, records.ObservedReview, sql.frag(REVIEWS + " ORDER BY item"))
    assert [(r.item, r.id, r.thread_id) for r in found] == [("comment", 5, "PRRT_1"), ("pr_comment", 5, None)]
    numbered = records.select(records.ItemNumber).order_by("number").all(ctx.conn)
    assert [(n.kind, n.id) for n in numbered] == [("pr_comment", "5"), ("review_comment", "5")]


def ignoring(env: CanopyEnv, *patterns: str) -> Context:
    """The workspace's context, migrated, with `connect.ignore_comments` set to `patterns` in the user file."""
    before = env.user_file.read_text().split("\n[connect]\n")[0]
    env.write_user(f"{before}\n[connect]\nignore_comments = {json.dumps(patterns)}\n")
    ctx = context(env)
    db.migrate(ctx.conn, resources.migrations_dir())
    return ctx


def test_a_comment_the_operator_ignores_is_recorded_marked_and_unnumbered_and_heeded_leaves_it_out(
    canopy_env: CanopyEnv,
    connector_state: Path,
) -> None:
    ctx = ignoring(canopy_env, "I looked at this\\.?")
    thread = {"id": "PRRT_1", "path": "a.py", "line": 1}
    signed = {"kind": "review", "pr": PR, "author": "carol", "body": "I looked at this."}
    prints(
        connector_state,
        {"kind": "pr", "url": PR, "repository": "acme/api", "number": 7},
        signed | {"item": "pr_comment", "id": 5},
        signed | {"item": "comment", "id": 6, "thread": thread},
        signed | {"item": "review", "id": 7, "state": "approved"},
        signed | {"item": "pr_comment", "id": 8, "body": "I looked at this. Why a retry?"},
    )
    ran = run(ctx)
    assert (ran.status, ran.ignored, ran.recorded) == (ConnectorRunStatus.OK, 3, {"pr": 1, "review": 4})
    found = records.fetch_all(ctx.conn, records.ObservedReview, sql.frag(REVIEWS + " ORDER BY id"))
    assert [(r.id, r.ignored, r.number is not None, r.body) for r in found] == [
        (5, True, False, "I looked at this."),
        (6, True, False, "I looked at this."),
        # A review is numbered for its state, which it keeps.
        (7, True, True, "I looked at this."),
        (8, False, True, "I looked at this. Why a retry?"),
    ]
    assert [(r.id, r.state, r.body) for r in observe.heeded(found)] == [
        (7, "approved", ""),
        (8, None, "I looked at this. Why a retry?"),
    ]

    # Once no pattern names them, the next read takes them up, numbered after what any cursor has passed.
    ctx = ignoring(canopy_env)
    run(ctx)
    found = records.fetch_all(ctx.conn, records.ObservedReview, sql.frag(REVIEWS + " ORDER BY id"))
    assert [r.ignored for r in found] == [False] * 4
    assert sorted(r.number or 0 for r in found if r.id in (5, 6)) > sorted(r.number or 0 for r in found if r.id == 8)


@pytest.mark.parametrize(
    "where",
    [{"thread": {"id": "PRRT_1", "path": "a.py", "line": 1}}, {"review": 101}],
    ids=["thread", "review"],
)
def test_a_comment_on_the_prs_conversation_on_a_thread_or_in_a_review_is_refused(
    ctx: Context,
    connector_state: Path,
    where: Mapping[str, Any],
) -> None:
    prints(connector_state, {"kind": "review", "pr": PR, "item": "pr_comment", "id": 5, "body": "x", **where})
    found = run(ctx)
    assert (found.refused, found.whole.prs) == ({"review": 1}, frozenset())


def test_a_time_without_an_offset_is_the_sources_utc(ctx: Context, connector_state: Path) -> None:
    pr = {"kind": "pr", "url": PR, "repository": "acme/api", "number": 7}
    check = {"kind": "check", "pr": PR, "head_sha": "abc1234", "name": "build", "status": "queued"}
    review = {"kind": "review", "pr": PR, "item": "review", "id": 9, "time": "2026-10-18T09:00:00"}
    prints(connector_state, pr, check, review, {**review, "id": 10, "time": "yesterday"})
    found = run(ctx)
    assert found.refused == {"review": 1}
    prints(connector_state, pr, check, review)
    run(ctx)
    [seen] = records.fetch_all(ctx.conn, records.ObservedReview, sql.frag("SELECT * FROM observed_reviews"))
    assert seen.created_at == "2026-10-18T09:00:00.000Z"


def test_a_held_checks_re_run_is_observed_at_the_same_head_and_the_run_it_repeats_kept(
    ctx: Context,
    connector_state: Path,
) -> None:
    pr = {"kind": "pr", "url": PR, "repository": "acme/api", "number": 7}
    build = {"kind": "check", "pr": PR, "head_sha": "abc1234", "name": "build", "status": "completed"}
    prints(connector_state, pr, {**build, "conclusion": "failure", "run_id": 11})
    run(ctx)
    status = {**build, "name": "deploy", "conclusion": "failure", "run_id": None}
    rerun = {**build, "status": "in_progress", "run_id": 12}
    prints(connector_state, pr, rerun, status)
    run(ctx)
    prints(connector_state, pr, {**rerun, "status": "completed", "conclusion": "failure"}, status)
    run(ctx)
    checks = records.fetch_all(ctx.conn, records.ObservedCheck, sql.frag("SELECT * FROM observed_checks ORDER BY name"))
    assert [(c.name, c.head_sha, c.run_id) for c in checks] == [("build", "abc1234", 12), ("deploy", "abc1234", None)]
    kept = records.fetch_all(ctx.conn, records.ObservedCheckRun, sql.frag("SELECT * FROM observed_check_runs"))
    assert sorted((r.run_id, r.name, r.head_sha, r.conclusion) for r in kept) == [
        (11, "build", "abc1234", "failure"),
        (12, "build", "abc1234", "failure"),
    ], "a commit status has no run to keep"


def test_a_checks_description_is_kept_on_one_line_cut_and_none_when_blank(ctx: Context, connector_state: Path) -> None:
    pr = {"kind": "pr", "url": PR, "repository": "acme/api", "number": 7}
    check = {"kind": "check", "pr": PR, "head_sha": "abc1234", "status": "pending"}
    prints(
        connector_state,
        pr,
        {**check, "name": "owners", "description": "Waiting on\n1 approval  from the owners"},
        {**check, "name": "merge-queue", "description": "q" * (observe.MAX_TITLE + 10)},
        {**check, "name": "blank", "description": "  \n "},
        {**check, "name": "build"},
    )
    assert run(ctx).status is ConnectorRunStatus.OK
    checks = records.select(records.ObservedCheck).order_by("name").all(ctx.conn)
    assert [(c.name, c.description) for c in checks] == [
        ("blank", None),
        ("build", None),
        ("merge-queue", "q" * (observe.MAX_TITLE - 3) + "..."),
        ("owners", "Waiting on 1 approval from the owners"),
    ]


def test_a_commit_status_keeps_a_run_each_time_it_is_seen_running_again_or_ending_another_way(
    ctx: Context,
    connector_state: Path,
) -> None:
    """A status has no run id: a run is a start seen and the end after it, or an end with another conclusion.

    Each run takes a journal number when first seen ended, which the check holds while its status shows that run.
    """
    pr = {"kind": "pr", "url": PR, "repository": "acme/api", "number": 7}
    status = {"kind": "check", "pr": PR, "head_sha": "abc1234", "name": "jenkins", "status": "completed"}
    pending = {**status, "status": "pending"}
    numbers: list[int | None] = []
    for read in (
        pending,
        {**status, "conclusion": "failure"},
        {**status, "conclusion": "failure"},
        pending,
        pending,
        {**status, "conclusion": "failure"},
        {**status, "conclusion": "success"},
        {**pending, "head_sha": "def5678"},
    ):
        prints(connector_state, pr, read)
        run(ctx)
        [check] = records.select(records.ObservedCheck).all(ctx.conn)
        numbers.append(check.number)
    kept = records.select(records.ObservedStatusRun).order_by("id").all(ctx.conn)
    assert [(r.head_sha, r.conclusion) for r in kept] == [
        ("abc1234", "failure"),
        ("abc1234", "failure"),
        ("abc1234", "success"),
        ("def5678", None),
    ], "a failure read twice is one run; one seen pending between is two; a new head's pending is open"
    first, again, green = (r.number for r in kept[:3])
    assert first is not None
    assert again is not None
    assert green is not None
    assert first < again < green
    assert numbers == [None, first, first, None, None, again, green, None], "a run keeps its number across reads"
    named = item_numbers.named(ctx.conn, [first])[first]
    assert (named.kind, named.subject, named.id) == (NumberedItem.STATUS_RUN, PR, str(kept[0].id))


def test_a_status_run_after_the_newest_one_is_removed_takes_a_number_of_its_own(
    ctx: Context,
    connector_state: Path,
) -> None:
    """A run's row id names its number, so the upkeep removing the newest row leaves its id to no later run."""
    pr = {"kind": "pr", "url": PR, "repository": "acme/api", "number": 7}
    status = {"kind": "check", "pr": PR, "head_sha": "abc1234", "name": "jenkins", "status": "completed"}
    prints(connector_state, pr, {**status, "conclusion": "failure"})
    run(ctx)
    [removed] = records.select(records.ObservedStatusRun).all(ctx.conn)
    records.delete(records.ObservedStatusRun).where("id = ?", removed.id).run(ctx.conn)
    prints(connector_state, pr, {**status, "head_sha": "def5678", "conclusion": "failure"})
    run(ctx)
    [later] = records.select(records.ObservedStatusRun).all(ctx.conn)
    assert later.id != removed.id
    assert later.number is not None
    assert removed.number is not None
    assert later.number > removed.number


def test_a_prs_title_is_kept_to_one_line_cut_and_marked_and_none_when_not_printed(
    ctx: Context,
    connector_state: Path,
) -> None:
    pr = {"kind": "pr", "url": PR, "repository": "acme/api", "number": 7}
    prints(connector_state, {**pr, "title": "Retry the upstream\non a 503 " + "x" * 300})
    assert run(ctx).refused == {}
    [seen] = records.fetch_all(ctx.conn, records.ObservedPr, sql.frag("SELECT * FROM observed_prs"))
    assert (seen.title or "").startswith("Retry the upstream on a 503 x")
    assert (len(seen.title or ""), (seen.title or "").endswith("...")) == (observe.MAX_TITLE, True)

    prints(connector_state, pr)
    run(ctx)
    [seen] = records.fetch_all(ctx.conn, records.ObservedPr, sql.frag("SELECT * FROM observed_prs"))
    assert seen.title is None, "a reader that prints no title leaves none, rather than the last one read"


def test_a_prs_times_are_kept_in_the_journals_shape_and_none_when_not_printed(
    ctx: Context,
    connector_state: Path,
) -> None:
    pr = {"kind": "pr", "url": PR, "repository": "acme/api", "number": 7}
    times = {
        "created_at": "2026-10-17T09:00:00Z",
        "ready_at": "2026-10-18T08:00:00+02:00",
        "review_requested_at": "2026-10-18T09:00:00",
        "merged_at": "2026-10-19T15:00:00Z",
        "closed_at": "2026-10-19T15:00:00Z",
    }
    prints(connector_state, {**pr, **times})
    assert run(ctx).refused == {}
    [seen] = records.fetch_all(ctx.conn, records.ObservedPr, sql.frag("SELECT * FROM observed_prs"))
    assert (seen.created_at, seen.ready_at, seen.review_requested_at, seen.merged_at, seen.closed_at) == (
        "2026-10-17T09:00:00.000Z",
        "2026-10-18T06:00:00.000Z",
        "2026-10-18T09:00:00.000Z",
        "2026-10-19T15:00:00.000Z",
        "2026-10-19T15:00:00.000Z",
    )

    prints(connector_state, {**pr, "merged_at": "last Tuesday"})
    assert run(ctx).refused == {"pr": 1}, "a time canopy cannot read refuses the line"
    prints(connector_state, pr)
    run(ctx)
    [seen] = records.fetch_all(ctx.conn, records.ObservedPr, sql.frag("SELECT * FROM observed_prs"))
    assert (seen.created_at, seen.ready_at, seen.review_requested_at, seen.merged_at, seen.closed_at) == (
        None,
        None,
        None,
        None,
        None,
    ), "a reader that prints no times, as an older one, leaves none"


def test_the_request_holds_only_what_is_asked() -> None:
    assert observe.Request(prs=[]).to_json() == {"prs": []}
    tickets = [observe.AskedTicket("PROJ-1", "2026-10-18T09:00:00.000Z"), observe.AskedTicket("PROJ-2")]
    assert observe.Request(query="q", tickets=tickets).to_json() == {
        "query": "q",
        "tickets": [{"key": "PROJ-1", "comments_since": "2026-10-18T09:00:00.000Z"}, {"key": "PROJ-2"}],
    }


def test_each_item_keeps_its_journal_number_across_reads_and_a_later_one_takes_a_later_number(
    ctx: Context,
    connector_state: Path,
) -> None:
    pr = {"kind": "pr", "url": PR, "repository": "acme/api", "number": 7}
    first = {"kind": "review", "pr": PR, "item": "review", "id": 9, "time": "2026-10-18T09:00:00Z"}
    build = {"kind": "check", "pr": PR, "head_sha": "abc1234", "name": "build", "status": "in_progress", "run_id": 12}
    prints(connector_state, pr, first, build)
    run(ctx)
    [going] = records.fetch_all(ctx.conn, records.ObservedCheck, sql.frag("SELECT * FROM observed_checks"))
    assert going.number is None, "a run still going is numbered once it completes"
    # Read again, the PR's rows replaced: the first review keeps its number. One submitted since, though dated before
    # it, takes a later number, as does the run that completed.
    late = {**first, "id": 8, "time": "2026-10-18T08:00:00Z"}
    completed = {**build, "status": "completed", "conclusion": "failure"}
    prints(connector_state, pr, first, late, completed)
    run(ctx)
    numbers = {r.id: r.number for r in records.fetch_all(ctx.conn, records.ObservedReview, sql.frag(REVIEWS))}
    [done] = records.fetch_all(ctx.conn, records.ObservedCheck, sql.frag("SELECT * FROM observed_checks"))
    [kept] = records.fetch_all(ctx.conn, records.ObservedCheckRun, sql.frag("SELECT * FROM observed_check_runs"))
    assert None not in (numbers[9], numbers[8], done.number)
    assert (numbers[9] or 0) < (numbers[8] or 0) < (done.number or 0) == kept.number
    run(ctx)
    again = {r.id: r.number for r in records.fetch_all(ctx.conn, records.ObservedReview, sql.frag(REVIEWS))}
    assert again == numbers


def test_a_read_counts_the_rows_it_left_different_and_times_its_fetch_and_its_record(
    ctx: Context,
    connector_state: Path,
) -> None:
    """A row read as it was is recorded and not counted changed; a new, a changed, and a removed one each are."""
    pr = {"kind": "pr", "url": PR, "repository": "acme/api", "number": 7}
    review = {"kind": "review", "pr": PR, "item": "review", "id": 9, "time": "2026-10-18T09:00:00Z"}
    build = {"kind": "check", "pr": PR, "head_sha": "abc1234", "name": "build", "status": "in_progress", "run_id": 12}
    lint = {**build, "name": "lint", "run_id": 13}
    prints(connector_state, pr, review, build, lint, branch("agent/PROJ-1"))
    first = run(ctx)
    assert first.changed == {"branch": 1, "check": 2, "pr": 1, "review": 1}
    assert first.fetch_seconds is not None
    assert first.record_seconds is not None
    assert first.fetch_seconds > 0 <= first.record_seconds
    # Read again as it was: everything is recorded again, and none of it is news.
    again = run(ctx)
    assert again.recorded == first.recorded == {"branch": 1, "check": 2, "pr": 1, "review": 1}
    assert again.changed == {}
    # One check completed, the other is gone, and the branch moved.
    built = {**build, "status": "completed", "conclusion": "success"}
    prints(connector_state, pr, review, built, branch("agent/PROJ-1", "def5678"))
    assert run(ctx).changed == {"branch": 1, "check": 2}


def test_a_run_that_records_nothing_counts_and_times_nothing(ctx: Context, connector_state: Path) -> None:
    """A connector that ends without its `end` line is `failed`: no split of its time, and no count."""
    prints(connector_state, end=None)
    failed = run(ctx)
    assert (failed.status, failed.fetch_seconds, failed.record_seconds, failed.changed) == (
        ConnectorRunStatus.FAILED,
        None,
        None,
        None,
    )
