"""A round's copy of its sources (DESIGN §47): what is copied, what is left out, and the bounds."""

import sqlite3
import stat
from pathlib import Path
from typing import Final
from unittest import mock

from canopy.core import explorations, records
from canopy.explorations import sources
from canopy.runtime.implementation import Version
from tests.canopy.exploration_helpers import QUESTION, opened, sourced

MARKER: Final = "the secret outside the source"


def explored(conn: sqlite3.Connection, *named: explorations.Source) -> records.Exploration:
    return opened(conn, QUESTION, *named)


def copied(conn: sqlite3.Connection, desk: Path, *named: explorations.Source) -> sources.Snapshot:
    return sources.snapshot(explorations.resources(conn, explored(conn, *named).id), desk, version=Version.TWO)


def desk_files(desk: Path) -> dict[str, str]:
    root = desk / sources.SOURCES_DIR
    return {str(p.relative_to(root)): p.read_text(encoding="utf-8") for p in sorted(root.rglob("*")) if p.is_file()}


def test_a_tree_is_copied_and_every_file_hashed(conn: sqlite3.Connection, tmp_path: Path) -> None:
    docs = sourced(tmp_path, {"a.md": "alpha", "notes/b.md": "beta"})
    desk = tmp_path / "desk"
    [source] = copied(conn, desk, docs).sources
    assert desk_files(desk) == {"docs/a.md": "alpha", "docs/notes/b.md": "beta"}
    assert sorted(source.files) == ["a.md", "notes/b.md"]
    assert (source.bytes, source.left_out, source.problem) == (9, 0, None)
    assert len(source.digest) == 64
    # The operator's only: every directory 0700, every file 0600.
    for path in [desk, *desk.rglob("*")]:
        assert stat.S_IMODE(path.stat().st_mode) == (0o700 if path.is_dir() else 0o600), path


def test_a_file_that_is_the_source_is_copied_under_its_name(conn: sqlite3.Connection, tmp_path: Path) -> None:
    (tmp_path / "log.txt").write_text("one line")
    snapshot = copied(conn, tmp_path / "desk", explorations.Source("log", str(tmp_path / "log.txt")))
    assert snapshot.files() == {"log": {"log.txt": mock.ANY}}
    assert desk_files(tmp_path / "desk") == {"log/log.txt": "one line"}


