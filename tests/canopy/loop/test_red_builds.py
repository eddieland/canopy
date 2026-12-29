"""Tests for what the harness would do about a red build: derived in shadow, and compared with the overseer (§37)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final
from unittest import mock

import pytest

from canopy.core import db, records
from canopy.core.vocab import (
    BuildAction,
    BuildHold,
    Decider,
    NumberedItem,
    Phase,
    PlanStatus,
    RunKind,
    RunStatus,
    TickStatus,
)
from canopy.infra import metrics, tracing
from canopy.loop import agreement, harness, harness_dispatches, phases, red_builds
from tests.canopy.helpers import KEY, READ_PR, check_fails, context, in_tick, last_tick, waits
from tests.canopy.observation_helpers import (
    FRESH,
    HEAD,
    NOW,
    OLD,
    PR,
    TRACKER,
    check,
    held,
    number_of,
    observe_pr,
    observe_ticket,
    review,
)
from tests.canopy.scenario_helpers import RATE_LIMITED

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Sequence
    from pathlib import Path

    from tests.canopy.scenario_helpers import Scenario
    from tests.conftest import CanopyEnv

#: The ticket whose branch KEY's PR is stacked on, and that ticket's PR.
BLOCKER: Final = "PROJ-9"
BLOCKER_PR: Final = "https://github.com/acme/repo/pull/8"
BASE: Final = "agent/PROJ-9-base"
RESUME: Final = red_builds.Move(KEY, "repo", BuildAction.RESUME, "build")
WAIT: Final = red_builds.Move(KEY, "repo", BuildAction.WAIT, "its PR carries the label On Hold", BuildHold.HOLD_LABEL)
COOLING: Final = red_builds.Move(KEY, "repo", BuildAction.WAIT, "still cooling", BuildHold.COOLDOWN)
LIMITED: Final = red_builds.Move(KEY, "repo", BuildAction.WAIT, "no attempts left", BuildHold.ATTEMPT_LIMIT)


@pytest.fixture
def red(canopy_env: CanopyEnv, conn: sqlite3.Connection) -> sqlite3.Connection:
    """KEY, open with the queue label, whose one unit's PR has a failed `build` at a head first observed with it.

    Returns the journal.
    """
    canopy_env.configure(canopy_env.user_file, TRACKER)
    held(canopy_env, conn, KEY)
    observe_ticket(conn)
    db.set_unit(conn, KEY, str(canopy_env.root), "repo", pr_url=PR)
    observe_pr(conn)
    check(conn, "build", "completed", "failure")
    conn.execute("UPDATE observed_prs SET head_observed_at = ?", (FRESH,))
    conn.execute("UPDATE observed_checks SET state_observed_at = ?", (FRESH,))
    conn.commit()
    return conn


def moves(env: CanopyEnv) -> list[red_builds.Move]:
    """What the harness would do about the red builds of `env`'s journal, derived at NOW."""
    ctx = context(env)
    with in_tick(ctx.conn) as tick_id:
        return red_builds.derive(ctx, tick_id, phases.derive(ctx, NOW), NOW)


def only(env: CanopyEnv) -> tuple[BuildAction, BuildHold | None]:
    """The one move of `env`'s journal, and what holds it."""
    [move] = moves(env)
    return move.action, move.held_by


def labeled(conn: sqlite3.Connection, *labels: str) -> None:
    conn.execute("UPDATE observed_prs SET labels = ? WHERE url = ?", (json.dumps(labels), PR))
    conn.commit()


def noticed(conn: sqlite3.Connection, set_at: str, ended_at: str) -> None:
    """A notice in force from `set_at` until the operator ended it at `ended_at`."""
    records.insert(
        records.Notice,
        body="The build cluster is down.",
        set_at=set_at,
        channel="cli",
        lapses_at="2026-10-21T12:00:00.000Z",
        ended_at=ended_at,
        ended_channel="cli",
    ).run(conn)
    conn.commit()


