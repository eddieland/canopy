"""What a sample can say, and how surely: its middle, its spread, a share's interval, and when it is too thin.

Every report that reads a figure from the journal's runs or tickets reads it from few of them, some weeks from one or
two. These are the figures' shared rules, so no page says from three runs what another says from three hundred. Plain
arithmetic on values the caller read: nothing here reads the journal.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable

#: Under how many samples a median, a rate, or a difference says too little to be read: it is shown with its count, as
#: too few to say.
THIN_BELOW: Final = 10
#: The standard normal's quantile for a 95% interval, both tails.
_Z95: Final = 1.959963984540054


def thin(n: int) -> bool:
    """Whether `n` samples are too few to say anything from.

    Returns:
        True under `THIN_BELOW`.
    """
    return n < THIN_BELOW


def median(values: Iterable[float]) -> float | None:
    """The middle of `values`: half are at or under it, half at or over.

    Returns:
        The median, the mean of the two middle values of an even count; None with no values.
    """
    return quantile(list(values), 0.5)


def quantile(values: Collection[float], q: float) -> float | None:
    """The value a share `q` of `values` is at or under, between two of them by how far it falls from each.

    The linear rule numpy, R (type 7), and a spreadsheet's PERCENTILE.INC share, so a figure can be checked in any.

    Returns:
        The quantile; None with no values.

    Raises:
        ValueError: `q` is not from 0 to 1.
    """
    if not 0 <= q <= 1:
        msg = f"a quantile is from 0 to 1, not {q}"
        raise ValueError(msg)
    if not values:
        return None
    ordered = sorted(values)
    at = (len(ordered) - 1) * q
    under = math.floor(at)
    low, high = ordered[under], ordered[math.ceil(at)]
    return low + (high - low) * (at - under)


def wilson(successes: int, n: int) -> tuple[float, float]:
    """The 95% Wilson score interval of a share, `successes` of `n`: where the true share plausibly lies.

    Unlike the share give or take its standard error, it stays within 0 and 1, and is still wide at none or all of a
    few: 3 of 3 is from 0.44, not certainly 1.

    Returns:
        Its low and high ends, each from 0 to 1; the whole of 0 to 1 with no samples, which say nothing.

    Raises:
        ValueError: `successes` is not from 0 to `n`.
    """
    if not 0 <= successes <= n:
        msg = f"{successes} of {n} is no share"
        raise ValueError(msg)
    if n == 0:
        return 0.0, 1.0
    share, square = successes / n, _Z95**2
    middle = (share + square / (2 * n)) / (1 + square / n)
    half = _Z95 * math.sqrt(share * (1 - share) / n + square / (4 * n**2)) / (1 + square / n)
    # Exact at the ends, where the arithmetic alone leaves a rounding error past none or short of all.
    return (0.0 if successes == 0 else middle - half), (1.0 if successes == n else middle + half)
