"""canopy comments once on a public ticket it marks done, when it saw each of its PRs merged (DESIGN §46)."""

import json
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any, Final
from unittest import mock

import pytest

from canopy.core import config, conversation, db, records, workspace
from canopy.core.context import Context
from canopy.core.vocab import Decider, DoneCommentStatus, PrState, StartStatus, TicketState, TickStatus
from canopy.infra import logs, procs
from canopy.loop import done_comments
from tests.canopy.helpers import (
    KEY,
    READ_PR,
    TRACKER_POSTS,
    decides,
    done_and_merged,
    last_tick,
    reads,
    ticket_sets,
)
from tests.canopy.scenario_helpers import Scenario
from tests.conftest import CanopyEnv

#: The keys of the private file that turn the comment on, with a `tracker` source that posts.
ON: Final = {"trust": {"done_comment": True}, "connect": TRACKER_POSTS}
#: What canopy says on a ticket whose one PR, `READ_PR`, merged.
SAID: Final = (
    f"CANOPY: This looks done: {READ_PR} has merged. canopy closes no ticket, so this one is left open for a person to "
    "close."
)
OTHER_PR: Final = "https://github.com/acme/web/pull/4"


@pytest.fixture
def ctx(canopy_env: CanopyEnv, github_state: Path) -> Context:
    """The context `canopy` builds in the workspace, the comment on, over a journal with `KEY`'s PR merged."""
    canopy_env.configure(canopy_env.private_file, ON)
    found = loaded(canopy_env, canopy_env.journal())
    done_and_merged(found.conn)
    github_state.write_text(json.dumps({}))
    return found


def loaded(env: CanopyEnv, conn: sqlite3.Connection) -> Context:
    """The context `canopy` builds in `env`'s workspace as its config stands now, over the journal `conn`."""
    cfg = config.load(env.root, env.user_file)
    return Context(config=cfg, conn=conn, runner=procs.SubprocessRunner(), ws=workspace.load(env.root))


def noted(ctx: Context, key: str = KEY) -> bool:
    """Note `key`'s comment as the transaction that marks it done does.

    Returns:
        Whether one was noted.
    """
    with db.transaction(ctx.conn):
        return done_comments.note(ctx, key)


def comments(conn: sqlite3.Connection) -> list[records.DoneComment]:
    """Every comment's row, by ticket."""
    return records.select(records.DoneComment).order_by("ticket_key").all(conn)


def posts(ctx: Context) -> int:
    """Post the comments that wait, as a live tick does.

    Returns:
        How many it posted.
    """
    return done_comments.post(ctx, logs.for_tick(None))


def github(state: Path, **keys: object) -> None:
    """Set `keys` in the fake GitHub's state, keeping the rest."""
    held: dict[str, Any] = json.loads(state.read_text()) if state.exists() else {}
    state.write_text(json.dumps({**held, **keys}))


def test_a_ticket_marked_done_with_its_pr_merged_gets_one_marked_comment(
    scenario: Scenario,
    github_state: Path,
) -> None:
    conn = scenario.conn
    scenario.configures("private", **ON)
    # A change of it in another repository may be next, so the harness leaves the ticket to the overseer (§37).
    scenario.configures("workspace", repos={"web": {"url": "https://example.test/acme/web.git"}})
    scenario.seen()
    db.set_unit(conn, KEY, str(scenario.env.root), "repo", pr_url=READ_PR)
    github(github_state, prs={READ_PR: {"pr": {"state": "merged"}}})

    scenario.tick(ticket_sets(KEY, done=True), decides(KEY, "done", f"merged: {READ_PR}"))
    [decision] = [d for d in db.decisions_for_tick(conn, last_tick(conn).id) if d.ticket_key == KEY]
    assert (decision.action, decision.decider) == ("done", Decider.OVERSEER)
    assert reads(github_state, "post") == [{"ticket": KEY, "body": SAID}]
    [row] = comments(conn)
    assert (row.status, row.attempts, row.why) == (DoneCommentStatus.SENT, 0, None)
    assert row.url == "https://github.com/acme/api/issues/1#issuecomment-9001"
    assert row.comment_id == "9001"
    trust = config.load(scenario.env.root).trust
    assert conversation.worker_marked(row.body, trust.comment_prefix, trust.comment_suffix)

    # Marked done again, after the operator forgot its work, it gets no second comment.
    scenario.operator("forget", KEY)
    scenario.tick(ticket_sets(KEY, done=True), decides(KEY, "done", f"merged: {READ_PR}"))
    assert len(reads(github_state, "post")) == 1