def ran(
    conn: sqlite3.Connection,
    root: Path,
    kind: RunKind = RunKind.RESUME,
    status: RunStatus = RunStatus.DONE,
    *,
    key: str = KEY,
    ended: str = "2026-10-20T11:00:00.000Z",
    result: str | None = None,
) -> int:
    """A run of `kind` on `key`, a `resume` for its red build, that ended `status` at `ended`; its id."""
    with in_tick(conn, ends_ok=True) as tick_id:
        run_id = db.insert_run(
            conn,
            tick_id=tick_id,
            key=key,
            kind=kind,
            branch=f"agent/{key}-work",
            slots=[db.RunSlot("repo", root, f"lease-{key}", "canopy", "main")],
            runs_dir=root,
            reasons=["ci"] if kind is RunKind.RESUME else (),
        )
        assert db.finish_run(conn, "runs", run_id, status, result)
    conn.execute("UPDATE runs SET ended_at = ? WHERE id = ?", (ended, run_id))
    conn.commit()
    return run_id


def holds_an_item(conn: sqlite3.Connection) -> None:
    """The overseer asked the author a question about KEY, which nobody has answered."""
    with in_tick(conn, ends_ok=True) as tick_id:
        db.record_decision(conn, tick_id, KEY, "attention:needs_author", "Which shard?", decider=Decider.OVERSEER)


def stacked(env: CanopyEnv, conn: sqlite3.Connection, *, state: str = "open", at: str = FRESH) -> None:
    """KEY's PR targets BLOCKER's branch, whose own PR is `state`, read `at`."""
    held(env, conn, BLOCKER)
    db.set_unit(conn, BLOCKER, str(env.root), "repo", pr_url=BLOCKER_PR)
    conn.execute("UPDATE ticket_units SET branch = ? WHERE ticket_key = ?", (BASE, BLOCKER))
    observe_pr(conn, url=BLOCKER_PR, at=at)
    conn.execute("UPDATE observed_prs SET state = ? WHERE url = ?", (state, BLOCKER_PR))
    conn.execute("UPDATE observed_prs SET base_ref = ? WHERE url = ?", (BASE, PR))
    conn.commit()


def blocker_check(conn: sqlite3.Connection, conclusion: str) -> None:
    """BLOCKER's PR has a check of its own at its head, ended `conclusion`."""
    conn.execute(
        "INSERT INTO observed_checks (pr_url, name, head_sha, status, conclusion, observed_at) "
        "VALUES (?, 'build', ?, 'completed', ?, ?)",
        (BLOCKER_PR, HEAD, conclusion, FRESH),
    )
    conn.commit()


def test_a_red_build_nothing_holds_is_resumed_naming_its_failed_checks(
    canopy_env: CanopyEnv,
    red: sqlite3.Connection,
) -> None:
    assert moves(canopy_env) == [RESUME]


def test_the_row_stays_the_overseers(canopy_env: CanopyEnv, red: sqlite3.Connection) -> None:
    """Nothing acts on a move: the row waits on a measurement of these (DESIGN §37, The evidence gate)."""
    labeled(red, "On Hold")
    canopy_env.configure(canopy_env.shared_file, {"policy": {"hold_labels": ["on hold"]}})
    ctx = context(canopy_env)
    derived = phases.derive(ctx, NOW)
    assert only(canopy_env) == (BuildAction.WAIT, BuildHold.HOLD_LABEL)
    assert harness.decide(ctx, derived) == []
    assert Phase.CI_RED not in harness_dispatches.ROWS


def test_a_pr_with_a_label_the_workspace_says_holds_one_waits_whatever_its_case(
    canopy_env: CanopyEnv,
    red: sqlite3.Connection,
) -> None:
    labeled(red, "enhancement", "On Hold")
    assert only(canopy_env)[0] is BuildAction.RESUME, "no label holds a PR until one is named"
    canopy_env.configure(canopy_env.shared_file, {"policy": {"hold_labels": ["do-not-merge", "on hold"]}})
    assert moves(canopy_env) == [WAIT]
    canopy_env.configure(canopy_env.private_file, {"policy": {"hold_labels": [" enhancement "]}})
    assert moves(canopy_env)[0].reason == "its PR carries the label enhancement", "the operator's list replaces it"
    labeled(red, "On Hold")
    assert only(canopy_env)[0] is BuildAction.RESUME


