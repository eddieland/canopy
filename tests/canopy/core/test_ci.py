"""What CI did on the PRs canopy observed (DESIGN §11): the CI page's report, over a journal of check runs by hand."""

import fnmatch
import json
import sqlite3
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Final
from unittest import mock

import pytest

from canopy.core import ci, db, records, spend, workspace
from canopy.core.vocab import CheckConclusion, ResumeReason, RunKind, RunStatus
from canopy.core.workspace import CheckRole, CheckRules
from tests.canopy.helpers import check_ran, earlier, in_zone, kicked, worker_ran
from tests.conftest import Journals

NOW: Final = datetime(2026, 10, 8, 12, tzinfo=UTC)
PR_1: Final = "https://github.com/acme/web/pull/1"
PR_2: Final = "https://github.com/acme/web/pull/2"
PR_3: Final = "https://github.com/acme/web/pull/3"


S, F, E, T, X, C, K, N = (
    CheckConclusion.SUCCESS,
    CheckConclusion.FAILURE,
    CheckConclusion.ERROR,
    CheckConclusion.TIMED_OUT,
    CheckConclusion.STARTUP_FAILURE,
    CheckConclusion.CANCELLED,
    CheckConclusion.SKIPPED,
    CheckConclusion.NEUTRAL,
)


def no_roles(repo: str | None) -> CheckRules:
    """A map that gives no check a role, so every check is CI."""
    return CheckRules()


def journal_of_checks(conn: sqlite3.Connection) -> None:
    """Two PRs' check runs over the week, and one before it."""
    # Before the window: its head is not the window's, though the run after it on a new head is.
    check_ran(conn, PR_1, "a0", "unit", F, earlier(NOW, 9))
    # PR 1's first head in the window: `unit` red, then rerun green at the same head; `lint` green.
    check_ran(conn, PR_1, "a1", "unit", F, earlier(NOW, 3))
    check_ran(conn, PR_1, "a1", "lint", S, earlier(NOW, 3))
    check_ran(conn, PR_1, "a1", "unit", S, earlier(NOW, 3, -1))
    # Its next head: green first time, a skipped preview counting as neither.
    check_ran(conn, PR_1, "a2", "unit", S, earlier(NOW, 2))
    check_ran(conn, PR_1, "a2", "lint", S, earlier(NOW, 2))
    check_ran(conn, PR_1, "a2", "preview", K, earlier(NOW, 2))
    # PR 2: errors and a timeout, and a head of nothing but neither.
    check_ran(conn, PR_2, "b1", "e2e", E, earlier(NOW, 1))
    check_ran(conn, PR_2, "b1", "build", T, earlier(NOW, 1))
    check_ran(conn, PR_2, "b1", "deploy", X, earlier(NOW, 1))
    check_ran(conn, PR_2, "b1", "docs", F, earlier(NOW, 1))
    check_ran(conn, PR_2, "b1", "lint", C, earlier(NOW, 1))
    check_ran(conn, PR_2, "b2", "e2e", F, earlier(NOW, 0, 2))
    check_ran(conn, PR_2, "b2", "build", S, earlier(NOW, 0, 2))
    check_ran(conn, PR_2, "b3", "lint", N, earlier(NOW, 0, 1))


def test_checks_are_the_worst_first_with_how_often_a_new_head_fixed_them(tmp_path: Path, journals: Journals) -> None:
    """Each check counts its red and green runs, and how often the next run on a new head of its PR passed."""
    conn = journals.open(tmp_path / "canopy.db")
    journal_of_checks(conn)
    found = ci.report(conn, NOW, 7, no_roles)
    assert [(c.name, c.runs, c.red, c.green, c.followed, c.passed) for c in found.checks] == [
        # The most red runs first, then the highest share of red among red and green.
        ("e2e", 2, 2, 0, 1, 0),
        ("deploy", 1, 1, 0, 0, 0),
        ("docs", 1, 1, 0, 0, 0),
        ("build", 2, 1, 1, 1, 1),
        # A rerun at the same head is no new head: `unit`'s red run is followed by a2's green.
        ("unit", 3, 1, 2, 1, 1),
        # Cancelled, skipped, and neutral runs count as neither red nor green.
        ("lint", 4, 0, 2, 0, 0),
        ("preview", 1, 0, 0, 0, 0),
    ]


