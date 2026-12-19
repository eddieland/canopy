"""The derivation, in shadow (DESIGN §30): §7's table derived from journals written by hand, one case per row.

Each case is checked against snapshots; the tests also cover how a tick's derivation compares with what its overseer set
and decided.

The snapshots are syrupy's, in `__snapshots__/test_phases.ambr`; `make snapshots` records the ones that differ.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final

import pytest

from canopy.core import conversation, db, item_numbers, records, sql
from canopy.core.config import CANOPY_REVIEWER
from canopy.core.vocab import Decider, NumberedItem, Phase, TickStatus
from canopy.loop import phases
from tests.canopy.helpers import KEY, context, decides, in_tick, seen
from tests.canopy.observation_helpers import artifact_comment, held, sent_draft
from tests.canopy.scenario_helpers import sets_phase

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Iterable
    from pathlib import Path

    from syrupy.assertion import SnapshotAssertion

    from tests.canopy.scenario_helpers import Scenario
    from tests.conftest import CanopyEnv

#: The time each case is derived at; an observation since `FRESH` is fresh, one at `OLD` stale.
NOW: Final = datetime(2026, 10, 20, 12, tzinfo=UTC)
FRESH: Final = "2026-10-20T11:59:00.000Z"
OLD: Final = "2026-10-20T10:00:00.000Z"
PR: Final = "https://github.com/acme/repo/pull/7"
HEAD: Final = "abc1234"
#: canopy_env's queue label.
LABEL: Final = "agent-ready-tester"
#: A tracker source, so tickets are observed.
TRACKER: Final = {"sources": {"jira": {"kind": "tracker", "cmd": "connector jira"}}}

type Case = Callable[[CanopyEnv, sqlite3.Connection], None]


def observe_ticket(
    conn: sqlite3.Connection,
    key: str = KEY,
    *,
    state: str = "open",
    labels: Mapping[str, str | None] | None = None,
    blockers: Iterable[str] = (),
    at: str = FRESH,
) -> None:
    """Record the tracker's view of `key`: labeled with the queue label unless `labels` says otherwise."""
    named = {LABEL: None} if labels is None else labels
    conn.execute(
        "INSERT INTO observed_tickets (key, title, body, state, labels, updated_at, blockers, observed_at) "
        "VALUES (?, 'Fix the build', '', ?, ?, NULL, ?, ?)",
        (
            key,
            state,
            json.dumps([{"name": n, "added_at": a} for n, a in named.items()]),
            json.dumps(list(blockers)),
            at,
        ),
    )


def comment(conn: sqlite3.Connection, at: str, *, author: str = "acc-1", source: str = "tracker") -> None:
    """Record a tracker comment on KEY at `at`."""
    conn.execute(
        "INSERT INTO observed_comments (ticket, id, author, commented_at, body, truncated, source, observed_at) "
        "VALUES (?, ?, ?, ?, 'Go ahead.', 0, ?, ?)",
        (KEY, at, author, at, source, FRESH),
    )


def branches_read(conn: sqlite3.Connection, *names: str) -> None:
    """Record a `vcs` run that read the repository's branches whole, with `names` under the prefix."""
    conn.execute(
        "INSERT INTO connector_runs (tick_id, source, kind, started_at, ended_at, status, request, recorded, refused, "
        "stderr) VALUES (NULL, 'github', 'vcs', ?, ?, 'ok', ?, '{}', '{}', '')",
        (FRESH, FRESH, json.dumps({"repositories": [{"name": "repo"}]})),
    )
    for name in names:
        conn.execute(
            "INSERT INTO observed_branches (repository, name, head_sha, observed_at) VALUES ('repo', ?, ?, ?)",
            (name, HEAD, FRESH),
        )


def unit(env: CanopyEnv, conn: sqlite3.Connection, *, pr: str | None = PR, **cursors: str) -> None:
    """Give KEY a unit in `repo`, with `pr` and the cursors given."""
    db.set_unit(conn, KEY, str(env.root), "repo", pr_url=pr, cursors=cursors)


def observe_pr(conn: sqlite3.Connection, *, state: str = "open", mergeable: str = "mergeable", at: str = FRESH) -> None:
    """Record PR as the reader saw it, opened by `operator`, at HEAD."""
    conn.execute(
        "INSERT INTO observed_prs (url, repository, number, head_sha, base_ref, state, draft, mergeable, author, "
        "observed_at, labels, mergeable_state) VALUES (?, 'acme/repo', 7, ?, 'main', ?, 0, ?, 'operator', ?, '[]', ?)",
        (PR, HEAD, state, mergeable, at, "dirty" if mergeable == "conflicting" else "clean"),
    )


def check(
    conn: sqlite3.Connection,
    name: str = "build",
    status: str = "completed",
    conclusion: str | None = "success",
) -> int | None:
    """Record a check at PR's head, its run 11.

    Returns:
        The run's journal number once it completed, what the `ci` cursor names; None while it runs.
    """
    done = status == "completed" and conclusion is not None
    number = item_numbers.take(conn, NumberedItem.CHECK_RUN, PR, 11, at=FRESH) if done else None
    conn.execute(
        "INSERT INTO observed_checks (pr_url, name, head_sha, status, conclusion, run_id, url, observed_at, number) "
        "VALUES (?, ?, ?, ?, ?, 11, NULL, ?, ?)",
        (PR, name, HEAD, status, conclusion, FRESH, number),
    )
    return number


def review(conn: sqlite3.Connection, author: str, state: str, *, at: str = FRESH, body: str = "") -> int:
    """Record a review of PR by `author`.

    Returns:
        Its journal number, what the `review` cursor names.
    """
    ident = conn.execute("SELECT count(*) + 1 FROM observed_reviews").fetchone()[0]
    number = item_numbers.take(conn, NumberedItem.REVIEW, PR, ident, at=FRESH)
    conn.execute(
        "INSERT INTO observed_reviews (pr_url, item, id, author, bot, state, created_at, body, observed_at, number) "
        "VALUES (?, 'review', ?, ?, 0, ?, ?, ?, ?, ?)",
        (PR, ident, author, state, at, body, FRESH, number),
    )
    return number