@pytest.mark.parametrize(
    ("set_at", "ended_at", "action"),
    [
        ("2026-10-20T11:00:00.000Z", "2026-10-20T11:58:30.000Z", BuildAction.LEAVE),
        # Over well before canopy first read the head, which it may not have been able to do at the push.
        ("2026-10-20T07:00:00.000Z", "2026-10-20T08:00:00.000Z", BuildAction.LEAVE),
        # Set only once the check had failed, as an outage's notice often is.
        ("2026-10-20T11:59:30.000Z", "2026-10-20T11:59:40.000Z", BuildAction.LEAVE),
        # No longer shown to the overseer, and over before the head was read.
        ("2026-10-10T07:00:00.000Z", "2026-10-10T08:00:00.000Z", BuildAction.RESUME),
    ],
)
def test_a_failure_a_notice_may_explain_is_the_overseers_even_once_it_ended(
    canopy_env: CanopyEnv,
    red: sqlite3.Connection,
    set_at: str,
    ended_at: str,
    action: BuildAction,
) -> None:
    noticed(red, set_at, ended_at)
    assert only(canopy_env)[0] is action


def test_a_failure_long_seen_is_the_overseers_where_an_old_notice_was_in_force_at_its_head(
    canopy_env: CanopyEnv,
    red: sqlite3.Connection,
) -> None:
    noticed(red, "2026-10-10T07:00:00.000Z", "2026-10-10T08:00:00.000Z")
    red.execute("UPDATE observed_prs SET head_observed_at = '2026-10-10T08:20:00.000Z'")
    red.commit()
    assert only(canopy_env)[0] is BuildAction.LEAVE


@pytest.mark.parametrize("column", ["head_observed_at", "base_ref"])
def test_a_pr_whose_push_or_base_is_not_known_is_the_overseers(
    canopy_env: CanopyEnv,
    red: sqlite3.Connection,
    column: str,
) -> None:
    records.update(records.ObservedPr).set(**{column: None}).where("url = ?", PR).run(red)
    red.commit()
    assert only(canopy_env)[0] is BuildAction.LEAVE


def test_a_failure_a_worker_had_that_went_red_again_is_the_overseers(
    canopy_env: CanopyEnv,
    red: sqlite3.Connection,
) -> None:
    """The dispatch would be refused `handled`: whether to run it again is judgment (DESIGN §35)."""
    red.execute("UPDATE ticket_units SET ci_cursor = ?", (number_of(red, NumberedItem.CHECK_RUN, 11),))
    check(red, "build", "completed", "failure", run_id=12)
    red.execute("UPDATE observed_checks SET state_observed_at = ?", (FRESH,))
    red.commit()
    [move] = moves(canopy_env)
    assert (move.action, move.reason) == (BuildAction.LEAVE, "the claims refuse its resume handled")


def test_only_the_failures_no_worker_had_are_named(canopy_env: CanopyEnv, red: sqlite3.Connection) -> None:
    red.execute("UPDATE ticket_units SET ci_cursor = ?", (number_of(red, NumberedItem.CHECK_RUN, 11),))
    check(red, "lint", "completed", "failure", run_id=12)
    red.commit()
    [move] = moves(canopy_env)
    assert (move.action, move.reason) == (BuildAction.RESUME, "lint")


@pytest.mark.parametrize(
    "status",
    [RunStatus.CRASHED, RunStatus.TIMEOUT, RunStatus.FAILED, RunStatus.UNPUSHED, RunStatus.UNKNOWN],
)
def test_a_ticket_whose_latest_run_failed_waits_for_a_person(
    canopy_env: CanopyEnv,
    red: sqlite3.Connection,
    status: RunStatus,
) -> None:
    ran(red, canopy_env.root, RunKind.IMPLEMENT, status)
    assert only(canopy_env) == (BuildAction.WAIT, BuildHold.FAILED_RUN)
    ran(red, canopy_env.root, RunKind.RESUME)
    assert only(canopy_env)[0] is BuildAction.RESUME


def test_a_failed_run_a_queue_label_added_since_lifts_holds_no_build(
    canopy_env: CanopyEnv,
    red: sqlite3.Connection,
) -> None:
    refused = json.dumps({"summary": "not authorized: the ticket carries no queue label"})
    ran(red, canopy_env.root, RunKind.IMPLEMENT, RunStatus.FAILED, result=refused)
    assert only(canopy_env) == (BuildAction.WAIT, BuildHold.FAILED_RUN)
    [label, *_] = context(canopy_env).config.tracker.labels
    added = json.dumps([{"name": label, "added_at": "2026-10-20T11:30:00.000Z"}])
    records.update(records.ObservedTicket).set(labels=added).where("key = ?", KEY).run(red)
    red.commit()
    assert only(canopy_env)[0] is BuildAction.RESUME


