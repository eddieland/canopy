"""The operator's verbs on drafts (DESIGN §29, Sending): edit, drop, send, stage, and settle, through `canopy draft`."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final
from unittest import mock

import pytest

from canopy.core import observe, records
from canopy.core.config import load
from canopy.core.vocab import DraftStatus, Reaction, ResumeReason, RunKind
from canopy.infra import logs, procs
from canopy.runs import drafted, drafts, drafts_manage
from tests.canopy.helpers import (
    APPROVE,
    DRAFTS_PR,
    TRACKER_POSTS,
    TRACKER_SOURCE,
    all_drafts,
    comment,
    github_has,
    in_run,
    present,
    reads,
    report_events,
    sources,
    thread,
    tick_reads,
    tracker_holds,
)
from tests.canopy.scenario_helpers import dispatches, sends_drafts
from tests.conftest import executable

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping

    from canopy.core.config import Config, Source
    from canopy.core.context import Context
    from tests.canopy.scenario_helpers import Scenario

PR: Final = DRAFTS_PR
OLD: Final = "2020-01-01T00:00:00Z"
ISSUE: Final = "https://github.com/acme/api/issues/1"
#: A resume of KEY for a conflict on its PR: a reason no observation has to authorize, which the drafts do not need.
RESUME: Final = dispatches(kind=RunKind.RESUME, reasons=[ResumeReason.CONFLICT])


def drafted_run(
    scenario: Scenario,
    state: Path,
    entries: object,
    connect: Mapping[str, object] | None = None,
    *,
    post: str | None = None,
) -> int:
    """A run whose drafts `entries` were checked against a PR holding comments 501 and 502, on two threads.

    Args:
        scenario: The story the run is told in.
        state: The fake GitHub's state file.
        entries: The drafts the run's worker sends.
        connect: The `connect` keys of the private file, if any.
        post: How the fake poster answers canopy's own post of the ticket's comment at the run's end, "ok" if None;
            the poster answers "ok" again once the run is over.
    """
    scenario.configures("private", trust=APPROVE, **({"connect": connect} if connect else {}))
    reviews = ({**comment(501), "time": OLD}, {**comment(502, "PRRT_2"), "time": OLD})
    github_has(state, *reviews, **({"post": post} if post else {}))
    run_id = scenario.run(dispatches(slug="work"), worker=sends_drafts(entries)).id
    if post:
        state.write_text(json.dumps({**state_of(state), "post": "ok"}))
    return run_id


def hashed(conn: sqlite3.Connection, run_id: int, number: int) -> str:
    draft = drafts_manage.find(conn, run_id, number)
    return f"{number}@{drafts_manage.hash_of_version(drafts.text_of(conn, draft.id))}"


def state_of(path: Path) -> dict[str, Any]:
    found: dict[str, Any] = json.loads(path.read_text())
    return found


@pytest.mark.usefixtures("git_pool")
def test_drafts_sent_together_post_their_text_verbatim_as_one_review(scenario: Scenario, github_state: Path) -> None:
    conn = scenario.conn
    reply = "Renamed.\n\nSee `app.py`."
    entries = [thread(501, text=reply), thread(502, "answered", "Because."), {"on": "pr", "pr": PR, "text": "Done."}]
    run_id = drafted_run(scenario, github_state, entries)
    sent = scenario.operator("draft", "send", f"run:{run_id}", *(hashed(conn, run_id, n) for n in (1, 2, 3)))
    [posted] = reads(github_state, "post")
    assert posted == {
        "pr": PR,
        "delete_pending": None,
        "body": "Done.",
        "replies": [{"comment": 501, "text": reply}, {"comment": 502, "text": "Because."}],
    }
    first, second, body = all_drafts(conn)
    assert {d.status for d in (first, second, body)} == {DraftStatus.SENT}
    assert first.sent_comment_id is not None
    assert first.sent_url == f"{PR}#discussion_r{first.sent_comment_id}"
    assert body.sent_comment_id is None
    assert body.sent_review_id == first.sent_review_id
    assert body.sent_url == f"{PR}#pullrequestreview-{body.sent_review_id}"
    assert first.sent_channel == "cli"
    assert "Sent run" in sent.out
    # GitHub holds exactly the text, under the operator's login, with no mark.
    texts = [r["body"] for r in state_of(github_state)["prs"][PR]["reviews"] if r.get("author") == "me"]
    assert texts == [reply, "Because.", "Done."]


@pytest.mark.usefixtures("git_pool")
def test_a_second_send_posts_nothing(scenario: Scenario, github_state: Path) -> None:
    run_id = drafted_run(scenario, github_state, [thread(501)])
    wanted = hashed(scenario.conn, run_id, 1)
    scenario.operator("draft", "send", f"run:{run_id}", wanted)
    scenario.operator("draft", "send", f"run:{run_id}", wanted)
    assert len(reads(github_state, "post")) == 1


@pytest.mark.usefixtures("git_pool")
def test_an_edit_since_the_operator_read_the_draft_refuses_the_send_stale(
    scenario: Scenario,
    github_state: Path,
) -> None:
    conn = scenario.conn
    run_id = drafted_run(scenario, github_state, [thread(501)])
    seen = hashed(conn, run_id, 1)
    scenario.operator("draft", "edit", f"run:{run_id}", "1", "--text", "Renamed it to `retries`.")
    refused = scenario.operator("draft", "send", f"run:{run_id}", seen, code=1)
    assert "send refused (stale)" in refused.err
    assert reads(github_state, "post") == []
    scenario.operator("draft", "send", f"run:{run_id}", hashed(conn, run_id, 1))
    [posted] = reads(github_state, "post")
    assert posted["replies"] == [{"comment": 501, "text": "Renamed it to `retries`."}]
    [draft] = all_drafts(conn)
    assert drafts.text_of(conn, draft.id).version == 2


@pytest.mark.usefixtures("git_pool")
def test_an_edit_while_the_send_reads_the_pr_refuses_it_stale_and_posts_nothing(
    scenario: Scenario,
    github_state: Path,
) -> None:
    run_id = drafted_run(scenario, github_state, [thread(501)])
    seen = hashed(scenario.conn, run_id, 1)
    read = observe.read

    def edited_meanwhile(
        conn: sqlite3.Connection,
        config: Config,
        runner: procs.Runner,
        prs: Collection[str],
        log: logs.TickAdapter,
    ) -> observe.Read:
        # The operator edits in another tab while the send reads the PR again, after it checked the hash.
        found = read(conn, config, runner, prs, log)
        scenario.operator("draft", "edit", f"run:{run_id}", "1", "--text", "Not what was seen.")
        return found

    with mock.patch.object(observe, "read", autospec=True, side_effect=edited_meanwhile):
        refused = scenario.operator("draft", "send", f"run:{run_id}", seen, code=1)
    assert "send refused (stale)" in refused.err
    assert reads(github_state, "post") == []
    assert drafts_manage.find(scenario.conn, run_id, 1).status is DraftStatus.WAITING


@pytest.mark.usefixtures("git_pool")
def test_a_comment_since_the_draft_refuses_the_send_once_and_names_it(scenario: Scenario, github_state: Path) -> None:
    run_id = drafted_run(scenario, github_state, [thread(501)])
    state = state_of(github_state)
    newer = {**comment(510, author="bob", body="Also the docstring."), "time": "2099-01-01T00:00:00Z"}
    # A sign-off the operator ignores, newer still, is no comment to read before sending (DESIGN §30).
    scenario.configures("private", connect={"ignore_comments": ["I looked at this"]})
    signed = {**comment(511, author="bob", body="I looked at this"), "time": "2099-01-02T00:00:00Z"}
    state["prs"][PR]["reviews"] += [newer, signed]
    github_state.write_text(json.dumps(state))
    wanted = hashed(scenario.conn, run_id, 1)
    err = scenario.operator("draft", "send", f"run:{run_id}", wanted, code=1).err
    assert "send refused (thread_changed)" in err
    assert "comment 510 by bob: Also the docstring." in err
    assert reads(github_state, "post") == []
    [draft] = all_drafts(scenario.conn)
    assert draft.basis == "2099-01-01T00:00:00.000Z"
    # The operator has seen it: sending again posts.
    scenario.operator("draft", "send", f"run:{run_id}", wanted)
    assert len(reads(github_state, "post")) == 1


@pytest.mark.usefixtures("git_pool")
def test_a_draft_that_waits_on_a_read_cannot_be_sent(scenario: Scenario, github_state: Path) -> None:
    scenario.configures("private", trust=APPROVE)
    tracker_holds(scenario.conn)  # the sources read the world before GitHub goes down
    github_has(github_state, comment(501), down=True)
    run_id = scenario.run(dispatches(slug="work"), worker=sends_drafts([thread(501)])).id
    refused = scenario.operator("draft", "send", f"run:{run_id}", hashed(scenario.conn, run_id, 1), code=1)
    assert "send refused (unchecked)" in refused.err
    assert reads(github_state, "post") == []


@pytest.mark.usefixtures("git_pool")
def test_the_draft_verbs_refuse_inside_a_run(scenario: Scenario, github_state: Path) -> None:
    run_id = drafted_run(scenario, github_state, [thread(501)])
    wanted = hashed(scenario.conn, run_id, 1)
    with in_run(run_id):
        refusals = [
            scenario.operator("draft", "send", f"run:{run_id}", wanted, code=1),
            scenario.operator("draft", "edit", f"run:{run_id}", "1", "--text", "x", code=1),
            scenario.operator("draft", "drop", f"run:{run_id}", "1", code=1),
        ]
    assert ["(inside_run)" in refused.err for refused in refusals] == [True, True, True]
    assert reads(github_state, "post") == []


@pytest.mark.usefixtures("git_pool")
def test_a_dropped_draft_is_not_sent_until_the_drop_is_taken_back(scenario: Scenario, github_state: Path) -> None:
    conn = scenario.conn
    run_id = drafted_run(scenario, github_state, [thread(501)])
    wanted = hashed(conn, run_id, 1)
    scenario.operator("draft", "drop", f"run:{run_id}", "1")
    assert "send refused (dropped)" in scenario.operator("draft", "send", f"run:{run_id}", wanted, code=1).err
    scenario.operator("draft", "drop", f"run:{run_id}", "1", "--undo")
    assert present(drafts.get(conn, all_drafts(conn)[0].id)).status is DraftStatus.WAITING
    scenario.operator("draft", "send", f"run:{run_id}", wanted)


@pytest.mark.usefixtures("git_pool")
def test_a_refused_post_leaves_the_drafts_waiting_and_names_its_pending_review_for_the_next(
    scenario: Scenario,
    github_state: Path,
) -> None:
    conn = scenario.conn
    run_id = drafted_run(scenario, github_state, [thread(501)])
    state = state_of(github_state)
    github_state.write_text(json.dumps({**state, "post": "pending_left"}))
    wanted = hashed(conn, run_id, 1)
    unsent = scenario.operator("draft", "send", f"run:{run_id}", wanted, code=1)
    assert "was not sent: nothing was posted" in unsent.out
    [draft] = all_drafts(conn)
    assert draft.status is DraftStatus.WAITING
    assert draft.pending_review is not None
    github_state.write_text(json.dumps({**state_of(github_state), "post": "ok"}))
    scenario.operator("draft", "send", f"run:{run_id}", wanted)
    assert reads(github_state, "post")[-1]["delete_pending"] == draft.pending_review
    assert present(drafts.get(conn, draft.id)).pending_review is None


@pytest.mark.usefixtures("git_pool")
@pytest.mark.parametrize(("posted", "status"), [(True, DraftStatus.SENT), (False, DraftStatus.WAITING)])
def test_an_unconfirmed_send_is_settled_by_a_read_never_by_sending_again(
    scenario: Scenario,
    github_state: Path,
    ctx: Context,
    *,
    posted: bool,
    status: DraftStatus,
) -> None:
    conn = scenario.conn
    run_id = drafted_run(scenario, github_state, [thread(501)])
    state = state_of(github_state)
    if posted:
        state["prs"][PR]["pr"] = {"state": "closed"}
    github_state.write_text(json.dumps({**state, "post": "unknown", "posted": posted}))
    wanted = hashed(conn, run_id, 1)
    assert "may have been posted" in scenario.operator("draft", "send", f"run:{run_id}", wanted, code=1).out
    [draft] = all_drafts(conn)
    assert draft.status is DraftStatus.UNCONFIRMED
    assert draft.pending_review_id is not None
    refused = scenario.operator("draft", "send", f"run:{run_id}", wanted, code=1)
    assert "send refused (unconfirmed)" in refused.err
    assert len(reads(github_state, "post")) == 1
    if posted:
        observed = present(records.select(records.ObservedPr).where("url = ?", PR).one(conn))
        assert observed.terminal_observed_at is not None
        scenario.time_passes(minutes=16)
    tick_reads(ctx)
    assert reads(github_state)[-1]["prs"] == [PR]
    settled = present(drafts.get(conn, draft.id))
    assert settled.status is status
    if posted:
        assert settled.sent_review_id == draft.pending_review_id
        assert settled.sent_comment_id is not None


@pytest.mark.usefixtures("git_pool")
def test_a_tickets_comment_the_tracker_refused_is_sent_and_settled_by_the_operator(
    scenario: Scenario,
    github_state: Path,
) -> None:
    conn = scenario.conn
    ticket = {"on": "ticket", "url": ISSUE, "text": "Which base should this target?"}
    run_id = drafted_run(scenario, github_state, [ticket], TRACKER_POSTS, post="refused")
    [held] = all_drafts(conn)
    assert held.status is DraftStatus.WAITING
    assert "nothing was posted" in present(held.why)
    assert len(drafted.waiting(conn)) == 1
    scenario.operator("draft", "send", f"run:{run_id}", hashed(conn, run_id, 1))
    assert reads(github_state, "post")[1:] == [{"issue": ISSUE, "ticket": "PROJ-1", "body": ticket["text"]}]
    [draft] = all_drafts(conn)
    assert draft.status is DraftStatus.SENT
    assert draft.sent_url is not None

    scenario.polls()
    github_state.write_text(json.dumps({**state_of(github_state), "post": "refused"}))
    second = scenario.run(RESUME, worker=sends_drafts([ticket])).id
    github_state.write_text(json.dumps({**state_of(github_state), "post": "unknown", "posted": True}))
    scenario.operator("draft", "send", f"run:{second}", hashed(conn, second, 1), code=1)
    assert drafts_manage.find(conn, second, 1).status is DraftStatus.UNCONFIRMED
    scenario.operator("draft", "settle", f"run:{second}", "1", "--sent")
    assert drafts_manage.find(conn, second, 1).status is DraftStatus.SENT


@pytest.mark.usefixtures("git_pool")
def test_canopy_posts_a_runs_ticket_comment_itself_marked_and_named_by_its_key(
    scenario: Scenario,
    github_state: Path,
) -> None:
    conn = scenario.conn
    scenario.configures("workspace", tracker={"ticket_url": "https://jira.example/browse/{key}"})
    # The worker's URL points elsewhere: canopy keeps the ticket's own page and posts by the key alone.
    ticket = {"on": "ticket", "url": "https://elsewhere.example/9", "text": "Which base should this target?"}
    drafted_run(scenario, github_state, [ticket], TRACKER_POSTS)
    assert reads(github_state, "post") == [{"ticket": "PROJ-1", "body": "CANOPY: Which base should this target?"}]
    [draft] = all_drafts(conn)
    assert (draft.status, draft.sent_channel) == (DraftStatus.SENT, "harness")
    assert draft.issue_url == "https://jira.example/browse/PROJ-1"
    assert draft.sent_url is not None
    assert drafted.waiting(conn) == []


@pytest.mark.usefixtures("git_pool")
@pytest.mark.parametrize(
    ("model", "served", "said"),
    [
        # A router: the comment names the models it sent the run on to, which the commits' trailer cannot.
        (
            "acme/auto",
            [["anthropic", "claude-x", 0.4], ["openai", "gpt-y", 0.1]],
            "\n\nThe router acme/auto served this run with anthropic/claude-x, openai/gpt-y.",
        ),
        # A model that served its own run: the comment is the worker's alone.
        ("anthropic/claude-x", [["anthropic", "claude-x", 0.4]], ""),
    ],
)
def test_the_ticket_comment_of_a_run_on_a_router_names_the_models_that_served_it(
    scenario: Scenario,
    github_state: Path,
    opencode_state: Path,
    model: str,
    served: list[list[object]],
    said: str,
) -> None:
    opencode_state.write_text(json.dumps({"models": [model], "sessions": {"ses_w1": served}}))
    scenario.configures(runtime={"models": {"worker": model}})
    ticket = {"on": "ticket", "url": ISSUE, "text": "Which base should this target?"}
    with report_events(scenario.env):
        drafted_run(scenario, github_state, [ticket], TRACKER_POSTS)
    assert reads(github_state, "post") == [
        {"ticket": "PROJ-1", "body": f"CANOPY: Which base should this target?{said}"},
    ]
    # The draft keeps the worker's words alone: the operator sends those, should a post fail.
    [draft] = all_drafts(scenario.conn)
    assert drafts.text_of(scenario.conn, draft.id).body == ticket["text"]


@pytest.mark.usefixtures("git_pool")
def test_a_ticket_comment_whose_post_ends_without_saying_is_unconfirmed(scenario: Scenario, github_state: Path) -> None:
    ticket = {"on": "ticket", "url": ISSUE, "text": "Which base should this target?"}
    run_id = drafted_run(scenario, github_state, [ticket], TRACKER_POSTS, post="unknown")
    assert drafts_manage.find(scenario.conn, run_id, 1).status is DraftStatus.UNCONFIRMED


@pytest.mark.usefixtures("git_pool")
def test_a_ticket_comment_is_left_for_the_operator_once_no_source_posts(scenario: Scenario, github_state: Path) -> None:
    conn, env = scenario.conn, scenario.env
    ticket = {"on": "ticket", "url": ISSUE, "text": "Which base should this target?"}
    run_id = drafted_run(scenario, github_state, [ticket], TRACKER_POSTS, post="refused")
    scenario.configures("private", connect={"sources": {TRACKER_SOURCE: {"post_cmd": None}}})
    config = load(env.root, env.user_file)
    sent = drafts_manage.post_ticket(conn, config, procs.SubprocessRunner(), run_id, log=logs.for_tick(None))
    assert sent == drafts_manage.Sent()
    draft = drafts_manage.find(conn, run_id, 1)
    assert draft.status is DraftStatus.WAITING
    assert "no [connect.sources] post_cmd posts to the ticket now" in present(draft.why)
    assert len(reads(github_state, "post")) == 1


@pytest.mark.usefixtures("git_pool")
def test_a_ticket_draft_with_a_mistyped_url_is_pointed_at_its_ticket_and_sent(
    scenario: Scenario,
    github_state: Path,
) -> None:
    """A draft an older run aimed at a mistyped page says what to do in `list`, and `--to ticket` makes it sendable."""
    conn = scenario.conn
    typo = "https://jira.exmaple/browse/PROJ-1"
    ticket = {"on": "ticket", "url": typo, "text": "Which base should this target?"}
    run_id = drafted_run(scenario, github_state, [ticket], TRACKER_POSTS, post="refused")
    edit = f"canopy draft edit run:{run_id} 1 --to ticket"
    # canopy knows no page for the ticket yet, so it says what would let it point the draft there.
    assert f"set tracker.ticket_url and run `{edit}`" in scenario.operator("draft", "list").out
    refused = scenario.operator("draft", "edit", f"run:{run_id}", "1", "--to", "ticket", code=1)
    assert "edit refused (no_page): tracker.ticket_url is unset" in refused.err

    page = "https://jira.example/browse/PROJ-1"
    scenario.configures("workspace", tracker={"ticket_url": "https://jira.example/browse/{key}"})
    before = hashed(conn, run_id, 1)
    assert f"its page is not PROJ-1's, {page}: `{edit}` points it there" in scenario.operator("draft", "list").out
    out = scenario.operator("draft", "edit", f"run:{run_id}", "1", "--to", "ticket").out
    assert f"Run {run_id}'s draft 1 goes to PROJ-1's ticket now, {page}." in out
    draft = drafts_manage.find(conn, run_id, 1)
    assert (draft.status, draft.issue_url) == (DraftStatus.WAITING, page)
    # The refusal it met was about the page it no longer names.
    assert draft.why is None
    # The words are as they were, so the hash the operator read still sends them.
    assert hashed(conn, run_id, 1) == before
    assert "--to ticket" not in scenario.operator("draft", "list").out
    scenario.operator("draft", "send", f"run:{run_id}", before)
    assert reads(github_state, "post")[-1] == {"issue": page, "ticket": "PROJ-1", "body": ticket["text"]}
    assert drafts_manage.find(conn, run_id, 1).status is DraftStatus.SENT
    # Once sent, it points nowhere else.
    scenario.operator("draft", "edit", f"run:{run_id}", "1", "--to", "ticket", code=1)


@pytest.mark.usefixtures("git_pool")
def test_only_a_tickets_draft_is_pointed_at_the_ticket_and_alone(
    scenario: Scenario,
    github_state: Path,
) -> None:
    """A PR's draft is refused `--to ticket`, and `--to ticket` takes no new words beside it."""
    conn = scenario.conn
    ticket = {"on": "ticket", "url": "https://jira.exmaple/browse/PROJ-1", "text": "Which base?"}
    run_id = drafted_run(scenario, github_state, [thread(501), ticket], TRACKER_POSTS, post="refused")
    scenario.configures("workspace", tracker={"ticket_url": "https://jira.example/browse/{key}"})
    refused = scenario.operator("draft", "edit", f"run:{run_id}", "1", "--to", "ticket", code=1)
    assert f"edit refused (not_ticket): run {run_id}'s draft 1 is not a ticket's; it goes to {PR}" in refused.err
    both = scenario.operator("draft", "edit", f"run:{run_id}", "2", "--to", "ticket", "--text", "Which?", code=2)
    assert "give --to ticket alone" in both.err
    draft = drafts_manage.find(conn, run_id, 2)
    assert draft.issue_url == "https://jira.exmaple/browse/PROJ-1"
    assert drafts.text_of(conn, draft.id).body == "Which base?"


