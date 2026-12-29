"""What the bytes of an exploration's sources tell canopy about their age (DESIGN §47)."""

import hashlib
import json
import os
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Final

import pytest

from canopy.core import conversation, db, exploration_age, exploration_items, explorations, records
from canopy.core.context import Context
from canopy.core.vocab import ExplorationStatus, RoundOutcome
from canopy.infra import resources
from tests.canopy.exploration_helpers import (
    QUESTION,
    accept_sources,
    legacy_open,
    legacy_round,
    opened,
    reads,
    report,
    run_round,
    sourced,
)
from tests.canopy.helpers import journal_at, present
from tests.conftest import Journals

FIRST: Final = datetime(2026, 12, 27, 12, tzinfo=UTC)


def test_only_an_exact_first_line_can_age_the_file_and_never_renew_it(ctx: Context, tmp_path: Path) -> None:
    files = {
        "old": "Fetched: 2026-11-27\r\nnotes",
        "tomorrow": "Fetched: 2026-12-28\nnotes",
        "later": "notes\nFetched: 2000-01-01",
        "extra": "Fetched: 2000-01-01 PLANTED\n",
        "invalid": "Fetched: 2026-11-31",
        "copied": "an old mtime tells us nothing",
    }
    docs = sourced(tmp_path, files)
    os.utime(tmp_path / "docs" / "copied", (0, 0))
    opened(ctx.conn, QUESTION, docs)
    one = run_round(ctx, 1, report("unchanged", reads=reads("old")), now=FIRST)
    dates = exploration_age.files_of(ctx.conn, one)
    assert dates["docs", "copied"].modified == "1970-01-01"
    assert dates["docs", "old"].fetched == "2026-11-27"
    assert all(d.fetched is None for (_, path), d in dates.items() if path != "old")
    assert "PLANTED" not in one.sources_json
    weeks = FIRST + timedelta(weeks=5)
    # Copy all of them again. Even now that tomorrow has come, these are the same bytes.
    sourced(tmp_path, files)
    two = run_round(ctx, 1, report("unchanged"), now=weeks)
    ages = exploration_age.days_by_file(exploration_age.files_of(ctx.conn, two), weeks.date())
    assert ages == {("docs", path): 65 if path == "old" else 35 for path in files}
    assert exploration_items.items(ctx.conn, now=weeks) == []


def test_changing_one_file_of_ten_renews_only_that_file(ctx: Context, tmp_path: Path) -> None:
    files = {f"{n}.md": "old" for n in range(10)}
    docs = sourced(tmp_path, files)
    explorations.open_(ctx.conn, QUESTION, sources=[docs], fresh=["docs=30d"])
    accept_sources(ctx.conn)
    run_round(ctx, 1, report("unchanged", reads=reads("0.md")), now=FIRST)
    assert exploration_items.items(ctx.conn, now=FIRST + timedelta(days=30)) == []
    later = FIRST + timedelta(days=31)
    sourced(tmp_path, {"0.md": "new"})
    two = run_round(ctx, 1, report("unchanged", reads=reads("0.md")), now=later)
    ages = exploration_age.days_by_file(exploration_age.files_of(ctx.conn, two), later.date())
    assert ages == {("docs", path): 0 if path == "0.md" else 31 for path in files}
    [item] = exploration_items.items(ctx.conn, now=later)
    assert item.reason == exploration_items.STALE
    assert "docs has material 31d old" in item.detail
    assert "No current claim cites it" in item.detail
    sourced(tmp_path, dict.fromkeys(files, "new"))
    run_round(ctx, 1, report("unchanged", reads=reads("1.md")), now=later)
    assert exploration_items.items(ctx.conn, now=later) == []
    # A checkout of an old version brings back its age.
    sourced(tmp_path, {"0.md": "old"})
    four = run_round(ctx, 1, report("unchanged", reads=reads("2.md")), now=later)
    assert exploration_age.files_of(ctx.conn, four)["docs", "0.md"].first == 1


def test_an_open_exploration_keeps_its_age_across_the_upgrade(
    journals: Journals,
    ctx: Context,
    tmp_path: Path,
) -> None:
    conn = journal_at(journals, tmp_path, 63)
    old = replace(ctx, conn=conn)
    docs = sourced(tmp_path, {"a.md": "notes"})
    legacy_open(conn, docs)
    one = legacy_round(conn, outcome=RoundOutcome.FAILED)
    hashes = {"a.md": hashlib.sha256(b"notes").hexdigest()}
    snapshot = json.dumps([{"name": "docs", "hashes": hashes, "given": ["a.md"]}])
    records.update(records.ExplorationRound).set(
        started_at=db.format_time(FIRST),
        sources_json=snapshot,
    ).where("id = ?", one).run(conn)
    db.migrate(conn, resources.migrations_dir())
    later = FIRST + timedelta(weeks=6)
    assert explorations.freshness(conn, 1) == {}
    assert exploration_age.summaries(conn, 1, explorations.latest_round(conn, 1), later) == {
        "docs": "oldest 42d, first seen 2026-12-27",
    }
    two = run_round(old, 1, report("unchanged", reads=reads("a.md")), now=later)
    assert (two.n, two.outcome) == (2, RoundOutcome.UNCHANGED)
    assert present(explorations.get(conn, 1)).status is ExplorationStatus.OPEN
    assert exploration_items.items(conn, now=later) == []
    explorations.set_fresh(conn, 1, ["docs=30d"])
    [item] = exploration_items.items(conn, now=later)
    assert "42d old" in item.detail


@pytest.mark.parametrize("bad", ["unknown=7d", "docs=0d", "docs=1h", "docs=-2d", "docs=1d\n", "logs=4d"])
def test_bad_or_repeated_limits_leave_nothing_open(ctx: Context, tmp_path: Path, bad: str) -> None:
    docs = sourced(tmp_path, {"notes": "text"})
    logs = sourced(tmp_path, {"one": "entries"}, name="logs")
    with pytest.raises(conversation.Refused, match="bad_"):
        explorations.open_(ctx.conn, QUESTION, sources=[docs, logs], fresh=["logs=3d", bad])
    assert explorations.get(ctx.conn, 1) is None
    assert explorations.freshness(ctx.conn, 1) == {}
