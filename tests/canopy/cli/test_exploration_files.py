"""The operator's view of the files of a round, from the journal alone (DESIGN §47)."""

import json
from collections.abc import Iterable
from pathlib import Path
from typing import Final
from unittest import mock

import pytest

from canopy.core import explorations, records
from canopy.core.vocab import RoundOutcome
from canopy.explorations import sources
from tests.canopy.exploration_helpers import (
    QUESTION,
    a_round,
    brief,
    candidate,
    evidence,
    opened,
    reads,
    refutation,
    report,
    revised,
    run_round,
    sourced,
)
from tests.canopy.helpers import context, present
from tests.canopy.scenario_helpers import Scenario

FILES: Final = ("exploration", "files", "exploration:1")


def test_given_and_reported_are_per_source_and_per_round(scenario: Scenario, tmp_path: Path) -> None:
    """A repeated read counts again. Neither the current tree nor what a different round read enters the lists."""
    ctx = context(scenario.env)
    docs = sourced(tmp_path, {"a.md": "old contents", "b.md": "waiting to be read"})
    notes = sourced(tmp_path, {"a.md": "something else"}, "notes")
    opened(ctx.conn, QUESTION, docs, notes)
    first = brief(candidates=[candidate("cache", supports=[evidence(path="a.md")])], leading="cache")
    assert run_round(ctx, 1, revised(first, reads=reads("a.md"))).version == 1
    again = report("unchanged", refutation=refutation("cache"), reads=reads("a.md") + reads("a.md", source="notes"))
    assert run_round(ctx, 1, again).outcome is RoundOutcome.UNCHANGED
    (tmp_path / "docs" / "a.md").rename(tmp_path / "docs" / "new.md")
    before = present(explorations.get(ctx.conn, 1))
    assert (before.seen_version, before.seen_at) == (0, None)
    old = scenario.operator(*FILES, "--round", "1", "--all").out
    assert "round 1  revised" in old
    assert "docs  0 left out\n  Reported as used (1)\n    a.md\n  Given (2)\n    a.md\n    b.md" in old
    assert "notes  0 left out\n  Reported as used (0)\n  Given (1)\n    a.md" in old
    assert "new.md" not in old
    assert "old contents" not in old
    newest = scenario.operator(*FILES).out
    assert "round 2  unchanged" in newest
    assert newest.count("Reported as used (1)\n    a.md") == 2
    assert "canopy exploration files exploration:1 --round N" in scenario.operator("show", "exploration:1").out
    assert explorations.get(ctx.conn, 1) == before


def test_what_waits_and_what_was_skipped_are_counted_separately(scenario: Scenario, tmp_path: Path) -> None:
    ctx = context(scenario.env)
    files = {"a.md": "a" * 60, "b.md": "b" * 60, "whole.md": "w" * 400, ".secret": "key", "image": "a\0b"}
    opened(ctx.conn, QUESTION, sourced(tmp_path, files))
    with mock.patch.object(sources, "MAX_TEXT_BYTES", 120):
        one = run_round(ctx, 1, None)
        run_round(ctx, 1, None)
    assert ".secret" not in one.sources_json
    old = scenario.operator(*FILES, "--round", "1").out
    assert "docs  4 left out, 2 skipped before hashing (1 hidden, 1 not text)" in old
    assert "Reported as used — not recorded" in old
    assert (
        "Given (1)\n    a.md\n  Waiting for a later round (1)\n    b.md\n  Too large for a round (1)\n    whole.md"
        in old
    )
    assert "Given (1)\n    b.md\n  Waiting for a later round (1)\n    a.md" in scenario.operator(*FILES).out


def test_a_large_source_is_short_unless_asked_for_in_full(scenario: Scenario, tmp_path: Path) -> None:
    ctx = context(scenario.env)
    docs = sourced(tmp_path, {f"{n:03}.md": "contents" for n in range(400)})
    opened(ctx.conn, QUESTION, docs, explorations.Source("notes", str(tmp_path / "gone")))
    run_round(ctx, 1, None)
    short = scenario.operator(*FILES).out
    assert "Given (400)\n    000.md\n    001.md\n    002.md\n    … 397 more (--all)" in short
    assert "399.md" not in short
    assert "notes  Source unavailable" in short
    full = scenario.operator(*FILES, "--all", "--source", "docs").out
    assert "notes" not in full
    assert "contents" not in full
    assert [line.strip() for line in full.splitlines() if line.endswith(".md")] == [f"{n:03}.md" for n in range(400)]


def test_old_counts_and_untrusted_paths(scenario: Scenario) -> None:
    """Do not invent a reason, a list or a read. Even the full listing names hidden characters."""
    opened(scenario.conn)
    running = a_round(scenario.conn, 1, outcome=None)
    path = "x\x1b[31m\n\u202e" + "y" * 200
    entries = [
        {"name": "docs", "files": 5, "left_out": 3},
        {"name": "notes", "files": 2, "left_out": 0, "given": [path], "too_large": list[str]()},
    ]
    records.update(records.ExplorationRound).set(sources_json=json.dumps(entries)).where("id = ?", running.id).run(
        scenario.conn,
    )
    for args in ((), ("--all",)):
        shown = scenario.operator(*FILES, *args).out
        assert "round 1  running" in shown
        assert "5 files in snapshot, 3 skipped before hashing (reasons not recorded)" in shown
        assert "Given — not recorded" in shown
        assert "Waiting for a later round — not recorded" in shown
        assert "x<U+001B>[31m<U+000A><U+202E>" in shown
        assert "\x1b" not in shown
        assert "\u202e" not in shown
    assert "y" * 200 in scenario.operator(*FILES, "--all").out


def test_no_round_or_no_snapshot(scenario: Scenario) -> None:
    opened(scenario.conn)
    assert "has no round yet" in scenario.operator(*FILES).out
    a_round(scenario.conn, 1)
    assert "No source snapshot recorded" in scenario.operator(*FILES).out


@pytest.mark.parametrize(
    ("args", "reason"),
    [
        (("task:1",), "bad_ref"),
        (("exploration:2",), "canopy has no exploration:2"),
        (("exploration:1", "--round", "2"), "has no round 2"),
        (("exploration:1", "--source", "other"), "no record of source 'other'"),
    ],
)
def test_no_such_files(scenario: Scenario, args: Iterable[str], reason: str) -> None:
    opened(scenario.conn)
    a_round(scenario.conn, 1)
    assert reason in scenario.operator("exploration", "files", *args, code=1).err