@pytest.mark.usefixtures("git_pool")
def test_a_send_that_read_a_ticket_draft_before_it_was_pointed_elsewhere_posts_nothing(
    scenario: Scenario,
    github_state: Path,
) -> None:
    """A send claims a ticket's draft only at the page it read, so it never posts where the draft no longer goes."""
    ticket = {"on": "ticket", "url": "https://jira.exmaple/browse/PROJ-1", "text": "Which base?"}
    run_id = drafted_run(scenario, github_state, [ticket], TRACKER_POSTS, post="refused")
    scenario.configures("workspace", tracker={"ticket_url": "https://jira.example/browse/{key}"})
    seen = hashed(scenario.conn, run_id, 1)
    poster = drafts_manage._poster  # noqa: SLF001  (the step between a send's read of its drafts and its claim)

    def pointed_meanwhile(config: Config, key: drafts_manage._Key) -> Source:
        # The operator points the draft at its ticket in another shell while this send is under way.
        scenario.operator("draft", "edit", f"run:{run_id}", "1", "--to", "ticket")
        return poster(config, key)

    with mock.patch.object(drafts_manage, "_poster", autospec=True, side_effect=pointed_meanwhile):
        refused = scenario.operator("draft", "send", f"run:{run_id}", seen, code=1)
    assert "send refused (moved)" in refused.err
    assert len(reads(github_state, "post")) == 1
    assert drafts_manage.find(scenario.conn, run_id, 1).status is DraftStatus.WAITING