def a_tick(conn: sqlite3.Connection) -> int:
    """A tick for a run or a review to belong to."""
    return db.start_tick(conn, dry_run=False)


def running(conn: sqlite3.Connection, kind: str = "implement") -> int:
    """A run of KEY still running."""
    cur = conn.execute(
        "INSERT INTO runs (tick_id, ticket_key, kind, branch, started_at, log_path) VALUES (?, ?, ?, '', ?, 'x')",
        (a_tick(conn), KEY, kind, FRESH),
    )
    return int(cur.lastrowid or 0)


def reviewed(conn: sqlite3.Connection, findings: int, persona: str | None = None) -> None:
    """A review run of PR's head that ended done, with `findings` findings, in `persona`."""
    found = [{"severity": "major", "title": f"Finding {n}"} for n in range(1, findings + 1)]
    result = {"status": "done", "verdict": "findings" if found else "clean", "impact": "normal", "findings": found}
    conn.execute(
        "INSERT INTO review_runs (tick_id, pr_url, sha, ticket_key, started_at, ended_at, status, result_json, "
        "log_path, persona, persona_digest) VALUES (?, ?, ?, ?, ?, ?, 'done', ?, 'x', ?, ?)",
        (a_tick(conn), PR, HEAD, KEY, FRESH, FRESH, json.dumps(result), persona, persona and "x"),
    )


