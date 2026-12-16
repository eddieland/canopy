"""`text.quoted`: untrusted text as a Markdown quote that no line of it can leave; `text.head`, long output cut."""

import re
from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from canopy.infra import text


def test_quoted_prefixes_every_line_and_drops_control_characters() -> None:
    assert text.quoted("one\r\n## two\n\nthree\x1b[2J") == "> one\n> ## two\n> \n> three [2J"


def test_quoted_empty_text_is_one_empty_quote_line() -> None:
    assert text.quoted("") == "> "


@given(st.text())
def test_no_line_of_quoted_text_leaves_the_quote(value: str) -> None:
    assert all(line.startswith("> ") for line in text.quoted(value).split("\n"))


def test_tail_keeps_the_last_lines_then_the_last_characters_of_printable_text() -> None:
    assert text.tail("\n a\x07\nb\r\nc\n\n", lines=2, chars=100) == "b\nc"
    assert text.tail("one\ntwo\nthree", lines=5, chars=7) == "o\nthree"
    assert text.tail(" \n\t\n", lines=5, chars=100) == ""


def test_head_keeps_text_that_fits_as_it_is() -> None:
    assert text.head("one\ntwo", 7) == "one\ntwo"


def test_head_cuts_at_a_line_and_says_how_many_lines_it_left_out_and_where_they_are() -> None:
    said = "first line\nsecond\nthird\nfourth"

    assert text.head(said, 17) == "first line\nsecond\n[2 more lines not shown]"
    assert text.head(said, 16, whole_in=Path("/ws/.canopy/canopy.log")) == (
        "first line\n[3 more lines not shown; the whole is in /ws/.canopy/canopy.log]"
    )


def test_head_cuts_a_first_line_too_long_to_keep_whole() -> None:
    assert text.head("0123456789\nnext", 8) == "01234...\n[1 more line not shown]"
    assert text.head("0123456789", 8) == "01234..."
    assert text.head("0123456789", 8, whole_in=Path("log")) == "01234...\n[the whole is in log]"


@given(st.text(), st.integers(min_value=0, max_value=50))
def test_head_keeps_only_whole_lines_of_text_cut_after_its_first(value: str, limit: int) -> None:
    """What is kept is the first lines whole, within `limit`, or the first line cut; the marker counts the rest."""
    out = text.head(value, limit)
    if len(value) <= limit:
        assert out == value
        return
    lines = value.splitlines()
    *body, last = out.split("\n")
    if re.fullmatch(r"\[\d+ more lines? not shown\]", last):
        assert last == f"[{len(lines) - len(body)} more line{'s' if len(lines) - len(body) != 1 else ''} not shown]"
    else:
        body.append(last)
    assert len("\n".join(body)) <= limit
    if body == lines[: len(body)]:
        return
    [cut] = body
    assert lines[0].startswith(cut.removesuffix("...")) if limit >= len("...") else cut == lines[0][:limit]