def test_a_head_is_green_first_time_when_no_checks_first_run_was_red(tmp_path: Path, journals: Journals) -> None:
    """A head counts by the first run of each check on it, and a head of nothing but neither counts not at all."""
    conn = journals.open(tmp_path / "canopy.db")
    journal_of_checks(conn)
    found = ci.report(conn, NOW, 7, no_roles)
    # a1 red first (its rerun passed), a2 green, b1 and b2 red, b3 neither; a0 before the window.
    assert (found.heads, found.green_first) == (4, 1)


def test_a_rerun_on_a_head_its_check_was_red_on_is_counted_with_whether_it_passed(
    tmp_path: Path,
    journals: Journals,
) -> None:
    """A run after a red one of its check on the same head is a rerun; one after a green run, or on a new head, not."""
    conn = journals.open(tmp_path / "canopy.db")
    check_ran(conn, PR_1, "h1", "e2e", F, earlier(NOW, 3))
    check_ran(conn, PR_1, "h1", "unit", S, earlier(NOW, 3))
    check_ran(conn, PR_1, "h1", "e2e", F, earlier(NOW, 3, -1))
    check_ran(conn, PR_1, "h1", "unit", S, earlier(NOW, 3, -1))
    check_ran(conn, PR_1, "h1", "e2e", S, earlier(NOW, 3, -2))
    check_ran(conn, PR_1, "h2", "e2e", S, earlier(NOW, 2))
    # Red before the window, rerun green in it: the rerun counts, the red run before it does not.
    check_ran(conn, PR_2, "b1", "unit", F, earlier(NOW, 9))
    check_ran(conn, PR_2, "b1", "unit", S, earlier(NOW, 1))
    found = ci.report(conn, NOW, 7, no_roles)
    assert [(c.name, c.runs, c.reruns, c.reruns_green) for c in found.checks] == [("e2e", 4, 2, 1), ("unit", 3, 1, 1)]


def test_a_red_runs_next_run_on_a_new_head_is_its_checks_first_on_any_other_head(
    tmp_path: Path,
    journals: Journals,
) -> None:
    """Every red run of a check waits for its next run on another head, whatever that run's conclusion."""
    conn = journals.open(tmp_path / "canopy.db")
    # Red, and red again on a rerun: both are followed by h2's cancelled run, which passed neither.
    check_ran(conn, PR_1, "h1", "e2e", F, earlier(NOW, 3))
    check_ran(conn, PR_1, "h1", "e2e", F, earlier(NOW, 3, -1))
    check_ran(conn, PR_1, "h2", "e2e", C, earlier(NOW, 2))
    # Red after a cancelled run on its head, which is no rerun, then green on the next head.
    check_ran(conn, PR_1, "h2", "e2e", F, earlier(NOW, 2, -1))
    check_ran(conn, PR_1, "h3", "e2e", S, earlier(NOW, 1))
    # A rerun on h1, red again, which no run followed.
    check_ran(conn, PR_1, "h1", "e2e", F, earlier(NOW, 0, 2))
    found = ci.report(conn, NOW, 7, no_roles)
    assert [(c.runs, c.red, c.green, c.followed, c.passed, c.reruns, c.reruns_green) for c in found.checks] == [
        (6, 4, 1, 3, 1, 2, 0),
    ]