def green(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """KEY's unit holds PR, open, its one check green."""
    unit(env, conn)
    observe_pr(conn)
    check(conn)


def case_ready(_env: CanopyEnv, conn: sqlite3.Connection) -> None:
    branches_read(conn)


def case_plan_proposed(_env: CanopyEnv, conn: sqlite3.Connection) -> None:
    branches_read(conn)
    run = running(conn, "plan")
    conn.execute("UPDATE runs SET status = 'done', ended_at = ? WHERE id = ?", (FRESH, run))
    conn.execute(
        "INSERT INTO plans (ticket_key, run_id, created_at, status, sha256, size) VALUES (?, ?, ?, 'proposed', 'x', 1)",
        (KEY, run, FRESH),
    )


def case_blocked(_env: CanopyEnv, conn: sqlite3.Connection) -> None:
    branches_read(conn)
    conn.execute("UPDATE observed_tickets SET blockers = '[\"PROJ-9\"]' WHERE key = ?", (KEY,))
    observe_ticket(conn, "PROJ-9", labels={})


def case_running(_env: CanopyEnv, conn: sqlite3.Connection) -> None:
    running(conn)


def case_pushed_no_pr(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    branches_read(conn, f"agent/{KEY}-fix-the-build")
    unit(env, conn, pr=None)


def case_conflicted(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    unit(env, conn)
    observe_pr(conn, mergeable="conflicting")


def case_ci_running(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    unit(env, conn)
    observe_pr(conn)
    check(conn)
    check(conn, "test", "in_progress", None)


def case_ci_red(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    # A cursor that passed no run, as one the migration found passing nothing observed: the failure is newer.
    unit(env, conn, ci="0")
    observe_pr(conn)
    check(conn, conclusion="failure")


def case_review_pending(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    env.configure(env.user_file, {"review": {"agent_prs": True}})
    green(env, conn)


def case_review_findings(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    env.configure(env.user_file, {"review": {"agent_prs": True}, "trust": {"trusted_reviewers": [CANOPY_REVIEWER]}})
    green(env, conn)
    reviewed(conn, findings=2)


def case_changes_requested(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    env.configure(env.user_file, {"trust": {"trusted_reviewers": ["Octocat"]}})
    green(env, conn)
    review(conn, "octocat", "changes_requested", body="Rename it.")


def case_untrusted_review(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    green(env, conn)
    review(conn, "stranger", "commented", body="Why not a map?")


def case_green_unreviewed(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    green(env, conn)


def case_approved(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    green(env, conn)
    review(conn, "octocat", "approved")


def case_merged(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    unit(env, conn)
    observe_pr(conn, state="merged")


def case_needs_human(_env: CanopyEnv, conn: sqlite3.Connection) -> None:
    branches_read(conn, f"agent/{KEY}-fix-the-build")
    labels = json.dumps([{"name": LABEL, "added_at": None}, {"name": "needs-human", "added_at": FRESH}])
    conn.execute("UPDATE observed_tickets SET labels = ? WHERE key = ?", (labels, KEY))


def case_human_replied(env: CanopyEnv, conn: sqlite3.Connection) -> None:
    case_needs_human(env, conn)
    env.configure(env.user_file, {"trust": {"authorized_repliers": ["acc-1"]}})
    comment(conn, "2026-10-20T11:59:30.000Z")


CASES: Final[Mapping[str, Case]] = {
    "ready": case_ready,
    "plan_proposed": case_plan_proposed,
    "blocked": case_blocked,
    "running": case_running,
    "pushed_no_pr": case_pushed_no_pr,
    "conflicted": case_conflicted,
    "ci_running": case_ci_running,
    "ci_red": case_ci_red,
    "review_pending": case_review_pending,
    "review_findings": case_review_findings,
    "changes_requested": case_changes_requested,
    "untrusted_review": case_untrusted_review,
    "green_unreviewed": case_green_unreviewed,
    "approved": case_approved,
    "merged": case_merged,
    "needs_human": case_needs_human,
    "human_replied": case_human_replied,
}


def derived(env: CanopyEnv) -> list[phases.Derived]:
    """What the derivation makes of `env`'s journal at NOW, read with its config as it is now."""
    ctx = context(env)
    return phases.derive(ctx, NOW)


@pytest.fixture
def observed(canopy_env: CanopyEnv, conn: sqlite3.Connection) -> sqlite3.Connection:
    """A tracker source configured, and KEY held, then observed open with the queue label. Returns the journal."""
    canopy_env.configure(canopy_env.user_file, {"connect": TRACKER})
    held(canopy_env, conn, KEY)
    observe_ticket(conn)
    conn.commit()
    return conn


@pytest.mark.parametrize("case", CASES, ids=list(CASES))
def test_each_row_of_the_phase_table(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
    case: str,
    snapshot: SnapshotAssertion,
) -> None:
    CASES[case](canopy_env, observed)
    observed.commit()
    found = derived(canopy_env)
    assert found == snapshot
    assert any(case in d.phases for d in found), f"{case} did not hold"


def test_a_head_is_review_pending_until_each_of_personas_reviewers_has_reviewed_it(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    # DESIGN §31: under `[personas] reviewers`, a head waits on a `done` review in each persona.
    reviewers = {"personas": {"reviewers": ["skeptic", "explainer"]}}
    canopy_env.configure(canopy_env.user_file, {"review": {"agent_prs": True}, **reviewers})
    green(canopy_env, observed)
    reviewed(observed, findings=0, persona="skeptic")
    observed.commit()
    assert any(phases.Phase.REVIEW_PENDING in d.phases for d in derived(canopy_env))
    reviewed(observed, findings=0, persona="explainer")
    observed.commit()
    assert not any(phases.Phase.REVIEW_PENDING in d.phases for d in derived(canopy_env))


def test_a_closed_ticket_has_no_phase(canopy_env: CanopyEnv, observed: sqlite3.Connection) -> None:
    observed.execute("UPDATE observed_tickets SET state = 'closed'")
    observed.commit()
    assert derived(canopy_env) == [phases.Derived(KEY, None, candidate=False, closed=True)]


def test_a_ticket_without_the_queue_label_is_no_candidate(canopy_env: CanopyEnv, observed: sqlite3.Connection) -> None:
    observed.execute("UPDATE observed_tickets SET labels = '[]'")
    observed.commit()
    assert derived(canopy_env) == [phases.Derived(KEY, None, candidate=False, closed=False)]


@pytest.mark.parametrize(
    ("statement", "stale"),
    [
        ("DELETE FROM observed_tickets", f"{KEY} never observed"),
        ("UPDATE observed_tickets SET observed_at = '2026-10-20T10:00:00.000Z'", f"{KEY} last observed {OLD}"),
        ("UPDATE observed_tickets SET blockers = '[\"PROJ-9\"]'", "blocker PROJ-9 never observed"),
        # A candidate with no PR depends on the branches, which no run read.
        ("", "branches of repo not observed since 2026-10-20T11:30:00.000Z"),
    ],
    ids=["missing", "old", "blocker", "branches"],
)
def test_a_ticket_that_depends_on_a_stale_or_missing_observation_is_stale(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
    statement: str,
    stale: str,
) -> None:
    if statement:
        observed.execute(statement)
    observed.commit()
    # Stale by the `tracker` source's reads, but for the branches, which the `vcs` source's read.
    vcs = stale.startswith("branches")
    assert derived(canopy_env) == [phases.Derived(KEY, None, stale=stale, stale_tracker=not vcs, stale_vcs=vcs)]


def test_a_unit_whose_pr_is_stale_is_stale(canopy_env: CanopyEnv, observed: sqlite3.Connection) -> None:
    unit(canopy_env, observed)
    observe_pr(observed, at=OLD)
    observed.commit()
    assert derived(canopy_env)[1] == phases.Derived(KEY, "repo", stale=f"{PR} last observed {OLD}", stale_vcs=True)


@pytest.mark.parametrize("at", [None, OLD], ids=["missing", "old"])
def test_a_candidate_whose_open_blockers_pr_is_stale_is_stale_by_the_vcs_source(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
    at: str | None,
) -> None:
    """Stacking on it, or going on stacked, reads that PR, which the overseer reads no longer (DESIGN §39)."""
    blocker = "https://github.com/acme/repo/pull/9"
    branches_read(observed)
    observed.execute("UPDATE observed_tickets SET blockers = '[\"PROJ-9\"]' WHERE key = ?", (KEY,))
    observe_ticket(observed, "PROJ-9", labels={})
    db.set_unit(observed, "PROJ-9", str(canopy_env.root), "repo", pr_url=blocker)
    if at is not None:
        observed.execute(
            "INSERT INTO observed_prs (url, repository, number, head_sha, base_ref, state, draft, mergeable, author, "
            "observed_at, labels, mergeable_state) VALUES (?, 'acme/repo', 9, ?, 'main', 'open', 0, 'mergeable', "
            "'operator', ?, '[]', 'clean')",
            (blocker, HEAD, at),
        )
    observed.commit()
    why = f"blocker PROJ-9's PR {blocker} " + ("never observed" if at is None else f"last observed {at}")
    assert derived(canopy_env)[0] == phases.Derived(KEY, None, stale=why, stale_vcs=True)
    # One marked done is owed nothing, so its PR is not read for it.
    db.set_ticket(observed, "PROJ-9", str(canopy_env.root), done=True)
    observed.commit()
    assert derived(canopy_env)[0].phases == (phases.Phase.BLOCKED,)


def test_a_candidate_with_a_pr_of_its_own_waits_on_no_blockers_pr(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    """Only a ticket with no branch is stacked, so one with its own PR goes on whatever its blocker's PR was read."""
    green(canopy_env, observed)
    observed.execute("UPDATE observed_tickets SET blockers = '[\"PROJ-9\"]' WHERE key = ?", (KEY,))
    observe_ticket(observed, "PROJ-9", labels={})
    db.set_unit(observed, "PROJ-9", str(canopy_env.root), "repo", pr_url="https://github.com/acme/repo/pull/9")
    observed.commit()
    assert derived(canopy_env)[0].stale is None


def test_a_check_the_repository_names_human_is_not_ci(canopy_env: CanopyEnv, observed: sqlite3.Connection) -> None:
    canopy_env.configure(canopy_env.shared_file, {"repos": {"repo": {"checks": {"deploy/approval": "human"}}}})
    green(canopy_env, observed)
    check(observed, "deploy/approval", "pending", None)
    observed.commit()
    assert derived(canopy_env)[1].phases == (phases.Phase.GREEN_UNREVIEWED,)


@pytest.mark.parametrize("role", ["human", "merge", "advisory", "ignore", "rollup"])
@pytest.mark.parametrize(("status", "conclusion"), [("queued", None), ("completed", "failure")])
def test_a_check_the_repository_gives_a_role_but_ci_is_not_ci(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
    role: str,
    status: str,
    conclusion: str | None,
) -> None:
    # A merge queue's status is never green on an open PR: the PR passes its checks while it waits or fails.
    green(canopy_env, observed)
    check(observed, "merge-queue", status, conclusion)
    observed.commit()
    assert phases.Phase.GREEN_UNREVIEWED not in derived(canopy_env)[1].phases
    canopy_env.configure(canopy_env.shared_file, {"repos": {"repo": {"checks": {"merge-queue": role}}}})
    assert derived(canopy_env)[1].phases == (phases.Phase.GREEN_UNREVIEWED,)


def test_an_advisory_check_whose_failure_is_ci_s_holds_nothing_pending_and_is_ci_red_failed(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    advisory = {"manual/e2e": {"role": "advisory", "failure": "ci"}}
    canopy_env.configure(canopy_env.shared_file, {"repos": {"repo": {"checks": advisory}}})
    green(canopy_env, observed)
    # Pending until someone runs it, it only recommends: the PR passes its checks.
    check(observed, "manual/e2e", "pending", None)
    observed.commit()
    assert derived(canopy_env)[1].phases == (phases.Phase.GREEN_UNREVIEWED,)
    # Run and failed, it is CI's, as the map says: red, not green.
    observed.execute("DELETE FROM observed_checks WHERE name = 'manual/e2e'")
    check(observed, "manual/e2e", "completed", "failure")
    observed.commit()
    assert derived(canopy_env)[1].phases == (phases.Phase.CI_RED,)
    # Its failure the operator's, as unset, the PR passes its checks still.
    canopy_env.configure(canopy_env.shared_file, {"repos": {"repo": {"checks": {"manual/e2e": "advisory"}}}})
    assert derived(canopy_env)[1].phases == (phases.Phase.GREEN_UNREVIEWED,)


def test_a_pattern_gives_a_family_of_checks_a_role_and_an_exact_name_overrides_it(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    green(canopy_env, observed)
    check(observed, "merge-queue/main", "queued", None)
    observed.commit()
    canopy_env.configure(canopy_env.shared_file, {"repos": {"repo": {"checks": {"merge-queue/*": "merge"}}}})
    assert derived(canopy_env)[1].phases == (phases.Phase.GREEN_UNREVIEWED,)
    # Named exactly beside the pattern, it is CI again, whatever the pattern says.
    both = {"merge-queue/*": "merge", "merge-queue/main": "ci"}
    canopy_env.configure(canopy_env.shared_file, {"repos": {"repo": {"checks": both}}})
    assert derived(canopy_env)[1].phases == (phases.Phase.CI_RUNNING,)


def test_a_required_check_not_reported_at_the_head_holds_the_pr_at_ci_running(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    green(canopy_env, observed)
    observed.commit()
    # The build it requires reported and passed.
    canopy_env.configure(canopy_env.shared_file, {"repos": {"repo": {"checks": {"build": {"required": True}}}}})
    assert derived(canopy_env)[1].phases == (phases.Phase.GREEN_UNREVIEWED,)
    # Its e2e has not reported: the PR does not pass its checks, as it would with no e2e required.
    canopy_env.configure(canopy_env.shared_file, {"repos": {"repo": {"checks": {"e2e": {"required": True}}}}})
    assert derived(canopy_env)[1].phases == (phases.Phase.CI_RUNNING,)
    # Reported and running, it is pending as any CI is.
    check(observed, "e2e", "in_progress", None)
    observed.commit()
    assert derived(canopy_env)[1].phases == (phases.Phase.CI_RUNNING,)


@pytest.mark.parametrize(("conclusion", "ended"), [("success", "green_unreviewed"), ("failure", "ci_red")])
def test_once_the_checks_it_requires_ended_a_stage_left_pending_holds_nothing(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
    conclusion: str,
    ended: str,
) -> None:
    """A build aborted leaves its stages' statuses pending; the check it requires gave its verdict (#2746)."""
    unit(canopy_env, observed)
    observe_pr(observed)
    check(observed, conclusion=conclusion)
    check(observed, "stage/test", "in_progress", None)
    observed.commit()
    red = (phases.Phase.CI_RED,) if conclusion == "failure" else ()
    assert derived(canopy_env)[1].phases == (phases.Phase.CI_RUNNING, *red)
    # With no check required, a stage still pending holds it as before; required, the build's own check ends it.
    canopy_env.configure(canopy_env.shared_file, {"repos": {"repo": {"checks": {"build": {"required": True}}}}})
    assert derived(canopy_env)[1].phases == (phases.Phase(ended),)


def test_a_failure_the_ci_cursor_has_passed_is_not_ci_red(canopy_env: CanopyEnv, observed: sqlite3.Connection) -> None:
    observe_pr(observed)
    unit(canopy_env, observed, ci=str(check(observed, conclusion="failure")))
    observed.commit()
    assert derived(canopy_env)[1].phases == ()


def test_a_bot_approval_is_no_approval_and_feedback_at_the_cursor_is_handled(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    observe_pr(observed)
    check(observed)
    unit(canopy_env, observed, review=str(review(observed, "stranger", "commented", body="Why?")))
    observed.execute("UPDATE observed_reviews SET bot = 1, state = 'approved'")
    observed.commit()
    assert derived(canopy_env)[1].phases == (phases.Phase.GREEN_UNREVIEWED,)


@pytest.mark.parametrize(
    ("author", "bot", "ignored", "found"),
    [
        ("octocat", False, False, {Phase.CHANGES_REQUESTED}),
        ("stranger", False, False, {Phase.UNTRUSTED_REVIEW}),
        ("codecov[bot]", True, False, set()),
        ("operator", False, False, set()),
        ("octocat", False, True, set()),
    ],
    ids=["trusted", "untrusted", "bot", "pr-author", "ignored"],
)
def test_a_comment_on_the_prs_conversation_is_feedback_unless_a_bot_or_the_author_wrote_it_or_it_is_ignored(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
    author: str,
    *,
    bot: bool,
    ignored: bool,
    found: set[Phase],
) -> None:
    canopy_env.configure(canopy_env.user_file, {"trust": {"trusted_reviewers": ["octocat"]}})
    green(canopy_env, observed)
    number = item_numbers.take(observed, NumberedItem.PR_COMMENT, PR, 9, at=FRESH)
    observed.execute(
        "INSERT INTO observed_reviews (pr_url, item, id, author, bot, created_at, body, observed_at, number, ignored) "
        "VALUES (?, 'pr_comment', 9, ?, ?, ?, 'Does this cover the retry path?', ?, ?, ?)",
        (PR, author, bot, OLD, FRESH, number, ignored),
    )
    observed.commit()
    feedback = {Phase.CHANGES_REQUESTED, Phase.UNTRUSTED_REVIEW}
    assert feedback & set(derived(canopy_env)[1].phases) == found


def test_a_comment_on_an_artifact_that_is_authority_is_a_reply(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    case_needs_human(canopy_env, observed)
    canopy_env.configure(canopy_env.user_file, {"artifacts": {"authorized_authors": ["u_ana"]}})
    artifact_comment(observed, "c1", "u_bob")
    observed.commit()
    [own] = [d for d in derived(canopy_env) if d.repo is None]
    assert (Phase.NEEDS_HUMAN in own.phases, Phase.HUMAN_REPLIED in own.phases) == (True, False)
    # A listed author's is, as an operator message is (DESIGN §38).
    artifact_comment(observed, "c2", "u_ana")
    observed.commit()
    [own] = [d for d in derived(canopy_env) if d.repo is None]
    assert Phase.HUMAN_REPLIED in own.phases


def test_a_tracker_reply_past_the_comment_cursor_is_a_reply_without_the_label(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    """An authorized replier's comment past the cursor, or any while it is unset, is a reply, as the claims take it."""
    canopy_env.configure(canopy_env.user_file, {"trust": {"authorized_repliers": ["acc-1"]}})
    green(canopy_env, observed)
    comment(observed, "2026-10-20T11:58:00.000Z", author="stranger")
    observed.commit()
    [own] = [d for d in derived(canopy_env) if d.repo is None]
    assert Phase.HUMAN_REPLIED not in own.phases
    at = "2026-10-20T11:59:30.000Z"
    comment(observed, at)
    number = item_numbers.take(observed, NumberedItem.COMMENT, KEY, at, at=FRESH)
    observed.execute("UPDATE observed_comments SET number = ? WHERE ticket = ? AND id = ?", (number, KEY, at))
    observed.commit()
    [own] = [d for d in derived(canopy_env) if d.repo is None]
    assert (Phase.NEEDS_HUMAN in own.phases, Phase.HUMAN_REPLIED in own.phases) == (False, True)
    # Once a `resume` for `reply` moves the cursor to it, it is answered.
    observed.execute("UPDATE tickets SET comment_cursor = ? WHERE key = ?", (number, KEY))
    observed.commit()
    [own] = [d for d in derived(canopy_env) if d.repo is None]
    assert Phase.HUMAN_REPLIED not in own.phases


def test_while_the_label_is_on_only_a_reply_newer_than_it_counts(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    """A reply older than the label, the cursor short of it, leaves the ticket needing a human and nothing else."""
    case_needs_human(canopy_env, observed)
    canopy_env.configure(canopy_env.user_file, {"trust": {"authorized_repliers": ["acc-1"]}})
    comment(observed, "2026-10-20T11:00:00.000Z")
    observed.commit()
    [own] = [d for d in derived(canopy_env) if d.repo is None]
    assert (Phase.NEEDS_HUMAN in own.phases, Phase.HUMAN_REPLIED in own.phases) == (True, False)


def test_a_private_ticket_needs_a_human_from_the_journal_alone(canopy_env: CanopyEnv, conn: sqlite3.Connection) -> None:
    seen(conn, canopy_env)
    conn.execute(
        "INSERT INTO starts (subject_kind, subject_id, status, started_at, channel) "
        "VALUES ('ticket', ?, 'started', ?, 'cli')",
        (KEY, FRESH),
    )
    run = running(conn)
    conn.execute("UPDATE runs SET status = 'blocked', ended_at = ? WHERE id = ?", (FRESH, run))
    branches_read(conn, f"agent/{KEY}-work")
    conn.commit()
    assert derived(canopy_env)[0] == phases.Derived(
        KEY,
        None,
        (phases.Phase.NEEDS_HUMAN,),
        candidate=True,
        closed=False,
    )


@pytest.mark.parametrize(
    ("observed_as", "phase"),
    [("open", Phase.BLOCKED), ("closed", Phase.READY), (None, Phase.READY)],
    ids=["blocker-open", "blocker-closed", "blocker-unread"],
)
def test_a_private_ticket_is_blocked_while_the_tracker_last_read_a_blocker_open(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    observed_as: str | None,
    phase: Phase,
) -> None:
    """A started ticket waits on its blockers as a public one does, read from the tracker; one never read holds none."""
    seen(conn, canopy_env)
    conn.execute(
        "INSERT INTO starts (subject_kind, subject_id, status, started_at, channel) "
        "VALUES ('ticket', ?, 'started', ?, 'cli')",
        (KEY, FRESH),
    )
    observe_ticket(conn, blockers=["PROJ-9"])
    if observed_as is not None:
        observe_ticket(conn, "PROJ-9", state=observed_as, labels={})
    branches_read(conn)
    conn.commit()
    [own] = [d for d in derived(canopy_env) if d.ticket_key == KEY and d.repo is None]
    assert own.phases == (phase,)


def test_a_private_ticket_the_tracker_never_read_is_ready(canopy_env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """A private ticket's row is the journal's, so with no observation of it there is no blocker to wait on."""
    seen(conn, canopy_env)
    conn.execute(
        "INSERT INTO starts (subject_kind, subject_id, status, started_at, channel) "
        "VALUES ('ticket', ?, 'started', ?, 'cli')",
        (KEY, FRESH),
    )
    branches_read(conn)
    conn.commit()
    [own] = [d for d in derived(canopy_env) if d.ticket_key == KEY and d.repo is None]
    assert own.phases == (Phase.READY,)


def test_an_untrusted_review_waits_on_an_operator_reply_and_no_verbs_instruction(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    case_untrusted_review(canopy_env, observed)
    ticket = conversation.Ref(conversation.TICKET, KEY)
    with db.transaction(observed):
        conversation.write_reply(
            observed,
            ticket,
            "Address item 1 of feedback plan 1.",
            channel="cli",
            submission="x",
            answers=False,
        )
    assert any(phases.Phase.UNTRUSTED_REVIEW in d.phases for d in derived(canopy_env))
    with db.transaction(observed):
        conversation.write_reply(observed, ticket, "Go ahead with the map.", channel="cli", submission=None)
    assert not any(phases.Phase.UNTRUSTED_REVIEW in d.phases for d in derived(canopy_env))


def test_a_reply_the_operator_sent_is_no_feedback_on_a_pr_they_did_not_open(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
) -> None:
    # Known by its id, not by its author: on someone else's PR the operator's login is no PR author's.
    green(canopy_env, observed)
    observed.execute("UPDATE observed_prs SET author = 'teammate'")
    review(observed, "operator", "commented", body="Renamed.")
    assert any(Phase.UNTRUSTED_REVIEW in d.phases for d in derived(canopy_env))
    [(ident,)] = observed.execute("SELECT id FROM observed_reviews WHERE author = 'operator'").fetchall()
    sent_draft(canopy_env, observed, comment_id=0, review_id=ident)
    assert not any(Phase.UNTRUSTED_REVIEW in d.phases for d in derived(canopy_env))


@pytest.mark.parametrize(
    ("reviewer", "first_seen", "wait", "rows"),
    [
        ("octocat", FRESH, 30, (Phase.CI_RUNNING, Phase.CHANGES_REQUESTED)),
        ("octocat", OLD, 30, (Phase.CHANGES_REQUESTED,)),
        ("octocat", FRESH, 0, (Phase.CHANGES_REQUESTED,)),
        ("stranger", OLD, 30, (Phase.CI_RUNNING, Phase.UNTRUSTED_REVIEW)),
    ],
    ids=["waits", "waited-out", "never-waits", "untrusted-waits"],
)
def test_trusted_feedback_waits_on_pending_checks_only_so_long(
    canopy_env: CanopyEnv,
    observed: sqlite3.Connection,
    reviewer: str,
    first_seen: str,
    wait: int,
    rows: tuple[Phase, ...],
) -> None:
    """A queue of builds holds a trusted reviewer's feedback `policy.feedback_ci_wait_minutes` from when it was seen."""
    canopy_env.configure(
        canopy_env.user_file,
        {"trust": {"trusted_reviewers": ["octocat"]}, "policy": {"feedback_ci_wait_minutes": wait}},
    )
    unit(canopy_env, observed)
    observe_pr(observed)
    check(observed, status="queued", conclusion=None)
    number = review(observed, reviewer, "changes_requested", body="Rename it.")
    observed.execute("UPDATE item_numbers SET numbered_at = ? WHERE number = ?", (first_seen, number))
    observed.commit()
    [unit_row] = [d for d in derived(canopy_env) if d.repo == "repo"]
    assert unit_row.phases == rows


def recorded(conn: sqlite3.Connection, tick_id: int, *derived: phases.Derived) -> None:
    """Record `derived` as tick `tick_id`'s derivation."""
    phases.record(conn, tick_id, derived)


@pytest.mark.parametrize(
    ("phase", "actions", "verdict"),
    [
        ("ci_red", ["dispatch:resume"], "agrees"),
        ("ci_red", ["wait", "attention:attempt_limit"], "agrees"),
        ("ci_running", ["wait"], "disagrees"),
        ("ci_red", ["attention:needs_reviewer"], "disagrees"),
        ("ci_red", ["attention:crashed"], "disagrees"),
    ],
    ids=["resume", "wait-at-limit", "other-phase", "other-action", "harness-item-only"],
)
def test_a_ticket_agrees_when_the_overseer_set_a_row_that_held_and_decided_what_it_allows(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    phase: str,
    actions: Iterable[str],
    verdict: str,
) -> None:
    unit(canopy_env, conn)
    with in_tick(conn) as tick_id:
        recorded(
            conn,
            tick_id,
            phases.Derived(KEY, None, (), candidate=True, closed=False),
            phases.Derived(KEY, "repo", (phases.Phase.CI_RED, phases.Phase.CONFLICTED)),
        )
        db.set_unit(conn, KEY, str(canopy_env.root), "repo", phase=phase)
        for action in actions:
            db.record_decision(conn, tick_id, KEY, action, "because")
        phases.record_overseer(conn, tick_id)
    [compared] = phases.compare(conn, tick_id)
    assert compared.verdict == verdict, compared.why


@pytest.mark.parametrize(
    ("decided", "verdict"),
    [
        ([("wait", Decider.OVERSEER), ("attention:needs_reviewer", Decider.HARNESS)], "agrees"),
        ([("wait", Decider.OVERSEER)], "disagrees"),
        ([("attention:needs_reviewer", Decider.OVERSEER)], "agrees"),
    ],
    ids=["wait-on-the-harnesss-item", "wait-alone", "the-item-an-older-overseer-recorded"],
)
def test_a_wait_agrees_where_the_harness_raised_the_item_the_row_names(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    decided: Iterable[tuple[str, Decider]],
    verdict: str,
) -> None:
    # The harness raises `green_unreviewed`'s item from its cause (DESIGN §37), and the overseer waits on it.
    unit(canopy_env, conn)
    with in_tick(conn) as tick_id:
        recorded(
            conn,
            tick_id,
            phases.Derived(KEY, None, (), candidate=True, closed=False),
            phases.Derived(KEY, "repo", (phases.Phase.GREEN_UNREVIEWED,)),
        )
        db.set_unit(conn, KEY, str(canopy_env.root), "repo", phase=phases.Phase.GREEN_UNREVIEWED)
        for action, by in decided:
            db.record_decision(conn, tick_id, KEY, action, "because", decider=by)
        phases.record_overseer(conn, tick_id)
    [compared] = phases.compare(conn, tick_id)
    assert compared.verdict == verdict, compared.why


@pytest.mark.parametrize(
    ("action", "verdict"),
    [("dispatch:implement", "agrees"), ("dispatch:plan", "agrees"), ("wait", "disagrees")],
)
def test_a_ready_ticket_the_overseer_dispatched_agrees_though_it_left_it_running(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    action: str,
    verdict: str,
) -> None:
    seen(conn, canopy_env)
    with in_tick(conn) as tick_id:
        recorded(conn, tick_id, phases.Derived(KEY, None, (phases.Phase.READY,), candidate=True, closed=False))
        db.record_decision(conn, tick_id, KEY, action, "because")
        db.set_ticket(conn, KEY, str(canopy_env.root), phase=phases.Phase.RUNNING)
        phases.record_overseer(conn, tick_id)
    [compared] = phases.compare(conn, tick_id)
    assert compared.verdict == verdict, compared.why


@pytest.mark.parametrize(
    ("action", "verdict"),
    [("wait", "agrees"), ("dispatch:plan", "agrees"), ("dispatch:implement", "agrees"), ("done", "disagrees")],
)
def test_a_blocked_ticket_may_wait_be_stacked_or_be_planned(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    action: str,
    verdict: str,
) -> None:
    """A plan does not wait on the blocker: the operator ruled the overseer's plans of blocked tickets right (M38)."""
    seen(conn, canopy_env)
    with in_tick(conn) as tick_id:
        recorded(conn, tick_id, phases.Derived(KEY, None, (phases.Phase.BLOCKED,), candidate=True, closed=False))
        db.record_decision(conn, tick_id, KEY, action, "because")
        db.set_ticket(conn, KEY, str(canopy_env.root), phase=phases.MOVES_TO.get(action, phases.Phase.BLOCKED))
        phases.record_overseer(conn, tick_id)
    [compared] = phases.compare(conn, tick_id)
    assert compared.verdict == verdict, compared.why


@pytest.mark.parametrize(
    ("left", "action", "mismatch"),
    [
        (phases.Phase.CI_RED, "dispatch:resume", None),
        (phases.Phase.CI_RUNNING, "wait", "phase"),
        (phases.Phase.CI_RED, "done", "action"),
        (phases.Phase.CI_RUNNING, "done", "both"),
    ],
    ids=["agrees", "the-phase-alone", "the-decision", "both"],
)
def test_a_disagreement_says_whether_it_is_about_the_phase_the_decision_or_both(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    left: phases.Phase,
    action: str,
    mismatch: str | None,
) -> None:
    """A subject left at a phase no row held for has its decision held to what the rows that did hold allow."""
    unit(canopy_env, conn)
    with in_tick(conn) as tick_id:
        recorded(
            conn,
            tick_id,
            phases.Derived(KEY, None, (), candidate=True, closed=False),
            phases.Derived(KEY, "repo", (phases.Phase.CI_RED,)),
        )
        db.set_unit(conn, KEY, str(canopy_env.root), "repo", phase=left)
        db.record_decision(conn, tick_id, KEY, action, "because")
        phases.record_overseer(conn, tick_id)
    [compared] = phases.compare(conn, tick_id)
    assert compared.mismatch == mismatch, compared.why
    assert compared.verdict == ("agrees" if mismatch is None else "disagrees")
    # A disagreement gives what was decided and what the row that held allows as lists, whatever its words name.
    if mismatch is None:
        assert (compared.decided, compared.allowed) == ((), ())
    else:
        assert (compared.decided, compared.allowed) == ((action,), tuple(sorted(phases.ALLOWS[phases.Phase.CI_RED])))
    # And the phase it left the subject at, where no row held for it.
    assert compared.left == (() if mismatch in {None, "action"} else (str(left),))


def changes_requested(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    *decided: tuple[str, bool],
    dry_run: bool = False,
) -> int:
    """A tick that closed `ok` with KEY's unit at `changes_requested`, the overseer recording `decided`.

    Each of `decided` is an action and whether it is an item the overseer keeps.

    Returns:
        The tick's id.
    """
    with in_tick(conn, dry_run=dry_run) as tick_id:
        recorded(
            conn,
            tick_id,
            phases.Derived(KEY, None, (), candidate=True, closed=False),
            phases.Derived(KEY, "repo", (phases.Phase.CHANGES_REQUESTED,)),
        )
        db.set_unit(conn, KEY, str(canopy_env.root), "repo", phase=phases.Phase.CHANGES_REQUESTED)
        for action, kept in decided:
            db.record_decision(conn, tick_id, KEY, action, "because", kept=kept)
        phases.record_overseer(conn, tick_id)
        db.finish_tick(conn, tick_id, TickStatus.OK, "test")
    return tick_id


def verdict_of(conn: sqlite3.Connection, tick_id: int) -> str:
    """How KEY, the one ticket tick `tick_id` derived, compared."""
    [compared] = phases.compare(conn, tick_id)
    return compared.verdict


def test_a_wait_agrees_while_an_item_the_overseer_keeps_stands(canopy_env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """It records the item once, a `wait` beside it, and only a `wait` in the ticks after, until it acts."""
    unit(canopy_env, conn)
    kept = changes_requested(canopy_env, conn, ("attention:needs_author", True), ("wait", False))
    waited = changes_requested(canopy_env, conn, ("wait", False))
    # A dry run's `resume` starts nothing, so the item stands through it.
    changes_requested(canopy_env, conn, ("dispatch:resume", False), dry_run=True)
    still = changes_requested(canopy_env, conn, ("wait", False))
    resumed = changes_requested(canopy_env, conn, ("dispatch:resume", False))
    after = changes_requested(canopy_env, conn, ("wait", False))
    assert [verdict_of(conn, t) for t in (kept, waited, still, resumed)] == ["agrees"] * 4
    # The `resume` took the item as ended, so a `wait` after it is held to the row again.
    assert verdict_of(conn, after) == "disagrees"


def test_a_wait_disagrees_with_no_item_kept_or_one_only_a_dry_run_recorded(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
) -> None:
    """A dry run's record holds nothing in the live ticks after it (D036)."""
    unit(canopy_env, conn)
    assert verdict_of(conn, changes_requested(canopy_env, conn, ("wait", False))) == "disagrees"
    changes_requested(canopy_env, conn, ("attention:needs_author", True), dry_run=True)
    assert verdict_of(conn, changes_requested(canopy_env, conn, ("wait", False))) == "disagrees"


def test_a_closed_ticket_agrees_when_marked_done_and_a_stale_one_is_counted_apart(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
) -> None:
    with in_tick(conn) as tick_id:
        recorded(
            conn,
            tick_id,
            phases.Derived("PROJ-1", None, candidate=False, closed=True),
            phases.Derived("PROJ-2", None, stale="PROJ-2 never observed"),
            phases.Derived("PROJ-3", None, (phases.Phase.READY,), candidate=True, closed=False),
        )
        db.record_decision(conn, tick_id, "PROJ-1", "done", "closed")
        db.record_decision(conn, tick_id, "PROJ-2", "wait", "why not")
        db.record_decision(conn, tick_id, "PROJ-3", "wait", "no capacity")
        phases.record_overseer(conn, tick_id)
    assert [(c.ticket_key, c.verdict) for c in phases.compare(conn, tick_id)] == [
        ("PROJ-1", "agrees"),
        ("PROJ-2", "stale"),
        ("PROJ-3", "disagrees"),
    ]
    counts = phases.tally(conn, tick_id)
    assert phases.describe(counts) == "derived 1 agree, 1 disagree, 1 stale"
    assert phases.describe(Counter()) == ""


def test_an_open_ticket_no_candidate_is_compared_only_when_the_overseer_decided_it(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
) -> None:
    # One left out of the block (`let_go`) is decided by no one, so it neither agrees nor disagrees.
    with in_tick(conn) as tick_id:
        recorded(
            conn,
            tick_id,
            phases.Derived("PROJ-1", None, candidate=False, closed=False),
            phases.Derived("PROJ-2", None, candidate=False, closed=False),
        )
        db.record_decision(conn, tick_id, "PROJ-2", "skip", "not_labeled")
        phases.record_overseer(conn, tick_id)
    assert [(c.ticket_key, c.verdict) for c in phases.compare(conn, tick_id)] == [("PROJ-2", "agrees")]


def test_a_tick_derives_in_shadow_and_records_the_phase_its_overseer_left(
    scenario: Scenario,
    connector_state: Path,
) -> None:
    scenario.configures(
        "private",
        connect={
            "sources": {
                "jira": {"kind": "tracker", "cmd": "connector jira", "timeout_minutes": 1},
                "github": {"kind": "vcs", "cmd": "connector github", "timeout_minutes": 1},
            },
        },
    )
    scenario.seen("PROJ-1", "PROJ-2")
    labeled = [{"name": LABEL}, {"name": "needs-human", "added_at": "2026-10-18T09:00:00Z"}]
    lines = [
        {"kind": "ticket", "key": "PROJ-1", "title": "One", "state": "open", "labels": labeled},
        {"kind": "ticket", "key": "PROJ-2", "title": "Two", "state": "open", "labels": [{"name": LABEL}]},
    ]
    connector_state.write_text(json.dumps({"jira": {"lines": lines, "query": ["PROJ-1", "PROJ-2"]}}))
    ticked = scenario.tick(
        sets_phase("PROJ-1", Phase.NEEDS_HUMAN),
        decides("PROJ-1", "wait", "waits on a human"),
        sets_phase("PROJ-2", Phase.NEEDS_HUMAN),
        decides("PROJ-2", "wait", "waits on a human"),
    )
    tick_id = ticked.tick.id
    rows = records.fetch_all(
        scenario.conn,
        records.Derivation,
        sql.frag("SELECT * FROM derivations ORDER BY ticket_key"),
    )
    assert [(r.ticket_key, json.loads(r.phases), r.overseer_phase) for r in rows] == [
        ("PROJ-1", ["ready", "needs_human"], "needs_human"),
        ("PROJ-2", ["ready"], "needs_human"),
    ]
    assert {(c.ticket_key, c.verdict) for c in phases.compare(scenario.conn, tick_id)} == {
        ("PROJ-1", "agrees"),
        ("PROJ-2", "disagrees"),
    }
    # In shadow: the derivation decides nothing. The query the source read is the harness's to record (DESIGN §6).
    assert [d.action for d in db.decisions_for_tick(scenario.conn, tick_id)] == ["queried", "wait", "wait"]
