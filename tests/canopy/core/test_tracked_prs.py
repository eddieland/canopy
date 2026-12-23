"""The PRs canopy tracked in a window (DESIGN §11): each PR a run's result named, and the ticket that owns it."""

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

import pytest

from canopy.core import db, records, tracked_prs
from canopy.core.vocab import Phase, RunKind, RunStatus
from tests.canopy.helpers import earlier
from tests.conftest import Journals

NOW: Final = datetime(2026, 10, 8, 12, tzinfo=UTC)
PR_1: Final = "https://github.com/acme/web/pull/1"
PR_2: Final = "https://github.com/acme/api/pull/2"
PR_3: Final = "https://github.com/acme/web/pull/3"


def ran(conn: sqlite3.Connection, key: str, started: str, result: dict[str, object] | None) -> None:
    """A worker run on `key` that started at `started` and stored `result`."""
    db.touch_ticket(conn, key, "/ws")
    tick = records.insert(records.Tick, started_at=started, dry_run=0).run(conn).lastrowid
    assert tick is not None
    records.insert(
        records.Run,
        tick_id=tick,
        ticket_key=key,
        kind=RunKind.IMPLEMENT,
        branch=f"agent/{key}",
        started_at=started,
        status=RunStatus.DONE,
        result_json=None if result is None else json.dumps(result),
        log_path="l",
    ).run(conn)


def test_a_pr_is_tracked_from_the_first_run_that_named_it(tmp_path: Path, journals: Journals) -> None:
    """A window's PRs are those its runs named, dated by the first and the last run to name it, owned by its unit."""
    conn = journals.open(tmp_path / "canopy.db")
    since, until = earlier(NOW, 7), earlier(NOW, -1)
    # Named before the window and again in it: tracked, from the first.
    ran(conn, "PROJ-1", earlier(NOW, 10), {"prs": {"web": PR_1}})
    ran(conn, "PROJ-1", earlier(NOW, 2), {"prs": {"web": PR_1, "api": PR_2}})
    # Named only before the window, only after it, by no URL, or by no result: none of them.
    ran(conn, "PROJ-2", earlier(NOW, 9), {"pr": PR_3})
    ran(conn, "PROJ-2", earlier(NOW, -2), {"pr": PR_3})
    ran(conn, "PROJ-3", earlier(NOW, 1), {"pr": "not a url"})
    ran(conn, "PROJ-3", earlier(NOW, 1), None)
    # PR 2's unit belongs to another ticket, which owns it, at its phase.
    db.touch_ticket(conn, "PROJ-9", "/ws")
    records.insert(records.TicketUnit, ticket_key="PROJ-9", repo="api", pr_url=PR_2, phase=Phase.CI_RED).run(conn)
    found = tracked_prs.tracked(conn, since, until)
    assert list(found.values()) == [
        tracked_prs.TrackedPr(
            url=PR_1,
            first_named=earlier(NOW, 10),
            last_named=earlier(NOW, 2),
            ticket="PROJ-1",
            phase=None,
        ),
        tracked_prs.TrackedPr(
            url=PR_2,
            first_named=earlier(NOW, 2),
            last_named=earlier(NOW, 2),
            ticket="PROJ-9",
            phase=Phase.CI_RED,
        ),
    ]


def test_an_empty_window_tracks_no_pr(tmp_path: Path, journals: Journals) -> None:
    """A window no run started in tracks nothing."""
    conn = journals.open(tmp_path / "canopy.db")
    assert tracked_prs.tracked(conn, earlier(NOW, 7), earlier(NOW, -1)) == {}


def test_one_read_answers_each_window_as_tracked_does(tmp_path: Path, journals: Journals) -> None:
    """The runs read once, to the latest window's end, give each earlier window the PRs `tracked` gives it alone."""
    conn = journals.open(tmp_path / "canopy.db")
    ran(conn, "PROJ-1", earlier(NOW, 10), {"prs": {"web": PR_1}})
    ran(conn, "PROJ-2", earlier(NOW, 5), {"pr": PR_3})
    ran(conn, "PROJ-1", earlier(NOW, 2), {"prs": {"web": PR_1, "api": PR_2}})
    ran(conn, "PROJ-2", earlier(NOW, -2), {"pr": PR_3})
    db.touch_ticket(conn, "PROJ-9", "/ws")
    records.insert(records.TicketUnit, ticket_key="PROJ-9", repo="api", pr_url=PR_2, phase=Phase.CI_RED).run(conn)
    read = tracked_prs.read(conn, earlier(NOW, -1))
    for since, until in (
        (earlier(NOW, 11), earlier(NOW, 6)),
        ("", earlier(NOW, 3)),
        (earlier(NOW, 7), earlier(NOW, -1)),
    ):
        assert read.tracked(since, until) == tracked_prs.tracked(conn, since, until)
    # A window ending past the read is not answered from it: the runs after the read are not in it.
    with pytest.raises(ValueError, match="read to"):
        read.tracked(earlier(NOW, 7), earlier(NOW, -3))


@pytest.mark.parametrize(
    "stored",
    [
        "",
        "not json",
        "null",
        json.dumps([{"pr": PR_1}]),
        json.dumps({"summary": "s"}),
        json.dumps({"pr": PR_1, "prs": None}),
        json.dumps({"pr": PR_1, "prs": [PR_2]}),
        json.dumps({"pr": PR_1, "prs": {}}),
        json.dumps({"prs": {"web": PR_1, "api": 3, "docs": "http://github.com/acme/docs/pull/1", "ui": PR_2}}),
        json.dumps({"prs": {"web": f"{PR_1}\u00e9", "api": f"{PR_1}\ud800", "docs": f"{PR_1}\0", "ui": f"{PR_1} "}}),
        json.dumps({"pr": PR_1, "cost": float("nan")}),
    ],
)
def test_a_window_reads_the_whole_history_of_the_prs_it_names(
    tmp_path: Path,
    journals: Journals,
    stored: str,
) -> None:
    """SQLite finds the runs before a window that named its PRs, whatever shape their results have, as `read` does."""
    conn = journals.open(tmp_path / "canopy.db")
    ran(conn, "PROJ-1", earlier(NOW, 9), {})
    records.update(records.Run).set(result_json=stored).where("ticket_key = ?", "PROJ-1").run(conn)
    ran(conn, "PROJ-2", earlier(NOW, 8), {"prs": {"web": PR_1, "api": PR_2}})
    ran(conn, "PROJ-2", earlier(NOW, 8), {"pr": PR_3})
    ran(conn, "PROJ-3", earlier(NOW, 1), {"pr": PR_1})
    since, until = earlier(NOW, 7), earlier(NOW, 0)
    every = tracked_prs.read(conn, until)
    window = tracked_prs.read_from(conn, since, until)
    assert window.tracked(since, until) == every.tracked(since, until)
    # The runs it holds are those that named the window's PR, and a PR asked for beside it comes with its history too.
    held = [run for run in every.runs if PR_1 in run.prs]
    assert [run for run in window.runs if PR_1 in run.prs] == held
    also = tracked_prs.read_from(conn, since, until, [PR_3]).tracked("", until)
    assert {url: also[url] for url in (PR_1, PR_3)} == {url: every.tracked("", until)[url] for url in (PR_1, PR_3)}
    assert PR_3 not in window.tracked("", until)
