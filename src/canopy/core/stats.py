"""What a count of cases may claim as a rate: the count, its 95% interval, or that there are too few (DESIGN §48).

`canopy review eval` reads its rates here, and the trials' report takes its threshold for too few. The case is the unit:
a caller that runs one several times counts it once, as the share of its runs that hit.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from statistics import NormalDist
from typing import Final

#: Fewer cases than this, and a count of them is not read as a rate.
TOO_FEW: Final = 10
#: The z of a 95% interval.
_Z: Final = NormalDist().inv_cdf(0.975)


@dataclass(frozen=True)
class Rate:
    """How many cases of how many, read as a rate only when there are enough of them; as text, its words."""

    #: The cases that hit. A case run several times adds the share of its runs that hit, so this may be a fraction.
    hits: float
    #: The cases scored, each once however often it ran.
    of: int

    @property
    def share(self) -> float | None:
        """The rate itself, from 0 to 1; None when no case is scored."""
        return self.hits / self.of if self.of else None

    @property
    def interval(self) -> tuple[float, float]:
        """The rate's 95% Wilson score interval, from 0 to 1; the whole range when no case is scored."""
        p, n = self.share, self.of
        if p is None:
            return 0.0, 1.0
        scale = 1 + _Z**2 / n
        center = (p + _Z**2 / (2 * n)) / scale
        half = _Z * math.sqrt(p * (1 - p) / n + _Z**2 / (4 * n**2)) / scale
        # At a share of 0 or 1 one end is the share itself, which rounding can put just inside it.
        return max(0.0, min(p, center - half)), min(1.0, max(p, center + half))

    @property
    def too_few(self) -> bool:
        """Whether there are too few cases to read as a rate."""
        return self.of < TOO_FEW

    def __str__(self) -> str:
        """Return `7 of 10 (95% interval 40% to 89%)`, or its count and that it is too few."""
        count = f"{round(self.hits, 2):g} of {self.of}"
        if self.too_few:
            return f"{count}, too few to read as a rate"
        low, high = self.interval
        return f"{count} (95% interval {low:.0%} to {high:.0%})"