@pytest.mark.usefixtures("git_pool")
def test_list_and_show_print_each_draft_with_its_thread_and_hash(scenario: Scenario, github_state: Path) -> None:
    reply = "Renamed.\n\nThe old name stays an alias."
    run_id = drafted_run(scenario, github_state, [thread(501, text=reply), thread(999)])
    out = scenario.operator("draft", "list").out
    assert "Review replies: approve." in out
    assert f"run:{run_id} 1  waiting  a reply to comment 501 on {PR} (changed)" in out
    # The fake reader's times come back in the journal's own format.
    assert "> alice at 2020-01-01T00:00:00.000Z: Rename this." in out
    # Each line of a draft prints as a line, never as a named line feed.
    assert f"hash {drafts_manage.hash_of(reply, None)}:\n    Renamed.\n    \n    The old name stays an alias.\n" in out
    assert "comment 999" not in out
    out = scenario.operator("draft", "show", f"run:{run_id}").out
    assert f"2: unknown_thread: {PR} has no review comment 999" in out


@pytest.mark.usefixtures("git_pool")
def test_a_reaction_is_added_with_its_draft_and_one_alone_posts_no_comment(
    scenario: Scenario,
    github_state: Path,
) -> None:
    conn = scenario.conn
    alone = {"on": "thread", "pr": PR, "comment": 502, "did": "answered", "react": "heart"}
    run_id = drafted_run(scenario, github_state, [{**thread(501), "react": "+1"}, alone])
    scenario.operator("draft", "send", f"run:{run_id}", hashed(conn, run_id, 1), hashed(conn, run_id, 2))
    [posted] = reads(github_state, "post")
    assert posted["replies"] == [
        {"comment": 501, "text": "Renamed.", "reaction": "+1"},
        {"comment": 502, "reaction": "heart"},
    ]
    assert state_of(github_state)["reactions"] == [
        {"pr": PR, "comment": 501, "reaction": "+1", "by": "me"},
        {"pr": PR, "comment": 502, "reaction": "heart", "by": "me"},
    ]
    beside, only = all_drafts(conn)
    assert (beside.status, beside.reacted) == (DraftStatus.SENT, Reaction.THUMBS_UP)
    assert beside.sent_comment_id is not None
    assert (only.status, only.reacted, only.sent_comment_id) == (DraftStatus.SENT, Reaction.HEART, None)
    assert only.sent_url == f"{PR}#discussion_r502"


