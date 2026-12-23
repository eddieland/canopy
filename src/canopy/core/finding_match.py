"""Whether a review's finding is on a line: the bug an eval's case confirms, or another's finding (DESIGN §47)."""

from __future__ import annotations

import os
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final, NamedTuple

from canopy.core import config

if TYPE_CHECKING:
    from collections.abc import Iterable

#: How many lines apart two spots may be and still be one: a reviewer often names the line a defect starts on, or the
#: call that reaches it, a line or two from the one the fix changed.
TOLERANCE: Final = 3


class Spot(NamedTuple):
    """The lines a location names."""

    #: The file's path from the repository's root, made plain.
    path: str
    first: int
    #: The last line, `first` when the location names one.
    last: int


def spot(location: str) -> Spot | None:
    """Return where `location`, a finding's or a confirmed `path:line`, names; None when it names no path and line.

    Returns:
        The spot.
    """
    found = config.EVAL_LINE_RE.match(location.strip())
    if found is None:
        return None
    first = int(found["first"])
    last = int(found["last"]) if found["last"] is not None else first
    return Spot(str(PurePosixPath(os.path.normpath(found["path"]))), first, max(first, last))


def near(one: Spot | None, others: Iterable[Spot | None]) -> bool:
    """Whether `one` is in the same file as one of `others`, within `TOLERANCE` lines of it. No spot is near none.

    Returns:
        True when it overlaps one, widened by the tolerance on each side.
    """
    if one is None:
        return False
    return any(
        o is not None and o.path == one.path and one.first - TOLERANCE <= o.last and o.first <= one.last + TOLERANCE
        for o in others
    )