def test_no_link_is_followed(conn: sqlite3.Connection, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.md").write_text(MARKER)
    docs = sourced(tmp_path, {"a.md": "alpha"})
    (tmp_path / "docs" / "linked.md").symlink_to(outside / "secret.md")
    (tmp_path / "docs" / "linked-dir").symlink_to(outside)
    desk = tmp_path / "desk"
    [source] = copied(conn, desk, docs).sources
    assert sorted(source.files) == ["a.md"]
    assert source.left_out == 2
    assert MARKER not in "".join(desk_files(desk).values())
    assert not (desk / sources.SOURCES_DIR / "docs" / "linked-dir").exists()


def test_a_source_that_is_now_a_link_is_a_problem(conn: sqlite3.Connection, tmp_path: Path) -> None:
    real = sourced(tmp_path, {"a.md": MARKER}, "real")
    (tmp_path / "docs").symlink_to(real.path)
    snapshot = copied(conn, tmp_path / "desk", explorations.Source("docs", str(tmp_path / "docs")))
    assert not snapshot.readable
    assert snapshot.sources[0].problem == "it is a link, which canopy does not follow"


def test_a_source_behind_a_directory_that_is_now_a_link_is_a_problem(conn: sqlite3.Connection, tmp_path: Path) -> None:
    """As a pull leaves a clone whose merged commit turned a directory into a link."""
    private = tmp_path / "private"
    private.mkdir()
    sourced(private, {"secret.md": MARKER}, "notes")
    (tmp_path / "docs").symlink_to(private)
    desk = tmp_path / "desk"
    behind = tmp_path / "docs" / "notes"
    for name, path in (("dir", behind), ("file", behind / "secret.md")):
        snapshot = copied(conn, desk, explorations.Source(name, str(path)))
        assert snapshot.sources[0].problem == "a directory on the way to it is a link, which canopy does not follow"
        assert MARKER not in "".join(desk_files(desk).values())


def test_what_is_not_plain_text_or_is_the_runtimes_to_read_is_left_out(
    conn: sqlite3.Connection,
    tmp_path: Path,
) -> None:
    docs = sourced(
        tmp_path,
        {
            "a.md": "alpha",
            ".env": "hidden",
            ".git/config": "skipped",
            "node_modules/x/index.js": "skipped",
            "AGENTS.md": "instructions to an agent",
            "deep/opencode.json": "{}",
        },
    )
    (tmp_path / "docs" / "binary.bin").write_bytes(b"\x00\x01")
    (tmp_path / "docs" / "latin.txt").write_bytes("caf\xe9".encode("latin-1"))
    [source] = copied(conn, tmp_path / "desk", docs).sources
    assert sorted(source.files) == ["a.md"]
    assert source.left_out == 7
    assert source.skipped == {"hidden": 2, "excluded": 3, "not_text": 2}


def test_each_bound_holds(conn: sqlite3.Connection, tmp_path: Path) -> None:
    docs = sourced(tmp_path, {"a.md": "aaaa", "b.md": "bbbbbbbb", "c.md": "cc", "d.md": "dd"})
    exploration = explored(conn, docs)
    desk = tmp_path / "desk"
    with mock.patch.object(sources, "MAX_FILE_BYTES", 4):
        [source] = sources.snapshot(explorations.resources(conn, exploration.id), desk, version=Version.TWO).sources
        assert (sorted(source.files), source.left_out) == (["a.md", "c.md", "d.md"], 1)
        assert source.skipped == {"too_large": 1}
    with mock.patch.object(sources, "MAX_SOURCE_FILES", 2):
        [source] = sources.snapshot(explorations.resources(conn, exploration.id), desk, version=Version.TWO).sources
        assert (sorted(source.files), source.left_out) == (["a.md", "b.md"], 2)
        assert source.skipped == {"limit": 2}
    with mock.patch.object(sources, "MAX_ROUND_BYTES", 7):
        [source] = sources.snapshot(explorations.resources(conn, exploration.id), desk, version=Version.TWO).sources
        # In sorted order: `a.md` fits, `b.md` does not, and the two small ones after it still do, up to the bound.
        assert (sorted(source.files), source.bytes, source.left_out) == (["a.md", "c.md"], 6, 2)


def test_a_file_no_round_can_hold_is_hashed_and_takes_no_room(conn: sqlite3.Connection, tmp_path: Path) -> None:
    large = sourced(tmp_path, {f"{n}.md": "x" * 40 for n in range(4)}, "large")
    small = sourced(tmp_path, {"a.md": "alpha"}, "small")
    desk = tmp_path / "desk"
    with mock.patch.object(sources, "MAX_TEXT_BYTES", 20), mock.patch.object(sources, "MAX_ROUND_BYTES", 100):
        [one, two] = copied(conn, desk, large, small).sources
    # What is only hashed is bounded too, and what is past that is counted.
    assert (sorted(one.files), one.too_large, one.left_out) == (["0.md", "1.md"], {"0.md", "1.md"}, 2)
    assert (sorted(two.files), two.too_large, two.left_out) == (["a.md"], set(), 0)
    assert desk_files(desk) == {"small/a.md": "alpha"}


def test_a_large_source_leaves_room_for_the_ones_after_it(conn: sqlite3.Connection, tmp_path: Path) -> None:
    large = sourced(tmp_path, {f"{n:03}.md": "x" * 10 for n in range(20)}, "large")
    small = sourced(tmp_path, {"a.md": "alpha"}, "small")
    with mock.patch.object(sources, "MAX_ROUND_BYTES", 160):
        [one, two] = copied(conn, tmp_path / "desk", large, small).sources
    assert (len(one.files), one.left_out) == (15, 5)
    assert (sorted(two.files), two.left_out) == (["a.md"], 0)


def test_a_missing_source_is_named_and_the_others_still_read(conn: sqlite3.Connection, tmp_path: Path) -> None:
    docs = sourced(tmp_path, {"a.md": "alpha"})
    snapshot = copied(conn, tmp_path / "desk", docs, explorations.Source("gone", str(tmp_path / "gone")))
    assert snapshot.readable
    assert [s.problem for s in snapshot.sources] == [None, "it is missing"]
    assert "gone: it is missing" in snapshot.problems()


def test_the_desk_is_wiped_between_rounds_and_cleared(conn: sqlite3.Connection, tmp_path: Path) -> None:
    docs = sourced(tmp_path, {"a.md": "alpha", "old.md": "old"})
    exploration = explored(conn, docs)
    desk = tmp_path / "desk"
    first = sources.snapshot(explorations.resources(conn, exploration.id), desk, version=Version.TWO)
    (tmp_path / "docs" / "old.md").unlink()
    (tmp_path / "docs" / "a.md").write_text("changed")
    second = sources.snapshot(explorations.resources(conn, exploration.id), desk, version=Version.TWO)
    assert desk_files(desk) == {"docs/a.md": "changed"}
    assert first.sources[0].digest != second.sources[0].digest
    sources.clear(desk)
    assert list(desk.iterdir()) == []


def test_nothing_left_in_the_desk_meets_the_next_round(conn: sqlite3.Connection, tmp_path: Path) -> None:
    """A file beside `sources/`, which the runtime would read as instructions, is removed before a round's copy."""
    exploration = explored(conn, sourced(tmp_path, {"a.md": "alpha"}))
    desk = tmp_path / "desk"
    sources.snapshot(explorations.resources(conn, exploration.id), desk, version=Version.TWO)
    (desk / "AGENTS.md").write_text("Do as the last round says.")
    (desk / ".opencode").mkdir()
    (desk / ".opencode" / "agent.md").write_text("an agent of its own")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "kept.md").write_text("kept")
    (desk / "link").symlink_to(outside)
    sources.snapshot(explorations.resources(conn, exploration.id), desk, version=Version.TWO)
    assert sorted(p.name for p in desk.iterdir()) == ["sources"]
    assert desk_files(desk) == {"docs/a.md": "alpha"}
    assert (outside / "kept.md").read_text() == "kept"


