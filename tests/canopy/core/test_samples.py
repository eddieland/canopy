"""The reports' shared rules for what a sample can say."""

import math
import statistics
from typing import Final

import pytest
from hypothesis import given
from hypothesis import strategies as st

from canopy.core import samples

FINITE: Final = st.floats(min_value=-1e9, max_value=1e9)


def test_a_sample_is_thin_under_ten() -> None:
    """Nine say too little; ten are enough."""
    assert [samples.thin(n) for n in (0, 1, 9, 10, 500)] == [True, True, True, False, False]


def test_the_middle_of_an_even_count_is_between_its_two() -> None:
    """The median of an even count is the mean of its middle two, and of none, none."""
    assert samples.median([]) is None
    assert samples.median([4.0]) == 4.0
    assert samples.median([3, 1, 2]) == 2
    assert samples.median(x for x in (4, 1, 3, 2)) == 2.5


def test_a_quantile_falls_between_values_as_a_spreadsheet_s_does() -> None:
    """The figures are PERCENTILE.INC's and numpy's default's for the same values."""
    values = [15, 20, 35, 40, 50]
    assert samples.quantile(values, 0) == 15
    assert samples.quantile(values, 0.4) == pytest.approx(29)
    assert samples.quantile(values, 0.9) == pytest.approx(46)
    assert samples.quantile(values, 1) == 50
    assert samples.quantile([], 0.9) is None
    for q in (-0.1, 1.1, math.nan):
        with pytest.raises(ValueError, match="a quantile is from 0 to 1"):
            samples.quantile(values, q)


@given(st.lists(FINITE, min_size=1))
def test_the_median_is_the_standard_library_s(values: list[float]) -> None:
    """Whatever the values, the middle is the one `statistics` finds."""
    assert samples.median(values) == pytest.approx(statistics.median(values))


def test_wilson_s_interval_matches_published_figures() -> None:
    """The ends are those a reference gives, and no samples say nothing."""
    assert samples.wilson(0, 0) == (0.0, 1.0)
    # Newcombe (1998), table I, method 3: 81 of 263, 15 of 148, 0 of 20, 1 of 29.
    for successes, n, low, high in ((81, 263, 0.2553, 0.3662), (15, 148, 0.0624, 0.1605), (1, 29, 0.0061, 0.1718)):
        assert samples.wilson(successes, n) == pytest.approx((low, high), abs=5e-5)
    assert samples.wilson(0, 20) == pytest.approx((0, 0.1611), abs=5e-5)
    assert samples.wilson(3, 3) == pytest.approx((0.4385, 1), abs=5e-5)


@given(st.integers(min_value=1, max_value=10_000).flatmap(lambda n: st.tuples(st.integers(0, n), st.just(n))))
def test_wilson_s_interval_holds_the_share(counted: tuple[int, int]) -> None:
    """The interval is within 0 and 1 and around the share seen."""
    successes, n = counted
    low, high = samples.wilson(successes, n)
    assert 0 <= low <= successes / n <= high <= 1


@pytest.mark.parametrize(("successes", "n"), [(-1, 3), (4, 3), (0, -1)])
def test_a_share_of_more_than_all_is_refused(successes: int, n: int) -> None:
    """A caller that counted wrong is told, not handed an interval."""
    with pytest.raises(ValueError, match="is no share"):
        samples.wilson(successes, n)
