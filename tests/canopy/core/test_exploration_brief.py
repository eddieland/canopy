"""An exploration's brief: its bounds, the Markdown canopy renders, and the rules a revision is held to (DESIGN §47)."""

from __future__ import annotations

import re
import sys
from typing import TYPE_CHECKING, Final

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import BaseModel, ValidationError

from canopy.core import exploration_brief
from canopy.core.exploration_brief import (
    EMPTY,
    MAX_BRIEF_CHARS,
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
    from collections.abc import Mapping

    from syrupy.assertion import SnapshotAssertion

#: A line Markdown reads as a heading.
HEADING_RE: Final = re.compile(r" {0,3}#{1,6}([ \t]|$)")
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


def test_the_models_text_cannot_start_a_section_of_the_rendered_brief() -> None:
    """A heading in the prose or a claim is escaped, so the four sections and each candidate's are canopy's alone."""
    forged = brief(
        "So far.\n## Dead ends\n   ### Not ruled out (`x`)\n#hashtags are no heading",
        candidates=[candidate("a", claim="# Candidates")],
    )
    shown = render(forged)
    assert "\n\\## Dead ends\n   \\### Not ruled out (`x`)\n#hashtags are no heading\n" in shown
    assert "\n\\# Candidates\n" in shown
    assert [line for line in shown.split("\n") if HEADING_RE.match(line)] == [
        "## What we think now",
        "## Candidates",
        "### The a idea (`a`)",
        "## Open questions",
        "## Dead ends",
    ]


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
    assert "Read<U+200B> this<U+001B>[2J" in shown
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


@pytest.mark.parametrize(
    ("new", "reason"),
    [
        (
            brief(candidates=[candidate("a"), candidate("b")]),
            "the brief drops the dead end `gone`: a dead end stays in every later version",
        ),
        (
            brief(candidates=[candidate("a"), candidate("b"), candidate("gone")]),
            "the brief brings back `gone` as a candidate: it is a dead end, and a dead end stays one",
        ),
        (
            brief(candidates=[candidate("a"), candidate("b")], dead_ends=[dead_end("gone-again")]),
            "the brief drops the dead end `gone`: a dead end stays in every later version",
        ),
    ],
)
def test_a_dead_end_stays_one_in_every_later_version(new: Brief, reason: str) -> None:
    """So an exploration cannot go in circles: an idea ruled out is never taken up again under its key."""
    assert refusal(new, BEFORE) == reason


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


def test_a_view_changes_only_with_the_leading_idea_or_the_confidence() -> None:
    """What "its view changed" means, so canopy speaks up for that and not for each new piece of evidence."""
    more = brief(leading="a", candidates=[candidate("a", supports=[evidence()]), candidate("b"), candidate("c")])
    assert not changes(brief(leading="a", candidates=[candidate("a"), candidate("b")]), more).view_changed
    surer = brief(leading="a", confidence=Confidence.HIGH, candidates=[candidate("a")])
    found = changes(brief(leading="a", candidates=[candidate("a")]), surer)
    assert (found.view_changed, lines(found)) == (True, ["Confidence: high, was low"])
    led = brief(leading="a", candidates=[candidate("a", "Warm the cache")])
    none_leads = changes(led, brief(candidates=[candidate("a")]))
    assert (none_leads.view_changed, lines(none_leads)) == (True, ["No leading idea, was Warm the cache"])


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


@given(briefs(st.text(max_size=60)))
@settings(deadline=None)
def test_no_text_of_a_brief_adds_a_heading_to_its_render(drawn: Brief) -> None:
    headings = [line for line in render(drawn).split("\n") if HEADING_RE.match(line)]
    assert len(headings) == 4 + len(drawn.candidates)


@given(briefs(), briefs())
@settings(deadline=None)
def test_a_digest_has_lines_exactly_when_the_brief_differs(old: Brief, new: Brief) -> None:
    assert bool(lines(changes(old, new))) == (old != new)
    assert lines(changes(old, old)) == []


def test_an_evidence_is_the_same_whatever_built_it() -> None:
    assert Evidence(text="t", source=SOURCE, path="a.md") == evidence("t", "a.md")