@pytest.mark.usefixtures("git_pool")
def test_drafts_that_are_all_reactions_alone_open_no_review(scenario: Scenario, github_state: Path) -> None:
    conn = scenario.conn
    alone = {"on": "thread", "pr": PR, "comment": 501, "did": "changed", "react": "hooray"}
    run_id = drafted_run(scenario, github_state, [alone])
    wanted = hashed(conn, run_id, 1)
    assert f"hash {wanted.split('@')[1]}, the reaction hooray alone\n" in scenario.operator("draft", "list").out
    scenario.operator("draft", "send", f"run:{run_id}", wanted)
    [draft] = all_drafts(conn)
    assert (draft.status, draft.sent_review_id) == (DraftStatus.SENT, None)
    assert [r for r in state_of(github_state)["prs"][PR]["reviews"] if r.get("author") == "me"] == []


@pytest.mark.usefixtures("git_pool")
def test_the_operator_sets_changes_and_clears_a_reaction_and_each_is_a_new_hash(
    scenario: Scenario,
    github_state: Path,
) -> None:
    conn = scenario.conn
    run_id = drafted_run(scenario, github_state, [thread(501), {"on": "pr", "pr": PR, "text": "Done."}])
    plain = hashed(conn, run_id, 1)
    scenario.operator("draft", "edit", f"run:{run_id}", "1", "--react", "eyes")
    version = drafts.text_of(conn, drafts_manage.find(conn, run_id, 1).id)
    assert (version.body, version.reaction, version.version) == ("Renamed.", Reaction.EYES, 2)
    assert "send refused (stale)" in scenario.operator("draft", "send", f"run:{run_id}", plain, code=1).err
    scenario.operator("draft", "edit", f"run:{run_id}", "1", "--text", "", "--react", "+1")
    version = drafts.text_of(conn, drafts_manage.find(conn, run_id, 1).id)
    assert (version.body, version.reaction) == ("", Reaction.THUMBS_UP)
    refused = scenario.operator("draft", "edit", f"run:{run_id}", "1", "--no-react", code=1)
    assert "edit refused (bad_text): its text is blank" in refused.err
    scenario.operator("draft", "edit", f"run:{run_id}", "1", "--text", "Renamed.", "--no-react")
    # Back to the run's own words, the draft is named as they were.
    assert hashed(conn, run_id, 1) == plain
    refused = scenario.operator("draft", "edit", f"run:{run_id}", "2", "--react", "+1", code=1)
    assert "edit refused (no_reaction)" in refused.err
    usage = scenario.operator("draft", "edit", f"run:{run_id}", "1", code=2)
    assert "a reaction with --react or --no-react, or --to ticket" in usage.err


