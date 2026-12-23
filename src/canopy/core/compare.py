"""Whether a figure moved between two windows of the journal, and how surely, so a report says only what did.

Reports compare a short window with a longer one before it, and two samples of anything differ. These are the tests a
difference has to pass to be said, in plain arithmetic on what the caller read: nothing here reads the journal.

- A share, such as the runs that failed, is tested twice, and the less sure answer counts. Fisher's exact test holds
  for a handful of runs, where the usual two-proportion z does not. The z beside it takes each share's variance over
  its tickets, not its runs, since one ticket's runs fail together: a ticket that failed eight times is one story.
- A median, such as a ticket's cost, is tested by the rank sum (Mann-Whitney), which asks whether one window's values
  sit above the other's and which one ticket of a hundred dollars cannot sway. Quartiles that do not overlap would ask
  the same without counting how many values there are: too much of a hundred, and too little of ten.

A report asks this of many figures at once, and at 95% one in twenty that never moved would pass. So `sure` holds the
whole set of them to one 5% (Holm's step-down): in a window where nothing changed, the odds that a report says anything
moved are at most one in twenty, however its figures depend on each other. That is of the figures tested: what a report
only counts, such as a failure it had never seen before, is outside it, and has to say so where it is shown.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from canopy.core.samples import median

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Sequence

#: The odds a report takes of saying something moved when nothing did, over every figure it tests together.
LEVEL: Final = 0.05
#: The least a share moves to be worth saying, as a difference of shares: 3 points. Thousands of runs make a
#: difference of a tenth of a point sure, and no more use to anyone.
MIN_SHARE_CHANGE: Final = 0.03
#: The least a median moves to be worth saying, as a share of what it was: a fifth.
MIN_MEDIAN_CHANGE: Final = 0.2
#: What of a rounding error two equally likely tables may differ by, so each counts beside the other.
_TIE: Final = 1 + 1e-7


@dataclass(frozen=True)
class Tally:
    """A share of a window's samples, `hits` of `n`, with how they gather in clusters: a ticket's runs, together.

    The sums are over the clusters, each of `size` samples with `hits` among them, so a variance needs no list.
    """

    hits: int = 0
    n: int = 0
    #: The clusters' hits squared, their hits times their sizes, and their sizes squared, each summed.
    hits_squared: int = 0
    hits_sized: int = 0
    sizes_squared: int = 0

    @property
    def share(self) -> float | None:
        """The share; None of no samples."""
        return self.hits / self.n if self.n else None


def tally(clusters: Iterable[tuple[int, int]]) -> Tally:
    """Count a share from its clusters, each its hits and its size.

    Returns:
        The share.
    """
    hits = n = hits_squared = hits_sized = sizes_squared = 0
    for hit, size in clusters:
        hits += hit
        n += size
        hits_squared += hit * hit
        hits_sized += hit * size
        sizes_squared += size * size
    return Tally(hits, n, hits_squared, hits_sized, sizes_squared)


def shares_differ(before: Tally, after: Tally) -> float:
    """How likely two shares this far apart are when nothing changed: the less sure of the module's two tests.

    Returns:
        A two-sided p, from 0 to 1; 1 where either has no samples.
    """
    if not before.n or not after.n:
        return 1.0
    return max(fisher(before.hits, before.n, after.hits, after.n), _z_by_cluster(before, after))


def fisher(hits: int, n: int, other_hits: int, other_n: int) -> float:
    """Fisher's exact test that `hits` of `n` and `other_hits` of `other_n` are two draws of one share, two-sided.

    Returns:
        The odds of a table no likelier than this one, its row and column sums the same.
    """
    total, all_hits = n + other_n, hits + other_hits

    def log_odds(k: int) -> float:
        return _log_choose(n, k) + _log_choose(other_n, all_hits - k) - _log_choose(total, all_hits)

    here = math.exp(log_odds(hits)) * _TIE
    each = (math.exp(log_odds(k)) for k in range(max(0, all_hits - other_n), min(n, all_hits) + 1))
    return min(1.0, math.fsum(odds for odds in each if odds <= here))


def medians_differ(before: Collection[float], after: Collection[float]) -> float:
    """How likely two medians this far apart are when nothing changed: the rank sum's p, where it agrees with them.

    Returns:
        A two-sided p, from 0 to 1; 1 where the values as a whole moved the other way from their median, or not at all.
    """
    was, now = median(before), median(after)
    if was is None or now is None:
        return 1.0
    z = _rank_z(before, after)
    return _two_sided(z) if z * (now - was) > 0 else 1.0


def rank_sum(before: Collection[float], after: Collection[float]) -> float:
    """The rank-sum test that two windows' values are drawn from one distribution, two-sided.

    By the normal approximation, with its corrections for ties and continuity, which ten of each are enough for.

    Returns:
        A p, from 0 to 1; 1 where either has no values, or every value is the same.
    """
    return _two_sided(_rank_z(before, after))


def sure(ps: Sequence[float], level: float = LEVEL) -> list[bool]:
    """Which of figures tested together moved, held as a set to one `level` (Holm): the surest is asked the most.

    Returns:
        One answer per p, in their order.
    """
    found = [False] * len(ps)
    for passed, i in enumerate(sorted(range(len(ps)), key=lambda i: ps[i])):
        if ps[i] > level / (len(ps) - passed):
            break
        found[i] = True
    return found


# The two-proportion z, each share's variance taken over its clusters, and no less than its samples alone give.
def _z_by_cluster(before: Tally, after: Tally) -> float:
    if before.share is None or after.share is None:
        return 1.0
    pooled = (before.hits + after.hits) / (before.n + after.n)
    alone = pooled * (1 - pooled) * (1 / before.n + 1 / after.n)
    variance = max(alone, _variance(before) + _variance(after))
    return 1.0 if variance == 0 else _two_sided((after.share - before.share) / math.sqrt(variance))


# A share's variance as a ratio of sums over its clusters: how far each cluster's hits fall from the share of its size.
def _variance(of: Tally) -> float:
    share = of.hits / of.n
    apart = of.hits_squared - 2 * share * of.hits_sized + share**2 * of.sizes_squared
    return max(0.0, apart) / of.n**2


def _log_choose(n: int, k: int) -> float:
    return math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)


# The rank sum's z: over 0 where the later values sit higher; 0 where nothing tells them apart.
def _rank_z(before: Collection[float], after: Collection[float]) -> float:
    n, m = len(before), len(after)
    if not n or not m:
        return 0.0
    ordered = sorted([(v, False) for v in before] + [(v, True) for v in after])
    ranks = ties = 0.0
    start = 0
    while start < len(ordered):
        end = start
        while end < len(ordered) and ordered[end][0] == ordered[start][0]:
            end += 1
        # Values that tie share the middle of the ranks they fill.
        ranks += (start + 1 + end) / 2 * sum(1 for _, late in ordered[start:end] if late)
        ties += (end - start) ** 3 - (end - start)
        start = end
    total = n + m
    variance = n * m / 12 * (total + 1 - ties / (total * (total - 1)))
    if variance <= 0:
        return 0.0
    apart = ranks - m * (total + 1) / 2
    return math.copysign(max(0.0, abs(apart) - 0.5) / math.sqrt(variance), apart)


def _two_sided(z: float) -> float:
    return math.erfc(abs(z) / math.sqrt(2))
