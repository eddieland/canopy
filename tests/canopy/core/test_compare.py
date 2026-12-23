"""Whether a figure moved between two windows: the tests a difference passes, and the one threshold they share."""

import random

import pytest

from canopy.core import compare


def runs(hits: int, n: int) -> compare.Tally:
    """A share whose every sample is a cluster of its own: a ticket's one run."""
    return compare.tally([(1, 1)] * hits + [(0, 1)] * (n - hits))


@pytest.mark.parametrize(
    ("table", "p"),
    [
        # From scipy.stats.fisher_exact, 1.18.1: the lady tasting tea first, then lopsided ones, one of them large.
        ((3, 4, 1, 4), 0.4857142857),
        ((14, 112, 9, 31), 0.0490851644),
        ((0, 40, 5, 12), 0.0003047373),
        ((1200, 16_000, 350, 4_000), 0.0089947262),
        ((0, 10, 0, 30), 1.0),
        ((10, 10, 30, 30), 1.0),
    ],
)
def test_fisher_s_exact_test_gives_the_reference_s_figures(table: tuple[int, int, int, int], p: float) -> None:
    """The odds of a table no likelier than this one, and the same read the other way around."""
    hits, n, other_hits, other_n = table
    assert compare.fisher(hits, n, other_hits, other_n) == pytest.approx(p, rel=1e-6)
    assert compare.fisher(other_hits, other_n, hits, n) == pytest.approx(p, rel=1e-6)


def test_a_share_that_moved_is_surer_the_more_samples_say_so() -> None:
    """The same two shares, of ten times as many runs; and a share that stayed where it was, never sure."""
    few, many = (compare.shares_differ(runs(k, 10 * k), runs(3 * k, 10 * k)) for k in (3, 30))
    assert many < 0.001
    assert few > 0.05
    assert compare.shares_differ(runs(5, 50), runs(2, 20)) == pytest.approx(1)
    assert compare.shares_differ(runs(0, 40), runs(0, 10)) == 1
    assert compare.shares_differ(compare.Tally(), runs(3, 10)) == 1


def test_one_ticket_s_runs_failing_together_are_one_story() -> None:
    """Eight failures on one ticket move the share as far as eight tickets' do, and are not nearly as sure."""
    before = runs(4, 100)
    spread = runs(8, 30)
    together = compare.tally([(8, 8), *[(0, 1)] * 22])
    assert (together.hits, together.n, together.share) == (spread.hits, spread.n, spread.share)
    assert compare.shares_differ(before, spread) < 0.01
    assert compare.shares_differ(before, together) > 0.2


def test_a_rank_sum_asks_which_window_s_values_sit_higher() -> None:
    """The normal approximation with its corrections, as scipy gives it, whichever window is named first."""
    before, after = [1.1, 2.2, 3.3, 4.4, 5.5, 6.6], [4.0, 7.0, 8.0, 9.0, 10.0]
    # scipy.stats.mannwhitneyu(before, after, method="asymptotic"), 1.18.1
    assert compare.rank_sum(before, after) == pytest.approx(0.0357637666)
    assert compare.rank_sum(after, before) == pytest.approx(compare.rank_sum(before, after))
    # Ties share their ranks.
    assert compare.rank_sum([1, 2, 2, 3], [2, 3, 3, 4]) == pytest.approx(0.1720337089)
    assert compare.rank_sum([5] * 20, [5] * 20) == 1
    assert compare.rank_sum([], [1, 2]) == 1


def test_one_huge_value_does_not_move_a_window() -> None:
    """A hundred-dollar ticket among ten of two dollars says nothing of the other nine."""
    before = [2 + i / 100 for i in range(40)]
    assert compare.rank_sum(before, [2.05 + i / 40 for i in range(9)] + [100.0]) > 0.05


def test_figures_tested_together_share_one_threshold() -> None:
    """Each is held to what is left of 5% over those not passed yet, and one that fails stops the rest."""
    assert compare.sure([0.04]) == [True]
    assert compare.sure([0.04, 0.9]) == [False, False]
    assert compare.sure([0.03, 0.001, 0.02, 0.8]) == [False, True, False, False]
    assert compare.sure([0.024, 0.001, 0.016]) == [True, True, True]
    assert compare.sure([]) == []


def test_a_window_where_nothing_changed_is_quiet_nineteen_times_in_twenty() -> None:
    """Thirty figures of one share, drawn a thousand times: at 95% each, most draws would cry wolf; together, few do."""
    draw = random.Random(7)  # noqa: S311  (a seeded sample, no secret)
    alone = together = 0
    for _ in range(1000):
        ps = []
        for _ in range(30):
            before = sum(draw.random() < 0.15 for _ in range(120))
            after = sum(draw.random() < 0.15 for _ in range(30))
            ps.append(compare.shares_differ(runs(before, 120), runs(after, 30)))
        alone += any(p < 0.05 for p in ps)
        together += any(compare.sure(ps))
    assert alone > 500
    assert together <= 50