@pytest.mark.usefixtures("git_pool")
def test_a_refused_reaction_posts_nothing_and_the_draft_waits(scenario: Scenario, github_state: Path) -> None:
    conn = scenario.conn
    run_id = drafted_run(scenario, github_state, [{**thread(501), "react": "+1"}])
    github_state.write_text(json.dumps({**state_of(github_state), "react": "refused"}))
    unsent = scenario.operator("draft", "send", f"run:{run_id}", hashed(conn, run_id, 1), code=1)
    assert "was not sent: nothing was posted" in unsent.out
    [draft] = all_drafts(conn)
    assert (draft.status, draft.reacted) == (DraftStatus.WAITING, None)
    assert "reactions" not in state_of(github_state)


@pytest.mark.usefixtures("git_pool")
def test_a_review_that_fails_after_its_reaction_keeps_the_reaction_and_sending_again_adds_none(
    scenario: Scenario,
    github_state: Path,
) -> None:
    conn = scenario.conn
    run_id = drafted_run(scenario, github_state, [{**thread(501), "react": "+1"}])
    wanted = hashed(conn, run_id, 1)
    github_state.write_text(json.dumps({**state_of(github_state), "post": "pending_left"}))
    scenario.operator("draft", "send", f"run:{run_id}", wanted, code=1)
    [draft] = all_drafts(conn)
    assert (draft.status, draft.reacted) == (DraftStatus.WAITING, Reaction.THUMBS_UP)
    out = scenario.operator("draft", "list").out
    assert "+1 is on comment 501 already: a send that did not post the rest added it" in out
    assert f"hash {wanted.split('@')[1]}, with the reaction +1:\n    Renamed.\n" in out
    github_state.write_text(json.dumps({**state_of(github_state), "post": "ok"}))
    scenario.operator("draft", "send", f"run:{run_id}", wanted)
    assert present(drafts.get(conn, draft.id)).status is DraftStatus.SENT
    assert len(state_of(github_state)["reactions"]) == 1