def test_runs_observed_at_once_are_in_the_order_of_their_ids(tmp_path: Path, journals: Journals) -> None:
    """Two runs a source observed at the same time are told apart by their ids, the lower first, not as written."""
    conn = journals.open(tmp_path / "canopy.db")
    for run_id, conclusion in ((7, F), (3, S)):
        records.insert(
            records.ObservedCheckRun,
            pr_url=PR_1,
            run_id=run_id,
            name="unit",
            head_sha="h1",
            conclusion=conclusion,
            observed_at=earlier(NOW, 1),
        ).run(conn)
    found = ci.report(conn, NOW, 7, no_roles)
    # Green first, then red: the head was green first time, and the red run is no rerun.
    assert (found.heads, found.green_first) == (1, 1)
    assert [(c.red, c.green, c.reruns) for c in found.checks] == [(1, 1, 0)]
    assert [(p.red_at, p.green_at) for p in found.pull_requests] == [(earlier(NOW, 1), None)]


def test_a_prs_runs_read_out_of_order_are_walked_in_order() -> None:
    """A PR's runs the grouped read gives back out of order are sorted by when each was observed, then its key."""
    # SQLite gives them back in order today, so the read is built by hand, in the order of its rows.
    pr_read = ci._PrRead  # noqa: SLF001  (one PR's read, as `_check_runs` gives it)
    walk = ci._PrRuns.of  # noqa: SLF001  (what the report makes of one PR's read)
    runs = [  # observed, key, name, head, conclusion: in the order the walk needs
        (earlier(NOW, 3), 1, "unit", "h1", F),
        (earlier(NOW, 3), 2, "lint", "h1", S),
        (earlier(NOW, 2), 3, "unit", "h1", F),
        (earlier(NOW, 1), 4, "unit", "h2", S),
    ]

    def read(order: Iterable[int]) -> ci._PrRead:
        picked = [runs[i] for i in order]
        return pr_read(
            pr_url=PR_1,
            names=json.dumps([r[2] for r in picked]),
            heads=json.dumps([r[3] for r in picked]),
            conclusions=json.dumps([str(r[4]) for r in picked]),
            observed=json.dumps([r[0] for r in picked]),
            keys=json.dumps([r[1] for r in picked]),
        )

    assert walk(read([3, 1, 0, 2]), ()) == walk(read([0, 1, 2, 3]), ())
    walked = walk(read([2, 0, 3, 1]), ())
    assert list(walked.observed) == [r[0] for r in runs]
    assert walked.reruns == {2}  # the second red `unit` on h1


@pytest.mark.parametrize("role", [CheckRole.HUMAN, CheckRole.MERGE, CheckRole.IGNORE, CheckRole.ROLLUP])
def test_a_check_its_repository_says_is_not_ci_counts_no_run(
    role: CheckRole,
    tmp_path: Path,
    journals: Journals,
) -> None:
    """PR 2's `deploy`, given a role in its unit's repository's map, is in no count; PR 1, with no unit, keeps its."""
    conn = journals.open(tmp_path / "canopy.db")
    journal_of_checks(conn)
    db.touch_ticket(conn, "PROJ-2", "/ws")
    records.insert(records.TicketUnit, ticket_key="PROJ-2", repo="web", pr_url=PR_2).run(conn)
    roles = {"web": CheckRules(roles={"dep*": role, "unit": CheckRole.IGNORE})}
    found = ci.report(conn, NOW, 7, lambda repo: roles.get(repo or "", CheckRules()))
    assert [(c.name, c.red) for c in found.checks] == [
        ("e2e", 2),
        ("docs", 1),
        ("build", 1),
        ("unit", 1),
        ("lint", 0),
        ("preview", 0),
    ]
    assert found.series == ["e2e", "build", "docs", "unit"]
    assert [list(d.red) for d in found.per_day[-3:]] == [[0, 0, 0, 0], [1, 1, 1, 0], [1, 0, 0, 0]]