def test_a_red_build_waits_out_an_outage(canopy_env: CanopyEnv, red: sqlite3.Connection) -> None:
    canopy_env.configure(canopy_env.private_file, {"policy": {"outage_runs": 2}})
    note = json.dumps({"harness": f"the worker reported no result; the runtime reported {RATE_LIMITED}"})
    for key in ("PROJ-7", "PROJ-8"):
        held(canopy_env, red, key)
        ran(red, canopy_env.root, RunKind.IMPLEMENT, RunStatus.UNKNOWN, key=key, ended=FRESH, result=note)
    assert only(canopy_env) == (BuildAction.WAIT, BuildHold.RUNTIME_FAILING)


def test_a_ticket_with_an_item_the_overseer_holds_is_its_own_unless_something_else_holds_the_build(
    canopy_env: CanopyEnv,
    red: sqlite3.Connection,
) -> None:
    """As every wait's rule has it: the harness takes such a ticket for a `wait`, and for no run (DESIGN §37)."""
    holds_an_item(red)
    assert only(canopy_env)[0] is BuildAction.LEAVE
    ran(red, canopy_env.root)
    canopy_env.configure(canopy_env.private_file, {"policy": {"max_resume_attempts": 1}})
    assert only(canopy_env) == (BuildAction.WAIT, BuildHold.ATTEMPT_LIMIT)
    labeled(red, "On Hold")
    canopy_env.configure(canopy_env.shared_file, {"policy": {"hold_labels": ["on hold"]}})
    assert only(canopy_env) == (BuildAction.WAIT, BuildHold.HOLD_LABEL)


def test_a_ticket_with_two_red_units_is_the_overseers(canopy_env: CanopyEnv, red: sqlite3.Connection) -> None:
    db.set_unit(red, KEY, str(canopy_env.root), "web", pr_url=BLOCKER_PR)
    observe_pr(red, url=BLOCKER_PR)
    blocker_check(red, "failure")
    [move] = moves(canopy_env)
    assert (move.action, move.reason) == (BuildAction.LEAVE, "more than one of its units is red: repo, web")


def test_a_resume_a_feedback_plan_gates_is_the_overseers(canopy_env: CanopyEnv, red: sqlite3.Connection) -> None:
    canopy_env.configure(canopy_env.private_file, {"policy": {"feedback_plan": "approve"}})
    assert only(canopy_env)[0] is BuildAction.LEAVE


def test_a_ticket_with_a_feedback_plan_is_the_overseers(canopy_env: CanopyEnv, red: sqlite3.Connection) -> None:
    records.insert(
        records.FeedbackPlan,
        ticket_key=KEY,
        run_id=ran(red, canopy_env.root, RunKind.FEEDBACK_PLAN),
        created_at=FRESH,
        status=PlanStatus.PROPOSED,
        sha256="0" * 64,
        size=1,
    ).run(red)
    red.commit()
    [move] = moves(canopy_env)
    assert (move.action, move.reason) == (BuildAction.LEAVE, "a feedback plan gates its resume")


@pytest.mark.parametrize(
    ("conclusion", "expected"),
    [("failure", (BuildAction.WAIT, BuildHold.BLOCKER_RED)), ("success", (BuildAction.RESUME, None))],
)
def test_a_pr_stacked_on_a_red_one_waits_for_it(
    canopy_env: CanopyEnv,
    red: sqlite3.Connection,
    conclusion: str,
    expected: tuple[BuildAction, BuildHold | None],
) -> None:
    stacked(canopy_env, red)
    blocker_check(red, conclusion)
    assert only(canopy_env) == expected


@pytest.mark.parametrize(("state", "at"), [("merged", FRESH), ("open", OLD)])
def test_a_pr_stacked_on_one_not_read_fresh_and_open_is_the_overseers(
    canopy_env: CanopyEnv,
    red: sqlite3.Connection,
    state: str,
    at: str,
) -> None:
    stacked(canopy_env, red, state=state, at=at)
    blocker_check(red, "failure")
    assert only(canopy_env)[0] is BuildAction.LEAVE