@pytest.mark.usefixtures("git_pool")
def test_status_says_how_replies_go_and_how_many_drafts_wait(scenario: Scenario, github_state: Path) -> None:
    scenario.configures("private", trust={"review_replies": "post"})
    assert "Review replies" not in scenario.operator("status").out
    # Unset, replies are drafted for the operator.
    scenario.configures("private", trust={"review_replies": None})
    assert "Review replies: approve, workers draft their comments for you\n" in scenario.operator("status").out
    drafted_run(scenario, github_state, [thread(501), thread(502)])
    out = scenario.operator("status").out
    assert (
        "Review replies: approve, workers draft their comments for you; 2 drafts wait on you: `canopy draft list`"
        in out
    )


@pytest.mark.usefixtures("git_pool")
def test_the_next_resume_is_told_what_the_operator_sent(scenario: Scenario, github_state: Path) -> None:
    run_id = drafted_run(scenario, github_state, [thread(501)])
    scenario.operator("draft", "send", f"run:{run_id}", hashed(scenario.conn, run_id, 1))
    [sent] = all_drafts(scenario.conn)
    scenario.polls()
    text = scenario.run(RESUME, worker=sends_drafts([])).prompt
    assert (
        f"The operator already sent these through canopy, unmarked, as their own: {PR}: comments "
        f"{sent.sent_comment_id}, reviews {sent.sent_review_id}." in text
    )


def on_github(state: Path, review_id: int, *, then: str) -> None:
    """The operator acts on their staged review on GitHub: `submit` it, `delete` it, or take its first reply `out`."""
    found = state_of(state)
    lines: list[dict[str, Any]] = found["prs"][PR]["reviews"]
    mine = [line for line in lines if line.get("review") == review_id]
    match then:
        case "submit":
            next(line for line in lines if line["item"] == "review" and line["id"] == review_id)["state"] = "commented"
        case "delete":
            lines[:] = [line for line in lines if line["id"] != review_id and line not in mine]
        case "out":
            lines.remove(mine[0])
            next(line for line in lines if line["item"] == "review" and line["id"] == review_id)["state"] = "commented"
        case _:
            raise AssertionError(then)
    state.write_text(json.dumps(found))