def test_a_check_that_is_not_ci_is_in_no_spell_fix_or_kick(tmp_path: Path, journals: Journals) -> None:
    """A sign-off red on every head neither keeps its PR red nor is a check a fix or a kick found red."""
    conn = journals.open(tmp_path / "canopy.db")
    run = worker_ran(conn, RunKind.IMPLEMENT, earlier(NOW, 4), prs={"web": PR_1})
    records.insert(records.TicketUnit, ticket_key="PROJ-1", repo="web", pr_url=PR_1).run(conn)
    check_ran(conn, PR_1, "h1", "sign-off", F, earlier(NOW, 3))
    check_ran(conn, PR_1, "h1", "e2e", F, earlier(NOW, 3))
    fix = worker_ran(conn, RunKind.RESUME, earlier(NOW, 2, 2), prs={"web": PR_1}, reasons=(ResumeReason.CI,))
    kicked(conn, run, "h1", "h2", earlier(NOW, 2, 1))
    check_ran(conn, PR_1, "h2", "sign-off", F, earlier(NOW, 2))
    check_ran(conn, PR_1, "h2", "e2e", S, earlier(NOW, 2))
    roles = {"web": CheckRules(roles={"sign-off": CheckRole.HUMAN})}
    found = ci.report(conn, NOW, 7, lambda repo: roles.get(repo or "", CheckRules()))
    assert [(p.red_at, p.green_at) for p in found.pull_requests] == [(earlier(NOW, 3), earlier(NOW, 2))]
    assert [(f.run_id, [(c.name, c.next) for c in f.checks]) for f in found.fixes] == [(fix, [("e2e", "green")])]
    assert [(list(k.red_before), list(k.still_red)) for k in found.kicks] == [(["e2e"], [])]


def test_a_check_is_matched_against_its_repositorys_patterns_once_a_read(tmp_path: Path, journals: Journals) -> None:
    """A report tests a check's name on every run of it, so `not_ci` matches each name only the first time in a read."""
    conn = journals.open(tmp_path / "canopy.db")
    db.touch_ticket(conn, "PROJ-1", "/ws")
    db.touch_ticket(conn, "PROJ-2", "/ws")
    records.insert(records.TicketUnit, ticket_key="PROJ-1", repo="web", pr_url=PR_1).run(conn)
    records.insert(records.TicketUnit, ticket_key="PROJ-2", repo="web", pr_url=PR_2).run(conn)
    rules = CheckRules(roles={"review/*": CheckRole.HUMAN, "deploy *": CheckRole.MERGE})

    def glob(pattern: str, name: str) -> bool:
        # The names hold no `[` or `\`, so `fnmatch` matches them as the rules' own matcher does.
        return fnmatch.fnmatchcase(name, pattern)

    with mock.patch.object(workspace, "_glob_matches", autospec=True, side_effect=glob) as matches:
        skip = ci.not_ci(conn, lambda _repo: rules, [PR_1, PR_2])
        # Both PRs' repository is `web`, so a name tested on either is matched once.
        assert ["review/owners" in skip[pr] for pr in (PR_1, PR_2, PR_1)] == [True] * 3
        assert ["build" in skip[pr] for pr in (PR_2, PR_1, PR_2)] == [False] * 3
    assert sorted(c.args for c in matches.call_args_list) == [
        ("deploy *", "build"),
        ("deploy *", "review/owners"),
        ("review/*", "build"),
        ("review/*", "review/owners"),
    ]


def test_a_commit_status_counts_as_its_runs_and_one_still_running_not_at_all(
    tmp_path: Path,
    journals: Journals,
) -> None:
    """A CI that reports by commit status, as Jenkins does, is counted beside check runs, by the runs canopy kept."""
    conn = journals.open(tmp_path / "canopy.db")
    check_ran(conn, PR_1, "h1", "lint", S, earlier(NOW, 3))
    for head, conclusion, at in (
        ("h1", F, earlier(NOW, 3)),
        ("h1", S, earlier(NOW, 3, -1)),
        ("h2", F, earlier(NOW, 2)),
        ("h3", None, earlier(NOW, 1)),
    ):
        records.insert(
            records.ObservedStatusRun,
            pr_url=PR_1,
            name="jenkins",
            head_sha=head,
            conclusion=conclusion,
            observed_at=at,
        ).run(conn)
    found = ci.report(conn, NOW, 7, no_roles)
    assert [(c.name, c.runs, c.red, c.green, c.reruns, c.reruns_green) for c in found.checks] == [
        ("jenkins", 3, 2, 1, 1, 1),
        ("lint", 1, 0, 1, 0, 0),
    ]
    assert (found.heads, found.green_first) == (2, 0), "h3's status is still running: no head checked yet"


