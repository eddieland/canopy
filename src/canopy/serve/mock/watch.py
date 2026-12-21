"""The mock journal's review watch (DESIGN §21, ROADMAP M77): the PRs it returned, as facts alone.

The mock operator's watch returns nine PRs. Dana's API PR 31 is asked of them and touches `billing/`, which they count
as risky; Sam, a new teammate they named, asked their team to review web PR 102; Lee's API PR 33 changes CI's workflows
in 900 lines, asked of no one; Kim's web PR 104 is a draft whose checks still run; Carol's API PR 14 has canopy's own
reviews at its head (`reviews`), and Dana's web PR 95 a review the operator asked for. Ana's mobile PR 7 the operator
reviewed at its head, PR 36 is approved, and web PR 88 is ABC-099's, the loop's own: none of the three is in the queue.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Final

from canopy.core import records
from canopy.serve.mock import reviews

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Callable, Mapping, Sequence

    from canopy.core import sql

#: The operator's account on the host, as `[review.watch]`'s `accounts` names it.
ACCOUNT: Final = "mock-operator"
#: Carol's PR, which canopy reviewed at its head.
CAROL: Final = 14
_PASSING: Final = {"checks_passed": 4}


def seed(conn: sqlite3.Connection, at: Callable[[int], str]) -> None:
    """Record what the watch last read of each of its PRs, a few minutes ago."""
    rows: Sequence[Mapping[str, sql.Arg]] = (
        _pr(
            at,
            "acme/api",
            31,
            "dana",
            ready=-3 * 24 * 60,
            requested=[ACCOUNT],
            paths=["billing/charge.py", "billing/test_charge.py"],
            lines=(36, 4),
            checks=_PASSING,
        ),
        _pr(
            at,
            "acme/web",
            102,
            "sam",
            ready=-26 * 60,
            requested=["acme/web-team"],
            paths=["src/search/useSearch.ts"],
            lines=(84, 30),
            checks=_PASSING,
            reviews=[{"author": "bo", "state": "commented", "commit": "71e0c4d2" + "6" * 32}],
        ),
        _pr(
            at,
            "acme/api",
            33,
            "lee",
            ready=-5 * 60,
            paths=[".github/workflows/ci.yml", "src/deploy/rollout.py", "src/deploy/test_rollout.py"],
            lines=(720, 180),
            checks={"checks_passed": 3, "checks_failed": 1},
        ),
        _pr(
            at,
            "acme/web",
            104,
            "kim",
            ready=None,
            paths=["src/settings/Theme.tsx"],
            lines=(18, 2),
            checks={"checks_passed": 1, "checks_pending": 2},
        ),
        _pr(
            at,
            "acme/api",
            14,
            "carol",
            ready=-2 * 24 * 60,
            requested=[ACCOUNT],
            paths=["src/upstream/retry.py"],
            lines=(52, 8),
            checks=_PASSING,
            head=reviews.SHA_14,
        ),
        _pr(at, "acme/web", 95, "dana", ready=-40, requested=[ACCOUNT], paths=["src/retry.ts"], lines=(22, 6)),
        _pr(
            at,
            "acme/mobile",
            7,
            "ana",
            ready=-4 * 24 * 60,
            requested=[ACCOUNT],
            paths=["app/Login.kt"],
            lines=(10, 3),
            checks=_PASSING,
            reviews=[{"author": ACCOUNT, "state": "commented", "commit": _head(7)}],
        ),
        _pr(
            at,
            "acme/api",
            36,
            "lee",
            ready=-6 * 60,
            paths=["docs/runbook.md"],
            lines=(12, 0),
            checks=_PASSING,
            decision="approved",
            reviews=[{"author": "bo", "state": "approved", "commit": _head(36)}],
        ),
        _pr(at, "acme/web", 88, "mock-operator", ready=-3 * 60, paths=["src/search/useSearch.ts"], lines=(40, 12)),
    )
    for row in rows:
        records.insert(records.WatchedPr, **row, observed_at=at(-3)).run(conn)


def _pr(
    at: Callable[[int], str],
    repository: str,
    number: int,
    author: str,
    *,
    ready: int | None,
    paths: Sequence[str],
    lines: tuple[int, int],
    requested: Sequence[str] = (),
    reviews: Sequence[Mapping[str, object]] = (),
    checks: Mapping[str, int] | None = None,
    decision: str | None = None,
    head: str | None = None,
) -> dict[str, sql.Arg]:
    """A watched PR's row, but for when it was read.

    Returns:
        The row's columns: opened ready at `ready` minutes from T0, or a draft when that is None.
    """
    opened = -7 * 24 * 60 if ready is None else ready
    return {
        "url": f"https://github.com/{repository}/pull/{number}",
        "repository": repository,
        "number": number,
        "author": author,
        "head_sha": head or _head(number),
        "state": "open",
        "draft": ready is None,
        "created_at": at(opened),
        "ready_at": None if ready is None else at(ready),
        "review_decision": decision or ("review_required" if requested else None),
        "requested": json.dumps(list(requested)),
        "reviews": json.dumps(list(reviews)),
        "additions": lines[0],
        "deletions": lines[1],
        "files": len(paths),
        "paths": json.dumps(list(paths)),
        "paths_complete": True,
        "checks_passed": 0,
        "checks_failed": 0,
        "checks_pending": 0,
        **(checks or {}),
    }


def _head(number: int) -> str:
    return f"{number:08x}" + "e" * 32
