"""The harness decides what needs no judgment (DESIGN §37, ROADMAP M38).

The tests cover its decisions over journals written by hand, what it leaves whole to the overseer, and `decided` for
what the overseer records about a ticket it took.

A ticket the harness takes is one every row of whose derivation is in `harness.ROWS`, rows it reads from its own journal
alone, so the cases here write the derivation's observations fresh at `NOW` and derive at it.
"""

from __future__ import annotations

import dataclasses
import json
from typing import TYPE_CHECKING, Final

import pytest

from canopy.core import db, plans, records
from canopy.core.vocab import Decider, Phase, RunKind, RunStatus, TickStatus
from canopy.loop import attention, harness, outlook, phases
from canopy.runs import remaining_work
from tests.canopy.helpers import (
    KEY,
    LABEL,
    UNOBSERVED,
    WORKER_PR,
    calls,
    context,
    decides,
    decisions,
    in_tick,
    messages,
    operator,
    overseer_calls,
    present,
    proposed,
    raises,
    running_run,
    ticket_sets,
    waits,
)
from tests.canopy.observation_helpers import (
    FRESH,
    NOW,
    OLD,
    PR,
    TRACKER,
    branches_read,
    check,
    held,
    observe_pr,
    observe_ticket,
    query_read,
    review,
)
from tests.canopy.scenario_helpers import (
    dispatches,
    pushes,
)

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Callable, Iterable
    from pathlib import Path

    from tests.canopy.scenario_helpers import Scenario
    from tests.conftest import CanopyEnv, GitPool

#: What the harness records for a ticket a worker of which is running.
RUNNING: Final = harness.Decision(KEY, Phase.RUNNING, "wait", "running: a worker of it is running")
#: What the harness records for a ticket whose PR's checks are running, the row its unit's.
CI_RUNNING: Final = harness.Decision(
    KEY,
    Phase.CI_RUNNING,
    "wait",
    "ci_running: its PR's checks are still running",
    ("repo",),
)
#: What the harness records for a ticket whose PR a person approved.
APPROVED: Final = harness.Decision(
    KEY,
    Phase.APPROVED,
    "wait",
    "approved: a person approved its PR, which waits to be merged",
    ("repo",),
)
#: What the harness records for a ticket whose green PR no person has approved.
GREEN: Final = harness.Decision(
    KEY,
    Phase.GREEN_UNREVIEWED,
    "wait",
    "green_unreviewed: its PR passes its checks and waits for a person to approve it",
    ("repo",),
)
#: What the harness records for a ticket whose one PR merged, and which no other repository is left to change for.
MERGED: Final = harness.Decision(
    KEY,
    Phase.MERGED,
    "done",
    "merged: every PR of it merged, and no repository is left to change",
    ("repo",),
)
#: What the harness records for a ticket the tracker says is closed.
CLOSED: Final = harness.Decision(KEY, None, "done", "closed: the tracker says it is closed")
#: What the harness records for an open ticket with no queue label that the query returned.
UNLABELED: Final = harness.Decision(KEY, None, "skip", "not_labeled: open, with no queue label")
#: The ticket that blocks KEY in the `blocked` cases.
BLOCKER: Final = "PROJ-9"
#: The second ticket that blocks KEY, where it has more than one open blocker.
OTHER_BLOCKER: Final = "PROJ-8"
#: OTHER_BLOCKER's PR.
OTHER_PR: Final = "https://github.com/acme/repo/pull/8"
#: What the harness records for a ticket blocked by BLOCKER, which has no PR to stack on.
BLOCKED: Final = harness.Decision(
    KEY,
    Phase.BLOCKED,
    "wait",
    f"blocked_by: {BLOCKER}; none of its open blockers has a PR to stack on",
)


@pytest.fixture
def observed(canopy_env: CanopyEnv, conn: sqlite3.Connection) -> sqlite3.Connection:
    """A tracker source configured, and KEY held and observed open with the queue label at FRESH.

    Returns the journal.
    """
    canopy_env.configure(canopy_env.user_file, TRACKER)
    held(canopy_env, conn, KEY)
    observe_ticket(conn)
    conn.commit()
    return conn


def test_a_ticket_whose_worker_is_running_is_the_harnesss(canopy_env: CanopyEnv, observed: sqlite3.Connection) -> None:
    running_run(context(canopy_env), KEY, private=False)
    assert decided(canopy_env) == [RUNNING]


def test_a_private_tickets_unanswered_question_is_the_harnesss(canopy_env: CanopyEnv, conn: sqlite3.Connection) -> None:
    # From the journal alone (DESIGN §22): its latest run ended `blocked`, and the operator has not answered. Its PR
    # closed unmerged, so its unit holds no row.
    assert operator("start", KEY) == 0
    ctx = context(canopy_env)
    run_id = running_run(ctx, KEY)
    conn.execute("UPDATE runs SET status = ?, ended_at = ? WHERE id = ?", (RunStatus.BLOCKED, FRESH, run_id))
    db.set_unit(conn, KEY, str(canopy_env.root), "repo", pr_url=PR)
    observe_pr(conn)
    conn.execute("UPDATE observed_prs SET state = 'closed'")
    conn.commit()
    question = "needs_human: its latest run asked the operator, who has not answered"
    assert decided(canopy_env) == [harness.Decision(KEY, Phase.NEEDS_HUMAN, "wait", question)]


