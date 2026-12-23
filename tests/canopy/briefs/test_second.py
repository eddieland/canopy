"""The second reader of a brief (DESIGN §49): a verdict on every part of it, and words that show each objection."""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from canopy.briefs import result, second
from canopy.briefs.second import Reading
from tests.canopy.brief_helpers import QUOTE, objection, reading, report


@pytest.fixture
def environ(tmp_path: Path) -> dict[str, str]:
    """What the run's server is told: the checkout, with `QUOTE` in it, and the brief `report()`."""
    (tmp_path / "app.py").write_text(f"{QUOTE}\n")
    brief = tmp_path / "brief.json"
    brief.write_text(second.given(result.Report.model_validate(report())).model_dump_json(indent=1))
    return {second.WHERE_ENV: second.Where(checkout=tmp_path, brief=brief).model_dump_json()}


def test_the_second_reader_is_given_all_the_brief_says_by_name() -> None:
    summary = "Not yet. It drops v2.1 rows, e.g. on `main`. Lines 2-3 of design.md say otherwise."
    given = second.given(result.Report.model_validate(report(summary=summary)))
    assert list(given.summary.values()) == [
        "Not yet.",
        "It drops v2.1 rows, e.g. on `main`.",
        "Lines 2-3 of design.md say otherwise.",
    ]
    assert list(given.named()) == ["S1", "S2", "S3", "W1", "D1", "A1", "U1", "L1", "Q1"]
    # What canopy found of a quote is not the second reader's to lean on, and an empty field says nothing.
    assert "detail" not in given.items["W1"]


def test_a_verdict_on_every_part_is_taken(environ: dict[str, str]) -> None:
    taken = Reading.model_validate(
        reading(
            W1=objection(),
            A1=objection("W1", "each call three times", "brief"),
            S1={"verdict": "cannot tell", "why": "Nothing says how large it is."},
        ),
    )
    assert second.check(taken, environ) is None


@pytest.mark.parametrize(
    ("changes", "why"),
    [
        ({"W1": objection(quote="RETRIES = 5")}, "W1's quote at app.py:1: the file does not say it"),
        ({"W1": objection("A9", "each call three times", "brief")}, "W1's quote at A9: the brief has no such item"),
        ({"W1": objection("A1", "each call three times", "brief")}, "W1's quote at A1: it says otherwise"),
        ({"W1": objection("design.md:1", kind="document")}, "no document was attached"),
        ({"W1": {"basis": None}}, "W1 is a claim, so its verdict says the `basis`"),
        ({"W1": {"basis": "inferred"}}, "W1 earned less than `fact`, so its verdict says why"),
        ({"W1": {"item": "W2"}}, "W1 has no verdict; the brief has no W2"),
        ({"Q1": {"item": "U1"}}, "Q1 has no verdict; U1 has 2 verdicts"),
    ],
)
def test_a_reading_that_is_not_of_the_whole_brief_is_refused(
    environ: dict[str, str],
    changes: Mapping[str, Mapping[str, object]],
    why: str,
) -> None:
    refused = second.check(Reading.model_validate(reading(**changes)), environ)
    assert refused is not None
    assert why in refused


@pytest.mark.parametrize(
    ("changes", "why"),
    [
        ({"W1": {"verdict": "wrong", "why": "It tries once."}}, "quotes the words that show it"),
        ({"W1": {**objection(), "why": ""}}, "says what fails"),
        ({"W1": {"verdict": "cannot tell"}}, "says what fails"),
        ({"W1": {"score": 3}}, "Extra inputs"),
    ],
)
def test_an_objection_that_shows_nothing_is_refused(changes: Mapping[str, Mapping[str, object]], why: str) -> None:
    with pytest.raises(ValidationError, match=why):
        Reading.model_validate(reading(**changes))


def test_a_failed_reading_says_why(environ: dict[str, str]) -> None:
    assert second.check(Reading.model_validate({"status": "failed", "summary": "No checkout."}), environ) is None
    with pytest.raises(ValidationError, match="a failed reading says why"):
        Reading.model_validate({"status": "failed"})


def test_a_quote_copied_from_the_briefs_json_is_found(environ: dict[str, str]) -> None:
    brief = report(unknowns=[{**report()["unknowns"][0], "text": 'Who reads the "late" queue?'}])
    where: dict[str, Any] = json.loads(environ[second.WHERE_ENV])
    Path(where["brief"]).write_text(second.given(result.Report.model_validate(brief)).model_dump_json())
    taken = Reading.model_validate(reading(brief, U1=objection("U1", r"the \"late\" queue", "brief")))
    assert second.check(taken, environ) is None
