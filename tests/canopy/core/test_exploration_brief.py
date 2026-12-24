"""An exploration's brief: its bounds, the Markdown canopy renders, and the rules a revision is held to (DESIGN §47)."""

from __future__ import annotations

import itertools
import re
import sys
from typing import TYPE_CHECKING, Final

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from markdown_it import MarkdownIt
from pydantic import BaseModel, ValidationError

from canopy.core import exploration_brief
from canopy.core.exploration_brief import (
    EMPTY,
    MAX_BRIEF_CHARS,
    MAX_DEAD_ENDS,
    Brief,
    Candidate,
    Changes,
    DeadEnd,
    Evidence,
    changes,
    lines,
    parse,
    refusal,
    render,
    sha256,
    size,
    stored,
    uncited,
)
from canopy.core.vocab import Confidence
from canopy.infra import procs
from tests.canopy.exploration_helpers import (
    SOURCE,
    brief,
    briefs,
    candidate,
    dead_end,
    evidence,
    question,
    sound_briefs,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from markdown_it.token import Token
    from syrupy.assertion import SnapshotAssertion

#: Markdown as canopy's pages read it (`canopy_artifacts`): CommonMark with tables and strikethrough, raw HTML off.
MARKDOWN: Final = MarkdownIt("commonmark", {"html": False}).enable(["table", "strikethrough"])
#: The blocks a rendered brief is made of: canopy's headings, paragraphs, and lists, and the quote of what it thinks.
BLOCKS: Final = frozenset(
    f"{block}_{end}"
    for block in ("heading", "paragraph", "bullet_list", "list_item", "blockquote")
    for end in ("open", "close")
) | {"inline"}
#: What a line of a rendered brief holds: text, emphasis as the model wrote it, and canopy's code spans around keys.
INLINES: Final = frozenset(
    {"text", "softbreak", "code_inline", "em_open", "em_close", "strong_open", "strong_close", "s_open", "s_close"},
)
#: Every character Markdown gives a meaning, with the white space and words between: text that tries every construct.
MARKED: Final = st.text(alphabet="#>-+*=_~|:`[]()<>!&;\\/.1a b\t\n", max_size=30)
#: A brief partway through an exploration: two candidates, one leading, a question open, and one idea ruled out.
FULL: Final = brief(
    "Deploys slow down because the cache starts cold.\nWarming it at deploy is the cheapest fix:\n\n"
    "- it needs no schema change\n- the index only helps the slowest query",
    leading="warm-cache",
    confidence=Confidence.MEDIUM,
    candidates=[
        candidate(
            "warm-cache",
            "Warm the cache at deploy",
            claim="Most of the slowdown after a deploy is cache misses, so filling the cache first removes it.",
            supports=[
                evidence("p95 is back to normal 9 minutes after each deploy", "notes/a.md"),
                evidence("misses are 80% of requests in the first minute", "log.txt"),
            ],
            against=[evidence("one deploy was slow for an hour, with a warm cache", "notes/b.md")],
        ),
        candidate("add-index", "Add an index on orders.created_at", claim="The slowest query scans the whole table."),
    ],
    open_questions=[question("hour-long", "What made the deploy of the 3rd slow for an hour?")],
    dead_ends=[dead_end("bigger-pool", "A bigger connection pool", "the pool never passes 40% in the logs")],
)


def test_a_brief_as_rendered(markdown_snapshot: SnapshotAssertion) -> None:
    assert render(FULL) == markdown_snapshot


def test_the_empty_brief_as_rendered(markdown_snapshot: SnapshotAssertion) -> None:
    assert render(EMPTY) == markdown_snapshot
    assert Brief(thinking="", confidence=Confidence.LOW) == EMPTY
    assert refusal(EMPTY, EMPTY) is None


def test_a_one_line_field_is_made_one_line_and_long_text_is_cut() -> None:
    made = candidate("a", "  two\nlines\tof  title ", claim="x" * 700)
    assert made.title == "two lines of title"
    assert (len(made.claim), made.claim[-4:]) == (exploration_brief.MAX_CLAIM, "x...")
    assert len(brief("y" * 3000).thinking) == exploration_brief.MAX_THINKING
    # What the operator reads keeps the model's own line breaks only in its prose.
    assert brief("  one\n\ntwo  ").thinking == "one\n\ntwo"


#: Fields each model takes, for a test to change one of.
GOOD: Final[Mapping[type[BaseModel], Mapping[str, object]]] = {
    Brief: {"thinking": "", "confidence": "low"},
    Candidate: {"key": "a", "title": "An idea", "claim": "What it claims."},
    DeadEnd: {"key": "a", "title": "An idea", "why": "ruled out"},
    Evidence: {"text": "what it shows", "source": SOURCE, "path": "notes/a.md"},
}


@pytest.mark.parametrize(
    ("model", "fields", "named"),
    [
        pytest.param(Candidate, {"key": "Not-A-Key"}, "key", id="key-upper-case"),
        pytest.param(Candidate, {"key": "a" * 41}, "key", id="key-too-long"),
        pytest.param(Candidate, {"key": "a\n"}, "key", id="key-line-feed"),
        pytest.param(Candidate, {"key": "1a"}, "key", id="key-digit-first"),
        pytest.param(Candidate, {"title": " \n "}, "title", id="title-blank"),
        pytest.param(Candidate, {"claim": 7}, "claim", id="claim-number"),
        pytest.param(Candidate, {"supports": [GOOD[Evidence]] * 7}, "supports", id="supports-too-many"),
        pytest.param(DeadEnd, {"why": ""}, "why", id="why-blank"),
        pytest.param(Evidence, {"source": "Docs"}, "source", id="source-no-name"),
        pytest.param(Evidence, {"path": "/etc/passwd"}, "path", id="path-absolute"),
        pytest.param(Evidence, {"path": "notes/../../private"}, "path", id="path-climbs"),
        pytest.param(Evidence, {"path": "notes/a\u202e.md"}, "path", id="path-hidden-character"),
        pytest.param(Evidence, {"path": "notes/a\n.md"}, "path", id="path-line-feed"),
        pytest.param(Evidence, {"path": "a" * 301}, "path", id="path-too-long"),
        pytest.param(Evidence, {"path": ""}, "path", id="path-empty"),
        pytest.param(Brief, {"candidates": [GOOD[Candidate]] * 9}, "candidates", id="candidates-too-many"),
        pytest.param(Brief, {"dead_ends": [GOOD[DeadEnd]] * 31}, "dead_ends", id="dead-ends-too-many"),
        pytest.param(Brief, {"confidence": "certain"}, "confidence", id="confidence-unknown"),
        pytest.param(Brief, {"notes": "more"}, "notes", id="field-unknown"),
    ],
)
def test_a_brief_out_of_shape_is_no_brief(model: type[BaseModel], fields: Mapping[str, object], named: str) -> None:
    assert model.model_validate(GOOD[model])
    with pytest.raises(ValidationError, match=named):
        model.model_validate({**GOOD[model], **fields})


def test_a_path_is_refused_where_other_text_is_cut() -> None:
    """A path cut short would name another file, so a long one is refused; so `uncited` compares what was written."""
    with pytest.raises(ValidationError, match="must be 1 to 300 characters"):
        evidence(path="a/" * 200)
    assert evidence(text="t" * 400).text.endswith("...")


def test_a_stored_brief_is_canonical_and_reads_back() -> None:
    kept = stored(FULL)
    assert parse(kept) == FULL
    assert kept.isascii()
    assert "\n" not in kept
    # The same brief, however it was built, is the same text and the same hash.
    again = Brief.model_validate_json(kept)
    assert (stored(again), sha256(again)) == (kept, sha256(FULL))
    assert sha256(FULL) != sha256(EMPTY)
    assert re.fullmatch(r"[0-9a-f]{64}", sha256(FULL))


@pytest.mark.parametrize(
    "text",
    [None, "", "not json", "[]", '{"thinking": ""}', '{"thinking": 1, "confidence": "low"}'],
)
def test_text_that_is_no_brief_parses_as_none(text: object) -> None:
    assert parse(text) is None


def test_a_brief_is_measured_as_it_is_rendered() -> None:
    assert size(FULL) == len(render(FULL))
    assert size(EMPTY) < size(FULL) < MAX_BRIEF_CHARS


def parsed(shown: Brief) -> list[Token]:
    """The blocks of `shown` as rendered and read back as Markdown, held to what a rendered brief is made of.

    Every block is one of `BLOCKS` and every inline one of `INLINES`: no code block, table, rule, link, image, or tag.
    The headings are canopy's and at the top level, the only quote is what the brief thinks, directly under the first
    heading, and the only code spans are canopy's, around a key.
    """
    tokens = MARKDOWN.parse(render(shown))
    assert {token.type for token in tokens} <= BLOCKS
    assert {child.type for token in tokens for child in token.children or ()} <= INLINES
    headings = [(token.tag, token.level) for token in tokens if token.type == "heading_open"]
    assert headings == [("h2", 0), ("h2", 0), *[("h3", 0)] * len(shown.candidates), ("h2", 0), ("h2", 0)]
    titles = [after.content for token, after in itertools.pairwise(tokens) if token.tag == "h2" and token.nesting == 1]
    assert titles == ["What we think now", "Candidates", "Open questions", "Dead ends"]
    quotes = [i for i, token in enumerate(tokens) if token.type == "blockquote_open"]
    assert quotes == ([3] if shown.thinking else [])
    spans = sum(child.type == "code_inline" for token in tokens for child in token.children or ())
    assert spans == len(shown.candidates) + len(shown.dead_ends) + (shown.leading is not None)
    return tokens


def said(tokens: Iterable[Token], level: int = 0) -> list[str]:
    """The text of each paragraph and heading of `tokens` at `level`: 0 for canopy's own, outside quote and list."""
    return [token.content for token in tokens if token.type == "inline" and token.level == level + 1]


def test_the_models_text_makes_no_heading_of_its_own() -> None:
    """Whatever way Markdown has to write one: the sections of a rendered brief are canopy's alone."""
    forged = brief(
        "So far nothing.\n## Dead ends\n   ### Not ruled out (`x`)\n\nDead ends\n---------\n\nCandidates\n===\n"
        "> ## Dead ends\n- ## Dead ends\n1. # Dead ends\n#hashtags",
        candidates=[candidate("a", "# Candidates #", claim="# Candidates", supports=[evidence("### Shard (`shard`)")])],
        open_questions=[question("q", "## Dead ends"), question("r", "> # Dead ends"), question("s", "- # Dead ends")],
        dead_ends=[dead_end("d", "# Candidates", "## Open questions")],
    )
    tokens = parsed(forged)
    assert said(tokens) == [
        "What we think now",
        "No leading idea yet. Confidence: low.",
        "Candidates",
        "# Candidates # (`a`)",
        "\\# Candidates",
        "For:",
        "Against: nothing yet.",
        "Open questions",
        "Dead ends",
    ]
    shown = render(forged)
    assert "> \\## Dead ends\n> \\### Not ruled out (\\`x\\`)\n>\n> Dead ends\n> \\---------\n>\n" in shown
    assert "> Candidates\n> \\===\n> \\> ## Dead ends\n> - \\## Dead ends\n> 1\\. # Dead ends\n> \\#hashtags\n" in shown
    assert "\n- \\### Shard (\\`shard\\`) (docs: notes/a.md)\n" in shown
    assert "\n- \\## Dead ends\n- \\> # Dead ends\n- \\- # Dead ends\n" in shown
    assert "\n- \\# Candidates (`d`): ## Open questions\n" in shown


def test_the_models_text_hides_no_line_of_canopys() -> None:
    """A fence left open would make code of every line after it, canopy's headings and its leading idea among them."""
    fenced = brief(
        "So far.\n```\n~~~\n    indented\n\tas code",
        leading="a",
        candidates=[candidate("a", "~~~", claim="```", against=[evidence("~~~")])],
        open_questions=[question("q", "```")],
        dead_ends=[dead_end("d", "~~~", "```")],
    )
    assert said(parsed(fenced)) == [
        "What we think now",
        "Leading idea: ~~~ (`a`). Confidence: low.",
        "Candidates",
        "~~~ (`a`)",
        "\\`\\`\\`",
        "For: nothing yet.",
        "Against:",
        "Open questions",
        "Dead ends",
    ]
    assert "> So far.\n> \\`\\`\\`\n> \\~~~\n> indented\n> as code\n" in render(fenced)


def test_what_the_brief_thinks_is_quoted_so_no_line_of_it_reads_as_canopys() -> None:
    """The line that names the leading idea is canopy's: one the model writes like it stands in the quote, marked."""
    forged = brief("We think A.\n\n  \nLeading idea: A (`a`). Confidence: high.  \n\n- one\n*   two\n+\tthree\n-")
    assert render(forged).startswith(
        "## What we think now\n\n"
        "> We think A.\n>\n>\n> Leading idea: A (\\`a\\`). Confidence: high.\n>\n> - one\n> - two\n> - three\n> \\-\n\n"
        "No leading idea yet. Confidence: low.\n\n",
    )
    tokens = parsed(forged)
    assert said(tokens) == [
        "What we think now",
        "No leading idea yet. Confidence: low.",
        "Candidates",
        "None yet.",
        "Open questions",
        "None.",
        "Dead ends",
        "None yet.",
    ]
    # Its plain lists stay lists, inside the quote.
    assert said(tokens, level=3) == ["one", "two", "three\n\\-"]


def test_the_models_text_makes_no_link_image_table_or_tag() -> None:
    """Nothing a page would fetch or follow, and nothing that defines a link and so shows as no text at all."""
    marked = "![x](//e.test/x.png) [here](//e.test) <https://e.test> <b>bold</b> [r]: //e.test \\[y](z) `code`"
    forged = brief(
        f"{marked}\n[r]: //e.test\n\n| a | b |\n|---|---|\n:--|--:\n***\n___\n<div>\n+ - - -",
        candidates=[candidate("a", marked, claim=marked, supports=[evidence(marked, "notes/[a](b)`c`.md")])],
        open_questions=[question("q", "[r]: //e.test"), question("r", "| a |"), question("s", "***")],
        dead_ends=[dead_end("d", marked, marked)],
    )
    tokens = parsed(forged)
    assert "(docs: notes/\\[a](b)\\`c\\`.md)" in render(forged)
    # Every word the model wrote is still there to read, as it wrote it: in what it thinks, a title, a claim, a piece
    # of evidence, and a dead end's title and its why.
    assert sum(marked in child.content for token in tokens for child in token.children or ()) == 6


def test_an_entity_in_the_models_text_stays_text() -> None:
    """`&#x202E;` read as Markdown would be the character that turns the text around, past the check that refuses it."""
    tokens = parsed(brief("Costs &#x202E;more&#8203; &amp; so on, R&D too."))
    [thinks] = [t for t in tokens if t.type == "inline" and "Costs" in t.content]
    shown = "".join(child.content for child in thinks.children or ())
    assert shown == "Costs &#x202E;more&#8203; &amp; so on, R&D too."


def test_a_brief_written_past_the_checks_is_rendered_with_its_hidden_characters_named() -> None:
    """What the journal holds may have been written by hand: the render shows all a model would read."""
    by_hand = Brief.model_construct(
        thinking="Read\u200b this\x1b[2J",
        leading=None,
        confidence=Confidence.LOW,
        candidates=(),
        open_questions=(question("q").model_copy(update={"text": "two\nlines\u202e"}),),
        dead_ends=(),
    )
    shown = render(by_hand)
    assert "> Read<U+200B> this<U+001B>\\[2J\n" in shown
    assert "- two lines<U+202E>\n" in shown


#: What a refusal says of text that looks like a credential.
LIKE_A_CREDENTIAL: Final = "its text looks like it holds a secret"


def hides(name: str) -> str:
    """What a refusal says of text that holds the hidden character `name`."""
    return f"its text holds {name}, a character that hides text"


#: A version to revise: `a` leads, `b` is in play, `gone` is ruled out, and one question is open.
BEFORE: Final = brief(
    leading="a",
    candidates=[candidate("a"), candidate("b")],
    open_questions=[question("q")],
    dead_ends=[dead_end("gone")],
)


@pytest.mark.parametrize(
    ("new", "reason"),
    [
        (
            brief(candidates=[candidate("a"), candidate("b"), candidate("a")], dead_ends=[dead_end("gone")]),
            "the brief uses the key `a` twice: each candidate and dead end has a key of its own",
        ),
        (
            brief(candidates=[candidate("a"), candidate("b")], dead_ends=[dead_end("gone"), dead_end("b")]),
            "the brief uses the key `b` twice: each candidate and dead end has a key of its own",
        ),
        (
            brief(
                candidates=[candidate("a"), candidate("b")],
                open_questions=[question("q"), question("q")],
                dead_ends=[dead_end("gone")],
            ),
            "the brief uses the key `q` for two open questions: each has a key of its own",
        ),
        (
            brief(leading="c", candidates=[candidate("a"), candidate("b")], dead_ends=[dead_end("gone")]),
            "the brief's `leading` is `c`, which is the key of none of its candidates",
        ),
        (
            brief(leading="gone", candidates=[candidate("a"), candidate("b")], dead_ends=[dead_end("gone")]),
            "the brief's `leading` is `gone`, which is the key of none of its candidates",
        ),
    ],
)
def test_a_brief_whose_keys_do_not_hold_is_refused(new: Brief, reason: str) -> None:
    assert refusal(new, BEFORE) == reason


#: What a refusal says of a candidate whose key was a dead end's, in the version before or in any canopy remembers.
RULED_OUT: Final = (
    "the key of an idea that was ruled out: what is ruled out stays so, and an idea worth a second look comes back "
    "under a new key"
)
#: What a refusal says of a dead end that left the brief with room to keep it.
NO_ROOM_NEEDED: Final = "a dead end leaves only to make room, when `dead_ends` is full or the round must prune"


@pytest.mark.parametrize(
    ("new", "reason"),
    [
        (brief(candidates=[candidate("a"), candidate("b")]), f"the brief drops the dead end `gone`: {NO_ROOM_NEEDED}"),
        (
            brief(candidates=[candidate("a"), candidate("b"), candidate("gone")]),
            f"the brief has the candidate `gone`, {RULED_OUT}",
        ),
        (
            brief(candidates=[candidate("a"), candidate("b")], dead_ends=[dead_end("gone-again")]),
            f"the brief drops the dead end `gone`: {NO_ROOM_NEEDED}",
        ),
    ],
)
def test_what_is_ruled_out_stays_ruled_out(new: Brief, reason: str) -> None:
    """So an exploration cannot go in circles: an idea ruled out is never taken up again under its key."""
    assert refusal(new, BEFORE) == reason


def test_canopy_remembers_a_dead_end_that_left_the_brief() -> None:
    """Its key is ruled out for good, though no version the rules compare still holds it."""
    remembered = frozenset({"gone", "older"})
    back = brief(candidates=[candidate("a"), candidate("b"), candidate("older")], dead_ends=[dead_end("gone")])
    assert refusal(back, BEFORE) is None
    assert refusal(back, BEFORE, ruled_out=remembered) == f"the brief has the candidate `older`, {RULED_OUT}"
    # However the round came by its duties: the leave to prune lets a dead end go, and lets none come back.
    assert (
        refusal(back, BEFORE, ruled_out=remembered, prune=True) == f"the brief has the candidate `older`, {RULED_OUT}"
    )
    renamed = brief(candidates=[candidate("a"), candidate("b"), candidate("older-again")], dead_ends=[dead_end("gone")])
    assert refusal(renamed, BEFORE, ruled_out=remembered) is None
    # A candidate held under such a key, in a journal written by hand, can still be ruled out.
    held = brief(candidates=[candidate("older")])
    assert refusal(held, held, ruled_out=remembered) == f"the brief has the candidate `older`, {RULED_OUT}"
    assert refusal(brief(dead_ends=[dead_end("older")]), held, ruled_out=remembered) is None


def test_a_dead_end_that_left_does_not_come_back_as_one_newly_ruled_out() -> None:
    """Listed again it would read as news, in the digest and to the count of rounds that found something."""
    again = brief(candidates=[candidate("a"), candidate("b")], dead_ends=[dead_end("gone"), dead_end("older")])
    assert refusal(again, BEFORE) is None
    assert refusal(again, BEFORE, ruled_out={"older"}) == (
        "the brief lists the dead end `older`, the key of an idea ruled out before that has left the brief: an idea "
        "ruled out now takes a key of its own"
    )
    # A dead end still in the brief is among what canopy remembers, and stays.
    assert refusal(BEFORE, BEFORE, ruled_out={"gone"}) is None


def test_a_dead_end_leaves_the_brief_only_to_make_room() -> None:
    """When the round must prune, or the list is full: so the bound on dead ends never keeps a candidate from one."""
    full = brief(candidates=[candidate("a")], dead_ends=[dead_end(f"d{n}") for n in range(MAX_DEAD_ENDS)])
    rest = full.dead_ends[1:]
    made_room = brief(dead_ends=[*rest, dead_end("a")])
    assert refusal(made_room, full) is None
    assert refusal(brief(candidates=[candidate("a")], dead_ends=rest), full) == (
        f"the brief drops the dead end `d0`: {NO_ROOM_NEEDED}"
    )
    assert refusal(brief(candidates=[candidate("a")], dead_ends=rest), full, prune=True) is None
    assert refusal(brief(candidates=[candidate("a")]), full, prune=True) is None
    # What left is ruled out all the same, once canopy remembers it.
    assert refusal(brief(candidates=[candidate("d0")], dead_ends=[*rest, dead_end("a")]), full) == (
        f"the brief has the candidate `d0`, {RULED_OUT}"
    )
    # A candidate never leaves that way: it is ruled out, with why, or stays.
    assert refusal(brief(dead_ends=rest), full, prune=True) == (
        "the brief drops the candidate `a`: a candidate stays, or moves to `dead_ends` with why"
    )


def test_a_candidate_stays_or_becomes_a_dead_end() -> None:
    """Nothing falls out of the brief silently: an idea no longer held is ruled out, with why."""
    dropped = brief(leading="a", candidates=[candidate("a")], dead_ends=[dead_end("gone")])
    assert refusal(dropped, BEFORE) == (
        "the brief drops the candidate `b`: a candidate stays, or moves to `dead_ends` with why"
    )
    ruled_out = brief(leading="a", candidates=[candidate("a")], dead_ends=[dead_end("gone"), dead_end("b")])
    assert refusal(ruled_out, BEFORE) is None


def test_a_revision_that_keeps_the_rules_may_follow() -> None:
    revised = brief(
        "We now think b.",
        leading="b",
        confidence=Confidence.MEDIUM,
        candidates=[candidate("b", "Reworded"), candidate("c")],
        dead_ends=[dead_end("gone", why="reworded too"), dead_end("a")],
    )
    assert refusal(revised, BEFORE) is None
    # The first version follows the empty brief, which holds nothing to keep.
    assert refusal(BEFORE, EMPTY) is None


@pytest.mark.parametrize(
    ("new", "where", "problem"),
    [
        (brief("Read this\u200b too."), "`thinking`", hides("U+200B (ZERO WIDTH SPACE)")),
        (
            brief(candidates=[candidate("a", "The token is ghp_16C7e42F292c6912E7710c838347Ae178B4a")]),
            "candidate `a`, in its `title`,",
            LIKE_A_CREDENTIAL,
        ),
        (
            brief(candidates=[candidate("a", claim="password = hunter2hunter2")]),
            "candidate `a`, in its `claim`,",
            LIKE_A_CREDENTIAL,
        ),
        (
            brief(candidates=[candidate("a", against=[evidence(), evidence("say\u202e this")])]),
            "candidate `a`, in `against[1].text`,",
            hides("U+202E (RIGHT-TO-LEFT OVERRIDE)"),
        ),
        (
            brief(open_questions=[question("q", "Is it sk-proj-abcdefghijklmnopqrstuv?")]),
            "open question `q`",
            LIKE_A_CREDENTIAL,
        ),
        (
            brief(dead_ends=[dead_end("d", why="ruled out\x1b[2K")]),
            "dead end `d`, in its `why`,",
            hides("U+001B"),
        ),
    ],
)
def test_text_that_hides_or_looks_like_a_secret_is_refused_by_where_it_is_never_by_what_it_says(
    new: Brief,
    where: str,
    problem: str,
) -> None:
    assert refusal(new, EMPTY) == f"the brief's {where} cannot be kept: {problem}"


def test_a_brief_past_the_bound_is_refused() -> None:
    """The fields' own bounds allow far more than a brief may be, so the whole is measured as rendered."""
    cited = [evidence("e" * 300, "p" * 300)] * exploration_brief.MAX_EVIDENCE
    bloated = brief(candidates=[candidate(f"c{n}", claim="c" * 600, supports=cited, against=cited) for n in range(8)])
    assert size(bloated) > MAX_BRIEF_CHARS
    assert refusal(bloated, EMPTY) == (
        f"the brief is {size(bloated):,} characters as canopy renders it, over the 16,000 a brief may be: prune it"
    )


def test_evidence_whose_file_no_round_read_is_found() -> None:
    read, unread = evidence("in a", "notes/a.md"), evidence("in b", "notes/b.md")
    held = brief(candidates=[candidate("a", supports=[read], against=[unread]), candidate("b", supports=[unread])])
    assert uncited(held, {(SOURCE, "notes/a.md")}) == (unread, unread)
    assert uncited(held, {(SOURCE, "notes/a.md"), (SOURCE, "notes/b.md")}) == ()
    # The same path in another source is another file.
    assert uncited(held, {("wiki", "notes/a.md"), (SOURCE, "notes/b.md")}) == (read,)
    assert uncited(EMPTY, frozenset()) == ()


def test_what_a_revision_changed_is_read_from_its_structure() -> None:
    first = brief(
        leading="a",
        candidates=[candidate("a", "Warm the cache", supports=[evidence("one")]), candidate("b", "Add an index")],
        open_questions=[question("q1"), question("q2")],
    )
    second = brief(
        "We changed our mind.",
        leading="b",
        confidence=Confidence.MEDIUM,
        candidates=[
            candidate("b", "Add an index", supports=[evidence("two"), evidence("three")], against=[evidence("four")]),
            candidate("c", "Shard the table", against=[evidence("five")]),
        ],
        open_questions=[question("q2"), question("q3")],
        dead_ends=[dead_end("a", "Warm the cache", "the cache was warm on the slow day"), dead_end("d", "Do nothing")],
    )
    found = changes(first, second)
    assert found == Changes(
        leading=("a", "b"),
        leading_titles=("Warm the cache", "Add an index"),
        confidence=(Confidence.LOW, Confidence.MEDIUM),
        added=("Shard the table",),
        ruled_out=(("Warm the cache", "the cache was warm on the slow day"), ("Do nothing", "the logs rule it out")),
        supports_added=2,
        against_added=2,
        questions_opened=1,
        questions_closed=1,
    )
    assert found.view_changed
    assert lines(found) == [
        "Leading idea: Add an index, was Warm the cache",
        "Confidence: medium, was low",
        "New candidate: Shard the table",
        "Ruled out: Warm the cache (the cache was warm on the slow day)",
        "Ruled out: Do nothing (the logs rule it out)",
        "Evidence: 2 for, 2 against, added",
        "Open questions: 1 opened, 1 closed",
    ]


def test_the_first_version_changes_the_empty_brief() -> None:
    found = changes(EMPTY, brief(leading="a", candidates=[candidate("a", "Warm the cache")]))
    assert lines(found) == ["Leading idea: Warm the cache, where there was none", "New candidate: Warm the cache"]
    assert found.view_changed


def test_a_view_changes_only_with_the_leading_idea_or_the_confidence_in_it() -> None:
    """What "its view changed" means, so canopy speaks up for that and not for each new piece of evidence."""
    more = brief(leading="a", candidates=[candidate("a", supports=[evidence()]), candidate("b"), candidate("c")])
    assert not changes(brief(leading="a", candidates=[candidate("a"), candidate("b")]), more).view_changed
    surer = brief(leading="a", confidence=Confidence.HIGH, candidates=[candidate("a")])
    found = changes(brief(leading="a", candidates=[candidate("a")]), surer)
    assert (found.view_changed, lines(found)) == (True, ["Confidence: high, was low"])
    led = brief(leading="a", candidates=[candidate("a", "Warm the cache")])
    none_leads = changes(led, brief(candidates=[candidate("a", "Warm the cache")]))
    assert (none_leads.view_changed, lines(none_leads)) == (True, ["No leading idea, was Warm the cache"])


def test_an_idea_swapped_under_the_key_it_leads_with_is_a_change_of_view() -> None:
    """A key says the idea is the same one; a new title under it says otherwise, and the leading line reads anew."""
    first = brief(
        leading="a",
        candidates=[candidate("a", "Cache is cold", claim="cold cache"), candidate("b", "Add an index")],
    )
    swapped = brief(
        leading="a",
        candidates=[candidate("a", "Index is missing", claim="no index"), candidate("b", "Add two indexes")],
    )
    assert refusal(swapped, first) is None
    found = changes(first, swapped)
    assert found == Changes(
        leading_retitled=("Index is missing", "Cache is cold"),
        retitled=(("Add two indexes", "Add an index"),),
    )
    assert found.view_changed
    assert lines(found) == [
        "Leading idea retitled: Index is missing, was Cache is cold",
        "Retitled: Add two indexes, was Add an index",
    ]
    # Another title under a key that does not lead is said, and is no change of view.
    other = changes(first, first.model_copy(update={"candidates": (first.candidates[0], swapped.candidates[1])}))
    assert (other.view_changed, lines(other)) == (False, ["Retitled: Add two indexes, was Add an index"])
    # A claim reworded under the same title is the same idea still.
    reclaimed = brief(leading="a", candidates=[candidate("a", "Cache is cold"), candidate("b", "Add an index")])
    assert changes(first, reclaimed) == Changes(reworded=True)


def test_a_retitled_idea_that_takes_the_lead_is_said_once_as_each() -> None:
    first = brief(leading="a", candidates=[candidate("a", "Warm the cache"), candidate("b", "Add an index")])
    second = brief(leading="b", candidates=[candidate("a", "Warm the cache"), candidate("b", "Add two indexes")])
    found = changes(first, second)
    assert (found.leading, found.leading_retitled) == (("a", "b"), None)
    assert lines(found) == [
        "Leading idea: Add two indexes, was Warm the cache",
        "Retitled: Add two indexes, was Add an index",
    ]


def test_a_brief_only_reworded_says_so_and_one_unchanged_says_nothing() -> None:
    before = brief("First wording.", candidates=[candidate("a", supports=[evidence("one"), evidence("two")])])
    pruned = brief("Second wording.", candidates=[candidate("a", supports=[evidence("one")])])
    found = changes(before, pruned)
    assert (found.reworded, found.view_changed) == (True, False)
    assert lines(found) == ["Reworded or pruned, with nothing else new"]
    assert changes(before, before) == Changes()
    assert lines(changes(before, before)) == []


def test_a_digest_line_cuts_a_long_why() -> None:
    found = changes(EMPTY, brief(dead_ends=[dead_end("a", "Shard", "w" * 300)]))
    assert lines(found) == [f"Ruled out: Shard ({'w' * 117}...)"]


def test_importing_the_brief_and_the_result_builds_no_model() -> None:
    """The empty brief is a constant, made without validating: canopy's start-up pays for no schema it does not use."""
    code = """
from canopy.core import exploration_brief, exploration_result
import pydantic
pending, built = [pydantic.BaseModel], []
while pending:
    for sub in pending.pop().__subclasses__():
        pending.append(sub)
        if sub.__module__.startswith("canopy.") and sub.__pydantic_complete__:
            built.append(f"{sub.__module__}.{sub.__qualname__}")
print(sorted(built))
"""
    result = procs.SubprocessRunner().run([sys.executable, "-c", code])
    assert result.ok, result.stderr
    assert result.stdout.strip() == "[]"


@given(briefs())
@settings(deadline=None)
def test_any_brief_is_stored_and_read_back_the_same(drawn: Brief) -> None:
    assert parse(stored(drawn)) == drawn
    assert stored(Brief.model_validate_json(stored(drawn))) == stored(drawn)


@given(sound_briefs())
@settings(deadline=None)
def test_a_brief_that_keeps_the_rules_may_follow_itself(drawn: Brief) -> None:
    assert refusal(drawn, drawn) is None
    assert refusal(drawn, EMPTY) is None


@given(briefs(), briefs())
@settings(deadline=None)
def test_any_brief_the_rules_take_is_within_the_bound_and_kept_what_was_there(new: Brief, previous: Brief) -> None:
    if refusal(new, previous) is not None:
        return
    assert size(new) <= MAX_BRIEF_CHARS
    held = {idea.key for idea in (*new.candidates, *new.dead_ends)}
    assert {idea.key for idea in (*previous.candidates, *previous.dead_ends)} <= held
    assert {end.key for end in previous.dead_ends} <= {end.key for end in new.dead_ends}


@given(briefs(), briefs(), st.frozensets(st.from_regex(exploration_brief.KEY_RE, fullmatch=True)), st.booleans())
@settings(deadline=None)
def test_no_brief_the_rules_take_has_a_candidate_that_was_ruled_out(
    new: Brief,
    previous: Brief,
    ruled_out: frozenset[str],
    prune: bool,  # noqa: FBT001  (drawn)
) -> None:
    """Whether or not the round may prune, and whether the dead end is in the last version or only remembered."""
    if refusal(new, previous, ruled_out=ruled_out, prune=prune) is not None:
        return
    remembered = ruled_out | {end.key for end in previous.dead_ends}
    assert not remembered & {candidate.key for candidate in new.candidates}
    # A candidate leaves only as a dead end, and pruning lets nothing but a dead end go.
    assert {candidate.key for candidate in previous.candidates} <= {end.key for end in new.dead_ends} | {
        candidate.key for candidate in new.candidates
    }
    if not prune:
        assert {end.key for end in previous.dead_ends} <= {end.key for end in new.dead_ends}


@given(sound_briefs(), st.data())
@settings(deadline=None)
def test_a_candidate_that_vanishes_is_always_refused(previous: Brief, data: st.DataObject) -> None:
    if not previous.candidates:
        return
    lost = data.draw(st.sampled_from(previous.candidates))
    kept = tuple(c for c in previous.candidates if c.key != lost.key)
    leading = previous.leading if previous.leading != lost.key else None
    without = previous.model_copy(update={"candidates": kept, "leading": leading})
    assert refusal(without, previous) == (
        f"the brief drops the candidate `{lost.key}`: a candidate stays, or moves to `dead_ends` with why"
    )


@given(briefs(MARKED) | briefs(st.text(max_size=60)))
@settings(deadline=None, max_examples=400)
def test_no_text_of_a_brief_makes_more_of_its_render_than_text(drawn: Brief) -> None:
    """Read back as Markdown, a rendered brief has canopy's headings, lists, and code spans, and one quote: `parsed`."""
    own = said(parsed(drawn))
    # The line that names the leading idea is canopy's, outside the quote, and so is what says a section is empty.
    first = ["What we think now", *([] if drawn.thinking else ["Nothing yet."])]
    assert own[: len(first)] == first
    assert own[len(first)].startswith(("Leading idea: ", "No leading idea yet. "))
    assert own[len(first) + 1] == "Candidates"
    last = [
        "Open questions",
        *([] if drawn.open_questions else ["None."]),
        "Dead ends",
        *([] if drawn.dead_ends else ["None yet."]),
    ]
    assert own[-len(last) :] == last


@given(briefs(), briefs())
@settings(deadline=None)
def test_a_digest_has_lines_exactly_when_the_brief_differs(old: Brief, new: Brief) -> None:
    assert bool(lines(changes(old, new))) == (old != new)
    assert lines(changes(old, old)) == []


def test_an_evidence_is_the_same_whatever_built_it() -> None:
    assert Evidence(text="t", source=SOURCE, path="a.md") == evidence("t", "a.md")