@pytest.mark.parametrize(
    ("ended", "policy", "hold"),
    [
        (FRESH, {}, BuildHold.COOLDOWN),
        ("2026-10-20T11:00:00.000Z", {"max_resume_attempts": 1}, BuildHold.ATTEMPT_LIMIT),
        ("2026-10-20T11:00:00.000Z", {}, None),
    ],
)
def test_a_unit_in_its_ci_cooldown_or_at_its_limit_waits(
    canopy_env: CanopyEnv,
    red: sqlite3.Connection,
    ended: str,
    policy: dict[str, object],
    hold: BuildHold | None,
) -> None:
    canopy_env.configure(canopy_env.private_file, {"policy": policy})
    ran(red, canopy_env.root, ended=ended)
    assert only(canopy_env) == (BuildAction.RESUME if hold is None else BuildAction.WAIT, hold)


def test_a_run_the_operator_granted_is_past_the_limit(canopy_env: CanopyEnv, red: sqlite3.Connection) -> None:
    canopy_env.configure(canopy_env.private_file, {"policy": {"max_resume_attempts": 1}})
    ran(red, canopy_env.root)
    records.insert(
        records.AttemptGrant,
        ticket_key=KEY,
        repo="repo",
        kind=RunKind.RESUME,
        runs=1,
        granted_at=FRESH,
    ).run(red)
    red.commit()
    assert only(canopy_env)[0] is BuildAction.RESUME


def test_a_red_blocker_is_what_holds_a_unit_in_its_cooldown_too(
    canopy_env: CanopyEnv,
    red: sqlite3.Connection,
) -> None:
    stacked(canopy_env, red)
    blocker_check(red, "failure")
    ran(red, canopy_env.root, ended=FRESH)
    assert only(canopy_env) == (BuildAction.WAIT, BuildHold.BLOCKER_RED)


def test_a_ticket_another_row_holds_for_or_with_a_stale_subject_has_no_move(
    canopy_env: CanopyEnv,
    red: sqlite3.Connection,
) -> None:
    review(red, 41, "octocat", "changes_requested", FRESH)
    red.commit()
    canopy_env.configure(canopy_env.user_file, {**TRACKER, "trust": {"trusted_reviewers": ["octocat"]}})
    assert moves(canopy_env) == []
    red.execute("DELETE FROM observed_reviews")
    red.execute("UPDATE observed_prs SET observed_at = ?", (OLD,))
    red.commit()
    assert moves(canopy_env) == []


@pytest.mark.parametrize(
    ("move", "decided", "refused", "agrees"),
    [
        (RESUME, ["dispatch:resume"], None, True),
        (RESUME, [], "capacity", True),
        (RESUME, [], "reserved", True),
        (RESUME, [], "no_slot", True),
        (RESUME, [], "runtime_failing", True),
        (RESUME, [], "notice_changed", True),
        (RESUME, ["dispatch:implement"], "capacity", False),
        (RESUME, ["wait"], None, False),
        (RESUME, [], "cooldown", False),
        (RESUME, [], None, False),
        (WAIT, ["wait"], None, True),
        (WAIT, ["wait", "done"], None, False),
        (WAIT, ["wait", "attention:notice_rerun"], None, False),
        (COOLING, ["skip"], "cooldown", False),
        (COOLING, ["attention:needs_author"], "cooldown", False),
        (LIMITED, ["attention:attempt_limit"], "attempt_limit", True),
        (WAIT, ["dispatch:resume"], None, False),
        (WAIT, ["wait", "dispatch:resume"], None, False),
        (WAIT, [], "cooldown", False),
        (COOLING, [], "cooldown", True),
        (red_builds.Move(KEY, "repo", BuildAction.LEAVE, "a notice"), ["wait"], None, None),
    ],
)
def test_a_move_is_held_to_what_the_overseer_did(
    conn: sqlite3.Connection,
    move: red_builds.Move,
    decided: Sequence[str],
    refused: str | None,
    agrees: bool | None,  # noqa: FBT001
) -> None:
    """One left to the overseer is not compared."""
    with in_tick(conn) as tick_id:
        red_builds.record(conn, tick_id, [move])
        for action in decided:
            db.record_decision(conn, tick_id, KEY, action, "why", decider=Decider.OVERSEER)
        if refused is not None:
            db.record_decision(conn, tick_id, KEY, f"refused:{refused}", "why", kind=RunKind.RESUME)
        found = red_builds.compare(conn, tick_id)
    assert [c.why is None for c in found] == ([] if agrees is None else [agrees])