@pytest.mark.usefixtures("git_pool")
def test_staged_drafts_wait_in_one_pending_review_until_the_operator_submits_it_on_github(
    scenario: Scenario,
    github_state: Path,
    ctx: Context,
) -> None:
    conn = scenario.conn
    entries = [thread(501), thread(502, "answered", "Because."), {"on": "pr", "pr": PR, "text": "Done."}]
    run_id = drafted_run(scenario, github_state, entries)
    staged = scenario.operator("draft", "stage", f"run:{run_id}", *(hashed(conn, run_id, n) for n in (1, 2, 3)))
    assert f"Staged run {run_id}'s drafts 1, 2, 3 in a review on {PR}; finish it at {PR}/files" in staged.out
    [posted] = reads(github_state, "post")
    assert posted == {
        "pr": PR,
        "delete_pending": None,
        "body": "Done.",
        "replies": [{"comment": 501, "text": "Renamed."}, {"comment": 502, "text": "Because."}],
        "submit": False,
    }
    first, second, body = all_drafts(conn)
    assert {d.status for d in (first, second, body)} == {DraftStatus.STAGED}
    review = first.pending_review_id
    assert review is not None
    assert first.sent_comment_id is not None
    # The loop knows the replies and the review as the operator's before they submit them.
    assert drafts.sent_by_pr(conn)[PR] == {
        "comments": [first.sent_comment_id, second.sent_comment_id],
        "reviews": [review],
    }
    assert "3 in the review you staged there" in drafted.waiting(conn)[0].detail
    assert "in the review you staged; submit or delete it" in scenario.operator("draft", "list").out
    refused = scenario.operator("draft", "edit", f"run:{run_id}", "1", "--text", "Other.", code=1)
    assert "edit refused (staged)" in refused.err

    tick_reads(ctx)
    assert {d.status for d in all_drafts(conn)} == {DraftStatus.STAGED}
    on_github(github_state, review, then="submit")
    tick_reads(ctx)
    first, second, body = all_drafts(conn)
    assert {d.status for d in (first, second, body)} == {DraftStatus.SENT}
    assert body.sent_review_id == review
    assert first.sent_url == f"{PR}#discussion_r{first.sent_comment_id}"
    assert drafted.waiting(conn) == []
    assert len(reads(github_state, "post")) == 1


@pytest.mark.usefixtures("git_pool")
def test_a_staged_review_deleted_on_github_leaves_its_drafts_waiting_to_send_again(
    scenario: Scenario,
    github_state: Path,
    ctx: Context,
) -> None:
    conn = scenario.conn
    run_id = drafted_run(scenario, github_state, [thread(501)])
    wanted = hashed(conn, run_id, 1)
    scenario.operator("draft", "stage", f"run:{run_id}", wanted)
    [draft] = all_drafts(conn)
    on_github(github_state, present(draft.pending_review_id), then="delete")
    tick_reads(ctx)
    [draft] = all_drafts(conn)
    assert draft.status is DraftStatus.WAITING
    assert draft.why == "the review you staged was deleted on GitHub"
    assert (draft.pending_review, draft.sent_comment_id) == (None, None)
    assert drafts.sent_by_pr(conn) == {}
    scenario.operator("draft", "send", f"run:{run_id}", wanted)
    assert reads(github_state, "post")[-1]["delete_pending"] is None
    assert all_drafts(conn)[0].status is DraftStatus.SENT


@pytest.mark.usefixtures("git_pool")
def test_a_reply_taken_out_of_the_staged_review_before_it_is_submitted_is_dropped(
    scenario: Scenario,
    github_state: Path,
    ctx: Context,
) -> None:
    conn = scenario.conn
    run_id = drafted_run(scenario, github_state, [thread(501), thread(502)])
    scenario.operator("draft", "stage", f"run:{run_id}", hashed(conn, run_id, 1), hashed(conn, run_id, 2))
    on_github(github_state, present(all_drafts(conn)[0].pending_review_id), then="out")
    tick_reads(ctx)
    first, second = all_drafts(conn)
    assert first.status is DraftStatus.DROPPED
    assert first.why == "taken out of the review you staged before you submitted it"
    assert second.status is DraftStatus.SENT
    assert drafts.sent_by_pr(conn)[PR]["comments"] == [second.sent_comment_id]


def own_pending(state: Path, **keys: object) -> None:
    """Give the operator a pending review of their own on the PR, opened on GitHub, with `keys` set in the state."""
    found = state_of(state)
    found["prs"][PR]["reviews"].append(
        {
            "item": "review",
            "id": 77,
            "author": "me",
            "bot": False,
            "state": "pending",
            "time": OLD,
            "body": "Mine.",
            "url": f"{PR}#pullrequestreview-77",
        },
    )
    state.write_text(json.dumps({**found, **keys}))


@pytest.mark.usefixtures("git_pool")
def test_a_stage_into_the_operators_review_github_refused_at_once_claims_nothing_of_its_body(
    scenario: Scenario,
    github_state: Path,
) -> None:
    """Counted by its replies, none of which landed: the body GitHub may have taken is not said to be missing."""
    conn = scenario.conn
    entries = [thread(501), {"on": "pr", "pr": PR, "text": "Done."}]
    run_id = drafted_run(scenario, github_state, entries)
    own_pending(github_state, post="joined_none")
    wanted = [hashed(conn, run_id, n) for n in (1, 2)]
    failed = scenario.operator("draft", "stage", f"run:{run_id}", *wanted, code=1).out
    assert "none of its replies are in your pending review on GitHub" in failed
    assert "staging again adds only what is missing" in failed
    assert "nothing was added" not in failed
    assert {(d.status, d.pending_review) for d in all_drafts(conn)} == {(DraftStatus.WAITING, None)}


