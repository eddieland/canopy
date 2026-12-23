"""Whether a finding's location is on a line someone confirmed, or another finding's (DESIGN §47)."""

from __future__ import annotations

import pytest

from canopy.core import finding_match


@pytest.mark.parametrize(
    ("one", "other", "expected"),
    [
        ("src/a.py:10", "src/a.py:13", True),
        ("src/a.py:10", "src/a.py:14", False),
        ("src/a.py:10-12", "src/a.py:15", True),
        ("./src/a.py:10", "src/a.py:10", True),
        ("src/a.py:10", "src/b.py:10", False),
        ("somewhere in src/a.py", "src/a.py:10", False),
    ],
)
def test_near(one: str, other: str, expected: bool) -> None:  # noqa: FBT001
    """Two spots are one within the tolerance in one file, whichever is asked of the other."""
    a, b = finding_match.spot(one), finding_match.spot(other)
    assert finding_match.near(a, [b]) is expected
    assert finding_match.near(b, [a]) is expected
