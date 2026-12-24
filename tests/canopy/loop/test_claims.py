"""A dispatch's claims, and a ticket set's cursors, checked in code against the connectors' observations (DESIGN §35).

Each case writes what the connectors observed by hand, at the real time, since a dispatch reads them at it, and
dispatches through the `dispatch` tool in a dry-run tick of its own, which records one decision: a refusal or the run
the dispatch would have started, with the cursors it would move. A ticket set goes through the `ticket-set` tool the
same way, and records a decision only when it is refused. A dispatch's default cursors (DESIGN §37) are read from the
dry run's decision, and seen moved by a live one once its worker starts.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Final

import pytest

from canopy.core import conversation, db, notice, records, review_runs
from canopy.core.vocab import NumberedItem, ResumeReason, ReviewRunStatus, RunKind
from canopy.loop import observations
from tests.canopy.helpers import (
    KEY,
    LABEL,
    calls,
    decisions,
    in_tick,
    operator,
    overseer_calls,
    present,
    tick_starts,
    ticket_sets,
)
from tests.canopy.observation_helpers import (
    HEAD,
    PR,
    TRACKER,
    TRUST,
    artifact_comment,
    branches_read,
    check,
    comment,
    held,
    number_of,
    observe_pr,
    observe_ticket,
    review,
    sent_draft,
    status_run,
)
from tests.canopy.scenario_helpers import dispatches, pushes

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Mapping, Sequence

    from tests.canopy.conftest import Ws
    from tests.canopy.scenario_helpers import Scenario
    from tests.conftest import CanopyEnv

BRANCH: Final = f"agent/{KEY}-work"
#: When the comments and review items here were written: long before the observations, which are the real time's.
EARLIER: Final = "2026-10-01T10:00:00Z"
LATER: Final = "2026-10-01T11:00:00Z"


@pytest.fixture
def observed(canopy_env: CanopyEnv, conn: sqlite3.Connection) -> sqlite3.Connection:
    """KEY observed fresh, labeled, with a branch and its PR in `repo`, held since before it was read.

    Returns the journal.
    """
    canopy_env.configure(canopy_env.user_file, {**TRACKER, **TRUST})
    held(canopy_env, conn, KEY, at=ago(hours=1))
    with_unit(canopy_env, conn, KEY)
    observe_ticket(conn, at=ago())
    observe_pr(conn, at=ago())
    branches_read(conn, at=ago())
    return conn


def test_a_label_not_observed_on_the_ticket_is_unauthorized(canopy_env: CanopyEnv, conn: sqlite3.Connection) -> None:
    canopy_env.configure(canopy_env.user_file, TRACKER)
    held(canopy_env, conn, KEY, at=ago(hours=1))
    read_at = ago()
    observe_ticket(conn, labels={"bug": None}, at=read_at)
    branches_read(conn, at=ago())
    action, reason = dispatched(conn, kind="implement", label=LABEL)
    assert action == "refused:unauthorized"
    assert reason.startswith(f"{LABEL!r} was not on {KEY} when the tracker source last read it, at {read_at}")


def test_a_ticket_observed_with_no_queue_label_is_unauthorized(canopy_env: CanopyEnv, conn: sqlite3.Connection) -> None:
    # With no label named, the guard checks the observation itself, and names when it was read, never a label (D051).
    canopy_env.configure(canopy_env.user_file, TRACKER)
    held(canopy_env, conn, KEY, at=ago(hours=1))
    read_at = ago()
    observe_ticket(conn, labels={"bug": None}, at=read_at)
    branches_read(conn, at=ago())
    said = f"{KEY} carried no queue label when the tracker source last read it, at {read_at}; nothing authorizes a run"
    assert dispatched(conn, kind="implement") == ("refused:unauthorized", f"{said} of it")


@pytest.mark.parametrize("named", [LABEL.upper(), None])
def test_a_label_observed_dispatches_named_or_not(observed: sqlite3.Connection, named: str | None) -> None:
    # Named case-insensitively, or left out for the harness to take from the observation, it records the configured one.
    observed.execute("UPDATE observed_tickets SET labels = ?", (json.dumps([{"name": "bug"}, {"name": LABEL}]),))
    action, rationale = dispatched(observed, kind="resume", label=named, reasons=["conflict"])
    assert action == "dispatch:resume"
    assert f"; label {LABEL};" in rationale


def test_a_label_named_must_be_a_configured_one_though_observed(observed: sqlite3.Connection) -> None:
    # The overseer may not pick another label it saw: the one it names must agree with config.
    observed.execute("UPDATE observed_tickets SET labels = ?", (json.dumps([{"name": "bug"}, {"name": LABEL}]),))
    action, reason = dispatched(observed, kind="resume", label="bug", reasons=["conflict"])
    assert (action, reason) == (
        "refused:unauthorized",
        f"'bug' is not a configured queue label; name the one you read on {KEY}",
    )


@pytest.mark.parametrize(
    ("stale", "why"),
    [
        pytest.param("ticket", f"{KEY} is stale ({KEY} last observed", id="the-ticket"),
        pytest.param("pr", f"{KEY} in repo is stale ({PR} last observed", id="its-units-pr"),
    ],
)
@pytest.mark.parametrize("label", [LABEL, None])
def test_a_dispatch_on_a_stale_subject_is_refused(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    stale: str,
    why: str,
    label: str | None,
) -> None:
    canopy_env.configure(canopy_env.user_file, {**TRACKER, **TRUST})
    held(canopy_env, conn, KEY, at=ago(hours=2))
    with_unit(canopy_env, conn, KEY)
    observe_ticket(conn, at=ago(hours=1) if stale == "ticket" else ago())
    observe_pr(conn, at=ago(hours=1) if stale == "pr" else ago())
    branches_read(conn, at=ago())
    action, reason = dispatched(conn, kind="resume", label=label, reasons=["conflict"])
    assert action == "refused:stale"
    assert reason.startswith(why)


def test_a_recorded_dispatch_whose_ticket_went_stale_before_its_start_is_refused_then(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
) -> None:
    """The claims are checked again as the tick starts the run: fresh at the ask, stale by then, it starts nothing."""
    canopy_env.configure(canopy_env.user_file, {**TRACKER, **TRUST})
    held(canopy_env, conn, KEY, at=ago(hours=2))
    with_unit(canopy_env, conn, KEY)
    observe_ticket(conn, at=ago(hours=0.25))
    observe_pr(conn, at=ago())
    branches_read(conn, at=ago())
    with in_tick(conn) as tick_id:
        said = overseer_calls(dispatches(kind=RunKind.RESUME, reasons=[ResumeReason.CONFLICT]))
        assert not said.error, said.text
        assert decisions(conn, tick_id) == []
        # Its bound shrinks past the ticket's age, as an overseer run that outlasts it would leave it.
        canopy_env.configure(canopy_env.user_file, {"connect": {"max_age_minutes": 10}})
        tick_starts()
        [(action, reason)] = decisions(conn, tick_id)
    assert action == "refused:stale"
    assert reason.startswith(f"{KEY} is stale ({KEY} last observed")


def test_a_stacked_dispatch_on_a_blockers_stale_pr_is_refused(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    blocker = "https://github.com/acme/repo/pull/8"
    with_unit(canopy_env, observed, "PROJ-2", pr=blocker)
    observe_pr(observed, url=blocker, at=ago(hours=1))
    action, reason = dispatched(observed, kind="implement", label=LABEL, base="agent/PROJ-2-work")
    assert action == "refused:stale"
    assert reason.startswith(f"blocker PROJ-2 in repo is stale ({blocker} last observed")


@pytest.mark.parametrize(
    ("author", "source", "action"),
    [
        pytest.param("acc-1", "tracker", "dispatch:resume", id="an-authorized-reply"),
        pytest.param("acc-9", "tracker", "refused:unauthorized", id="someone-not-authorized"),
        pytest.param("acc-1", "worker", "refused:unauthorized", id="a-workers-comment"),
    ],
)
def test_a_resume_for_reply_needs_a_new_authorized_reply_not_a_workers(
    observed: sqlite3.Connection,
    author: str,
    source: str,
    action: str,
) -> None:
    number = comment(observed, "101", author, EARLIER, "Go ahead.", source=source)
    found = dispatched(observed, kind="resume", label=LABEL, reasons=["reply"], cursors={"comment": str(number)})
    assert found[0] == action


def test_a_resume_for_reply_may_rest_on_an_operator_message_instead(observed: sqlite3.Connection) -> None:
    reply = {"comment": str(comment(observed, "101", "acc-9", EARLIER, "Go ahead."))}
    assert dispatched(observed, kind="resume", label=LABEL, reasons=["reply"], cursors=reply)[0] == (
        "refused:unauthorized"
    )
    assert operator("reply", KEY, "Do what acc-9 asks.") == 0
    [message] = conversation.operator_messages_after(observed, KEY, 0)
    cursors = {**reply, "message": str(message.id)}
    assert dispatched(observed, kind="resume", label=LABEL, reasons=["reply"], cursors=cursors)[0] == "dispatch:resume"


@pytest.mark.parametrize(
    ("author", "kind", "marked", "action"),
    [
        pytest.param("u_ana", "person", False, "dispatch:resume", id="a-listed-authors"),
        pytest.param("u_bob", "person", False, "refused:unauthorized", id="an-unlisted-authors"),
        pytest.param("u_ana", "agent", False, "refused:unauthorized", id="an-agents"),
        pytest.param("u_ana", "person", True, "refused:unauthorized", id="one-with-the-workers-marks"),
    ],
)
def test_a_resume_for_reply_may_rest_on_a_comment_on_an_artifact_that_is_authority(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
    author: str,
    kind: str,
    marked: bool,  # noqa: FBT001  (a parametrized argument)
    action: str,
) -> None:
    # Cited by its message, as an operator message is (DESIGN §38).
    canopy_env.configure(canopy_env.user_file, {"artifacts": {"authorized_authors": ["u_ana"]}})
    message = artifact_comment(observed, "c1", author, kind=kind, marked=marked)
    observed.commit()
    cursors = {"message": str(message)}
    assert dispatched(observed, kind="resume", label=LABEL, reasons=["reply"], cursors=cursors)[0] == action


def test_a_resume_for_review_covers_a_trusted_reviewers_item(observed: sqlite3.Connection) -> None:
    number = review(observed, 1, "octocat", "changes_requested", EARLIER, "Rename the helper.")
    found = dispatched(observed, kind="resume", label=LABEL, reasons=["review"], cursors={"review": str(number)})
    assert found[0] == "dispatch:resume"


def test_a_review_submitted_after_a_later_comment_is_still_new(observed: sqlite3.Connection) -> None:
    # A review dated before a comment the cursor passed, but first observed after it: its number is newer, so a resume
    # for review covers it, where a time cursor would have taken it as handled.
    passed = review(observed, 2, "octocat", None, LATER, "Use a map.", item="comment")
    observed.execute("UPDATE ticket_units SET review_cursor = ?", (passed,))
    late = review(observed, 1, "octocat", "changes_requested", EARLIER, "Rename the helper.")
    assert late > passed
    found = dispatched(observed, kind="resume", label=LABEL, reasons=["review"], cursors={"review": str(late)})
    assert found[0] == "dispatch:resume"


def test_untrusted_review_items_need_an_operator_message_after_them(observed: sqlite3.Connection) -> None:
    review(observed, 1, "octocat", "changes_requested", EARLIER, "Rename the helper.")
    covered = {"review": str(review(observed, 2, "stranger", None, LATER, "Why not a map?", item="comment"))}
    action, reason = dispatched(observed, kind="resume", label=LABEL, reasons=["review"], cursors=covered)
    assert action == "refused:unauthorized"
    assert reason.startswith(f"review comment 2 on {KEY} in repo is not a trusted reviewer's")
    assert operator("reply", KEY, "Take the map suggestion.") == 0
    [message] = conversation.operator_messages_after(observed, KEY, 0)
    cursors = {**covered, "message": str(message.id)}
    found = dispatched(observed, kind="resume", label=LABEL, reasons=["review", "reply"], cursors=cursors)
    assert found[0] == "dispatch:resume"


def test_a_reply_the_operator_sent_is_no_feedback_on_a_pr_they_did_not_open(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    # Known by its id, not by its author: on someone else's PR the operator's login is no PR author's.
    observed.execute("UPDATE observed_prs SET author = 'teammate'")
    review(observed, 1, "octocat", "changes_requested", EARLIER, "Rename the helper.")
    covered = {"review": str(review(observed, 2, "operator", None, LATER, "Renamed.", item="comment"))}
    action, reason = dispatched(observed, kind="resume", label=LABEL, reasons=["review"], cursors=covered)
    assert action == "refused:unauthorized"
    assert reason.startswith(f"review comment 2 on {KEY} in repo is not a trusted reviewer's")
    sent_draft(canopy_env, observed, comment_id=2, review_id=90)
    observed.commit()
    found = dispatched(observed, kind="resume", label=LABEL, reasons=["review"], cursors=covered)
    assert found[0] == "dispatch:resume"


def test_a_resume_for_review_covering_nothing_is_unauthorized(observed: sqlite3.Connection) -> None:
    action, reason = dispatched(observed, kind="resume", label=LABEL, reasons=["review"])
    assert action == "refused:unauthorized"
    assert reason.startswith(f"a resume for review covers no feedback by a trusted reviewer on {KEY} in repo")


def test_a_joint_resume_for_review_keeps_its_claim(ws_scenario: Scenario, ws: Ws) -> None:
    # A joint resume carries no unit's review cursor, so it covers nothing to check: its claim stays a claim.
    conn, web = ws_scenario.conn, "https://github.com/acme/web/pull/8"
    ws_scenario.configures("private", trust={"trusted_reviewers": ["octocat"]})
    db.touch_ticket(conn, KEY, str(ws.root))
    conn.execute("UPDATE tickets SET branch = ?", (BRANCH,))
    for repo, url in (("api", PR), ("web", web)):
        conn.execute("INSERT INTO ticket_units (ticket_key, repo, branch) VALUES (?, ?, ?)", (KEY, repo, BRANCH))
        db.set_unit(conn, KEY, str(ws.root), repo, pr_url=url)
        observe_pr(conn, url=url, at=ago())
    review(conn, 1, "octocat", "changes_requested", EARLIER, "Rename the helper.")
    observe_ticket(conn, at=ago())
    joint = dispatches(kind=RunKind.RESUME, repo=("api", "web"), reasons=[ResumeReason.REVIEW])
    ws_scenario.overseer(joint, dry_run=True)


@pytest.mark.parametrize(
    ("cursors", "reasons", "why"),
    [
        pytest.param(
            {"comment": "999"},
            ["reply"],
            "comment cursor 999 is the number of no comment observed",
            id="a-comment",
        ),
        pytest.param(
            {"review": "999"},
            ["review"],
            "review cursor 999 is the number of no review item",
            id="a-review",
        ),
        pytest.param(
            {"ci": "77"},
            ["ci"],
            f"ci cursor 77 is the number of no check run observed at the head of {PR}",
            id="ci",
        ),
    ],
)
def test_a_cursor_naming_nothing_observed_is_unobserved(
    observed: sqlite3.Connection,
    cursors: Mapping[str, str],
    reasons: Sequence[str],
    why: str,
) -> None:
    comment(observed, "101", "acc-1", EARLIER, "Go ahead.")
    review(observed, 1, "octocat", "changes_requested", EARLIER, "Rename the helper.")
    check(observed, "build", "completed", "failure", run_id=12)
    action, reason = dispatched(observed, kind="resume", label=LABEL, reasons=reasons, cursors=cursors)
    assert action == "refused:unobserved"
    assert reason.startswith(why)


def test_a_cursor_past_what_the_block_left_out_is_unobserved(observed: sqlite3.Connection) -> None:
    numbers = [
        comment(observed, f"{200 + n}", "acc-1", f"2026-10-01T10:{n:02}:00Z", f"Comment {n}.")
        for n in range(observations.MAX_NEW_ITEMS + 1)
    ]
    shown = {"comment": str(numbers[-2])}
    assert dispatched(observed, kind="resume", label=LABEL, reasons=["reply"], cursors=shown)[0] == "dispatch:resume"
    action, reason = dispatched(
        observed,
        kind="resume",
        label=LABEL,
        reasons=["reply"],
        cursors={"comment": str(numbers[-1])},
    )
    assert action == "refused:unobserved"
    assert "passes comments on PROJ-1 the state block left out" in reason


@pytest.mark.parametrize(
    ("before", "newest", "action"),
    [
        pytest.param([("build", HEAD)], 12, "refused:handled", id="red-to-red-at-the-same-head"),
        pytest.param([], 11, "refused:handled", id="the-same-run-still-red"),
        pytest.param([("lint", HEAD)], 12, "dispatch:resume", id="another-context-failed-before"),
        pytest.param([("build", "def5678")], 12, "dispatch:resume", id="it-failed-at-an-earlier-head"),
    ],
)
def test_a_resume_for_ci_alone_needs_a_failure_no_worker_had(
    observed: sqlite3.Connection,
    before: Sequence[tuple[str, str]],
    newest: int,
    action: str,
) -> None:
    # The unit's ci cursor is at run 11, which failed as `before` says; the build's newest run at the head is `newest`.
    for name, head in before:
        check(observed, name, "completed", "failure", run_id=11, head=head)
    check(observed, "build", "completed", "failure", run_id=newest)
    observed.execute("UPDATE ticket_units SET ci_cursor = ?", (number_of(observed, NumberedItem.CHECK_RUN, 11),))
    cursor = number_of(observed, NumberedItem.CHECK_RUN, newest)
    found = dispatched(observed, kind="resume", label=LABEL, reasons=["ci"], cursors={"ci": str(cursor)})
    assert found[0] == action
    if action == "refused:handled":
        assert found[1].startswith(f"every failed check at the head of {PR} (build) failed at that head at or behind")


@pytest.mark.parametrize(
    ("head", "recovered", "action"),
    [
        pytest.param(HEAD, False, "refused:handled", id="red-to-red-at-the-same-head"),
        # A pass between the two failures does not make the later one new to a CI-alone resume (DESIGN §35).
        pytest.param(HEAD, True, "refused:handled", id="red-green-red-at-the-same-head"),
        pytest.param("def5678", False, "dispatch:resume", id="red-at-a-new-head"),
    ],
)
def test_a_commit_statuss_failure_is_handled_by_its_runs_number(
    observed: sqlite3.Connection,
    head: str,
    recovered: bool,  # noqa: FBT001
    action: str,
) -> None:
    """A status has no run id, but its runs are numbered: one a worker had is behind the cursor, as a check run is."""
    had = status_run(observed, "jenkins", "failure")
    observed.execute("UPDATE ticket_units SET ci_cursor = ?", (had,))
    assert dispatched(observed, kind="resume", label=LABEL, reasons=["ci"], cursors={"ci": str(had)})[0] == (
        "refused:handled"
    )
    observed.execute("UPDATE observed_prs SET head_sha = ?", (head,))
    if recovered:
        status_run(observed, "jenkins", "success", head=head)
    again = status_run(observed, "jenkins", "failure", head=head)
    assert again > had
    # The unit's cursor stays at `had`, which the guard reads: at the same head, only `had`'s run tells it was had.
    found = dispatched(observed, kind="resume", label=LABEL, reasons=["ci"], cursors={"ci": str(again)})
    assert found[0] == action


def test_an_advisory_checks_failure_its_repository_says_is_ci_s_starts_a_resume_for_ci(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    # The build failed at run 11, which a worker had; `manual/e2e` failed since, at run 12, and the map counts it.
    advisory = {"manual/e2e": {"role": "advisory", "failure": "ci"}}
    canopy_env.configure(canopy_env.shared_file, {"repos": {"repo": {"checks": advisory}}})
    check(observed, "build", "completed", "failure", run_id=11)
    check(observed, "manual/e2e", "completed", "failure", run_id=12)
    had = str(number_of(observed, NumberedItem.CHECK_RUN, 11))
    new = str(number_of(observed, NumberedItem.CHECK_RUN, 12))
    assert moved(dispatched(observed, kind="resume", label=LABEL, reasons=["ci"])[1]) == {"ci": new}
    observed.execute("UPDATE ticket_units SET ci_cursor = ?", (had,))
    action, _ = dispatched(observed, kind="resume", label=LABEL, reasons=["ci"], cursors={"ci": new})
    assert action == "dispatch:resume"


@pytest.mark.parametrize("role", ["human", "merge", "advisory", "ignore", "rollup"])
def test_a_check_its_repository_says_is_not_ci_starts_no_resume_for_ci(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
    role: str,
) -> None:
    # The build failed at run 11, which a worker had; `owners` failed since, at run 12, and is not CI.
    canopy_env.configure(canopy_env.shared_file, {"repos": {"repo": {"checks": {"owners": role}}}})
    check(observed, "build", "completed", "failure", run_id=11)
    check(observed, "owners", "completed", "failure", run_id=12)
    had = str(number_of(observed, NumberedItem.CHECK_RUN, 11))
    # Its failure moves no default ci cursor past the build's.
    assert moved(dispatched(observed, kind="resume", label=LABEL, reasons=["ci"])[1]) == {"ci": had}
    observed.execute("UPDATE ticket_units SET ci_cursor = ?", (had,))
    action, reason = dispatched(observed, kind="resume", label=LABEL, reasons=["ci"], cursors={"ci": had})
    assert action == "refused:handled"
    assert reason.startswith(f"every failed check at the head of {PR} (build) failed at that head")


@pytest.mark.parametrize(
    ("reasons", "cursor"),
    [
        pytest.param(["ci", "conflict"], 11, id="not-for-ci-alone"),
        pytest.param(["ci"], None, id="with-the-ci-cursor-empty"),
    ],
)
def test_a_re_run_red_again_is_not_handled(
    observed: sqlite3.Connection,
    reasons: Sequence[str],
    cursor: int | None,
) -> None:
    check(observed, "build", "completed", "failure", run_id=11)
    check(observed, "build", "completed", "failure", run_id=12)
    # The unit's ci cursor at the run it names, or empty.
    first = None if cursor is None else number_of(observed, NumberedItem.CHECK_RUN, cursor)
    observed.execute("UPDATE ticket_units SET ci_cursor = ?", (first,))
    again = str(number_of(observed, NumberedItem.CHECK_RUN, 12))
    found = dispatched(observed, kind="resume", label=LABEL, reasons=reasons, cursors={"ci": again})
    assert found[0] == "dispatch:resume"


def test_a_private_ticket_is_not_refused(observed: sqlite3.Connection) -> None:
    # Its start record authorizes it, whatever was observed of it, stale included (DESIGN §22).
    assert operator("start", KEY) == 0
    observed.execute("UPDATE observed_tickets SET observed_at = ?, labels = '[]'", (ago(hours=1),))
    assert dispatched(observed, kind="resume", reasons=["reply"])[0] == "dispatch:resume"


def test_a_private_tickets_re_run_red_again_is_not_handled(observed: sqlite3.Connection) -> None:
    assert operator("start", KEY) == 0
    check(observed, "build", "completed", "failure", run_id=11)
    check(observed, "build", "completed", "failure", run_id=12)
    observed.execute("UPDATE ticket_units SET ci_cursor = ?", (number_of(observed, NumberedItem.CHECK_RUN, 11),))
    again = str(number_of(observed, NumberedItem.CHECK_RUN, 12))
    assert dispatched(observed, kind="resume", reasons=["ci"], cursors={"ci": again})[0] == "dispatch:resume"


def test_an_unobserved_pr_keeps_its_ci_claim(canopy_env: CanopyEnv, conn: sqlite3.Connection) -> None:
    # No source reads a PR of another host: what failed there, and whether a worker had it, stays the overseer's word.
    held(canopy_env, conn, KEY, at=ago(hours=1))
    observe_ticket(conn, at=ago())
    with_unit(canopy_env, conn, KEY, pr="https://git.example.com/acme/repo/-/merge_requests/7")
    conn.execute("UPDATE ticket_units SET ci_cursor = 11")
    assert dispatched(conn, kind="resume", label=LABEL, reasons=["ci"], cursors={"ci": "12"})[0] == "dispatch:resume"


def test_a_resume_moves_each_cursor_of_its_reasons_to_the_newest_item_shown(observed: sqlite3.Connection) -> None:
    # It passes none: each defaults to the newest item of its kind the block showed (DESIGN §37).
    comment(observed, "101", "acc-1", EARLIER, "Go ahead.")
    said = comment(observed, "102", "acc-9", LATER, "Me too.")
    check(observed, "build", "completed", "failure", run_id=11)
    check(observed, "lint", "completed", "failure", run_id=12)
    check(observed, "docs", "completed", "success", run_id=13)
    review(observed, 1, "octocat", "changes_requested", EARLIER, "Rename the helper.")
    newest = review(observed, 2, "octocat", None, LATER, "Use a map.", item="comment")
    assert operator("reply", KEY, "And bump the version.") == 0
    [message] = conversation.operator_messages_after(observed, KEY, 0)
    action, rationale = dispatched(observed, kind="resume", label=LABEL, reasons=["reply", "ci", "review"])
    assert action == "dispatch:resume"
    assert moved(rationale) == {
        # The newest comment, an authorized reply's or not, since one before it authorizes the run.
        "comment": str(said),
        "message": str(message.id),
        "ci": str(number_of(observed, NumberedItem.CHECK_RUN, 12)),
        "review": str(newest),
    }


def test_a_resume_moves_no_cursor_of_a_reason_it_does_not_name(observed: sqlite3.Connection) -> None:
    comment(observed, "101", "acc-1", EARLIER, "Go ahead.")
    check(observed, "build", "completed", "failure", run_id=11)
    review(observed, 1, "octocat", "changes_requested", EARLIER, "Rename the helper.")
    action, rationale = dispatched(observed, kind="resume", label=LABEL, reasons=["ci"])
    assert action == "dispatch:resume"
    assert moved(rationale) == {"ci": str(number_of(observed, NumberedItem.CHECK_RUN, 11))}


def test_a_ci_cursor_has_no_default_while_a_notice_may_hold_a_check(observed: sqlite3.Connection) -> None:
    # Whether the notice explains the failure is the overseer's judgment (DESIGN §8), so it names the cursor itself.
    check(observed, "build", "completed", "failure", run_id=11)
    notice.set_notice(observed, "Artifactory is down.", minutes=60, channel="cli")
    action, rationale = dispatched(observed, kind="resume", label=LABEL, reasons=["ci"])
    assert action == "dispatch:resume"
    assert moved(rationale) == {}


def test_a_message_the_tick_had_not_read_is_not_passed(observed: sqlite3.Connection) -> None:
    # The block shows the messages the tick read before the overseer ran; one sent since waits for the next tick.
    assert operator("reply", KEY, "Go ahead.") == 0
    [message] = conversation.operator_messages_after(observed, KEY, 0)
    with in_tick(observed, dry_run=True) as tick_id:
        assert operator("reply", KEY, "And bump the version.") == 0
        overseer_calls(dispatches(kind=RunKind.RESUME, reasons=[ResumeReason.REPLY]))
        [(action, rationale)] = decisions(observed, tick_id)
    assert action == "dispatch:resume"
    assert moved(rationale) == {"message": str(message.id)}


def test_a_review_cursor_stops_short_of_untrusted_feedback(observed: sqlite3.Connection) -> None:
    trusted = review(observed, 1, "octocat", "changes_requested", EARLIER, "Rename the helper.")
    untrusted = review(observed, 2, "stranger", None, LATER, "Why not a map?", item="comment")
    after = review(observed, 3, "octocat", None, LATER, "And a test.", item="comment")
    action, rationale = dispatched(observed, kind="resume", label=LABEL, reasons=["review"])
    assert action == "dispatch:resume"
    assert moved(rationale) == {"review": str(trusted)}
    # An operator message after it, which the dispatch carries, is the go-ahead to cover it.
    assert operator("reply", KEY, "Take the map suggestion.") == 0
    [message] = conversation.operator_messages_after(observed, KEY, 0)
    action, rationale = dispatched(observed, kind="resume", label=LABEL, reasons=["review", "reply"])
    assert action == "dispatch:resume"
    assert moved(rationale) == {"message": str(message.id), "review": str(after)}
    assert untrusted < after


def test_a_review_cursor_covering_nothing_it_may_moves_nowhere(observed: sqlite3.Connection) -> None:
    # The first new item waits on the operator, so nothing defaults, and the resume covers nothing it may address.
    review(observed, 1, "stranger", "changes_requested", EARLIER, "Why not a map?")
    action, reason = dispatched(observed, kind="resume", label=LABEL, reasons=["review"])
    assert action == "refused:unauthorized"
    assert reason.startswith(f"a resume for review covers no feedback by a trusted reviewer on {KEY} in repo")


def test_a_review_cursor_moves_to_the_end_of_the_review_run_it_names(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    canopy_env.configure(canopy_env.user_file, {"trust": {"trusted_reviewers": ["canopy:review"]}})
    run = reviewed(observed)
    end = present(review_runs.get_review_run(observed, run)).number
    action, rationale = dispatched(observed, kind="resume", label=LABEL, reasons=["review"], review_run=run)
    assert action == "dispatch:resume"
    assert moved(rationale) == {"review": str(end)}


@pytest.mark.parametrize("kind", ["comment", "review"])
def test_a_default_cursor_passes_nothing_the_block_left_out(observed: sqlite3.Connection, kind: str) -> None:
    numbers = [
        comment(observed, f"{200 + n}", "acc-1", f"2026-10-01T10:{n:02}:00Z", f"Comment {n}.")
        if kind == "comment"
        else review(observed, 200 + n, "octocat", None, f"2026-10-01T10:{n:02}:00Z", f"Fix {n}.", item="comment")
        for n in range(observations.MAX_NEW_ITEMS + 1)
    ]
    reason = "reply" if kind == "comment" else "review"
    action, rationale = dispatched(observed, kind="resume", label=LABEL, reasons=[reason])
    assert action == "dispatch:resume"
    assert moved(rationale) == {kind: str(numbers[-2])}


def test_a_cursor_passed_stops_shorter(observed: sqlite3.Connection) -> None:
    first = comment(observed, "101", "acc-1", EARLIER, "Go ahead.")
    comment(observed, "102", "acc-1", LATER, "Wait, I need to ask the team first.")
    passed = {"comment": str(first)}
    action, rationale = dispatched(observed, kind="resume", label=LABEL, reasons=["reply"], cursors=passed)
    assert action == "dispatch:resume"
    assert moved(rationale) == passed


def test_a_private_ticket_gets_no_default_cursor(observed: sqlite3.Connection) -> None:
    # Its start record authorizes it, not an observation, so no default rests on one: the overseer names its cursors.
    assert operator("start", KEY) == 0
    assert operator("reply", KEY, "Go ahead.") == 0
    action, rationale = dispatched(observed, kind="resume", reasons=["reply"])
    assert action == "dispatch:resume"
    assert moved(rationale) == {}


@pytest.mark.usefixtures("git_pool")
def test_default_cursors_move_once_the_worker_starts(scenario: Scenario) -> None:
    conn = with_a_fresh_pr(scenario)
    comment(conn, "101", "acc-1", EARLIER, "Go ahead.")
    said = comment(conn, "102", "acc-1", LATER, "Also the docs.")
    check(conn, "build", "completed", "failure", run_id=11)
    reviewed_item = review(conn, 1, "octocat", "changes_requested", EARLIER, "Rename the helper.")
    reasons = [ResumeReason.REPLY, ResumeReason.CI, ResumeReason.REVIEW]
    scenario.run(dispatches(kind=RunKind.RESUME, reasons=reasons), worker=pushes())
    assert cursors_of(conn) == (said, number_of(conn, NumberedItem.CHECK_RUN, 11), reviewed_item)


@pytest.mark.usefixtures("git_pool")
def test_a_refused_dispatch_moves_no_default_cursor(scenario: Scenario) -> None:
    conn = with_a_fresh_pr(scenario)
    comment(conn, "101", "acc-1", EARLIER, "Go ahead.")
    check(conn, "build", "completed", "failure", run_id=11)
    review(conn, 1, "octocat", "changes_requested", EARLIER, "Rename the helper.")
    reasons = [ResumeReason.REPLY, ResumeReason.CI, ResumeReason.REVIEW]
    # A label not on the ticket: the claims refuse it after its cursors defaulted.
    [(action, _)] = scenario.refuses(dispatches(kind=RunKind.RESUME, reasons=reasons, label="bug"))
    assert action == "refused:unauthorized"
    assert cursors_of(conn) == (None, None, None)


@pytest.mark.parametrize(
    ("cursors", "why"),
    [
        pytest.param({"comment": "999"}, "comment cursor 999 is the number of no comment observed", id="a-comment"),
        pytest.param({"review": "999"}, "review cursor 999 is the number of no review item", id="a-review"),
        pytest.param({"ci": "77"}, f"ci cursor 77 is the number of no check run observed at the head of {PR}", id="ci"),
    ],
)
def test_a_ticket_set_cursor_naming_nothing_observed_is_unobserved(
    observed: sqlite3.Connection,
    cursors: Mapping[str, str],
    why: str,
) -> None:
    said = comment(observed, "101", "acc-1", EARLIER, "Go ahead.")
    reviewed = review(observed, 1, "octocat", "changes_requested", EARLIER, "Rename the helper.")
    check(observed, "build", "completed", "failure", run_id=12)
    [(action, reason)] = ticket_set(observed, cursors)
    assert action == "refused:unobserved"
    assert reason.startswith(why)
    ran = number_of(observed, NumberedItem.CHECK_RUN, 12)
    cursors = {"comment": str(said), "review": str(reviewed), "ci": str(ran)}
    assert ticket_set(observed, cursors, {str(reviewed): "optional"}) == []


def test_a_review_cursor_past_feedback_no_worker_was_sent_names_it(observed: sqlite3.Connection) -> None:
    """Feedback a `ticket-set` passes is named with why it is left, so the journal says it was seen and left."""
    approved = review(observed, 1, "octocat", "approved", EARLIER)
    nit = review(observed, 2, "octocat", None, EARLIER, "Could use chain().", item="comment")
    [(action, reason)] = ticket_set(observed, {"review": str(nit)})
    assert action == "refused:unexplained"
    assert f"passes feedback on {PR} that no worker was sent: {nit} (comment 2 by octocat)" in reason
    # The approval is no feedback, so it needs no name.
    assert ticket_set(observed, {"review": str(nit)}, {str(nit): "optional"}) == []
    assert approved < nit


def test_feedback_is_left_for_an_approval_only_where_a_push_dismisses_one(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    """An approval stands where the map does not say a push dismisses it, so a fix after it gets a worker."""
    review(observed, 1, "octocat", "approved", EARLIER)
    fix = review(observed, 2, "octocat", None, EARLIER, "Handle the empty list.", item="comment")
    left = {str(fix): "would_reset_approval"}
    [(action, reason)] = ticket_set(observed, {"review": str(fix)}, left)
    assert action == "refused:approval_stands"
    assert f"leaves {fix} as would_reset_approval, but a push to repo dismisses no approval" in reason
    canopy_env.configure(canopy_env.shared_file, {"repos": {"repo": {"push_dismisses_approval": True}}})
    assert ticket_set(observed, {"review": str(fix)}, left) == []


@pytest.mark.parametrize(
    "name",
    [
        pytest.param("999", id="of-nothing-observed"),
        pytest.param("approval", id="of-what-is-no-feedback"),
        pytest.param("later", id="past-the-cursor"),
    ],
)
def test_a_passed_name_of_no_feedback_the_cursor_passes_is_a_bad_reference(
    observed: sqlite3.Connection,
    name: str,
) -> None:
    approved = review(observed, 1, "octocat", "approved", EARLIER)
    nit = review(observed, 2, "octocat", None, EARLIER, "A nit.", item="comment")
    later = review(observed, 3, "octocat", None, LATER, "Another.", item="comment")
    number = {"999": "999", "approval": str(approved), "later": str(later)}[name]
    [(action, reason)] = ticket_set(observed, {"review": str(nit)}, {str(nit): "optional", number: "optional"})
    assert action == "refused:bad_reference"
    assert reason.startswith(f"passed names {number}, the number of no feedback review cursor {nit} passes on {PR}")


def test_a_private_tickets_review_cursor_names_what_it_passes_too(observed: sqlite3.Connection) -> None:
    """Its start record authorizes its runs, but what the cursor passes is still the journal's to say."""
    assert operator("start", KEY) == 0
    nit = review(observed, 1, "octocat", None, EARLIER, "A nit.", item="comment")
    [(action, _)] = ticket_set(observed, {"review": str(nit)})
    assert action == "refused:unexplained"
    assert ticket_set(observed, {"review": str(nit)}, {str(nit): "question"}) == []


