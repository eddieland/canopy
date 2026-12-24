"""The operator's rulings on the patterns of disagreement `canopy agreement` finds (DESIGN §37; ROADMAP M38).

The operator rules once per pattern, so a pattern ruled here is not asked about again, nor counted against its row.
Only the overseer's mistakes are here. Where the overseer was right, the derivation is fixed instead, so the pattern
ends, and one that comes back is asked about again. A disagreement about the phase alone needs no ruling: it never
counts.

A ruling is of the pattern the operator saw, and no wider: another decision, another guard's refusal, or a phase left
beside it is another pattern. So the one on `approved` of 2026-12-16 (#388), a `resume` for review refused
`unauthorized`, is not here: the journal keeps no reason of a refused `resume`, and one for a reply the derivation
missed would read the same. A new one is an entry here, in a PR that cites the section of MEASUREMENTS that records it.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from canopy.core.vocab import Phase


@dataclass(frozen=True)
class Ruling:
    """One pattern of a row's disagreements, ruled the overseer's mistake."""

    row: str
    #: The day it was ruled, and the title of the MEASUREMENTS section that records it.
    ruled: str
    section: str
    #: What the pattern shares, as `agreement.Pattern` has it.
    decided: Sequence[str] = ()
    refused: Sequence[str] = ()
    left: Sequence[str] = ()


RULINGS: Final[Sequence[Ruling]] = (
    # It asked for a review of a head canopy had reviewed, and recorded nothing else (#2681).
    Ruling(
        Phase.GREEN_UNREVIEWED,
        "2026-12-16",
        "2026-12-22: M38, the green row's disagreements",
        refused=("reviewed",),
    ),
)


def ruling(row: str, *, decided: Sequence[str], refused: Sequence[str], left: Sequence[str]) -> Ruling | None:
    """Find the ruling on one pattern of `row`'s disagreements, each of its sequences distinct and sorted.

    Returns:
        The ruling, or None for a pattern not ruled on.
    """
    shared = (row, tuple(decided), tuple(refused), tuple(left))
    return next((r for r in RULINGS if (r.row, tuple(r.decided), tuple(r.refused), tuple(r.left)) == shared), None)
