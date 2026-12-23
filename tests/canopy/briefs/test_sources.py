"""The words a brief quotes, looked for where it says they are."""

from pathlib import Path
from typing import Final

import pytest

from canopy.briefs import sources
from canopy.briefs.sources import Check, Kind, Lines, Roots

APP: Final = "import os\n\n\ndef retry(call):\n    # Give up after\n    # three attempts.\n    return call()\n"
SHA: Final = "a" * 40


@pytest.fixture
def roots(tmp_path: Path) -> Roots:
    checkout, documents = tmp_path / "checkout", tmp_path / "documents"
    for path, text in (
        (checkout / "src" / "app.py", APP),
        (checkout / ".git" / "config", "url = https://token@example.com\n"),
        (documents / "design.md", "The queue is drained\nonce a day.\n"),
        (tmp_path / "outside.txt", "the operator's own words\n"),
    ):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    (checkout / "link.txt").symlink_to(tmp_path / "outside.txt")
    (checkout / "image.bin").write_bytes(b"\xff\xfe not text at all")
    return Roots(checkout, documents, {SHA: f"{SHA}\nA. Person\n2026-01-02\nDrop the retry\n"}.get)


@pytest.mark.parametrize(
    ("at", "lines"),
    [
        ("a.py:3", Lines("a.py", 3, 3)),
        ("a.py:3-9", Lines("a.py", 3, 9)),
        ("a.py", None),
        ("a.py:0", None),
        ("a.py:9-3", None),
        ("a.py:1-61", None),
        ("C:a.py:3", None),
    ],
)
def test_a_source_names_a_few_lines_of_one_file(at: str, lines: Lines | None) -> None:
    assert sources.lines_of(at) == lines


@pytest.mark.parametrize(
    ("kind", "at", "quote"),
    [
        ("code", "src/app.py:4", "def retry(call):"),
        # Across a line break and its indent, which the agent writes as one space.
        ("code", "src/app.py:5-6", "# Give up after # three attempts."),
        # A line or two off, as an agent miscounts.
        ("code", "src/app.py:5", "return call()"),
        ("document", "design.md:1-2", "drained once a day"),
        ("commit", SHA, "Drop the retry"),
    ],
)
def test_a_quote_is_found_where_it_is(roots: Roots, kind: Kind, at: str, quote: str) -> None:
    assert sources.check(roots, kind, at, quote).check is Check.FOUND


@pytest.mark.parametrize(
    ("kind", "at", "quote", "why"),
    [
        ("code", "src/app.py:1", "return call()", "those words are on line 7, not there"),
        ("code", "src/app.py:1", "Give up after # three", "those words are on other lines, not there"),
        ("code", "src/app.py:4", "def retry(call, times):", "the file does not say it"),
        ("code", "src/app.py", "def retry(call):", "write it as path:12"),
        ("code", "src/gone.py:4", "def retry(call):", "no such text file"),
        ("code", "image.bin:1", "not text at all", "no such text file"),
        ("document", "other.md:1", "The queue is", "no such text file"),
        ("commit", "a" * 12, "Drop the retry", "its full hash"),
        ("commit", "b" * 40, "Drop the retry", "no such commit"),
        ("commit", SHA, "Add the retry", "the commit does not say it"),
    ],
)
def test_a_quote_that_is_not_there_says_what_is_wrong(roots: Roots, kind: Kind, at: str, quote: str, why: str) -> None:
    found = sources.check(roots, kind, at, quote)
    assert found.check is Check.MISSING
    assert why in found.why


@pytest.mark.parametrize("at", ["../outside.txt:1", "link.txt:1", ".git/config:1", "src/../.git/config:1"])
def test_nothing_outside_the_checkout_is_read(roots: Roots, at: str) -> None:
    for quote in ("the operator's own words", "url = https://token@example.com"):
        assert sources.check(roots, "code", at, quote).why == "there is no such text file"


def test_a_source_canopy_cannot_read_is_unchecked(roots: Roots) -> None:
    assert sources.check(roots, "ticket", "PROJ-1", "must ship by May").check is Check.UNCHECKED
    alone = Roots(roots.checkout, None)
    assert sources.check(alone, "commit", SHA, "Drop the retry").check is Check.UNCHECKED
    assert sources.check(alone, "document", "design.md:1", "The queue is").why == "no document was attached"