def test_a_passed_name_on_a_unit_whose_pr_is_stale_is_a_bad_reference(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
) -> None:
    # A private ticket's cursors are its own, so a stale PR is no refusal of them; but none of its items can be named.
    canopy_env.configure(canopy_env.user_file, {**TRACKER, **TRUST})
    held(canopy_env, conn, KEY, at=ago(hours=2))
    with_unit(canopy_env, conn, KEY)
    observe_ticket(conn, at=ago())
    observe_pr(conn, at=ago(hours=1))
    branches_read(conn, at=ago())
    assert operator("start", KEY) == 0
    nit = review(conn, 1, "octocat", None, EARLIER, "A nit.", item="comment")
    [(action, reason)] = ticket_set(conn, {"review": str(nit)}, {str(nit): "optional"})
    assert action == "refused:bad_reference"
    assert reason.startswith(f"passed names {nit}, but this moves no review cursor over {KEY} in repo's PR")


def test_feedback_resolved_or_answered_on_its_thread_needs_no_name(observed: sqlite3.Connection) -> None:
    resolved = review(observed, 1, "octocat", None, EARLIER, "A nit.", item="comment", thread="T1", resolved=True)
    asked = review(observed, 2, "octocat", None, EARLIER, "Rename it.", item="comment", thread="T2")
    answered = review(observed, 3, "operator", None, LATER, "CANOPY: Renamed it.", item="comment", thread="T2")
    assert resolved < asked < answered
    assert ticket_set(observed, {"review": str(answered)}) == []


