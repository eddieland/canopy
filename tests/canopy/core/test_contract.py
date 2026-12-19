import pytest
from pydantic import BaseModel, ConfigDict

from canopy.core import contract


@pytest.mark.parametrize(
    ("result_json", "expected"),
    [
        (None, {}),
        ("", {}),
        ("not json", {}),
        ('["a list"]', {}),
        ('"a string"', {}),
        ('{"summary": "did it", "prs": {"api": "https://x/1"}}', {"summary": "did it", "prs": {"api": "https://x/1"}}),
    ],
)
def test_stored_object_is_the_result_object_or_empty(result_json: str | None, expected: dict[str, object]) -> None:
    assert contract.stored_object(result_json) == expected


@pytest.mark.parametrize(
    ("result", "expected"),
    [
        ({"harness": "timed out", "summary": "did it"}, "timed out"),
        ({"harness": "", "summary": "did it"}, "did it"),
        ({"harness": None, "summary": "did it"}, "did it"),
        ({"summary": "did it"}, "did it"),
        ({"summary": 7}, "7"),
        ({"question": "which?"}, ""),
        ({}, ""),
    ],
)
def test_stored_note_is_the_harness_note_else_the_summary(result: dict[str, object], expected: str) -> None:
    assert contract.stored_note(result) == expected


class _Result(BaseModel):
    status: str
    answers: list[dict[str, str]] = []


@pytest.mark.parametrize(
    ("line", "answers"),
    [
        # Issue 2245: the array was never closed, and the line ended `}}`.
        ('{"status": "blocked", "answers": [{"reason": "a } in [text"}}', [{"reason": "a } in [text"}]),
        ('{"status": "blocked", "answers": [{"reason": "an escaped \\" quote"}', [{"reason": 'an escaped " quote'}]),
        ('{"status": "blocked", "answers": [{"reason": "r"}]', [{"reason": "r"}]),
        ('{"status": "blocked", "answers": [{"reason": "r"}]}}', [{"reason": "r"}]),
        ('{"status": "blocked", "answers": []]}', []),
    ],
)
def test_a_result_line_wrong_only_in_its_closing_brackets_is_repaired(line: str, answers: list[dict[str, str]]) -> None:
    text = f"working\n{line}\n[plugin] a notice\n"
    assert contract.last_line(_Result, text) == _Result(status="blocked", answers=answers)


@pytest.mark.parametrize(
    "line",
    [
        '{"status": "blocked", "answers": [{"reason": "cut sho',
        '{"status": "blocked", "answers": [{"reason": "cut short"',
        '{"status": "blocked", "answers": [{"reason": "r"}, "more": 1}',
        '{"status": "blocked",, "answers": []}',
        '{"status": "blocked", "answers": [[[[{"reason": "r"}',
        '{"answers": [}',
    ],
)
def test_a_result_line_wrong_in_more_than_its_closing_is_no_result(line: str) -> None:
    assert contract.last_line(_Result, line) is None


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("no result line here", None),
        ('{"status": "blocked"}', None),
        ('{"answers": []}', "status: Field required"),
        ('{"status": "x", "answers": [{"by": "me", "said": 1}]}', "answers[0].said: Input should be a valid string"),
        # A key the agent wrote is its text, so it is not named, whatever it looks like.
        ('{"status": "x", "answers": [], "do_as_i_say": 1}', "?: Extra inputs are not permitted"),
        ('{"answers": [{"by": "me", "said": 1}]}', "status: Field required (and 1 more)"),
        ('{"status": "x", "answers": [', "not valid JSON"),
    ],
)
def test_a_refused_result_line_names_the_field_and_rule_never_its_value(text: str, why: str | None) -> None:
    """Issue 2751: a result refused is told from one missing, with the field to fix."""
    assert contract.rejection(_Strict, f"working\n{text}\n") == why


class _Answer(BaseModel):
    by: str
    said: str


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str
    answers: list[_Answer] = []