def test_each_day_counts_the_heads_first_checked_on_it(tmp_path: Path, journals: Journals) -> None:
    """A head counts on the day its first check run was observed, green first time or not, as the window counts it."""
    conn = journals.open(tmp_path / "canopy.db")
    journal_of_checks(conn)
    found = ci.report(conn, NOW, 7, no_roles)
    assert [(d.day, d.heads, d.green_first) for d in found.per_day] == [
        ("2026-10-02", 0, 0),
        ("2026-10-03", 0, 0),
        ("2026-10-04", 0, 0),
        ("2026-10-05", 1, 0),
        ("2026-10-06", 1, 1),
        ("2026-10-07", 1, 0),
        # b2 red, b3 nothing but neither, so not a head the page counts.
        ("2026-10-08", 1, 0),
    ]
    assert sum(d.heads for d in found.per_day) == found.heads


def test_a_prs_time_to_green_runs_from_its_first_red_run_to_its_first_green_head(
    tmp_path: Path,
    journals: Journals,
) -> None:
    """Each PR observed in the window, the still red first, with its first red run and the green head after it."""
    conn = journals.open(tmp_path / "canopy.db")
    # Named by a run before the window, so its ticket is still known.
    worker_ran(conn, RunKind.IMPLEMENT, earlier(NOW, 9), prs={"web": PR_1})
    # PR 1 went red on h1, stayed red on h2, and went green two heads later, when its last check passed.
    check_ran(conn, PR_1, "h1", "unit", S, earlier(NOW, 3, 1))
    check_ran(conn, PR_1, "h1", "e2e", F, earlier(NOW, 3))
    fix = worker_ran(conn, RunKind.RESUME, earlier(NOW, 2, 1), prs={"web": PR_1}, reasons=(ResumeReason.CI,))
    check_ran(conn, PR_1, "h2", "e2e", F, earlier(NOW, 2))
    check_ran(conn, PR_1, "h3", "e2e", S, earlier(NOW, 1))
    check_ran(conn, PR_1, "h3", "preview", K, earlier(NOW, 1, -1))
    check_ran(conn, PR_1, "h3", "unit", S, earlier(NOW, 1, -2))
    # PR 2 was never red.
    check_ran(conn, PR_2, "b1", "unit", S, earlier(NOW, 2))
    # PR 3 is still red: a cancelled rerun clears nothing.
    check_ran(conn, PR_3, "c1", "e2e", F, earlier(NOW, 1))
    check_ran(conn, PR_3, "c1", "e2e", C, earlier(NOW, 1, -1))
    stuck = worker_ran(
        conn,
        RunKind.RESUME,
        earlier(NOW, 0, 2),
        key="PROJ-3",
        prs={"web": PR_3},
        reasons=(ResumeReason.CI,),
    )
    found = ci.report(conn, NOW, 7, no_roles)
    assert [(p.url, p.ticket, p.red_at, p.green_at, p.to_green) for p in found.pull_requests] == [
        (PR_3, "PROJ-3", earlier(NOW, 1), None, None),
        (PR_1, "PROJ-1", earlier(NOW, 3), earlier(NOW, 1, -2), timedelta(days=2, hours=2)),
        (PR_2, None, None, None, None),
    ]
    assert found.median_to_green == timedelta(days=2, hours=2)
    assert {f.run_id: f.to_green for f in found.fixes} == {stuck: None, fix: timedelta(days=2, hours=2)}