def test_a_live_ticket_set_records_what_its_review_cursor_passed(observed: sqlite3.Connection) -> None:
    nit = review(observed, 1, "octocat", None, EARLIER, "A nit.", item="comment", thread="T1")
    done = review(observed, 2, "octocat", None, EARLIER, "Done already?", item="comment", thread="T2", resolved=True)
    assert ticket_set(observed, {"review": str(done)}, {str(nit): "optional"}) == []
    assert passed(observed) == []
    assert ticket_set(observed, {"review": str(done)}, {str(nit): "optional"}, dry_run=False) == []
    assert passed(observed) == [
        (nit, 1, "optional", "overseer"),
        (done, 2, "resolved", "harness"),
    ]


def test_passed_with_no_review_cursor_is_refused_as_invalid(observed: sqlite3.Connection) -> None:
    nit = review(observed, 1, "octocat", None, EARLIER, "A nit.", item="comment")
    with in_tick(observed, dry_run=True) as tick_id:
        said = overseer_calls(ticket_sets(KEY, repo="repo", passed={str(nit): "optional"}))
        assert said.error
        assert "passed names what a review cursor passes: set the review cursor too" in said.text
        assert decisions(observed, tick_id) == []


def test_a_ticket_set_cursor_past_what_the_block_left_out_is_unobserved(observed: sqlite3.Connection) -> None:
    numbers = [
        comment(observed, f"{200 + n}", "acc-1", f"2026-10-01T10:{n:02}:00Z", f"Comment {n}.")
        for n in range(observations.MAX_NEW_ITEMS + 1)
    ]
    assert ticket_set(observed, {"comment": str(numbers[-2])}) == []
    [(action, reason)] = ticket_set(observed, {"comment": str(numbers[-1])})
    assert action == "refused:unobserved"
    assert "passes comments on PROJ-1 the state block left out" in reason