@pytest.mark.parametrize("dry_run", [False, True])
def test_a_ticket_the_harness_marks_done_gets_its_comment_with_no_word_from_the_overseer(
    scenario: Scenario,
    github_state: Path,
    *,
    dry_run: bool,
) -> None:
    conn = scenario.conn
    scenario.configures("private", **ON)
    scenario.seen()
    db.set_unit(conn, KEY, str(scenario.env.root), "repo", pr_url=READ_PR)
    github(github_state, prs={READ_PR: {"pr": {"state": "merged"}}})

    scenario.tick(dry_run=dry_run)
    [decision] = [d for d in db.decisions_for_tick(conn, last_tick(conn).id) if d.ticket_key == KEY]
    assert (decision.action, decision.decider) == ("done", Decider.HARNESS)
    ticket = db.get_ticket(conn, KEY)
    assert ticket is not None
    assert bool(ticket.done) is not dry_run
    assert reads(github_state, "post") == ([] if dry_run else [{"ticket": KEY, "body": SAID}])


def test_a_post_that_raises_does_not_fail_the_tick(scenario: Scenario, github_state: Path) -> None:
    scenario.configures("private", **ON)
    scenario.seen()
    db.set_unit(scenario.conn, KEY, str(scenario.env.root), "repo", pr_url=READ_PR)
    github(github_state, prs={READ_PR: {"pr": {"state": "merged"}}})
    with mock.patch.object(done_comments, "post", autospec=True, side_effect=RuntimeError("no journal")):
        scenario.tick(ticket_sets(KEY, done=True), decides(KEY, "done", "merged"))
    assert last_tick(scenario.conn).status is TickStatus.OK
    assert [row.status for row in comments(scenario.conn)] == [DoneCommentStatus.WAITING]
    assert reads(github_state, "post") == []

    # The next tick posts it.
    scenario.tick()
    assert [row.status for row in comments(scenario.conn)] == [DoneCommentStatus.SENT]


def test_a_ticket_with_a_comments_row_is_never_removed(ctx: Context) -> None:
    assert noted(ctx)
    # All the journal holds of it besides: what the tracker source saw, and its unit.
    records.delete(records.ObservedTicket).where("key = ?", KEY).run(ctx.conn)
    records.delete(records.TicketUnit).where("ticket_key = ?", KEY).run(ctx.conn)
    assert not db.holds_nothing_of(ctx.conn, KEY)
    records.delete(records.DoneComment).where("ticket_key = ?", KEY).run(ctx.conn)
    assert db.holds_nothing_of(ctx.conn, KEY)


def test_a_dry_run_notes_and_posts_nothing(scenario: Scenario, github_state: Path) -> None:
    scenario.configures("private", **ON)
    scenario.seen()
    db.set_unit(scenario.conn, KEY, str(scenario.env.root), "repo", pr_url=READ_PR)
    github(github_state, prs={READ_PR: {"pr": {"state": "merged"}}})
    scenario.tick(ticket_sets(KEY, done=True), decides(KEY, "done", "merged"), dry_run=True)
    assert comments(scenario.conn) == []
    assert reads(github_state, "post") == []


def test_nothing_is_posted_unless_the_operator_turns_it_on(scenario: Scenario, github_state: Path) -> None:
    scenario.configures("private", connect=TRACKER_POSTS)
    scenario.seen()
    db.set_unit(scenario.conn, KEY, str(scenario.env.root), "repo", pr_url=READ_PR)
    github(github_state, prs={READ_PR: {"pr": {"state": "merged"}}})
    scenario.tick(ticket_sets(KEY, done=True), decides(KEY, "done", "merged"))
    assert comments(scenario.conn) == []
    assert reads(github_state, "post") == []