def test_a_public_tickets_needs_human_rests_on_the_tracker_so_is_left_to_the_overseer(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    # The tracker's label, which a connector observes: a row not enabled stays the overseer's (DESIGN §37).
    observed.execute(
        "UPDATE observed_tickets SET labels = ?",
        (f'[{{"name": "{LABEL}", "added_at": null}}, {{"name": "needs-human", "added_at": "{FRESH}"}}]',),
    )
    branches_read(observed, at=FRESH)
    observed.execute(
        "INSERT INTO observed_branches (repository, name, head_sha, observed_at) VALUES ('repo', ?, 'abc', ?)",
        (f"agent/{KEY}-work", FRESH),
    )
    observed.commit()
    assert held_rows(canopy_env) == {(KEY, None): (Phase.NEEDS_HUMAN,), (KEY, "repo"): (Phase.PUSHED_NO_PR,)}
    assert decided(canopy_env) == []


def test_one_row_of_judgment_leaves_the_whole_ticket_to_the_overseer(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    # Running, and its unit's PR is green with no reviewer: the harness raises `needs_reviewer`, but `green_unreviewed`
    # is not a row it decides, so the ticket's decision is the overseer's (DESIGN §37).
    running_run(context(canopy_env), KEY, private=False)
    db.set_unit(observed, KEY, str(canopy_env.root), "repo", pr_url=PR)
    observe_pr(observed)
    check(observed, "build", "completed", "success")
    observed.commit()
    assert held_rows(canopy_env)[KEY, "repo"] == (Phase.GREEN_UNREVIEWED,)
    assert decided(canopy_env) == []


@pytest.mark.parametrize(
    "statement",
    [
        pytest.param("UPDATE observed_tickets SET labels = '[]'", id="not-a-candidate"),
        pytest.param("UPDATE observed_tickets SET state = 'closed'", id="closed"),
    ],
)
def test_a_running_ticket_not_fresh_open_and_labeled_is_left_to_the_overseer(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
    statement: str,
) -> None:
    running_run(context(canopy_env), KEY, private=False)
    observed.execute(statement)
    observed.commit()
    assert decided(canopy_env) == []


@pytest.mark.parametrize("running", [False, True])
def test_a_ticket_the_tracker_source_left_stale_is_the_harnesss_wait_naming_what_is_old(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
    *,
    running: bool,
) -> None:
    """The overseer reads no tracker where a source does (DESIGN §39): the ticket waits for a whole read."""
    if running:
        running_run(context(canopy_env), KEY, private=False)
    db.change_ticket(observed, KEY, "phase", Phase.CI_RED)
    observed.execute("UPDATE observed_tickets SET observed_at = '2026-10-20T10:00:00.000Z'")
    observed.commit()
    [decision] = decided(canopy_env)
    assert (decision.key, decision.phase, decision.action) == (KEY, None, "wait")
    assert decision.rationale.startswith(f"stale: {KEY} last observed 2026-10-20T10:00:00.000Z")
    assert decision.rationale.endswith("; it waits for the tracker source to read it again")
    # No row was derived, so its phase stays as it was.
    with in_tick(observed, ends_ok=True) as tick_id:
        harness.record(context(canopy_env), tick_id, [decision])
    assert observed.execute("SELECT phase FROM tickets WHERE key = ?", (KEY,)).fetchone()[0] == Phase.CI_RED
    assert [d.ticket_key for d in harness.recorded(observed, tick_id)] == [KEY]


def test_a_ticket_marked_done_is_not_waited_on_though_the_query_finds_it_stale(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    """Owed nothing, as `recently_done` is (DESIGN §7)."""
    db.set_ticket(observed, KEY, str(canopy_env.root), done=True)
    query_read(observed, [KEY])
    observed.execute("UPDATE observed_tickets SET observed_at = '2026-10-20T10:00:00.000Z'")
    observed.commit()
    assert decided(canopy_env) == []


@pytest.mark.parametrize(
    ("stale", "why"),
    [
        pytest.param("old", f"{PR} last observed {OLD}", id="pr-old"),
        pytest.param("missing", f"{PR} never observed", id="pr-missing"),
        pytest.param("branches", "branches of repo not observed since 2026-10-20T11:30:00.000Z", id="branches"),
    ],
)
def test_a_candidate_the_vcs_source_left_stale_is_the_harnesss_wait_naming_what_is_old(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
    stale: str,
    why: str,
) -> None:
    """Where a `tracker` source runs, the overseer reads no GitHub either (DESIGN §39): it waits for a whole read."""
    if stale != "branches":
        db.set_unit(observed, KEY, str(canopy_env.root), "repo", pr_url=PR)
    if stale == "old":
        observe_pr(observed, at=OLD)
    observed.commit()
    expected = harness.Decision(KEY, None, "wait", f"stale: {why}; it waits for the vcs source to read it again")
    assert decided(canopy_env) == [expected]


@pytest.mark.parametrize("running", [False, True])
def test_a_candidate_whose_unit_names_no_pr_is_the_harnesss_wait_saying_no_source_reads_it(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
    *,
    running: bool,
) -> None:
    """No source reads such a URL, nor the overseer GitHub (DESIGN §39): no outage, and the wait says so."""
    if running:
        running_run(context(canopy_env), KEY, private=False)
    db.set_unit(observed, KEY, str(canopy_env.root), "repo", pr_url=WORKER_PR)
    observed.commit()
    assert decided(canopy_env) == [harness.Decision(KEY, None, "wait", UNOBSERVED)]


@pytest.mark.parametrize(
    "held_at",
    [pytest.param("2026-10-20T11:59:30.000Z", id="held-since"), pytest.param(None, id="found-by-the-query")],
)
def test_a_candidate_read_before_canopy_held_it_is_the_harnesss_wait_for_its_comments(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    held_at: str | None,
) -> None:
    """Comments are recorded only of a ticket canopy holds (DESIGN §30): read before that, it waits a read since."""
    canopy_env.configure(canopy_env.user_file, TRACKER)
    observe_ticket(conn)
    if held_at is None:
        query_read(conn, [KEY])
    else:
        held(canopy_env, conn, KEY, at=held_at)
    conn.commit()
    why = (
        f"stale: comments of {KEY} not observed since canopy first held it; it waits for the tracker source to read it"
    )
    assert decided(canopy_env) == [harness.Decision(KEY, None, "wait", f"{why} again")]


@pytest.mark.parametrize("url", [pytest.param(PR, id="stale"), pytest.param(WORKER_PR, id="unobserved")])
def test_a_closed_ticket_whose_pr_is_stale_or_unobserved_is_left_to_the_overseer_to_mark_done(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
    url: str,
) -> None:
    """Marking it done reads nothing of GitHub's, so nothing waits on the `vcs` source (DESIGN §7)."""
    db.set_unit(observed, KEY, str(canopy_env.root), "repo", pr_url=url)
    observed.execute("UPDATE observed_tickets SET state = 'closed'")
    observed.commit()
    assert decided(canopy_env) == []


@pytest.mark.parametrize("pr", [pytest.param(None, id="no-pr"), pytest.param("closed", id="pr-closed")])
def test_a_closed_ticket_is_the_harnesss_done(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
    pr: str | None,
) -> None:
    """Its row was measured right (MEASUREMENTS 2026-11-10, M38): a PR closed unmerged holds no row of its own."""
    if pr is not None:
        db.set_unit(observed, KEY, str(canopy_env.root), "repo", pr_url=PR)
        observe_pr(observed)
        observed.execute("UPDATE observed_prs SET state = ?", (pr,))
    observed.execute("UPDATE observed_tickets SET state = 'closed'")
    observed.commit()
    assert decided(canopy_env) == [CLOSED]


def test_a_closed_ticket_whose_pr_holds_a_row_is_left_to_the_overseer(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    # Its PR merged: `merged` is not a row the harness decides, so the ticket is the overseer's (DESIGN §37).
    db.set_unit(observed, KEY, str(canopy_env.root), "repo", pr_url=PR)
    observe_pr(observed)
    observed.execute("UPDATE observed_prs SET state = 'merged'")
    observed.execute("UPDATE observed_tickets SET state = 'closed'")
    observed.commit()
    assert held_rows(canopy_env)[KEY, "repo"] == (Phase.MERGED,)
    assert decided(canopy_env) == []


def test_a_ticket_whose_prs_checks_are_running_is_the_harnesss_wait(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    """Its row was measured right (MEASUREMENTS 2026-12-22, M38). The phase is the unit's, not the ticket's."""
    pr_open(canopy_env, observed)
    check(observed, "build", "in_progress", None)
    observed.commit()
    assert held_rows(canopy_env) == {(KEY, None): (), (KEY, "repo"): (Phase.CI_RUNNING,)}
    assert decided(canopy_env) == [CI_RUNNING]
    with in_tick(observed) as tick_id:
        harness.record(context(canopy_env), tick_id, [CI_RUNNING])
    ticket = db.get_ticket(observed, KEY)
    assert ticket is not None
    assert ticket.phase is None
    assert [(u.repo, u.phase) for u in db.units(observed, KEY)] == [("repo", Phase.CI_RUNNING)]


def test_a_ticket_whose_pr_is_approved_is_the_harnesss_wait(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    """Its row was measured right (MEASUREMENTS 2026-12-22, M38), and `ready_to_merge` is raised from its cause."""
    pr_open(canopy_env, observed)
    check(observed, "build", "completed", "success")
    review(observed, 41, "octocat", "approved", FRESH)
    observed.commit()
    assert held_rows(canopy_env)[KEY, "repo"] == (Phase.APPROVED,)
    assert decided(canopy_env) == [APPROVED]


def test_a_ticket_whose_green_pr_no_person_approved_is_the_harnesss_wait_once_its_head_is_reviewed(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    """Its row was measured right (MEASUREMENTS 2026-12-22, M38). A head owed canopy's review is the overseer's."""
    pr_open(canopy_env, observed)
    check(observed, "build", "completed", "success")
    observed.commit()
    assert held_rows(canopy_env)[KEY, "repo"] == (Phase.GREEN_UNREVIEWED,)
    assert decided(canopy_env) == [GREEN]
    canopy_env.append_user("[review]\nagent_prs = true\n")
    assert Phase.REVIEW_PENDING in held_rows(canopy_env)[KEY, "repo"]
    assert decided(canopy_env) == []


def test_a_ticket_whose_pr_the_operator_asked_to_have_reviewed_is_left_to_the_overseer(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    # Asked before the PR was the ticket's: the overseer answers the request, as the ticket's (DESIGN §21).
    pr_open(canopy_env, observed)
    check(observed, "build", "completed", "success")
    observed.commit()
    assert decided(canopy_env) == [GREEN]
    observed.execute("INSERT INTO review_requests (pr_url, created_at, channel) VALUES (?, ?, 'cli')", (PR, FRESH))
    observed.commit()
    assert decided(canopy_env) == []


def test_an_approval_that_ends_the_wait_on_checks_wakes_the_loop(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    # The harness records `wait` before and after, but the ticket has a `ready_to_merge` to raise (DESIGN §39).
    pr_open(canopy_env, observed)
    check(observed, "build", "in_progress", None)
    observed.commit()
    before = outlook.read(context(canopy_env), NOW)
    assert outlook.news(before, outlook.read(context(canopy_env), NOW)) == []
    check(observed, "build", "completed", "success")
    review(observed, 41, "octocat", "approved", FRESH)
    observed.commit()
    assert outlook.news(before, outlook.read(context(canopy_env), NOW)) == [("decision", KEY, "wait", "approved")]


@pytest.mark.parametrize("base", ["agent/PROJ-9-base", None])
def test_a_ticket_whose_pr_is_stacked_or_may_be_is_left_to_the_overseer(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
    base: str | None,
) -> None:
    # Once its blocker merges it wants a `resume` for `retarget`, which no row says (DESIGN §10).
    pr_open(canopy_env, observed)
    check(observed, "build", "in_progress", None)
    observed.execute("UPDATE observed_prs SET base_ref = ?", (base,))
    observed.commit()
    assert held_rows(canopy_env)[KEY, "repo"] == (Phase.CI_RUNNING,)
    assert decided(canopy_env) == []


def test_a_ticket_that_blocks_an_open_one_is_left_to_the_overseer(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    # The overseer stacks the other ticket on it only where the state block lists it (DESIGN §10).
    pr_open(canopy_env, observed)
    check(observed, "build", "in_progress", None)
    held(canopy_env, observed, "PROJ-2")
    observe_ticket(observed, "PROJ-2")
    observed.commit()
    assert CI_RUNNING in decided(canopy_env)
    observed.execute("UPDATE observed_tickets SET blockers = ? WHERE key = 'PROJ-2'", (f'["{KEY}"]',))
    observed.commit()
    assert KEY not in {d.key for d in decided(canopy_env)}


def test_a_ticket_whose_pr_holds_another_row_beside_it_is_left_to_the_overseer(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    pr_open(canopy_env, observed)
    check(observed, "build", "in_progress", None)
    check(observed, "lint", "completed", "failure", run_id=12)
    observed.commit()
    assert held_rows(canopy_env)[KEY, "repo"] == (Phase.CI_RUNNING, Phase.CI_RED)
    assert decided(canopy_env) == []


def test_a_ticket_whose_pr_merged_in_the_only_repository_is_the_harnesss_done(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    pr_merged(canopy_env, observed)
    assert held_rows(canopy_env)[KEY, "repo"] == (Phase.MERGED,)
    assert decided(canopy_env) == [MERGED]


@pytest.mark.parametrize(
    ("planned", "merged", "taken"),
    [
        pytest.param(None, ("repo",), False, id="unplanned-another-repository-may-be-next"),
        pytest.param(None, ("repo", "web"), True, id="unplanned-merged-in-every-repository"),
        pytest.param(("repo",), ("repo",), True, id="planned-here-alone"),
        pytest.param(("repo", "web"), ("repo",), False, id="planned-first-of-a-sequence"),
        pytest.param(("repo", "web"), ("repo", "web"), True, id="planned-last-of-a-sequence"),
        pytest.param(("web",), ("repo",), False, id="planned-elsewhere"),
    ],
)
def test_a_merged_change_of_several_repositories_is_done_only_once_each_its_plan_covers_merged(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
    planned: Iterable[str] | None,
    merged: tuple[str, ...],
    *,
    taken: bool,
) -> None:
    # The derivation reads the first change of a sequence as `merged` too, and a `done` would drop the rest (§18).
    with_web(canopy_env)
    if planned is not None:
        planned_over(canopy_env, observed, *planned)
        implemented(canopy_env, observed)
    subjects = [phases.Derived(KEY, None, candidate=True, closed=False)]
    subjects += [phases.Derived(KEY, repo, (Phase.MERGED,)) for repo in merged]
    found = [(d.action, d.repos) for d in harness.decide(context(canopy_env), subjects)]
    assert found == ([("done", merged)] if taken else [])


def replans_over_fewer(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """The operator asked for a change, and the next plan was dispatched over `repo` alone."""
    with_web(env)
    planned_over(env, conn, "repo", "web", approve=False)
    assert plans.supersede(conn, KEY) is not None
    planned_over(env, conn, "repo")
    implemented(env, conn)


def sandboxes_one(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """One plan could not be dispatched over both repositories, so its being over one says nothing of the other."""
    with_web(env)
    planned_over(env, conn, "repo")
    implemented(env, conn)
    sandbox = {"sandbox_repos": ["web"]}
    env.configure(env.private_file, {"runtime": sandbox})


def has_no_clone_of_one(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """A plan could not be dispatched over `web` until the operator syncs it."""
    with_web(env, cloned=False)
    planned_over(env, conn, "repo")
    implemented(env, conn)


def edits_the_ticket(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """Someone asked for more on the ticket once its plan was approved."""
    planned_over(env, conn, "repo")
    implemented(env, conn)
    conn.execute("UPDATE observed_tickets SET body = 'And the web client.'")


def changes_the_plan(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """The plan's file is no longer the one approved."""
    run_id = planned_over(env, conn, "repo")
    implemented(env, conn)
    plans.path_for(env.state_dir, KEY, run_id).write_text("Another plan.")


def splits(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """Its worker did the first piece of the plan's split."""
    planned_over(env, conn, "repo")
    conn.execute("UPDATE plans SET approved_split = 1")
    implemented(env, conn)


def splits_then_approves_it_whole(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """The operator took the split back after its first piece: the rest of the plan is this ticket's again."""
    splits(env, conn)
    assert operator("plan", KEY, "--approve") == 0
    assert present(plans.current(conn, KEY)).approved_split is False


def splits_then_skips_the_plan(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    splits(env, conn)
    assert operator("plan", KEY, "--skip") == 0
    assert plans.current(conn, KEY) is None


def splits_then_approves_it_whole_then_skips_it(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """Approving it whole took the split's mark off it, and skipping it leaves no current plan."""
    splits_then_approves_it_whole(env, conn)
    assert operator("plan", KEY, "--skip") == 0
    assert plans.current(conn, KEY) is None


def test_a_merged_ticket_is_the_overseers_while_the_map_names_no_repository(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    ctx = context(canopy_env)
    assert harness._finished(ctx, KEY, {"repo"})  # noqa: SLF001 - no journal state makes a map empty
    nowhere = dataclasses.replace(ctx, ws=dataclasses.replace(ctx.workspace, repos=()))
    assert not harness._finished(nowhere, KEY, {"repo"})  # noqa: SLF001


@pytest.mark.parametrize(
    "unsure",
    [
        replans_over_fewer,
        sandboxes_one,
        has_no_clone_of_one,
        edits_the_ticket,
        changes_the_plan,
        splits,
        splits_then_approves_it_whole,
        splits_then_skips_the_plan,
        splits_then_approves_it_whole_then_skips_it,
    ],
)
def test_a_merged_ticket_whose_plan_may_not_say_all_its_work_is_left_to_the_overseer(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
    unsure: Callable[[CanopyEnv, sqlite3.Connection], None],
) -> None:
    pr_merged(canopy_env, observed)
    unsure(canopy_env, observed)
    observed.commit()
    # The ticket's own rows hold nothing, so only what its plans say keeps it from the harness.
    assert held_rows(canopy_env) == {(KEY, None): (), (KEY, "repo"): (Phase.MERGED,)}
    assert decided(canopy_env) == []


def test_a_merged_ticket_the_overseer_holds_an_item_on_is_left_to_it(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    # Marked done, the item would end with no one having answered it (§14).
    pr_merged(canopy_env, observed)
    with in_tick(observed, ends_ok=True) as tick_id:
        db.record_decision(observed, tick_id, KEY, "attention:needs_author", "Which shard?", decider=Decider.OVERSEER)
    assert decided(canopy_env) == []


@pytest.mark.parametrize("answered", [False, True])
def test_a_merged_ticket_a_run_of_which_said_work_remains_is_left_to_the_overseer(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
    *,
    answered: bool,
) -> None:
    # The operator's answer lets the ticket be marked done (§8), but whether it means so is judgment.
    pr_merged(canopy_env, observed)
    ctx = context(canopy_env)
    run_id = running_run(ctx, KEY, private=False)
    result = json.dumps({"status": "done", "remaining": ["the web client"]})
    observed.execute(
        "UPDATE runs SET status = ?, ended_at = ?, result_json = ? WHERE id = ?",
        (RunStatus.DONE, OLD, result, run_id),
    )
    observed.commit()
    if answered:
        assert operator("reply", KEY, "That is all of it.") == 0
        # The overseer read it, so the ticket is no longer `human_replied`.
        observed.execute("UPDATE tickets SET last_message_id = (SELECT max(id) FROM messages)")
        observed.commit()
    assert bool(remaining_work.outstanding(observed, [KEY])) is not answered
    assert held_rows(canopy_env) == {(KEY, None): (), (KEY, "repo"): (Phase.MERGED,)}
    assert decided(canopy_env) == []


@pytest.mark.parametrize("base", ["agent/PROJ-9-base", None])
def test_a_ticket_whose_pr_merged_into_another_tickets_branch_or_may_have_is_left_to_the_overseer(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
    base: str | None,
) -> None:
    pr_merged(canopy_env, observed)
    observed.execute("UPDATE observed_prs SET base_ref = ?", (base,))
    observed.commit()
    assert held_rows(canopy_env)[KEY, "repo"] == (Phase.MERGED,)
    assert decided(canopy_env) == []


@pytest.mark.parametrize("rows", [(), (Phase.MERGED,), (Phase.CI_RUNNING,)])
def test_a_ticket_of_several_units_is_the_harnesss_only_when_each_holds_the_same_row(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
    rows: tuple[Phase, ...],
) -> None:
    subjects = [
        phases.Derived(KEY, None, candidate=True, closed=False),
        phases.Derived(KEY, "api", (Phase.CI_RUNNING,)),
        phases.Derived(KEY, "web", rows),
    ]
    found = [d.repos for d in harness.decide(context(canopy_env), subjects)]
    assert found == ([("api", "web")] if rows == (Phase.CI_RUNNING,) else [])


def test_an_unlabeled_ticket_the_query_returned_is_the_harnesss_skip(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    """Its row, `none`, was measured right (MEASUREMENTS 2026-11-10, M38)."""
    observed.execute("UPDATE observed_tickets SET labels = '[]'")
    query_read(observed, [KEY])
    observed.commit()
    assert decided(canopy_env) == [UNLABELED]


def test_an_unlabeled_ticket_the_query_did_not_return_is_let_go_undecided(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    # The state block leaves it out (`phases.let_go`), so no one owes it a decision (DESIGN §17).
    observed.execute("UPDATE observed_tickets SET labels = '[]'")
    query_read(observed, [])
    observed.commit()
    assert decided(canopy_env) == []


def test_an_unlabeled_ticket_whose_pr_holds_a_row_is_left_to_the_overseer(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    db.set_unit(observed, KEY, str(canopy_env.root), "repo", pr_url=PR)
    observe_pr(observed)
    check(observed, "build", "completed", "success")
    observed.execute("UPDATE observed_tickets SET labels = '[]'")
    query_read(observed, [KEY])
    observed.commit()
    assert held_rows(canopy_env)[KEY, "repo"] == (Phase.GREEN_UNREVIEWED,)
    assert decided(canopy_env) == []


@pytest.fixture
def blocked(canopy_env: CanopyEnv, observed: sqlite3.Connection) -> sqlite3.Connection:
    """KEY, with no branch, blocked by BLOCKER, observed open and with no PR, so there is none to stack on.

    Returns the journal.
    """
    branches_read(observed)
    observed.execute("UPDATE observed_tickets SET blockers = ? WHERE key = ?", (f'["{BLOCKER}"]', KEY))
    observe_ticket(observed, BLOCKER, labels={})
    observed.commit()
    assert held_rows(canopy_env) == {(KEY, None): (Phase.BLOCKED,)}
    return observed


def test_a_blocked_ticket_with_no_blocker_to_stack_on_is_the_harnesss_wait(
    canopy_env: CanopyEnv,
    blocked: sqlite3.Connection,
) -> None:
    """Its row was measured right (MEASUREMENTS 2026-12-02, M38), and the overseer records the same `wait` (§10)."""
    assert decided(canopy_env) == [BLOCKED]


@pytest.mark.parametrize("state", ["open", "closed"])
def test_a_blocked_ticket_whose_blocker_has_a_pr_is_left_to_the_overseer(
    canopy_env: CanopyEnv,
    blocked: sqlite3.Connection,
    state: str,
) -> None:
    """Whether to stack on an open one is judgment; one closed unmerged wants the overseer's `needs_author` (§10)."""
    db.set_unit(blocked, BLOCKER, str(canopy_env.root), "repo", pr_url=PR)
    observe_pr(blocked)
    blocked.execute("UPDATE observed_prs SET state = ?", (state,))
    blocked.commit()
    assert held_rows(canopy_env)[KEY, None] == (Phase.BLOCKED,)
    assert decided(canopy_env) == []


@pytest.mark.parametrize("prs", [0, 1, 2])
def test_a_ticket_with_several_open_blockers_is_the_harnesss_wait_whatever_their_prs(
    canopy_env: CanopyEnv,
    blocked: sqlite3.Connection,
    prs: int,
) -> None:
    """The overseer stacks only on exactly one unresolved blocker, so it could only wait (DESIGN §10, #2749)."""
    several_blockers(blocked)
    for blocker, url in [(BLOCKER, PR), (OTHER_BLOCKER, OTHER_PR)][:prs]:
        db.set_unit(blocked, blocker, str(canopy_env.root), "repo", pr_url=url)
        observe_pr(blocked, url=url)
        check(blocked, "build", "completed", "success")
    blocked.commit()
    assert held_rows(canopy_env)[KEY, None] == (Phase.BLOCKED,)
    why = (
        "none of its open blockers has a PR to stack on"
        if prs == 0
        else "more than one open blocker, so none to stack on"
    )
    assert decided(canopy_env) == [
        harness.Decision(KEY, Phase.BLOCKED, "wait", f"blocked_by: {BLOCKER}, {OTHER_BLOCKER}; {why}"),
    ]


def test_a_ticket_with_several_open_blockers_one_whose_pr_closed_unmerged_is_left_to_the_overseer(
    canopy_env: CanopyEnv,
    blocked: sqlite3.Connection,
) -> None:
    """That blocker never lands, which wants the overseer's `needs_author` (DESIGN §10)."""
    several_blockers(blocked)
    db.set_unit(blocked, OTHER_BLOCKER, str(canopy_env.root), "repo", pr_url=OTHER_PR)
    observe_pr(blocked, url=OTHER_PR)
    blocked.execute("UPDATE observed_prs SET state = 'closed'")
    blocked.commit()
    assert decided(canopy_env) == []


def test_a_blocked_ticket_is_the_harnesss_wait_whatever_its_blockers_pr_when_stacking_is_never(
    canopy_env: CanopyEnv,
    blocked: sqlite3.Connection,
) -> None:
    """`policy.stacking` `never` rules out stacking however the blocker's PR looks (DESIGN §10, #2749)."""
    canopy_env.configure(canopy_env.shared_file, {"policy": {"stacking": "never"}})
    db.set_unit(blocked, BLOCKER, str(canopy_env.root), "repo", pr_url=PR)
    observe_pr(blocked)
    check(blocked, "build", "completed", "success")
    blocked.commit()
    why = "policy.stacking is never, so it waits for its blocker to land"
    assert decided(canopy_env) == [harness.Decision(KEY, Phase.BLOCKED, "wait", f"blocked_by: {BLOCKER}; {why}")]

    blocked.execute("UPDATE observed_prs SET state = 'closed'")
    blocked.commit()
    assert decided(canopy_env) == []


def test_a_blocked_ticket_whose_blockers_unit_names_no_pr_is_the_harnesss_wait(
    canopy_env: CanopyEnv,
    blocked: sqlite3.Connection,
) -> None:
    """A URL that names no PR is never observed, so the overseer could not stack on it either (DESIGN §10)."""
    db.set_unit(blocked, BLOCKER, str(canopy_env.root), "repo", pr_url=WORKER_PR)
    blocked.commit()
    assert decided(canopy_env) == [BLOCKED]


@pytest.mark.parametrize("approved", [False, True])
def test_a_blocked_ticket_that_needs_a_plan_waits_too_with_no_blocker_to_stack_on(
    canopy_env: CanopyEnv,
    blocked: sqlite3.Connection,
    *,
    approved: bool,
) -> None:
    """Its plan is dispatched only with a blocker to stack on, at that blocker's branch (DESIGN §10, §25)."""
    canopy_env.configure(canopy_env.shared_file, {"policy": {"plan": "approve"}})
    if approved:
        run_id = proposed(blocked, context(canopy_env).state_dir)
        db.finish_run(blocked, "runs", run_id, RunStatus.DONE, None)
        blocked.commit()
        assert operator("plan", KEY, "--approve") == 0
    assert decided(canopy_env) == [BLOCKED]


def test_a_blocked_ticket_that_needs_a_plan_is_the_overseers_once_its_blocker_has_a_pr(
    canopy_env: CanopyEnv,
    blocked: sqlite3.Connection,
) -> None:
    """The overseer may plan it at the blocker's branch, then stack its implement (DESIGN §10)."""
    canopy_env.configure(canopy_env.shared_file, {"policy": {"plan": "approve"}})
    db.set_unit(blocked, BLOCKER, str(canopy_env.root), "repo", pr_url=PR)
    observe_pr(blocked)
    check(blocked, "build", "completed", "success")
    blocked.commit()
    assert decided(canopy_env) == []


def test_a_blocked_ticket_with_another_row_is_left_to_the_overseer(
    canopy_env: CanopyEnv,
    blocked: sqlite3.Connection,
) -> None:
    # A public ticket's `needs_human` rests on the tracker's label, a row not enabled (DESIGN §37).
    blocked.execute(
        "UPDATE observed_tickets SET labels = ? WHERE key = ?",
        (f'[{{"name": "{LABEL}", "added_at": null}}, {{"name": "needs-human", "added_at": "{FRESH}"}}]', KEY),
    )
    blocked.commit()
    assert held_rows(canopy_env)[KEY, None] == (Phase.BLOCKED, Phase.NEEDS_HUMAN)
    assert decided(canopy_env) == []


@pytest.mark.parametrize("dry_run", [False, True])
def test_its_done_marks_the_ticket_done_only_in_a_live_tick(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    *,
    dry_run: bool,
) -> None:
    # As the overseer's `ticket set` in a dry run: the first live tick would otherwise never see the ticket (D036).
    with in_tick(conn, dry_run=dry_run) as tick_id:
        harness.record(context(canopy_env), tick_id, [CLOSED])
    [decision] = harness.recorded(conn, tick_id)
    assert (decision.action, decision.rationale, decision.decider) == ("done", CLOSED.rationale, Decider.HARNESS)
    ticket = db.get_ticket(conn, KEY)
    assert ticket is not None
    assert bool(ticket.done) is not dry_run


def test_a_ticket_with_an_item_the_overseer_holds_is_the_harnesss_and_the_item_stands(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    # A tick that does not give the overseer the ticket does not end its item (DESIGN §37).
    running_run(context(canopy_env), KEY, private=False)
    with in_tick(observed, ends_ok=True) as tick_id:
        db.record_decision(observed, tick_id, KEY, "attention:needs_author", "its blocker's PR closed")
    assert decided(canopy_env) == [RUNNING]
    with in_tick(observed, ends_ok=True) as tick_id:
        harness.record(context(canopy_env), tick_id, [RUNNING])
    assert [(i.ticket_key, i.reason) for i in attention.current(observed)] == [(KEY, "needs_author")]


def test_its_decision_is_recorded_as_its_own_with_the_phase(canopy_env: CanopyEnv, conn: sqlite3.Connection) -> None:
    with in_tick(conn, dry_run=True) as tick_id:
        harness.record(context(canopy_env), tick_id, [RUNNING])
    [decision] = db.decisions_for_tick(conn, tick_id)
    assert (decision.ticket_key, decision.action, decision.decider) == (KEY, "wait", Decider.HARNESS)
    assert harness.recorded(conn, tick_id) == [decision]
    assert conn.execute("SELECT phase FROM tickets WHERE key = ?", (KEY,)).fetchone()[0] == Phase.RUNNING


def test_its_attention_items_are_marked_its_own_and_are_not_its_decisions(scenario: Scenario) -> None:
    scenario.configures(connect={"sources": {"jira": {"kind": "tracker", "cmd": "false"}}})
    ticked = scenario.tick()
    [failed] = [d for d in ticked.decisions if d.action == "attention:connector_failed"]
    assert failed.decider is Decider.HARNESS
    assert harness.recorded(scenario.conn, ticked.tick.id) == []


#: What the overseer records about a ticket, through each of its tools.
VERBS: Final = {
    "decide": decides(KEY, "wait", "r"),
    "dispatch": dispatches(),
    "attention": raises(KEY, "needs_author", "d"),
    "ticket-set": ticket_sets(KEY, phase="ready"),
}


@pytest.mark.parametrize("verb", VERBS, ids=list(VERBS))
def test_what_the_overseer_records_about_a_ticket_the_harness_decided_is_refused(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    verb: str,
) -> None:
    with in_tick(conn) as tick_id:
        harness.record(context(canopy_env), tick_id, [RUNNING])
        said = overseer_calls(VERBS[verb])
        assert said.error
        assert "refused (decided)" in said.text
        [_, (action, reason)] = decisions(conn, tick_id)
        assert action == "refused:decided"
        assert reason.startswith(f"the harness decided {KEY} this tick")
    assert conn.execute("SELECT phase FROM tickets WHERE key = ?", (KEY,)).fetchone()[0] == Phase.RUNNING
    assert conn.execute("SELECT count(*) FROM runs").fetchone()[0] == 0


def test_what_the_overseer_records_about_another_ticket_is_not_refused(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
) -> None:
    db.touch_ticket(conn, "PROJ-2", str(canopy_env.root))
    with in_tick(conn) as tick_id:
        harness.record(context(canopy_env), tick_id, [RUNNING])
        assert not overseer_calls(decides("PROJ-2", "wait", "r")).error
        assert not overseer_calls(ticket_sets("PROJ-2", title="Retry uploads")).error
    assert [a for a, _ in decisions(conn, tick_id)] == ["wait", "wait"]
    assert conn.execute("SELECT title FROM tickets WHERE key = 'PROJ-2'").fetchone()[0] == "Retry uploads"


def test_decisions_in_one_call_are_refused_together_when_the_harness_decided_one(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
) -> None:
    arguments = [
        {"key": "PROJ-2", "action": "wait", "rationale": "r"},
        {"key": KEY, "action": "wait", "rationale": "r"},
    ]
    db.touch_ticket(conn, "PROJ-2", str(canopy_env.root))
    with in_tick(conn) as tick_id:
        harness.record(context(canopy_env), tick_id, [RUNNING])
        said = overseer_calls(calls("canopy_decide", decisions=arguments))
        assert said.error
        assert said.text.endswith("the refusal was recorded, and nothing else in the call: decide the rest again")
        # Only the refusal is recorded: PROJ-2's wait is not, and is the overseer's to decide again.
        [_, (action, reason)] = decisions(conn, tick_id)
        assert action == "refused:decided"
        assert reason.startswith(f"the harness decided {KEY} this tick")


def test_a_ticket_set_of_several_is_refused_whole_when_the_harness_decided_one(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
) -> None:
    db.touch_ticket(conn, "PROJ-2", str(canopy_env.root))
    with in_tick(conn) as tick_id:
        harness.record(context(canopy_env), tick_id, [RUNNING])
        said = overseer_calls(ticket_sets("PROJ-2", KEY, phase="ready"))
        assert said.error
        assert said.text.startswith(f"{KEY}: ticket-set refused (decided)")
        assert said.text.endswith("nothing else in the call was recorded: set the rest again")
        # Only the refusal is recorded: PROJ-2's phase is not, and is the overseer's to set again.
        [_, (action, reason)] = decisions(conn, tick_id)
        assert action == "refused:decided"
        assert reason.startswith(f"the harness decided {KEY} this tick")
    assert conn.execute("SELECT phase FROM tickets WHERE key = 'PROJ-2'").fetchone()[0] is None
    assert conn.execute("SELECT phase FROM tickets WHERE key = ?", (KEY,)).fetchone()[0] == Phase.RUNNING


def test_a_tick_leaves_a_running_ticket_to_the_harness_and_the_overseer_only_the_rest(
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    # A private ticket at work, with its repository's branches read whole and none of its own pushed yet: every row
    # the derivation finds is `running`, which the harness reads from its runs.
    scenario.operator("start", KEY)
    working = scenario.starts(dispatches(label=None))
    scenario.seen("PROJ-2")
    branches_read(scenario.conn, at=db.now())
    scenario.conn.commit()
    ticked = scenario.tick(*waits("PROJ-2"))
    assert ticked.tick.status == TickStatus.OK
    [mine] = [d for d in ticked.decisions if d.ticket_key == KEY]
    assert (mine.action, mine.decider) == ("wait", Decider.HARNESS)
    state = scenario.state()
    assert state["harness"] == [{"ticket": KEY, "action": "wait", "why": RUNNING.rationale}]
    assert [t["key"] for t in state["tickets"]] == ["PROJ-2"]
    assert [t["key"] for t in state["observations"]["tickets"]] == ["PROJ-2"]
    # The query found it too: the harness decided it, so the overseer owes it nothing (DESIGN §6).
    query_read(scenario.conn, [KEY, "PROJ-2"], at=db.now())
    scenario.conn.commit()
    assert scenario.tick(*waits("PROJ-2")).tick.status == TickStatus.OK
    # One that records something about it anyway is refused, and the tick goes on.
    refused = scenario.tick(*waits(KEY, "PROJ-2"), raises(KEY, "needs_author"))
    assert refused.tick.status == TickStatus.OK
    assert [d.action for d in refused.decisions if d.ticket_key == KEY] == [
        "wait",
        "refused:decided",
        "refused:decided",
    ]
    working.finishes()
    # Its run ended: the ticket is the overseer's again.
    after = scenario.tick(*waits(KEY, "PROJ-2"))
    assert [d.decider for d in after.decisions if d.ticket_key == KEY] == [Decider.OVERSEER]


def test_a_ticket_whose_pr_no_source_reads_waits_unlisted_raising_its_item_until_the_operator_forgets_its_work(
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    """No source reads its PR, nor the overseer GitHub (DESIGN §39): the harness waits, saying so, and raises it."""
    scenario.configures(tracker={"query_every_minutes": 60})
    scenario.run(worker=pushes())
    ticked = scenario.tick()
    assert (ticked.tick.status, ticked.tick.overseer_ran) == (TickStatus.OK, False)
    waited = [(d.ticket_key, d.action, d.rationale) for d in harness.recorded(scenario.conn, ticked.tick.id)]
    assert waited == [(KEY, "wait", UNOBSERVED)]
    assert scenario.attention() == [(KEY, "unobserved_pr")]
    # Its work forgotten, its unit goes with the PR, and the ticket is the overseer's again, its item gone.
    scenario.operator("forget", KEY)
    again = scenario.tick(*waits(KEY))
    assert again.tick.overseer_ran == 1
    assert harness.recorded(scenario.conn, again.tick.id) == []
    assert scenario.attention() == []
    assert [t["key"] for t in scenario.state()["observations"]["tickets"]] == [KEY]


def test_an_item_the_overseer_raised_stands_while_the_harness_decides_its_ticket(
    scenario: Scenario,
    git_pool: GitPool,
    notified: Path,
) -> None:
    scenario.operator("start", KEY)
    # An item it records every tick its cause holds, not one it keeps (DESIGN §37).
    [working] = scenario.tick(dispatches(label=None), raises(KEY, "needs_human"), hold=True).working
    branches_read(scenario.conn, at=db.now())
    scenario.conn.commit()
    # The overseer is not given the ticket, so it cannot record the item again; the item stands, and is not news.
    ticked = scenario.tick()
    assert [(d.action, d.decider) for d in ticked.decisions if d.ticket_key == KEY] == [("wait", Decider.HARNESS)]
    assert scenario.attention() == [(KEY, "needs_human")]
    assert scenario.state()["attention"] == []
    assert len(messages(notified)) == 1
    working.finishes()
    # Given the ticket again, the overseer leaves the item out: its cause is gone.
    scenario.tick(*waits(KEY))
    assert scenario.attention() == []
    assert messages(notified)[1].startswith("canopy attention: 0 new, 1 resolved")


def test_a_dry_run_records_the_harnesss_decisions_and_starts_nothing(scenario: Scenario, git_pool: GitPool) -> None:
    scenario.operator("start", KEY)
    working = scenario.starts(dispatches(label=None))
    branches_read(scenario.conn, at=db.now())
    scenario.conn.commit()
    ticked = scenario.tick(dry_run=True)
    assert ticked.tick.status == TickStatus.OK
    assert [(d.ticket_key, d.action, d.decider) for d in harness.recorded(scenario.conn, ticked.tick.id)] == [
        (KEY, "wait", Decider.HARNESS),
    ]
    assert scenario.conn.execute("SELECT count(*) FROM runs").fetchone()[0] == 1
    working.finishes()


def test_a_ticket_the_harness_decided_is_not_compared_with_the_overseer(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
) -> None:
    with in_tick(conn) as tick_id:
        phases.record(
            conn,
            tick_id,
            [phases.Derived(KEY, None, (Phase.RUNNING,), candidate=True, closed=False)],
        )
        harness.record(context(canopy_env), tick_id, [RUNNING])
    assert phases.compare(conn, tick_id) == []


def several_blockers(conn: sqlite3.Connection) -> None:
    """Make KEY blocked by OTHER_BLOCKER too, observed open, beside BLOCKER."""
    conn.execute(
        "UPDATE observed_tickets SET blockers = ? WHERE key = ?",
        (f'["{BLOCKER}", "{OTHER_BLOCKER}"]', KEY),
    )
    observe_ticket(conn, OTHER_BLOCKER, labels={})


def pr_open(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """Give KEY a unit in `repo` whose PR is observed open, on the repository's base branch."""
    db.set_unit(conn, KEY, str(env.root), "repo", pr_url=PR)
    observe_pr(conn)


def pr_merged(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """Give KEY a unit in `repo` whose PR is observed merged into the repository's base branch."""
    pr_open(env, conn)
    conn.execute("UPDATE observed_prs SET state = 'merged'")
    conn.commit()


def with_web(env: CanopyEnv, *, cloned: bool = True) -> None:
    """Give the workspace a second repository, `web`, beside `repo`."""
    env.configure(env.shared_file, {"repos": {"web": {"url": "https://example.test/acme/web.git"}}})
    if cloned:
        (env.repo.parent / "web" / ".git").mkdir(parents=True)


def planned_over(env: CanopyEnv, conn: sqlite3.Connection, *repos: str, approve: bool = True) -> int:
    """Record a plan for KEY whose run held a slot in each of `repos`, approved by the operator unless not.

    Returns:
        Its run's id.
    """
    run_id = proposed(conn, env.state_dir)
    for repo in repos:
        records.insert(
            records.RunSlot,
            run_id=run_id,
            repo=repo,
            slot_path=f"/slots/{repo}",
            lease_id=f"lease-{repo}",
            lease_holder=KEY,
        ).run(conn)
    query = "UPDATE runs SET kind = ?, status = ?, ended_at = ? WHERE id = ?"
    conn.execute(query, (RunKind.PLAN, RunStatus.DONE, OLD, run_id))
    conn.commit()
    if approve:
        assert operator("plan", KEY, "--approve") == 0
    return run_id


def implemented(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """KEY's `implement` starts now, after whatever was approved before it, and ends done."""
    run_id = running_run(context(env), KEY, private=False)
    conn.execute("UPDATE runs SET status = ?, ended_at = ? WHERE id = ?", (RunStatus.DONE, OLD, run_id))
    conn.commit()


def decided(env: CanopyEnv) -> list[harness.Decision]:
    """What the harness decides of `env`'s journal, derived at NOW."""
    ctx = context(env)
    return harness.decide(ctx, phases.derive(ctx, NOW))


def held_rows(env: CanopyEnv) -> dict[tuple[str, str | None], tuple[Phase, ...]]:
    """The rows the derivation finds holding for each subject of `env`'s journal at NOW, by ticket and unit."""
    return {(d.ticket_key, d.repo): tuple(d.phases) for d in phases.derive(context(env), NOW)}