def test_a_red_build_with_no_worker_free_is_left_out_unless_something_else_holds_it(
    canopy_env: CanopyEnv,
    red: sqlite3.Connection,
) -> None:
    """The overseer's `wait` then says nothing of the build."""
    canopy_env.configure(canopy_env.private_file, {"capacity": {"max_workers": 1}})
    held(canopy_env, red, "PROJ-7")
    run_id = ran(red, canopy_env.root, RunKind.IMPLEMENT, key="PROJ-7")
    red.execute("UPDATE runs SET status = 'running', ended_at = NULL WHERE id = ?", (run_id,))
    red.commit()
    [move] = moves(canopy_env)
    assert (move.action, move.reason) == (BuildAction.LEAVE, "no worker is free")
    ran(red, canopy_env.root, ended=FRESH)
    assert only(canopy_env) == (BuildAction.WAIT, BuildHold.COOLDOWN)


def test_a_ticket_the_harness_decided_is_not_compared(conn: sqlite3.Connection) -> None:
    with in_tick(conn) as tick_id:
        red_builds.record(conn, tick_id, [RESUME])
        db.record_decision(conn, tick_id, KEY, "wait", "a worker runs", decider=Decider.HARNESS)
        assert red_builds.compare(conn, tick_id) == []


def test_the_agreement_counts_the_move_as_a_row_of_its_own_and_the_ticket_once(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
) -> None:
    """The row `ci_red` agrees with a wait and a resume alike; what held the build is part of the pattern to rule on."""
    db.set_unit(conn, KEY, str(canopy_env.root), "repo", phase=Phase.CI_RED)
    derived = [
        phases.Derived(KEY, None, (), candidate=True, closed=False),
        phases.Derived(KEY, "repo", (Phase.CI_RED,)),
    ]
    with in_tick(conn) as tick_id:
        phases.record(conn, tick_id, derived)
        red_builds.record(conn, tick_id, [WAIT])
        db.set_tick_overseer(conn, tick_id, runs=1)
        db.record_decision(conn, tick_id, KEY, "dispatch:resume", "the build failed", decider=Decider.OVERSEER)
        phases.record_overseer(conn, tick_id)
        db.finish_tick(conn, tick_id, TickStatus.OK, "test")
    found = agreement.agreement(conn, datetime.now(UTC), 1)
    assert found.decisions == 1
    assert [(r.row, r.decisions, r.agrees, r.to_rule) for r in found.rows] == [
        ("ci_red", 1, 1, 0),
        ("ci_red_wait", 1, 0, 1),
    ]
    [pattern] = found.patterns
    assert (pattern.row, pattern.decided) == ("ci_red_wait", ("dispatch:resume despite hold_label",))
    assert pattern.examples[0].rationale == "the build failed"