def test_a_review_cursor_may_name_a_review_runs_end(observed: sqlite3.Connection) -> None:
    # A review run takes its number when it ends, which the block shows and the overseer passes as the cursor.
    tick_id = db.start_tick(observed, dry_run=False)
    run = observed.execute(
        "INSERT INTO review_runs (tick_id, pr_url, sha, ticket_key, started_at, status, log_path) "
        "VALUES (?, ?, 'abc1234', ?, ?, 'running', 'x')",
        (tick_id, PR, KEY, "2026-10-01T11:59:00.000Z"),
    ).lastrowid
    assert run is not None
    assert db.finish_run(observed, "review_runs", run, ReviewRunStatus.DONE, None)
    number = present(review_runs.get_review_run(observed, run)).number
    assert ticket_set(observed, {"review": str(number)}) == []


@pytest.mark.parametrize(
    ("stale", "cursors", "why"),
    [
        pytest.param("ticket", {"comment": "1"}, "comment cursor 1 passes comments on PROJ-1", id="the-ticket"),
        pytest.param("pr", {"review": "2"}, f"review cursor 2: {KEY} in repo is stale", id="its-units-pr"),
    ],
)
def test_a_ticket_set_cursor_on_a_stale_subject_passes_nothing_new(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    stale: str,
    cursors: Mapping[str, str],
    why: str,
) -> None:
    # It starts nothing, so it is not refused stale, but the block shows nothing new of a stale subject to pass.
    canopy_env.configure(canopy_env.user_file, {**TRACKER, **TRUST})
    held(canopy_env, conn, KEY, at=ago(hours=2))
    with_unit(canopy_env, conn, KEY)
    observe_ticket(conn, at=ago(hours=1) if stale == "ticket" else ago())
    observe_pr(conn, at=ago(hours=1) if stale == "pr" else ago())
    branches_read(conn, at=ago())
    comment(conn, "101", "acc-1", EARLIER, "Go ahead.")
    review(conn, 1, "octocat", "changes_requested", EARLIER, "Rename the helper.")
    [(action, reason)] = ticket_set(conn, cursors)
    assert action == "refused:unobserved"
    assert reason.startswith(why)