def test_a_pr_red_again_after_green_is_in_a_new_spell_of_red(tmp_path: Path, journals: Journals) -> None:
    """A PR's row is its latest spell of red, and a fix's span is the spell it started in, not the PR's first."""
    conn = journals.open(tmp_path / "canopy.db")
    worker_ran(conn, RunKind.IMPLEMENT, earlier(NOW, 9), prs={"web": PR_1})
    check_ran(conn, PR_1, "h1", "e2e", F, earlier(NOW, 5))
    first = worker_ran(conn, RunKind.RESUME, earlier(NOW, 5, -1), prs={"web": PR_1}, reasons=(ResumeReason.CI,))
    check_ran(conn, PR_1, "h2", "e2e", S, earlier(NOW, 4))
    # Red again on a later head, which a second fix has not turned green.
    check_ran(conn, PR_1, "h3", "e2e", F, earlier(NOW, 2))
    second = worker_ran(conn, RunKind.RESUME, earlier(NOW, 2, -1), prs={"web": PR_1}, reasons=(ResumeReason.CI,))
    # A rerun at the old green head is no new spell: it is behind the head that ended the first.
    check_ran(conn, PR_1, "h1", "e2e", F, earlier(NOW, 1))
    found = ci.report(conn, NOW, 7, no_roles)
    assert [(p.red_at, p.green_at) for p in found.pull_requests] == [(earlier(NOW, 2), None)]
    assert found.median_to_green is None
    assert {f.run_id: f.to_green for f in found.fixes} == {first: timedelta(days=1), second: None}


def test_a_red_head_rerun_green_is_its_prs_green_head(tmp_path: Path, journals: Journals) -> None:
    """A PR whose red check passed on a rerun went green on that head, with no new commit."""
    conn = journals.open(tmp_path / "canopy.db")
    check_ran(conn, PR_1, "h1", "e2e", F, earlier(NOW, 1))
    check_ran(conn, PR_1, "h1", "e2e", S, earlier(NOW, 1, -3))
    check_ran(conn, PR_2, "b1", "e2e", F, earlier(NOW, 2))
    check_ran(conn, PR_2, "b2", "e2e", S, earlier(NOW, 2, -5))
    found = ci.report(conn, NOW, 7, no_roles)
    assert [(p.url, p.to_green) for p in found.pull_requests] == [
        (PR_2, timedelta(hours=5)),
        (PR_1, timedelta(hours=3)),
    ]
    assert found.median_to_green == timedelta(hours=4)


def test_red_runs_by_day_name_the_top_checks_and_sum_the_rest(tmp_path: Path, journals: Journals) -> None:
    """The chart's series are the most often red checks, then the rest as one; each day counts its red runs."""
    conn = journals.open(tmp_path / "canopy.db")
    journal_of_checks(conn)
    found = ci.report(conn, NOW, 7, no_roles)
    assert found.series == ["e2e", "build", "deploy", "docs", None]
    assert [(d.day, list(d.red)) for d in found.per_day] == [
        ("2026-10-02", [0, 0, 0, 0, 0]),
        ("2026-10-03", [0, 0, 0, 0, 0]),
        ("2026-10-04", [0, 0, 0, 0, 0]),
        ("2026-10-05", [0, 0, 0, 0, 1]),
        ("2026-10-06", [0, 0, 0, 0, 0]),
        ("2026-10-07", [1, 1, 1, 1, 0]),
        ("2026-10-08", [1, 0, 0, 0, 0]),
    ]


def test_a_check_is_red_on_the_local_day_it_was_observed(tmp_path: Path, journals: Journals) -> None:
    """A run observed at 02:00 UTC is the evening before in New York, and counts on that day."""
    conn = journals.open(tmp_path / "canopy.db")
    check_ran(conn, PR_1, "a1", "unit", F, "2026-10-08T02:00:00.000Z")
    with in_zone("America/New_York"):
        found = ci.report(conn, NOW, 2, no_roles)
    assert [(d.day, list(d.red)) for d in found.per_day] == [("2026-10-07", [1]), ("2026-10-08", [0])]