def test_replay_counts_each_hold_alone_and_keeps_each_difference(scenario: Scenario) -> None:
    """One ticket can wait for different reasons. A repeated difference needs both ticks' explanations."""
    conn = scenario.conn
    other = red_builds.Move("PROJ-2", "repo", BuildAction.WAIT, "just ran", BuildHold.COOLDOWN)
    different: list[int] = []
    for why in ("new failure", "try again"):
        with in_tick(conn, ends_ok=True) as tick:
            db.set_tick_overseer(conn, tick, runs=1)
            red_builds.record(conn, tick, [COOLING, other])
            db.record_decision(conn, tick, KEY, "dispatch:resume", why)
            db.record_decision(conn, tick, "PROJ-2", "refused:cooldown", "too soon", kind=RunKind.RESUME)
            different.append(tick)
    with in_tick(conn, ends_ok=True) as tick:
        db.set_tick_overseer(conn, tick, runs=1)
        red_builds.record(conn, tick, [WAIT, other])
        db.record_decision(conn, tick, KEY, "wait", "shelved")
        db.record_decision(conn, tick, "PROJ-2", "wait", "already decided", decider=Decider.HARNESS)
    with in_tick(conn, ends_ok=True) as tick:
        db.set_tick_overseer(conn, tick, runs=1)
        red_builds.record(conn, tick, [RESUME, red_builds.Move("PROJ-2", "repo", BuildAction.LEAVE, "notice")])
    with in_tick(conn, dry_run=True, ends_ok=True) as tick:
        db.set_tick_overseer(conn, tick, runs=1)
        red_builds.record(conn, tick, [COOLING])
    with in_tick(conn, ends_ok=True) as tick:
        red_builds.record(conn, tick, [COOLING])

    report = json.loads(scenario.operator("agreement", "--ci-waits", "--days", "14", "--json").out)
    assert (report["ticks"], report["decisions"]) == (4, 5)
    assert report["sources"] == []
    assert [(r["row"], r["situations"], r["decisions"], r["agrees"], r["to_rule"]) for r in report["rows"]] == [
        ("ci_red_wait:hold_label", 1, 1, 1, 0),
        ("ci_red_wait:cooldown", 2, 4, 2, 2),
    ]
    [pattern] = report["patterns"]
    assert (pattern["row"], pattern["tickets"], pattern["decisions"]) == ("ci_red_wait:cooldown", [KEY], 2)
    assert [(d["first_tick"], d["last_tick"], d["rationale"]) for d in report["disagreements"]] == [
        (different[1], different[1], "try again"),
        (different[0], different[0], "new failure"),
    ]
    assert all("still cooling" in d["why"] for d in report["disagreements"])


def test_a_replay_reads_the_hold_of_the_tick_and_starts_nothing(scenario: Scenario, github_state: Path) -> None:
    """The PR's label and the workspace policy have both changed since the tick."""
    assert "No recorded CI waits" in scenario.operator("agreement", "--ci-waits").out
    scenario.seen()
    db.set_unit(scenario.conn, KEY, str(scenario.env.root), "repo", pr_url=READ_PR)
    scenario.configures("workspace", policy={"hold_labels": ["shelved"]})
    check_fails(github_state)
    state = json.loads(github_state.read_text())
    state["prs"][READ_PR]["pr"] = {"labels": ["shelved"]}
    github_state.write_text(json.dumps(state))
    scenario.tick(*waits(KEY))
    scenario.configures("workspace", policy={"hold_labels": []})
    check_fails(github_state)
    scenario.tick(*waits(KEY))
    tick = last_tick(scenario.conn)
    with (
        mock.patch.object(db, "migrate", autospec=True) as migrate,
        mock.patch.object(tracing, "configure", autospec=True) as traces,
        mock.patch.object(metrics, "configure", autospec=True) as meters,
    ):
        printed = scenario.operator("agreement", "--ci-waits")
        migrate.assert_not_called()
        traces.assert_not_called()
        meters.assert_not_called()
    assert "ci_red_wait:hold_label 1 1 0" in " ".join(printed.out.split())
    assert last_tick(scenario.conn) == tick


def test_a_tick_records_the_move_and_leaves_the_ticket_to_the_overseer(scenario: Scenario, github_state: Path) -> None:
    conn = scenario.conn
    scenario.seen()
    db.set_unit(conn, KEY, str(scenario.env.root), "repo", pr_url=READ_PR)
    check_fails(github_state)
    scenario.tick(*waits(KEY))
    tick = last_tick(conn)
    [row] = records.select(records.BuildDerivation).all(conn)
    assert (row.tick_id, row.ticket_key, row.repo, row.action) == (tick.id, KEY, "repo", BuildAction.RESUME)
    assert row.reason == "unit-tests"
    deciders = [(d.action, d.decider) for d in db.decisions_for_tick(conn, tick.id) if d.ticket_key == KEY]
    assert deciders == [("wait", Decider.OVERSEER)]


def test_a_derivation_that_raises_leaves_the_tick_as_it_was(scenario: Scenario, github_state: Path) -> None:
    conn = scenario.conn
    scenario.seen()
    db.set_unit(conn, KEY, str(scenario.env.root), "repo", pr_url=READ_PR)
    check_fails(github_state)
    with mock.patch.object(red_builds, "derive", autospec=True, side_effect=RuntimeError("boom")):
        scenario.tick(*waits(KEY))
    assert last_tick(conn).status is TickStatus.OK
    assert records.select(records.BuildDerivation).all(conn) == []