def test_a_ticket_set_on_a_private_ticket_is_not_refused(canopy_env: CanopyEnv, conn: sqlite3.Connection) -> None:
    # Its start record authorizes it, whatever was observed of it (DESIGN §22).
    held(canopy_env, conn, KEY, at=ago(hours=1))
    with_unit(canopy_env, conn, KEY, pr=None)
    canopy_env.configure(canopy_env.user_file, TRACKER)
    observe_ticket(conn, at=ago(hours=1))
    assert operator("start", KEY) == 0
    assert ticket_set(conn, {"comment": "999"}) == []


@pytest.mark.parametrize("private", [False, True], ids=["public", "private"])
@pytest.mark.parametrize("cursor", ["4127", "999999999999999999999"])
def test_a_message_cursor_that_names_no_message_of_the_ticket_is_unobserved(
    observed: sqlite3.Connection,
    cursor: str,
    *,
    private: bool,
) -> None:
    # Taken, it would hide every later reply of the operator's: their ids are smaller.
    if private:
        assert operator("start", KEY) == 0
    assert operator("reply", KEY, "Go ahead.") == 0
    why = f"message cursor {cursor} is the id of no message on {KEY} this tick had read"
    cursors = {"message": cursor}
    action, reason = dispatched(observed, kind="resume", label=LABEL, reasons=["reply"], cursors=cursors)
    assert action == "refused:unobserved"
    assert reason.startswith(why)
    [(action, reason)] = ticket_set(observed, cursors, dry_run=False)
    assert action == "refused:unobserved"
    assert reason.startswith(why)
    assert present(db.get_ticket(observed, KEY)).last_message_id is None