def test_a_fix_says_whether_each_check_it_found_red_passed_on_the_next_head(tmp_path: Path, journals: Journals) -> None:
    """A `resume` for `ci` and a retired `fix-ci` are fixes; each red check is judged by its run on the next head."""
    conn = journals.open(tmp_path / "canopy.db")
    worker_ran(conn, RunKind.IMPLEMENT, earlier(NOW, 3, 1), prs={"web": PR_1})
    check_ran(conn, PR_1, "a1", "unit", F, earlier(NOW, 3))
    check_ran(conn, PR_1, "a1", "lint", F, earlier(NOW, 3))
    check_ran(conn, PR_1, "a1", "e2e", F, earlier(NOW, 3))
    check_ran(conn, PR_1, "a1", "build", S, earlier(NOW, 3))
    # The rerun the operator asked for: `e2e` is red again at the head the fix starts on.
    check_ran(conn, PR_1, "a1", "lint", S, earlier(NOW, 3, -1))
    fix = worker_ran(
        conn,
        RunKind.RESUME,
        earlier(NOW, 2, 1),
        prs={"web": PR_1},
        reasons=(ResumeReason.CI, ResumeReason.REVIEW),
        cost=0.5,
    )
    check_ran(conn, PR_1, "a2", "unit", S, earlier(NOW, 2))
    check_ran(conn, PR_1, "a2", "e2e", F, earlier(NOW, 2))
    # Retired, failed before it named a PR: its ticket's PR is the one it was sent for. No new head followed it.
    old = worker_ran(conn, RunKind.FIX_CI, earlier(NOW, 1), status=RunStatus.FAILED, cost=0.25)
    # A `resume` for review alone fixes no CI, and one before the window is outside it.
    worker_ran(conn, RunKind.RESUME, earlier(NOW, 1, 1), prs={"web": PR_1}, reasons=(ResumeReason.REVIEW,))
    worker_ran(conn, RunKind.RESUME, earlier(NOW, 9), prs={"web": PR_1}, reasons=(ResumeReason.CI,))
    found = ci.report(conn, NOW, 7, no_roles)
    assert [(f.run_id, f.kind, f.status, f.cost_usd) for f in found.fixes] == [
        (old, RunKind.FIX_CI, RunStatus.FAILED, 0.25),
        (fix, RunKind.RESUME, RunStatus.DONE, 0.5),
    ]
    assert [(c.pr_url, c.name, c.next) for c in found.fixes[1].checks] == [
        (PR_1, "unit", "green"),
        (PR_1, "e2e", "red"),
    ]
    assert [(c.name, c.next) for c in found.fixes[0].checks] == [("e2e", None)]


def test_a_kick_says_whether_its_check_came_back_red(tmp_path: Path, journals: Journals) -> None:
    """Each kick names its PR, its place in its head's chain, and the checks red before it that were red again."""
    conn = journals.open(tmp_path / "canopy.db")
    run = worker_ran(conn, RunKind.RESUME, earlier(NOW, 9), prs={"web": PR_1, "api": PR_2}, reasons=(ResumeReason.CI,))
    # Before the window, but the first of the chain the window's kicks continue.
    check_ran(conn, PR_1, "h0", "e2e", F, earlier(NOW, 9))
    kicked(conn, run, "h0", "h1", earlier(NOW, 9))
    check_ran(conn, PR_1, "h1", "e2e", F, earlier(NOW, 3))
    check_ran(conn, PR_1, "h1", "unit", S, earlier(NOW, 3))
    again = worker_ran(conn, RunKind.RESUME, earlier(NOW, 3, -1), prs={"web": PR_1}, reasons=(ResumeReason.CI,))
    kicked(conn, again, "h1", "h2", earlier(NOW, 3, -2))
    check_ran(conn, PR_1, "h2", "e2e", T, earlier(NOW, 3, -3))
    # A worker's push starts a new head of work, its chain empty; this kick has no run of its check yet.
    check_ran(conn, PR_1, "w1", "unit", F, earlier(NOW, 1))
    last = worker_ran(conn, RunKind.RESUME, earlier(NOW, 1, -1), prs={"web": PR_1}, reasons=(ResumeReason.CI,))
    kicked(conn, last, "w1", "w2", earlier(NOW, 1, -2))
    found = ci.report(conn, NOW, 7, no_roles)
    assert [(k.run_id, k.pr_url, k.kick, list(k.red_before), list(k.still_red), k.checked) for k in found.kicks] == [
        (last, PR_1, 1, ["unit"], [], False),
        (again, PR_1, 2, ["e2e"], ["e2e"], True),
    ]
    assert [(p.url, p.ticket, p.kicks, p.most, p.still_red) for p in found.kicked_prs] == [(PR_1, "PROJ-1", 2, 2, 1)]


