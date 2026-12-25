"""Tests for what the harness would do about a red build: derived in shadow, and compared with the overseer (§37)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final

import pytest

from canopy.core import db, records
from canopy.core.vocab import BuildAction, BuildHold, Decider, NumberedItem, Phase, RunKind, RunStatus, TickStatus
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
    labeled(red, "enhancement")
    assert only(canopy_env)[0] is BuildAction.RESUME


@pytest.mark.parametrize(
    ("set_at", "ended_at", "action"),
    [
        # In force when the head was pushed, and long over by now.
        ("2026-10-20T11:00:00.000Z", "2026-10-20T11:58:30.000Z", BuildAction.LEAVE),
        # Over before the head can have been pushed, at the oldest a read may be.
        ("2026-10-20T07:00:00.000Z", "2026-10-20T08:00:00.000Z", BuildAction.RESUME),
        # Set only once the check had failed.
        ("2026-10-20T11:59:30.000Z", "2026-10-20T11:59:40.000Z", BuildAction.RESUME),
    ],
)
def test_a_check_that_may_have_run_during_a_notice_is_the_overseers_even_once_it_ended(
    canopy_env: CanopyEnv,
    red: sqlite3.Connection,
    set_at: str,
    ended_at: str,
    action: BuildAction,
) -> None:
    noticed(red, set_at, ended_at)
    assert only(canopy_env)[0] is action


def test_a_check_whose_time_is_not_known_is_the_overseers(canopy_env: CanopyEnv, red: sqlite3.Connection) -> None:
    red.execute("UPDATE observed_checks SET state_observed_at = NULL")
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


def test_a_ticket_with_an_item_the_overseer_holds_is_its_own(canopy_env: CanopyEnv, red: sqlite3.Connection) -> None:
    with in_tick(red, ends_ok=True) as tick_id:
        db.record_decision(red, tick_id, KEY, "attention:needs_author", "Which shard?", decider=Decider.OVERSEER)
    assert only(canopy_env)[0] is BuildAction.LEAVE


def test_a_resume_a_feedback_plan_gates_is_the_overseers(canopy_env: CanopyEnv, red: sqlite3.Connection) -> None:
    canopy_env.configure(canopy_env.private_file, {"policy": {"feedback_plan": "approve"}})
    assert only(canopy_env)[0] is BuildAction.LEAVE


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
    with in_tick(red, ends_ok=True) as tick_id:
        run_id = db.insert_run(
            red,
            tick_id=tick_id,
            key=KEY,
            kind=RunKind.RESUME,
            branch="agent/PROJ-1-work",
            slots=[db.RunSlot("repo", canopy_env.root, "lease-1", "canopy", "main")],
            runs_dir=canopy_env.root,
            reasons=["ci"],
        )
        assert db.finish_run(red, "runs", run_id, RunStatus.DONE, None)
    red.execute("UPDATE runs SET ended_at = ?", (ended,))
    red.commit()
    assert only(canopy_env) == (BuildAction.RESUME if hold is None else BuildAction.WAIT, hold)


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
        (RESUME, ["wait"], None, False),
        (RESUME, [], "cooldown", False),
        (RESUME, [], None, False),
        (WAIT, ["wait"], None, True),
        (WAIT, ["dispatch:resume"], None, False),
        (WAIT, [], "cooldown", False),
        (red_builds.Move(KEY, "repo", BuildAction.WAIT, "cooling", BuildHold.COOLDOWN), [], "cooldown", True),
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