@pytest.mark.parametrize("private", [False, True], ids=["public", "private"])
def test_a_message_cursor_naming_another_tickets_message_is_unobserved(
    observed: sqlite3.Connection,
    *,
    private: bool,
) -> None:
    if private:
        assert operator("start", KEY) == 0
    db.touch_ticket(observed, "PROJ-2", "repo")
    observed.commit()
    assert operator("reply", "PROJ-2", "Go ahead.") == 0
    [message] = conversation.operator_messages_after(observed, "PROJ-2", 0)
    [(action, _)] = ticket_set(observed, {"message": str(message.id)})
    assert action == "refused:unobserved"


@pytest.mark.parametrize("private", [False, True], ids=["public", "private"])
def test_a_message_sent_since_the_tick_read_the_journal_is_unobserved(
    observed: sqlite3.Connection,
    *,
    private: bool,
) -> None:
    if private:
        assert operator("start", KEY) == 0
    # The overseer was not shown it, so it cannot have handled it.
    with in_tick(observed, ends_ok=True) as tick_id:
        assert operator("reply", KEY, "Wait, use the new name.") == 0
        [message] = conversation.operator_messages_after(observed, KEY, 0)
        assert overseer_calls(ticket_sets(KEY, cursors={"message": str(message.id)})).error
        assert [action for action, _ in decisions(observed, tick_id)] == ["refused:unobserved"]