@pytest.mark.usefixtures("git_pool")
def test_staging_where_the_operator_has_a_pending_review_adds_to_it_and_never_names_it_to_delete(
    scenario: Scenario,
    github_state: Path,
    ctx: Context,
) -> None:
    conn = scenario.conn
    entries = [thread(501), thread(502, "answered", "Because."), {"on": "pr", "pr": PR, "text": "Done."}]
    run_id = drafted_run(scenario, github_state, entries)
    own_pending(github_state, post="joined_partial")
    wanted = [hashed(conn, run_id, n) for n in (1, 2, 3)]
    failed = scenario.operator("draft", "stage", f"run:{run_id}", *wanted, code=1).out
    assert "GitHub refused part of it: 1 of its 2 replies are in your pending review on GitHub" in failed
    assert {(d.status, d.pending_review) for d in all_drafts(conn)} == {(DraftStatus.WAITING, None)}
    found = state_of(github_state)
    del found["post"]
    github_state.write_text(json.dumps(found))
    staged = scenario.operator("draft", "stage", f"run:{run_id}", *wanted)
    assert f"Added run {run_id}'s drafts 1, 2, 3 to your pending review on {PR}, keeping what it held" in staged.out
    assert [r["delete_pending"] for r in reads(github_state, "post")] == [None, None]
    lines = state_of(github_state)["prs"][PR]["reviews"]
    assert sorted(line["body"] for line in lines if line.get("review") == 77) == ["Because.", "Renamed."]
    assert next(line for line in lines if line["id"] == 77)["body"] == "Mine.\n\nDone."
    first, second, body = all_drafts(conn)
    assert {d.status for d in (first, second, body)} == {DraftStatus.STAGED}
    assert {(d.pending_review, d.pending_review_id) for d in (first, second, body)} == {(None, 77)}
    tick_reads(ctx)
    assert {d.status for d in all_drafts(conn)} == {DraftStatus.STAGED}
    on_github(github_state, 77, then="submit")
    tick_reads(ctx)
    assert {d.status for d in all_drafts(conn)} == {DraftStatus.SENT}


@pytest.mark.usefixtures("git_pool")
def test_nothing_else_is_sent_or_staged_on_a_pr_while_it_holds_a_staged_review(
    scenario: Scenario,
    github_state: Path,
) -> None:
    conn = scenario.conn
    run_id = drafted_run(scenario, github_state, [thread(501), thread(502)])
    first = hashed(conn, run_id, 1)
    scenario.operator("draft", "stage", f"run:{run_id}", first)
    for verb, wanted in (("send", hashed(conn, run_id, 2)), ("stage", hashed(conn, run_id, 2)), ("send", first)):
        refused = scenario.operator("draft", verb, f"run:{run_id}", wanted, code=1)
        assert f"{verb} refused (staged)" in refused.err
        assert "submit or delete it on GitHub" in refused.err
    assert len(reads(github_state, "post")) == 1


@pytest.mark.usefixtures("git_pool")
def test_a_tickets_draft_is_not_staged(scenario: Scenario, github_state: Path) -> None:
    conn = scenario.conn
    ticket = {"on": "ticket", "url": ISSUE, "text": "Which base should this target?"}
    run_id = drafted_run(scenario, github_state, [ticket], TRACKER_POSTS, post="refused")
    refused = scenario.operator("draft", "stage", f"run:{run_id}", hashed(conn, run_id, 1), code=1)
    assert "stage refused (not_pr)" in refused.err
    # Only canopy's own post at the run's end, which the tracker refused.
    assert len(reads(github_state, "post")) == 1


@pytest.mark.usefixtures("git_pool")
def test_a_stage_adds_its_reactions_at_once_and_sends_a_reaction_alone(scenario: Scenario, github_state: Path) -> None:
    conn = scenario.conn
    run_id = drafted_run(scenario, github_state, [thread(501), thread(502)])
    scenario.operator("draft", "edit", f"run:{run_id}", "1", "--react", "+1")
    scenario.operator("draft", "edit", f"run:{run_id}", "2", "--text", "", "--react", "heart")
    staged = scenario.operator("draft", "stage", f"run:{run_id}", hashed(conn, run_id, 1), hashed(conn, run_id, 2))
    [posted] = reads(github_state, "post")
    assert posted["replies"] == [
        {"comment": 501, "text": "Renamed.", "reaction": "+1"},
        {"comment": 502, "reaction": "heart"},
    ]
    reactions = {(r["comment"], r["reaction"]) for r in state_of(github_state)["reactions"]}
    assert reactions == {(501, "+1"), (502, "heart")}
    reply, alone = all_drafts(conn)
    assert (reply.status, reply.reacted) == (DraftStatus.STAGED, "+1")
    assert (alone.status, alone.reacted) == (DraftStatus.SENT, "heart")
    assert alone.pending_review_id is None
    assert reply.pending_review_id is not None
    assert f"Run {run_id}'s draft 1 put +1 on comment 501 now, not in the review" in staged.out
    assert f"Run {run_id}'s draft 2 put heart on comment 502 now" in staged.out


@pytest.mark.usefixtures("git_pool")
def test_a_stage_that_names_no_id_for_a_reply_is_unconfirmed_not_staged(
    scenario: Scenario,
    github_state: Path,
    tmp_path: Path,
) -> None:
    conn = scenario.conn
    # A poster that opens the review and says it is staged, but names no comment for the reply.
    lines = [
        {"kind": "as", "login": "me"},
        {"kind": "pending", "review": "PRR_1", "id": 7001},
        {"kind": "end", "submitted": False, "staged": True},
    ]
    printed = "".join(f"print({json.dumps(json.dumps(line))})\n" for line in lines)
    poster = executable(tmp_path / "poster", f"#!/usr/bin/env python3\nimport sys\nsys.stdin.read()\n{printed}")
    vcs = sources(github={"kind": "vcs", "cmd": "canopy-connect-github", "post_cmd": str(poster)})
    run_id = drafted_run(scenario, github_state, [thread(501)], vcs)
    scenario.operator("draft", "stage", f"run:{run_id}", hashed(conn, run_id, 1), code=1)
    [draft] = all_drafts(conn)
    assert draft.status is DraftStatus.UNCONFIRMED
    assert draft.pending_review_id == 7001