def test_the_comment_names_every_pr_of_a_ticket_in_several_repositories(ctx: Context) -> None:
    done_and_merged(ctx.conn, READ_PR, OTHER_PR)
    assert noted(ctx)
    [row] = comments(ctx.conn)
    assert row.body == (
        f"CANOPY: This looks done: its pull requests have all merged ({READ_PR}, {OTHER_PR}). canopy closes no ticket, "
        "so this one is left open for a person to close."
    )


def test_the_comment_carries_the_suffix_as_a_workers_does(canopy_env: CanopyEnv, ctx: Context) -> None:
    canopy_env.configure(canopy_env.private_file, {"trust": {"comment_prefix": "", "comment_suffix": "-- canopy"}})
    trust = config.load(canopy_env.root).trust
    body = done_comments.text(trust, [READ_PR])
    assert body.endswith("\n\n-- canopy")
    assert conversation.worker_marked(body, trust.comment_prefix, trust.comment_suffix)


def private(ctx: Context) -> None:
    """The operator started `KEY` in canopy, so its work never reaches the tracker."""
    records.insert(
        records.Start,
        subject_kind=conversation.TICKET,
        subject_id=KEY,
        status=StartStatus.STOPPED,
        started_at=db.now(),
        channel="cli",
    ).run(ctx.conn)


def closed(ctx: Context) -> None:
    """The tracker source last saw `KEY` closed."""
    records.update(records.ObservedTicket).set(state=TicketState.CLOSED).where("key = ?", KEY).run(ctx.conn)


def unread(ctx: Context) -> None:
    """The tracker source never read `KEY`."""
    records.delete(records.ObservedTicket).where("key = ?", KEY).run(ctx.conn)


def still_open(ctx: Context) -> None:
    """A second unit's PR is still open."""
    done_and_merged(ctx.conn, READ_PR, OTHER_PR)
    records.update(records.ObservedPr).set(state=PrState.OPEN).where("url = ?", OTHER_PR).run(ctx.conn)


def closed_unmerged(ctx: Context) -> None:
    """The PR was closed without merging."""
    done_and_merged(ctx.conn, state=PrState.CLOSED)


def no_pr(ctx: Context) -> None:
    """A second unit has a branch and no PR."""
    records.insert(records.TicketUnit, ticket_key=KEY, repo="web", branch="agent/PROJ-1").run(ctx.conn)


def no_unit(ctx: Context) -> None:
    """The ticket has no unit: canopy did no work for it."""
    records.delete(records.TicketUnit).where("ticket_key = ?", KEY).run(ctx.conn)


def unobserved(ctx: Context) -> None:
    """No source read the unit's PR, so that it merged is the overseer's word alone."""
    records.delete(records.ObservedPr).where("url = ?", READ_PR).run(ctx.conn)


@pytest.mark.parametrize(
    "world",
    [private, closed, unread, still_open, closed_unmerged, no_pr, no_unit, unobserved],
    ids=lambda world: world.__name__,
)
def test_a_done_mark_the_journal_does_not_bear_out_notes_no_comment(
    ctx: Context,
    world: Callable[[Context], None],
) -> None:
    world(ctx)
    assert not noted(ctx)
    assert comments(ctx.conn) == []


def test_a_post_that_says_nothing_was_posted_is_tried_again_then_left_as_failed(
    ctx: Context,
    github_state: Path,
) -> None:
    assert noted(ctx)
    github(github_state, post="refused")
    for attempt in range(1, done_comments.MAX_ATTEMPTS):
        assert posts(ctx) == 0
        [row] = comments(ctx.conn)
        assert (row.status, row.attempts) == (DoneCommentStatus.WAITING, attempt)
        assert row.why == "the post command posted nothing"
    assert posts(ctx) == 0
    [row] = comments(ctx.conn)
    assert (row.status, row.attempts) == (DoneCommentStatus.FAILED, done_comments.MAX_ATTEMPTS)
    github(github_state, post="ok")
    assert posts(ctx) == 0
    assert len(reads(github_state, "post")) == done_comments.MAX_ATTEMPTS


