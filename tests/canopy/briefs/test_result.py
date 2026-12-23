"""What a brief's agent may report, and what canopy sends back while it can still put it right."""

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from canopy.briefs import result
from canopy.briefs.result import Report, Where
from tests.canopy.brief_helpers import QUOTE, conflict, report, source


def _read(**changes: object) -> Report:
    return Report.model_validate(report(**changes))


def test_a_briefs_items_are_named_by_section_and_place() -> None:
    brief = _read(conflicts=[conflict()])
    assert [ref for ref, _ in result.items(brief)] == ["W1", "C1", "D1", "A1", "U1", "L1"]
    assert [(ref, cited.at) for ref, cited in result.cited(brief)] == [
        ("W1", "app.py:1"),
        ("C1", "design.md:2"),
        ("C1", "app.py:1"),
    ]


@pytest.mark.parametrize(
    ("changes", "why"),
    [
        ({"works": [{"text": "It retries.", "basis": "fact"}]}, "a fact needs a source"),
        ({"works": [{"text": "It retries.", "basis": "guess"}]}, "marked `guess` says what makes you"),
        ({"works": [{"text": "It retries.", "basis": "certain"}]}, "'fact', 'inferred' or 'guess'"),
        (
            {"works": [{"text": "It retries.", "basis": "inferred", "because": "The loop."}]},
            "what is inferred cites the lines",
        ),
        (
            {"works": [{"text": "It retries.", "basis": "inferred", "sources": [source()]}]},
            "marked `inferred` says what makes you",
        ),
        ({"conflicts": [conflict(sources=[source()])]}, "a conflict cites both sides"),
        ({"summary": ""}, "a brief has a `summary`"),
        ({"status": "failed", "summary": ""}, "a brief has a `summary`"),
        ({"unread": ""}, "a done brief has"),
        ({"assumptions": []}, "a done brief has"),
        ({"questions": [{"text": "Why?", "whom": "Them", "about": ["A2"]}]}, "about A2, and the brief has no such"),
        ({"questions": [{"text": "Why?", "whom": "Them", "about": ["the first"]}]}, "name an item by"),
        ({"works": [{"text": "It retries.", "basis": "guess", "because": "It must."}] * 6}, "at most 5"),
        ({"risk_score": 12}, "Extra inputs"),
    ],
)
def test_a_brief_that_does_not_say_what_it_rests_on_is_refused(changes: Mapping[str, Any], why: str) -> None:
    with pytest.raises(ValidationError, match=why):
        _read(**changes)


def test_a_brief_is_read_in_ten_minutes_and_its_detail_is_beside_that() -> None:
    long = {"text": "w " * 159 + "w", "basis": "guess", "because": "w " * 119 + "w"}
    whole = {**long, "sources": [source(quote="w " * 99 + "w")] * 3}
    with pytest.raises(ValidationError, match=r"words long \(.*works [0-9]+, .*\), and must be read in ten minutes"):
        _read(works=[whole] * 5)
    detailed = {"text": "It retries.", "basis": "guess", "because": "It must.", "detail": "w " * 700}
    assert result.words(_read(works=[detailed] * 5)) < 200


def test_a_failed_brief_needs_only_say_why() -> None:
    failed = Report.model_validate({"status": "failed", "summary": "The checkout is empty."})
    assert not list(result.items(failed))


@pytest.fixture
def environ(tmp_path: Path) -> dict[str, str]:
    (tmp_path / "app.py").write_text(f"{QUOTE}\n")
    return {result.WHERE_ENV: Where(checkout=tmp_path).model_dump_json()}


def test_a_brief_whose_quotes_are_there_is_taken(environ: dict[str, str]) -> None:
    claims = [
        {"text": "It retries.", "basis": "fact", "sources": [source(), source("PROJ-1", "try it thrice", "ticket")]},
        {"text": "It was two.", "basis": "fact", "sources": [source("a" * 40, "from two to three", "commit")]},
    ]
    assert result.check(_read(works=claims), environ) is None


def test_a_brief_whose_quote_is_not_there_is_refused_with_what_to_do(environ: dict[str, str]) -> None:
    claims = [{"text": "It retries.", "basis": "fact", "sources": [source(quote="RETRIES = 5")]}]
    refused = result.check(_read(works=claims), environ)
    assert refused is not None
    assert "W1 at app.py:1: the file does not say it" in refused
    assert "make the claim a guess" in refused
    # Without a checkout named, nothing can be looked for, and a failed brief has nothing to look for.
    assert result.check(_read(works=claims), {}) is None
    assert result.check(_read(status="failed", works=claims), environ) is None