def test_an_empty_window_lists_each_day_at_nothing(tmp_path: Path, journals: Journals) -> None:
    """A window with no check run has no heads, checks, or series, and each of its days."""
    conn = journals.open(tmp_path / "canopy.db")
    found = ci.report(conn, NOW, 3, no_roles)
    assert (found.heads, found.green_first, list(found.checks), list(found.series)) == (0, 0, [], [])
    assert [(d.day, list(d.red)) for d in found.per_day] == [
        ("2026-10-06", []),
        ("2026-10-07", []),
        ("2026-10-08", []),
    ]
    assert (list(found.fixes), list(found.kicks), list(found.kicked_prs)) == ([], [], [])
    assert (list(found.pull_requests), found.median_to_green) == ([], None)


def test_windows_read_together_are_each_as_read_alone(tmp_path: Path, journals: Journals) -> None:
    """Each window of several read at once, as the monthly report reads its months, is the report of it alone."""
    conn = journals.open(tmp_path / "canopy.db")
    journal_of_checks(conn)
    # A fix and a kick on PR 3, whose runs span the windows: each window reads the runs before and after its own.
    worker_ran(conn, RunKind.IMPLEMENT, earlier(NOW, 6), prs={"web": PR_3})
    check_ran(conn, PR_3, "c1", "unit", F, earlier(NOW, 6, -1))
    fix = worker_ran(conn, RunKind.RESUME, earlier(NOW, 4), prs={"web": PR_3}, reasons=(ResumeReason.CI,))
    kicked(conn, fix, "c1", "c2", earlier(NOW, 4, -1))
    check_ran(conn, PR_3, "c2", "unit", F, earlier(NOW, 2, 1))
    worker_ran(conn, RunKind.FIX_CI, earlier(NOW, 1), prs={"web": PR_3})
    check_ran(conn, PR_3, "c3", "unit", S, earlier(NOW, 0, 3))
    # Each of the last ten days, the fix-ci's among them, on which PR 3 had no check run but the fix's; then weeks.
    found = ci.report(conn, NOW, 10, no_roles)
    spans = [(db.parse_time(d.start), db.parse_time(d.start) + timedelta(days=1)) for d in found.per_day]
    spans += [spend.window(NOW, n) for n in (10, 7, 3)]
    assert ci.windows(conn, spans, no_roles) == [ci.between(conn, *span, no_roles) for span in spans]
    assert ci.windows(conn, [], no_roles) == []


def test_the_report_binds_no_parameter_for_each_pr_it_lists(tmp_path: Path, journals: Journals) -> None:
    """A statement takes only so many parameters, 32,766 as SQLite is built: a long window's PRs may be more."""
    conn = journals.open(tmp_path / "canopy.db")
    limit = 40
    prs = [f"https://github.com/acme/web/pull/{n}" for n in range(limit + 1)]
    for pr in prs:
        check_ran(conn, pr, "a1", "unit", F, earlier(NOW, 1))
    # Before the first read: a statement the connection has prepared already is not held to a later limit.
    conn.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, limit)
    assert {pr.url for pr in ci.report(conn, NOW, 7, no_roles).pull_requests} == set(prs)
