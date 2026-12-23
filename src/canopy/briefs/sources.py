"""Whether the words a brief quotes are where it says they are (DESIGN §49).

canopy reads the source itself: a line of the checkout or of an attached document, or a commit's own record. It shows
that the words are there, and nothing of whether they bear the claim out. A ticket is read only through the runtime's
servers, which the harness never reaches (D003), so a quote of one is `unchecked`, and shown so.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Final, Literal

type Kind = Literal["code", "document", "commit", "ticket"]

#: The fewest characters of a quote: shorter ones, such as a closing bracket, are on some line of every file.
MIN_QUOTE: Final = 8
#: The most lines a source may name: a wider range points at nothing.
MAX_LINES: Final = 60
#: How many lines before or after the ones named a quote may be: an agent miscounts by a line or two.
TOLERANCE: Final = 2
#: The largest file read for a quote.
_MAX_BYTES: Final = 4 * 1024 * 1024
_LINES_RE: Final = re.compile(r"(?P<path>[^:]+):(?P<first>[1-9][0-9]{0,6})(?:-(?P<last>[1-9][0-9]{0,6}))?")
_COMMIT_RE: Final = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


class Check(StrEnum):
    """What canopy found of a quote."""

    #: The words are where the brief says.
    FOUND = "found"
    #: They are not.
    MISSING = "missing"
    #: canopy cannot read that source.
    UNCHECKED = "unchecked"


@dataclass(frozen=True)
class Lines:
    """The lines a source names, of a file by its path from the root of the checkout or the documents."""

    path: str
    first: int
    last: int


@dataclass(frozen=True)
class Found:
    """What became of one quote, and why when it is not found."""

    check: Check
    why: str = ""


@dataclass(frozen=True)
class Roots:
    """What quotes are looked for in: the checkout, the operator's documents, and a commit's record by its hash."""

    checkout: Path
    documents: Path | None
    #: A commit's hash, author, date, and message; None for a commit the repository does not have. None reads none.
    commit: Callable[[str], str | None] | None = None


def lines_of(at: str) -> Lines | None:
    """The file and lines `at` names, `path:12` or `path:12-18`.

    Returns:
        Them, or None when `at` is not of that form, ends before it starts, or spans more than `MAX_LINES`.
    """
    found = _LINES_RE.fullmatch(at)
    if found is None:
        return None
    first = int(found["first"])
    last = int(found["last"] or first)
    return Lines(found["path"], first, last) if first <= last < first + MAX_LINES else None


def check(roots: Roots, kind: Kind, at: str, quote: str) -> Found:
    """Look for `quote` at `at`, comparing words alone: a run of blank space, a line break too, matches any other.

    Returns:
        Whether it is there, with what is wrong when it is not.
    """
    match kind:
        case "ticket":
            return Found(Check.UNCHECKED)
        case "commit":
            return _in_commit(roots, at, quote)
        case "code":
            return _in_file(roots.checkout, at, quote)
        case "document":
            if roots.documents is None:
                return Found(Check.MISSING, "no document was attached")
            return _in_file(roots.documents, at, quote)


def _in_commit(roots: Roots, at: str, quote: str) -> Found:
    if _COMMIT_RE.fullmatch(at) is None:
        return Found(Check.MISSING, "a commit is named by its full hash")
    if roots.commit is None:
        return Found(Check.UNCHECKED)
    record = roots.commit(at)
    if record is None:
        return Found(Check.MISSING, "the repository has no such commit")
    return Found(Check.FOUND) if _words(quote) in _words(record) else Found(Check.MISSING, "the commit does not say it")


def _in_file(root: Path, at: str, quote: str) -> Found:
    named = lines_of(at)
    if named is None:
        return Found(Check.MISSING, f"write it as path:12 or path:12-18, at most {MAX_LINES} lines")
    text = _read(root, named.path)
    if text is None:
        return Found(Check.MISSING, "there is no such text file")
    # Split at line feeds alone, as editors and GitHub number lines.
    lines = text.split("\n")
    wanted = _words(quote)
    near = lines[max(0, named.first - 1 - TOLERANCE) : named.last + TOLERANCE]
    if wanted in _words("\n".join(near)):
        return Found(Check.FOUND)
    if wanted in _words(text):
        number = next((n for n, line in enumerate(lines, 1) if wanted in _words(line)), None)
        where = f"line {number}" if number is not None else "other lines"
        return Found(Check.MISSING, f"those words are on {where}, not there")
    return Found(Check.MISSING, "the file does not say it")


def _read(root: Path, path: str) -> str | None:
    """The text of the file at `path` under `root`, never one a link or `..` leads out of it to, nor git's own.

    Returns:
        The text, or None when there is no such regular file, it is too large, or it is not UTF-8.
    """
    try:
        base = root.resolve()
        file = (base / path).resolve()
        inside = file.is_relative_to(base) and file.relative_to(base).parts[:1] != (".git",)
        if not inside or not file.is_file() or file.stat().st_size > _MAX_BYTES:
            return None
        return file.read_text(encoding="utf-8")
    except (OSError, ValueError):
        return None


def _words(text: str) -> str:
    return " ".join(text.split())