@pytest.mark.parametrize("private", [False, True], ids=["public", "private"])
def test_a_message_cursor_moves_on_and_never_back(
    observed: sqlite3.Connection,
    *,
    private: bool,
) -> None:
    if private:
        assert operator("start", KEY) == 0
    for text in ("Go ahead.", "And bump the version."):
        assert operator("reply", KEY, text) == 0
    first, second = (str(m.id) for m in conversation.operator_messages_after(observed, KEY, 0))
    for cursor in (first, second, second):  # the present one again passes nothing
        assert ticket_set(observed, {"message": cursor}, dry_run=False) == []
    [(action, reason)] = ticket_set(observed, {"message": first}, dry_run=False)
    assert action == "refused:unobserved"
    assert reason.startswith(f"message cursor {first} is before {KEY}'s present one, {second}")
    assert str(present(db.get_ticket(observed, KEY)).last_message_id) == second


@pytest.mark.parametrize(
    ("reason", "name", "repo", "repos"),
    [
        pytest.param("reply", "comment", None, ["repo"], id="a ticket's cursor"),
        pytest.param("ci", "ci", None, ["repo"], id="a unit's cursor"),
        pytest.param("ci", "ci", "repo", ["repo"], id="a unit's cursor, its repository named"),
        pytest.param("ci", "ci", None, ["repo", "repo"], id="a unit's cursor, its repository dispatched twice"),
    ],
)
def test_a_ticket_set_passes_nothing_a_run_not_started_yet_handles(
    observed: sqlite3.Connection,
    reason: str,
    name: str,
    repo: str | None,
    repos: Sequence[str],
) -> None:
    """Moved, it had the start refuse the run for handling nothing new, though no worker had."""
    if name == "comment":
        cursor = comment(observed, "200", "acc-1", LATER, "Go ahead.")
    else:
        check(observed, "build", "completed", "failure", run_id=12)
        cursor = number_of(observed, NumberedItem.CHECK_RUN, 12)
    cursors = {name: str(cursor)}
    named = {} if repo is None else {"repo": repo}
    with in_tick(observed, ends_ok=True) as tick_id:
        move = dispatches(kind=RunKind.RESUME, reasons=[ResumeReason(reason)], cursors=cursors, repo=repos)
        said = overseer_calls(move)
        assert not said.error, said.text
        assert overseer_calls(ticket_sets(KEY, cursors=cursors, **named)).error
        assert [action for action, _ in decisions(observed, tick_id)] == ["refused:not_started"]


