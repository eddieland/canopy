"""Rates as canopy reports them: a count, its interval, or too few (DESIGN §48)."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from canopy.core import stats


@pytest.mark.parametrize(
    ("hits", "of", "low", "high"),
    [
        # The Wilson score interval by hand with z = 1.96: (p + z²/2n ± z√(p(1-p)/n + z²/4n²)) / (1 + z²/n).
        (7, 10, 0.3968, 0.8922),
        (5, 10, 0.2366, 0.7634),
        (0, 10, 0.0, 0.2775),
        (10, 10, 0.7225, 1.0),
        (15, 30, 0.3315, 0.6685),
    ],
)
def test_the_interval_is_wilsons(hits: float, of: int, low: float, high: float) -> None:
    """A rate's interval is the 95% Wilson score interval."""
    assert stats.Rate(hits, of).interval == pytest.approx((low, high), abs=1e-4)


def test_a_rate_in_words() -> None:
    """Ten cases read as a range, nine as too few, and a case half found as half."""
    assert str(stats.Rate(7, 10)) == "7 of 10 (95% interval 40% to 89%)"
    assert str(stats.Rate(6.5, 10)).startswith("6.5 of 10 (")
    assert str(stats.Rate(7, 9)) == "7 of 9, too few to read as a rate"


def test_no_case_says_nothing() -> None:
    """With no case scored there is no rate, and it could be anything."""
    nothing = stats.Rate(0, 0)
    assert nothing.share is None
    assert nothing.interval == (0.0, 1.0)
    assert nothing.too_few


@given(st.integers(1, 500).flatmap(lambda n: st.tuples(st.floats(0, n), st.just(n))))
def test_the_interval_holds_its_rate(counted: tuple[float, int]) -> None:
    """The interval stays within 0 to 1 and never leaves its own rate out."""
    rate = stats.Rate(*counted)
    low, high = rate.interval
    assert rate.share is not None
    assert 0 <= low <= rate.share <= high <= 1
