"""The briefs a workspace keeps (DESIGN §49), each in a private directory of its own, `<state_dir>/briefs/<number>/`.

`brief.json` holds the brief, what canopy found of each quote, and what it was written from: a repository at a commit,
the operator's words, the tickets they named, and the documents they attached, which are beside it with the run's
prompt and log. Nothing of a brief is in the journal, and no agent is given one but its second reader.
"""

from __future__ import annotations

import contextlib
from collections.abc import Mapping, Sequence
from enum import StrEnum
from pathlib import Path
from typing import Final

from pydantic import BaseModel, ConfigDict, ValidationError

from canopy.briefs import result, second, sources
from canopy.infra import logs

#: Where a workspace keeps its briefs, in the state directory.
BRIEFS_DIR: Final = "briefs"
#: In a brief's own directory: the brief, and the documents it was written from.
BRIEF_FILE: Final = "brief.json"
DOCUMENTS_DIR: Final = "documents"


class Status(StrEnum):
    """How a brief's run ended."""

    DONE = "done"
    #: The agent said it could not write one.
    FAILED = "failed"
    #: The agent ended without a result canopy takes.
    UNKNOWN = "unknown"
    TIMEOUT = "timeout"
    #: Something but the agent failed.
    CRASHED = "crashed"


class Mark(StrEnum):
    """How far a claim is shown to be true: the agent's word, held to what canopy found of its quotes."""

    #: The words quoted are where the brief says. That they bear the claim out is the agent's word.
    FACT = "fact"
    #: Called a fact on a source canopy cannot read, a ticket.
    UNCHECKED = "fact, unchecked"
    #: Called a fact, or inferred, and no quote of it is where the brief says.
    UNSUPPORTED = "unsupported"
    #: Follows from lines the brief cites, at least one of them found. That it does is the agent's word.
    INFERRED = "inferred"
    GUESS = "guess"


class Quote(BaseModel):
    """What canopy found of one quote."""

    model_config = ConfigDict(extra="ignore", frozen=True, defer_build=True)

    #: The item that cites it, such as `A1`.
    item: str
    check: sources.Check
    why: str = ""


class Second(BaseModel):
    """What came of the second reader: how its run ended, and its reading when that was one of this brief."""

    model_config = ConfigDict(extra="ignore", frozen=True, defer_build=True)

    status: Status
    #: canopy's note on how the run ended, when it did not end `done`.
    note: str = ""
    cost_usd: float | None = None
    reading: second.Reading | None = None


class Brief(BaseModel):
    """One brief, as kept: what it was written from, how its run ended, and what the agent reported."""

    model_config = ConfigDict(extra="ignore", frozen=True, defer_build=True)

    number: int
    started_at: str
    repo: str
    #: The repository's clone URL, for links to its lines at `commit`.
    url: str
    branch: str
    commit: str
    about: str = ""
    tickets: Sequence[str] = ()
    documents: Sequence[str] = ()
    status: Status
    #: canopy's note on how the run ended, when it did not end `done`.
    note: str = ""
    cost_usd: float | None = None
    report: result.Report | None = None
    #: What canopy found of each quote, in the order `result.cited` gives them.
    quotes: Sequence[Quote] = ()
    #: What came of its second reader; None when none was asked.
    second_reading: Second | None = None

    def verdicts(self) -> Mapping[str, second.Verdict]:
        """What the second reader found, by the name of the item, question, or sentence of the summary.

        Returns:
            Its verdicts; none without a reading that is done.
        """
        reading = self.second_reading.reading if self.second_reading is not None else None
        return {verdict.item: verdict for verdict in reading.verdicts} if reading is not None else {}

    def lowered(self) -> Mapping[str, result.Basis]:
        """The claims the second reader found earned less than the brief gave them; it never raises one.

        Returns:
            The basis each earned, by its item's name.
        """
        verdicts = self.verdicts()
        return {
            ref: earned
            for ref, item in (result.items(self.report) if self.report is not None else ())
            if isinstance(item, result.Claim)
            and ref in verdicts
            and (earned := verdicts[ref].basis) is not None
            and second.lower(item.basis, earned)
        }

    def marks(self) -> Mapping[str, Mark]:
        """Each claim's mark by its item's name, on the basis `lowered` leaves it; an unknown claims nothing, so none.

        Returns:
            The marks, in the order the brief shows the items.
        """
        if self.report is None:
            return {}
        lowered = self.lowered()
        return {
            ref: _mark(lowered.get(ref, item.basis), [q.check for q in self.quotes if q.item == ref])
            for ref, item in result.items(self.report)
            if isinstance(item, result.Claim)
        }


def checked(report: result.Report, roots: sources.Roots) -> list[Quote]:
    """Look for every quote of `report` in `roots`.

    Returns:
        What was found of each, in the order `result.cited` gives them.
    """
    found: list[Quote] = []
    for ref, source in result.cited(report):
        looked = sources.check(roots, source.kind, source.at, source.quote)
        found.append(Quote(item=ref, check=looked.check, why=looked.why))
    return found


def new_dir(state_dir: Path) -> tuple[int, Path]:
    """Make the next brief's directory, private to the operator.

    Returns:
        The brief's number, one past the highest kept, and its directory.
    """
    parent = state_dir / BRIEFS_DIR
    parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    number = max(_numbers(parent), default=0) + 1
    while True:
        where = parent / str(number)
        with contextlib.suppress(FileExistsError):
            where.mkdir(mode=0o700)
            return number, where
        number += 1


def save(state_dir: Path, brief: Brief) -> Path:
    """Keep `brief` in its own directory, readable only by the operator.

    Returns:
        The file it is in.
    """
    path = state_dir / BRIEFS_DIR / str(brief.number) / BRIEF_FILE
    logs.write_private(path, brief.model_dump_json(indent=2) + "\n")
    return path


def load(state_dir: Path, number: int) -> Brief | None:
    """Read brief `number`.

    Returns:
        The brief, or None when there is none, or its file is not one canopy wrote.
    """
    try:
        return Brief.model_validate_json((state_dir / BRIEFS_DIR / str(number) / BRIEF_FILE).read_bytes())
    except (OSError, ValidationError):
        return None


def listed(state_dir: Path) -> list[Brief]:
    """Every brief the workspace keeps.

    Returns:
        The briefs, newest first, without one whose file cannot be read.
    """
    numbers = sorted(_numbers(state_dir / BRIEFS_DIR), reverse=True)
    return [brief for number in numbers if (brief := load(state_dir, number)) is not None]


def _numbers(parent: Path) -> list[int]:
    if not parent.is_dir():
        return []
    return [int(entry.name) for entry in parent.iterdir() if entry.name.isascii() and entry.name.isdecimal()]


def _mark(basis: result.Basis, checks: Sequence[sources.Check]) -> Mark:
    if basis == "guess":
        return Mark.GUESS
    fact = basis == "fact"
    if sources.Check.FOUND in checks:
        return Mark.FACT if fact else Mark.INFERRED
    if sources.Check.UNCHECKED not in checks:
        return Mark.UNSUPPORTED
    return Mark.UNCHECKED if fact else Mark.GUESS