def test_a_stopped_tickets_message_cursor_is_not_what_refuses_its_dispatch(observed: sqlite3.Connection) -> None:
    assert operator("start", KEY) == 0
    assert operator("stop", KEY) == 0
    action, _ = dispatched(observed, kind="resume", reasons=["reply"], cursors={"message": "4127"})
    assert action == "refused:stopped"


def test_a_message_cursor_already_past_every_message_may_move_back(observed: sqlite3.Connection) -> None:
    # As the overseer could set one before the check.
    db.set_ticket(observed, KEY, "repo", cursors={"message": "4127"})
    assert operator("reply", KEY, "Go ahead.") == 0
    [message] = conversation.operator_messages_after(observed, KEY, 0)
    assert ticket_set(observed, {"message": str(message.id)}, dry_run=False) == []
    assert present(db.get_ticket(observed, KEY)).last_message_id == message.id


def test_a_ticket_set_cursor_that_is_no_number_is_invalid(observed: sqlite3.Connection) -> None:
    # With a tracker source, a cursor is an item's number: anything else is no argument the tool takes.
    with in_tick(observed) as tick_id:
        said = overseer_calls(ticket_sets(KEY, cursors={"comment": "c-999"}))
        assert said.error
        assert decisions(observed, tick_id) == []
    assert present(db.get_ticket(observed, KEY)).comment_cursor is None


def dispatched(
    conn: sqlite3.Connection,
    *,
    kind: str,
    label: str | None = None,
    reasons: Sequence[str] = (),
    cursors: Mapping[str, str] | None = None,
    base: str | None = None,
    review_run: int | None = None,
) -> tuple[str, str]:
    """Dispatch KEY in `repo` through its tool, in a dry-run tick of its own.

    Returns:
        The one decision it recorded.
    """
    arguments: dict[str, object] = {"key": KEY, "kind": kind, "repos": ["repo"], "reasons": list(reasons)}
    arguments |= (
        {"cursors": dict(cursors or {})} | ({"label": label} if label else {}) | ({"base": base} if base else {})
    )
    arguments |= {"review_run": review_run} if review_run is not None else {}
    with in_tick(conn, dry_run=True) as tick_id:
        said = overseer_calls(calls("canopy_dispatch", **arguments))
        [decision] = decisions(conn, tick_id)
    assert said.error == decision[0].startswith("refused:"), said.text
    return decision


def ticket_set(
    conn: sqlite3.Connection,
    cursors: Mapping[str, str],
    passed: Mapping[str, str] | None = None,
    *,
    dry_run: bool = True,
) -> list[tuple[str, str]]:
    """Move KEY's cursors in `repo` through `ticket-set`, naming `passed`, in a tick of its own, dry by default.

    Returns:
        The decisions it recorded: none when it took the cursors, else the refusal.
    """
    named = {} if passed is None else {"passed": dict(passed)}
    with in_tick(conn, dry_run=dry_run, ends_ok=True) as tick_id:
        said = overseer_calls(ticket_sets(KEY, repo="repo", cursors=dict(cursors), **named))
        made = decisions(conn, tick_id)
    assert said.error == bool(made), said.text
    return made


def passed(conn: sqlite3.Connection) -> list[tuple[int, int, str, str]]:
    """The feedback the journal records as passed with no worker: each item's number and id, why, and on whose word."""
    return [
        (p.number, p.id, p.reason.value, p.decider.value)
        for p in records.select(records.PassedReview).order_by("number").all(conn)
    ]


def with_unit(env: CanopyEnv, conn: sqlite3.Connection, key: str, *, pr: str | None = PR) -> None:
    """Give `key` the branch its first implement would have recorded, and its unit in `repo` with `pr`."""
    branch = f"agent/{key}-work"
    db.touch_ticket(conn, key, str(env.root))
    conn.execute("UPDATE tickets SET branch = ? WHERE key = ?", (branch, key))
    conn.execute("INSERT INTO ticket_units (ticket_key, repo, branch) VALUES (?, 'repo', ?)", (key, branch))
    if pr is not None:
        db.set_unit(conn, key, str(env.root), "repo", pr_url=pr)


def ago(*, hours: float = 0) -> str:
    """The journal's form of the time `hours` ago: now, without any."""
    return db.format_time(datetime.now(UTC) - timedelta(hours=hours))


def moved(rationale: str) -> dict[str, str]:
    """The cursors a dry-run dispatch's rationale says it would move, by name."""
    found: dict[str, str] = {}
    for part in rationale.split("; "):
        if part.startswith("cursor "):
            name, _, value = part.removeprefix("cursor ").partition("=")
            found[name] = value
    return found


def reviewed(conn: sqlite3.Connection) -> int:
    """A canopy review run of KEY's PR at HEAD, ended done with a finding, so it took its number; return its id."""
    result = {
        "status": "done",
        "verdict": "findings",
        "impact": "normal",
        "findings": [{"severity": "major", "title": "X"}],
    }
    run = conn.execute(
        "INSERT INTO review_runs (tick_id, pr_url, sha, ticket_key, started_at, status, log_path) "
        "VALUES (?, ?, ?, ?, ?, 'running', 'x')",
        (db.start_tick(conn, dry_run=False), PR, HEAD, KEY, ago()),
    ).lastrowid
    assert run is not None
    assert db.finish_run(conn, "review_runs", run, ReviewRunStatus.DONE, json.dumps(result))
    return run


def with_a_fresh_pr(scenario: Scenario) -> sqlite3.Connection:
    """KEY observed fresh and labeled, implemented in `repo` with PR its pull request, and PR observed fresh at HEAD.

    Returns:
        The journal.
    """
    env, conn = scenario.env, scenario.conn
    scenario.configures(**TRACKER, **TRUST)
    held(env, conn, KEY, at=ago(hours=1))
    observe_ticket(conn, at=ago())
    branches_read(conn, at=ago())
    scenario.run(dispatches(), worker=pushes(prs={"repo": PR}))
    observe_pr(conn, at=ago())
    return conn


def cursors_of(conn: sqlite3.Connection) -> tuple[int | None, int | None, int | None]:
    """KEY's `comment` cursor, and its unit's in `repo` `ci` and `review` cursors."""
    [unit] = conn.execute("SELECT ci_cursor, review_cursor FROM ticket_units WHERE ticket_key = ?", (KEY,)).fetchall()
    return present(db.get_ticket(conn, KEY)).comment_cursor, unit["ci_cursor"], unit["review_cursor"]