def test_a_refused_post_posts_on_a_later_tick(ctx: Context, github_state: Path) -> None:
    assert noted(ctx)
    github(github_state, post="refused")
    assert posts(ctx) == 0
    github(github_state, post="ok")
    assert posts(ctx) == 1
    [row] = comments(ctx.conn)
    assert (row.status, row.attempts, row.why) == (DoneCommentStatus.SENT, 1, None)
    assert row.posted_at is not None


def test_a_post_that_does_not_say_how_it_ended_is_never_run_again(ctx: Context, github_state: Path) -> None:
    assert noted(ctx)
    github(github_state, post="unknown", posted=True)
    assert posts(ctx) == 0
    [row] = comments(ctx.conn)
    assert (row.status, row.why) == (DoneCommentStatus.UNKNOWN, "the post command did not say how it ended")
    github(github_state, post="ok")
    assert posts(ctx) == 0
    assert len(reads(github_state, "post")) == 1


def test_a_comment_a_dead_tick_left_claimed_is_unknown_and_not_posted(ctx: Context, github_state: Path) -> None:
    assert noted(ctx)
    records.update(records.DoneComment).set(status=DoneCommentStatus.POSTING).where("ticket_key = ?", KEY).run(ctx.conn)
    assert posts(ctx) == 0
    [row] = comments(ctx.conn)
    assert row.status is DoneCommentStatus.UNKNOWN
    assert reads(github_state, "post") == []


def test_a_post_command_that_cannot_start_is_tried_again(ctx: Context, canopy_env: CanopyEnv) -> None:
    assert noted(ctx)
    sources = {"sources": {"jira": {**TRACKER_POSTS["sources"]["jira"], "post_cmd": "/nonexistent/post"}}}
    canopy_env.configure(canopy_env.private_file, {"connect": sources})
    assert posts(loaded(canopy_env, ctx.conn)) == 0
    [row] = comments(ctx.conn)
    assert (row.status, row.attempts) == (DoneCommentStatus.WAITING, 1)
    assert present_why(row).startswith("the post command did not start:")


def present_why(row: records.DoneComment) -> str:
    """Why `row` was not posted, which the test knows it has."""
    assert row.why is not None
    return row.why


@pytest.mark.parametrize("world", [closed, unread], ids=lambda world: world.__name__)
def test_a_waiting_comment_is_dropped_once_the_ticket_no_longer_wants_it(
    ctx: Context,
    github_state: Path,
    world: Callable[[Context], None],
) -> None:
    assert noted(ctx)
    world(ctx)
    assert posts(ctx) == 0
    assert comments(ctx.conn) == []
    assert reads(github_state, "post") == []


def test_a_waiting_comment_is_dropped_once_the_operator_forgets_the_ticket(ctx: Context, github_state: Path) -> None:
    assert noted(ctx)
    db.change_ticket(ctx.conn, KEY, "done", 0)
    assert posts(ctx) == 0
    assert comments(ctx.conn) == []
    assert reads(github_state, "post") == []


def test_a_tick_posts_a_few_comments_and_leaves_the_rest_for_the_next(ctx: Context, github_state: Path) -> None:
    keys = [f"PROJ-{n}" for n in range(1, done_comments.POST_LIMIT + 2)]
    for n, key in enumerate(keys):
        done_and_merged(ctx.conn, f"https://github.com/acme/repo/pull/{n + 1}", key=key)
        assert noted(ctx, key)
    assert posts(ctx) == done_comments.POST_LIMIT
    assert posts(ctx) == 1
    assert [r["ticket"] for r in reads(github_state, "post")] == keys


def test_the_comment_needs_a_tracker_source_that_posts(canopy_env: CanopyEnv) -> None:
    canopy_env.configure(canopy_env.private_file, {"trust": {"done_comment": True}})
    with pytest.raises(config.ConfigError, match=r"trust\.done_comment needs a post_cmd on the tracker source"):
        config.load(canopy_env.root, canopy_env.user_file)