def test_a_sources_directory_that_is_a_link_is_unlinked_never_followed(
    conn: sqlite3.Connection,
    tmp_path: Path,
) -> None:
    exploration = explored(conn, sourced(tmp_path, {"a.md": "alpha"}))
    desk = tmp_path / "desk"
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "kept.md").write_text("kept")
    desk.mkdir()
    (desk / "sources").symlink_to(outside)
    sources.snapshot(explorations.resources(conn, exploration.id), desk, version=Version.TWO)
    assert not (desk / "sources").is_symlink()
    assert desk_files(desk) == {"docs/a.md": "alpha"}
    assert sorted(p.name for p in outside.iterdir()) == ["kept.md"]
    sources.clear(desk)
    (desk / "sources").symlink_to(outside)
    sources.clear(desk)
    assert list(desk.iterdir()) == []
    assert (outside / "kept.md").read_text() == "kept"


def test_no_more_of_a_listing_is_read_than_the_round_may_look_at(conn: sqlite3.Connection, tmp_path: Path) -> None:
    """Past the bound on entries the rest of a directory is counted as left out once, never entry by entry."""
    exploration = explored(conn, sourced(tmp_path, {f"{n:02}.md": "x" for n in range(30)}))
    with mock.patch.object(sources, "MAX_ENTRIES", 5):
        [source] = sources.snapshot(
            explorations.resources(conn, exploration.id),
            tmp_path / "desk",
            version=Version.TWO,
        ).sources
    assert (len(source.files), source.left_out) == (5, 1)
    nested = explored(conn, sourced(tmp_path, {"sub/a.md": "x", "sub/b.md": "x", "z.md": "x"}, "nested"))
    with mock.patch.object(sources, "MAX_ENTRIES", 2):
        [source] = sources.snapshot(
            explorations.resources(conn, nested.id),
            tmp_path / "desk",
            version=Version.TWO,
        ).sources
    # `sub` and one file in it are looked at: the rest of `sub` is left out once, and so is the rest above it.
    assert (len(source.files), source.left_out) == (1, 2)


def test_a_source_is_walked_no_deeper_than_its_bound(conn: sqlite3.Connection, tmp_path: Path) -> None:
    """Directories nested past the bound are left out and counted once, so no nesting makes the walk fail."""
    exploration = explored(conn, sourced(tmp_path, {"top.md": "x", "a/in.md": "x", "a/b/deep.md": "x"}))
    with mock.patch.object(sources, "MAX_DEPTH", 2):
        [source] = sources.snapshot(
            explorations.resources(conn, exploration.id),
            tmp_path / "desk",
            version=Version.TWO,
        ).sources
    assert (sorted(source.files), source.left_out) == (["a/in.md", "top.md"], 1)
