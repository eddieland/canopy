"""An exploration's living brief: what it thinks now, which canopy bounds, renders, and holds to rules (DESIGN §47).

An exploration keeps one brief, revised a round at a time: what it thinks now, the candidate answers with the evidence
for and against each, the questions still open, and the dead ends with why each was ruled out. A round's agent writes no
file: it reports the whole revised brief as a field of its result (`core.exploration_result`), and canopy validates it,
keeps it as a version (`stored`), and renders the Markdown the operator reads (`render`). All of it is a model's text,
written after reading sources nobody vetted, so it is untrusted (TRUST_MODEL T1): every field is bounded, a one-line
field is made one line, the brief as rendered is held to `MAX_BRIEF_CHARS`, and the render shows the text as text, so
the headings and the structure the operator reads are canopy's alone.

A revision is held to rules in code (`refusal`), against the version before it, so an exploration cannot go in circles,
lose what it learned, or grow without end:

- each candidate and dead end has a key of its own, and the leading idea is one of the candidates;
- what is ruled out stays ruled out: no candidate takes the key of a dead end, one of the version before or of any
  version canopy remembers (`ruled_out`), and a dead end leaves the brief only to make room, its key still remembered;
- a candidate stays, or becomes a dead end that says why: nothing falls out silently;
- no text holds a character that hides text from a person, or anything that looks like a secret (`memory_text`);
- the brief as rendered fits the bound.

Evidence names the file it came from, and `uncited` finds the evidence whose file no round read. `changes` says what one
version changed from another, from its structure alone, never by reading its prose: canopy's digest for the operator is
built from it, and `Changes.view_changed`, a different leading idea, title, or confidence, is what "its view changed"
means.

This module is pure: it reads no journal and no file.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Annotated, Final

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StrictStr

from canopy.core import contract, memory_text
from canopy.core.contract import bounded, one_line
from canopy.core.vocab import Confidence

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Mapping, Sequence
    from collections.abc import Set as AbstractSet

#: The most a brief may be, in characters of the Markdown canopy renders from it (`size`).
MAX_BRIEF_CHARS: Final = 16_000
#: The share of `MAX_BRIEF_CHARS` past which the next round must leave the brief smaller than it found it.
PRUNE_AT: Final = 0.8
MAX_THINKING: Final = 2400
MAX_TITLE: Final = 120
MAX_CLAIM: Final = 600
#: The most one piece of evidence, one open question, or one dead end's why may say.
MAX_LINE: Final = 300
MAX_PATH: Final = 300
MAX_CANDIDATES: Final = 8
#: The most evidence a candidate holds on one side, for or against.
MAX_EVIDENCE: Final = 6
MAX_OPEN_QUESTIONS: Final = 10
MAX_DEAD_ENDS: Final = 30
#: The most of a dead end's why a digest line says (`lines`).
MAX_WHY_SHOWN: Final = 120
#: A key: a lowercase slug that starts with a letter, at most 40 characters. It names a candidate, a dead end, or an
#: open question from one version to the next, so the rules below are held by key, never by comparing text.
KEY_RE: Final = re.compile(r"[a-z][a-z0-9-]{0,39}")
#: What Markdown reads as more than text wherever it stands, each escaped in the model's text (`render`): a backslash,
#: which would undo an escape; a backtick, which opens a code span or a fence; an opening bracket, which a link, an
#: image, and a link's definition start with; the start of a tag or of an address in angle brackets; and the start of
#: an entity, which could name a character that hides text.
_INLINE_RE: Final = re.compile(r"[\\`\[]|<(?=[A-Za-z/!?])|&(?=[A-Za-z#])")
#: What opens a block of Markdown's at the start of a line: a heading, a quote, a list's item, a rule, a fence, a
#: table's row, or the line under a heading. One alternative finds the place before such a character, the other a
#: numbered item's digits, and `_text` puts the backslash after either.
_OPENS_RE: Final = re.compile(r"(\s*)(?=[#>+*=_~|:-])|(\s*[0-9]{1,9})(?=[.)](?:[ \t]|$))")
#: A line of the model's prose that is one item of a plain list, which `render` keeps as one: its marker.
_BULLET_RE: Final = re.compile(r"[-+*][ \t]+(?=\S)")


def _key(value: str) -> str:
    if KEY_RE.fullmatch(value) is None:
        raise ValueError(
            "is not a key: lowercase letters, digits, and hyphens, starting with a letter, at most 40 characters",
        )
    return value


def _source(value: str) -> str:
    if KEY_RE.fullmatch(value) is None:
        raise ValueError("is not a source's name, as your message gives it")
    return value


def _path(value: str) -> str:
    # Refused, where other text is cut: a path cut short names another file.
    if not value or len(value) > MAX_PATH:
        raise ValueError(f"must be 1 to {MAX_PATH} characters")
    if memory_text.first_hidden(value) is not None:
        raise ValueError("holds a character that hides text")
    if value.startswith("/") or ".." in value.split("/"):
        raise ValueError("must be a file's path inside its source, as your message lists it")
    return value


def _filled(value: str) -> str:
    if not value:
        raise ValueError("is blank")
    return value


#: Refuses a text that is blank once its whitespace is collapsed.
FILLED: Final = AfterValidator(_filled)
#: A key, as `KEY_RE` holds it.
Key = Annotated[StrictStr, AfterValidator(_key)]
#: A named source of the exploration's: the operator's name for it, a slug as a key is.
SourceName = Annotated[StrictStr, AfterValidator(_source)]
#: A file's path inside a source, as canopy's snapshot of the source lists it.
SourcePath = Annotated[StrictStr, AfterValidator(_path)]
#: The model's text of one line, not blank: its whitespace collapsed, and cut to its bound.
Title = Annotated[StrictStr, one_line, FILLED, bounded(MAX_TITLE)]
Line = Annotated[StrictStr, one_line, FILLED, bounded(MAX_LINE)]


# Each model comes after the ones its fields hold: pydantic reads a field's type as the class is made, and a result's
# input, a subclass made in another module (`run_result`), cannot look a name up here later.


class Evidence(BaseModel):
    """One thing a file of a named source shows, for or against a candidate."""

    model_config = ConfigDict(extra="forbid", frozen=True, defer_build=True)

    text: Line = Field(
        description=f"What the file shows, in your own words, in one line of at most {MAX_LINE} characters.",
    )
    source: SourceName = Field(description="The source the file is in, by the name your message gives it.")
    path: SourcePath = Field(
        description="The file, by its path in that source as your message lists it. A round must have read it: this "
        "one, with the file among its `reads`, or an earlier one.",
    )


class Candidate(BaseModel):
    """One answer an exploration still holds possible, with the evidence for and against it."""

    model_config = ConfigDict(extra="forbid", frozen=True, defer_build=True)

    key: Key = Field(
        description="A short name for the idea that stays the same in every version, such as `cache-at-deploy`: "
        "lowercase letters, digits, and hyphens, starting with a letter, at most 40 characters. No other candidate "
        "or dead end has it.",
    )
    title: Title = Field(description=f"The idea, in one line of at most {MAX_TITLE} characters.")
    claim: Annotated[StrictStr, one_line, FILLED, bounded(MAX_CLAIM)] = Field(
        description=f"What the idea says and what follows if it is right, in at most {MAX_CLAIM} characters.",
    )
    supports: tuple[Evidence, ...] = Field(
        default=(),
        max_length=MAX_EVIDENCE,
        description=f"The evidence for it, the strongest first, at most {MAX_EVIDENCE}.",
    )
    against: tuple[Evidence, ...] = Field(
        default=(),
        max_length=MAX_EVIDENCE,
        description=f"The evidence against it, the strongest first, at most {MAX_EVIDENCE}. Look for it as hard as "
        "for what supports it.",
    )


class OpenQuestion(BaseModel):
    """One thing an exploration has yet to find out."""

    model_config = ConfigDict(extra="forbid", frozen=True, defer_build=True)

    key: Key = Field(
        description="A short name for the question that stays the same while it is open, as a candidate's `key` is "
        "written. No other open question has it.",
    )
    text: Line = Field(description=f"The question, in one line of at most {MAX_LINE} characters.")


class DeadEnd(BaseModel):
    """One idea an exploration ruled out, and why, so no later round takes it up again under its key."""

    model_config = ConfigDict(extra="forbid", frozen=True, defer_build=True)

    key: Key = Field(
        description="The key the idea had as a candidate, or a new one for an idea ruled out as soon as it came up.",
    )
    title: Title = Field(description=f"The idea, in one line of at most {MAX_TITLE} characters.")
    why: Line = Field(
        description=f"Why it is ruled out, in one line of at most {MAX_LINE} characters: what a later round needs "
        "to know not to try it again.",
    )


class Brief(BaseModel):
    """One version of an exploration's brief: everything it thinks now, and nothing of how it got there."""

    model_config = ConfigDict(extra="forbid", frozen=True, defer_build=True)

    thinking: Annotated[StrictStr, AfterValidator(str.strip), bounded(MAX_THINKING)] = Field(
        description="What you think now, in plain prose the operator can read cold: the answer as it stands, what it "
        "rests on, and what would change it. Plain text: but for a plain list, Markdown is shown as you wrote it, not "
        f"rendered. At most {MAX_THINKING:,} characters; the rest is cut.",
    )
    leading: Key | None = Field(
        default=None,
        description="The `key` of the candidate you now think most likely right. Leave it out while none leads.",
    )
    confidence: Confidence = Field(
        description="How sure you are of the leading idea: `low` while none leads or its evidence is thin, `medium` "
        "when the evidence favors it, `high` only once you tried to refute it and could not.",
    )
    candidates: tuple[Candidate, ...] = Field(
        default=(),
        max_length=MAX_CANDIDATES,
        description=f"Every answer still in play, the likeliest first, at most {MAX_CANDIDATES}. Keep each candidate "
        "of the last version under its `key`, or move it to `dead_ends` and say why: a brief that drops one is "
        "refused.",
    )
    open_questions: tuple[OpenQuestion, ...] = Field(
        default=(),
        max_length=MAX_OPEN_QUESTIONS,
        description=f"What you still need to find out, the most valuable first, at most {MAX_OPEN_QUESTIONS}. Drop "
        "one once it is answered.",
    )
    dead_ends: tuple[DeadEnd, ...] = Field(
        default=(),
        max_length=MAX_DEAD_ENDS,
        description=f"Every idea ruled out, with why, at most {MAX_DEAD_ENDS}. Keep every dead end of the last "
        "version under its `key`. One may leave only to make room, the oldest first: when this list is full, or when "
        "your message says the round must prune. Its key stays ruled out all the same: no candidate takes the key of "
        "an idea ever ruled out, so an idea worth a second look comes back under a new key.",
    )


#: The brief before an exploration's first round: it thinks nothing yet. Made without validating, so importing this
#: module builds no model (`defer_build`).
EMPTY: Final = Brief.model_construct(
    thinking="",
    leading=None,
    confidence=Confidence.LOW,
    candidates=(),
    open_questions=(),
    dead_ends=(),
)


def stored(brief: Brief) -> str:
    """Write `brief` as the journal keeps a version: canonical JSON, the same text for the same brief.

    Returns:
        One line of ASCII JSON with its keys in order, which `parse` reads back and `sha256` hashes.
    """
    return json.dumps(brief.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))


def parse(text: object) -> Brief | None:
    """Read a brief the journal stored. None if `text` is not one.

    Returns:
        The validated brief, or None when `text` is not a non-empty string or does not validate.
    """
    return contract.stored(Brief, text)


def sha256(brief: Brief) -> str:
    """Hash `brief` as stored, so two versions are the same brief exactly when their hashes are equal.

    Returns:
        The hex digest of `stored(brief)`.
    """
    return hashlib.sha256(stored(brief).encode("ascii")).hexdigest()


def size(brief: Brief) -> int:
    """Measure `brief` as its bound counts it: the characters of the Markdown canopy renders from it.

    Returns:
        `len(render(brief))`.
    """
    return len(render(brief))


def render(brief: Brief, *, ages: Mapping[tuple[str, str], int] | None = None) -> str:
    """Render `brief` as Markdown, adding claim numbers and file ages only for display.

    The brief's size and pruning rules use the undated rendering so the passage of time changes neither.

    The headings, the labels, the lists, and each `(source: path)` are canopy's; everything else is the model's text,
    shown as text, so it makes no heading, code block, quote, table, link, image, or tag of its own, and hides no
    line of canopy's. A one-line field is on one line; what the model thinks now is a block quote, so no line of it
    reads as one of canopy's, and keeps its line breaks and its plain lists. Every hidden character is named
    (`memory_text.visible`), and what Markdown would read as more than text is escaped with a backslash (`_text`);
    only emphasis is left as written. Each candidate and dead end shows its key, which canopy's refusals name.

    Returns:
        Four sections, `What we think now`, `Candidates`, `Open questions`, and `Dead ends`, each saying so in one
        line when it is empty, ending with a line feed.
    """
    parts = [
        "## What we think now",
        _prose(brief.thinking) or "Nothing yet.",
        _leading(brief),
        "## Candidates",
        *(
            [part for n, candidate in enumerate(brief.candidates, 1) for part in _candidate(candidate, n, ages)]
            or ["None yet."]
        ),
        "## Open questions",
        "\n".join(f"- {_shown(question.text, opens=True)}" for question in brief.open_questions) or "None.",
        "## Dead ends",
        "\n".join(
            f"- {_shown(end.title, opens=True)} (`{_shown(end.key)}`): {_shown(end.why)}" for end in brief.dead_ends
        )
        or "None yet.",
    ]
    return "\n\n".join(parts) + "\n"


def refusal(
    new: Brief,
    previous: Brief,
    *,
    ruled_out: AbstractSet[str] = frozenset(),
    prune: bool = False,
) -> str | None:
    """Why `new` may not follow `previous` as the brief's next version; None when it may.

    The rules, first failure first: keys are not repeated and `leading` names a candidate; no candidate has a key
    that was ruled out, and no new dead end takes one; a dead end of `previous` is still one, unless it left to make
    room; every candidate of `previous` is still one or is now a dead end; no text holds a hidden character or looks
    like a secret; the brief as rendered is within `MAX_BRIEF_CHARS`. `EMPTY` is the version before the first.

    Args:
        new: The revision.
        previous: The version it would follow.
        ruled_out: The key of every dead end any earlier version held, which canopy remembers after the dead end
            left the brief. The dead ends of `previous` count whether or not they are among them.
        prune: Whether the round had to leave the brief smaller. A dead end may leave the brief then, or when `new`
            holds `MAX_DEAD_ENDS` of them, and at no other time.

    Returns:
        The reason, in canopy's words: it names the key and the rule, and never quotes the brief's text.
    """
    return (
        _keys_refusal(new)
        or _kept_refusal(new, previous, ruled_out, prune=prune)
        or _text_refusal(new)
        or _size_refusal(new)
    )


def text_problem(value: str) -> str | None:
    """What keeps `value`, a model's text, from being kept: `memory_text.check_text`'s rules but its length.

    Returns:
        Why, in canopy's words and never quoting `value`: it holds a character that hides text, or looks like it holds
        a secret. None for text canopy keeps, blank text among it, which a field's own rule refuses where it matters.
    """
    if not value.strip():
        return None
    try:
        memory_text.check_text(value, len(value))
    except memory_text.TextRefused as e:
        return str(e)
    return None


def uncited(brief: Brief, cited: AbstractSet[tuple[str, str]]) -> tuple[Evidence, ...]:
    """Find the evidence in `brief` whose file is not in `cited`, the `(source, path)` of each file a round read.

    Returns:
        Each such piece of evidence, in the brief's order: what a round claims of a file it never read.
    """
    return tuple(
        evidence
        for candidate in brief.candidates
        for evidence in (*candidate.supports, *candidate.against)
        if (evidence.source, evidence.path) not in cited
    )


@dataclass(frozen=True)
class Changes:
    """What one version of a brief changed from another, read from its structure, never from its prose."""

    #: The leading idea's key before and now, when they differ; None in the pair is no leading idea.
    leading: tuple[str | None, str | None] | None = None
    #: Those two ideas' titles when the leading idea differs, for a person: None beside a None key. Model text.
    leading_titles: tuple[str | None, str | None] = (None, None)
    #: The leading idea's title now and before, when it leads under the same key with another title: the idea canopy
    #: names as leading reads as another, which no key shows. Model text, compared and never read.
    leading_retitled: tuple[str, str] | None = None
    #: The confidence before and now, when they differ.
    confidence: tuple[Confidence, Confidence] | None = None
    #: The titles of the candidates added.
    added: Sequence[str] = ()
    #: Each other candidate kept under its key with another title: its title now, and before.
    retitled: Sequence[tuple[str, str]] = ()
    #: Each idea ruled out, a candidate that became a dead end or an idea that came up and went: its title and why.
    ruled_out: Sequence[tuple[str, str]] = ()
    #: How many pieces of evidence were added for candidates, and against them.
    supports_added: int = 0
    against_added: int = 0
    #: How many open questions were opened, and how many closed.
    questions_opened: int = 0
    questions_closed: int = 0
    #: Whether the two differ in nothing above: only reworded, or pruned.
    reworded: bool = False

    @property
    def view_changed(self) -> bool:
        """Whether the exploration's view changed.

        Returns:
            True when it leads with another idea, the idea it leads with has another title, or it is more or less
            sure of it.
        """
        return self.leading is not None or self.leading_retitled is not None or self.confidence is not None


def changes(old: Brief, new: Brief) -> Changes:
    """Say what `new` changed from `old`, an earlier version of the same brief, or `EMPTY`.

    Returns:
        The changes, each read by key: none of them, and `reworded` False, exactly when the two are equal.
    """
    if old == new:
        return Changes()
    was = {candidate.key: candidate for candidate in old.candidates}
    now = {candidate.key: candidate for candidate in new.candidates}
    dead = {end.key for end in old.dead_ends}
    asked = {question.key for question in old.open_questions}
    asks = {question.key for question in new.open_questions}
    leads = old.leading != new.leading
    retitled = {
        c.key: (c.title, was[c.key].title) for c in new.candidates if c.key in was and c.title != was[c.key].title
    }
    found = Changes(
        leading=(old.leading, new.leading) if leads else None,
        leading_titles=(_title(was, old.leading), _title(now, new.leading)) if leads else (None, None),
        leading_retitled=retitled.get(new.leading) if new.leading is not None and not leads else None,
        confidence=(old.confidence, new.confidence) if old.confidence != new.confidence else None,
        added=tuple(candidate.title for candidate in new.candidates if candidate.key not in was),
        retitled=tuple(titles for key, titles in retitled.items() if leads or key != new.leading),
        ruled_out=tuple((end.title, end.why) for end in new.dead_ends if end.key not in dead),
        supports_added=sum(_new(c.supports, was[c.key].supports if c.key in was else ()) for c in new.candidates),
        against_added=sum(_new(c.against, was[c.key].against if c.key in was else ()) for c in new.candidates),
        questions_opened=len(asks - asked),
        questions_closed=len(asked - asks),
    )
    return replace(found, reworded=True) if found == Changes() else found


def lines(changed: Changes) -> list[str]:
    """Say `changed` as a digest does: one short line for each kind of change, the change of view first.

    The titles and whys in them are the model's text: data wherever the lines are shown.

    Returns:
        The lines, without a full stop; none when nothing changed.
    """
    found: list[str] = []
    if changed.leading is not None:
        found.append(_leading_change(changed.leading, changed.leading_titles))
    if changed.leading_retitled is not None:
        now, was = changed.leading_retitled
        found.append(f"Leading idea retitled: {now}, was {was}")
    if changed.confidence is not None:
        was, now = changed.confidence
        found.append(f"Confidence: {now}, was {was}")
    found += [f"New candidate: {title}" for title in changed.added]
    found += [f"Retitled: {now}, was {was}" for now, was in changed.retitled]
    found += [f"Ruled out: {title} ({contract.cut(why, MAX_WHY_SHOWN)})" for title, why in changed.ruled_out]
    if changed.supports_added or changed.against_added:
        found.append(f"Evidence: {changed.supports_added} for, {changed.against_added} against, added")
    if changed.questions_opened or changed.questions_closed:
        found.append(f"Open questions: {changed.questions_opened} opened, {changed.questions_closed} closed")
    if changed.reworded:
        found.append("Reworded or pruned, with nothing else new")
    return found


def _prose(text: str) -> str:
    """The model's prose of several lines, as `render` shows it: a block quote, so every line of it is marked as said.

    Returns:
        Its lines after `> `, each as text (`_text`), its hidden characters but a tab named. A line that is an item
        of a plain list stays one, its marker canopy's `- `; nothing else of it is more than a paragraph. Empty for
        blank text.
    """
    said = text.strip()
    return "\n".join(f"> {_line(line.strip(' \t'))}".rstrip() for line in said.split("\n")) if said else ""


def _line(line: str) -> str:
    bullet = _BULLET_RE.match(line)
    rest = memory_text.quoted(_text(line[bullet.end() :] if bullet is not None else line, opens=True), "")
    return f"- {rest}" if bullet is not None else rest


def _text(text: str, *, opens: bool) -> str:
    """One line of the model's text as Markdown that shows it as text.

    Args:
        text: The line, with no line feed in it.
        opens: Whether it stands at the start of a paragraph or of a list's item, where a first character can open a
            block: after canopy's own words on a line it cannot.

    Returns:
        `text` with a backslash before each match of `_INLINE_RE`, and before what `_OPENS_RE` finds at its start.
    """
    escaped = _INLINE_RE.sub(r"\\\g<0>", text)
    return _OPENS_RE.sub(r"\1\2\\", escaped, count=1) if opens and _OPENS_RE.match(escaped) is not None else escaped


def _leading(brief: Brief) -> str:
    if brief.leading is None:
        return f"No leading idea yet. Confidence: {brief.confidence}."
    title = _title({candidate.key: candidate for candidate in brief.candidates}, brief.leading)
    named = f"{_shown(title)} (`{_shown(brief.leading)}`)" if title is not None else f"`{_shown(brief.leading)}`"
    return f"Leading idea: {named}. Confidence: {brief.confidence}."


def _title(candidates: Mapping[str, Candidate], key: str | None) -> str | None:
    found = candidates.get(key) if key is not None else None
    return found.title if found is not None else None


def _candidate(candidate: Candidate, number: int, ages: Mapping[tuple[str, str], int] | None) -> list[str]:
    label = f"Claim {number}. " if ages else ""
    return [
        f"### {label}{_shown(candidate.title)} (`{_shown(candidate.key)}`)",
        _shown(candidate.claim, opens=True),
        *_evidence("For", candidate.supports, ages),
        *_evidence("Against", candidate.against, ages),
    ]


def _evidence(label: str, evidence: Sequence[Evidence], ages: Mapping[tuple[str, str], int] | None) -> list[str]:
    if not evidence:
        return [f"{label}: nothing yet."]
    lines: list[str] = []
    for e in evidence:
        days = ages.get((e.source, e.path)) if ages is not None else None
        age = f", {days}d old" if days is not None else ""
        lines.append(f"- {_shown(e.text, opens=True)} ({_shown(e.source)}: {_shown(e.path)}{age})")
    listed = "\n".join(lines)
    return [f"{label}:", listed]


def _shown(text: str, *, opens: bool = False) -> str:
    # A one-line field as `render` shows it: its whitespace collapsed, as text (`_text`), every hidden character named.
    return memory_text.visible(_text(" ".join(text.split()), opens=opens))


def _keys_refusal(new: Brief) -> str | None:
    repeated = _repeated([*(c.key for c in new.candidates), *(end.key for end in new.dead_ends)])
    if repeated is not None:
        return f"the brief uses the key `{repeated}` twice: each candidate and dead end has a key of its own"
    repeated = _repeated(question.key for question in new.open_questions)
    if repeated is not None:
        return f"the brief uses the key `{repeated}` for two open questions: each has a key of its own"
    if new.leading is not None and new.leading not in {candidate.key for candidate in new.candidates}:
        return f"the brief's `leading` is `{new.leading}`, which is the key of none of its candidates"
    return None


def _repeated(keys: Iterable[str]) -> str | None:
    seen: set[str] = set()
    for key in keys:
        if key in seen:
            return key
        seen.add(key)
    return None


def _kept_refusal(new: Brief, previous: Brief, ruled_out: AbstractSet[str], *, prune: bool) -> str | None:
    candidates = {candidate.key for candidate in new.candidates}
    dead = {end.key for end in new.dead_ends}
    was_dead = {end.key for end in previous.dead_ends}
    held = was_dead | {candidate.key for candidate in previous.candidates}
    for candidate in new.candidates:
        if candidate.key in was_dead or candidate.key in ruled_out:
            return (
                f"the brief has the candidate `{candidate.key}`, the key of an idea that was ruled out: what is ruled "
                "out stays so, and an idea worth a second look comes back under a new key"
            )
    for end in new.dead_ends:
        # A dead end that left comes back as nothing: listed again, it would read as an idea newly ruled out.
        if end.key in ruled_out and end.key not in held:
            return (
                f"the brief lists the dead end `{end.key}`, the key of an idea ruled out before that has left the "
                "brief: an idea ruled out now takes a key of its own"
            )
    may_leave = prune or len(new.dead_ends) == MAX_DEAD_ENDS
    for end in previous.dead_ends:
        if end.key not in dead and not may_leave:
            return (
                f"the brief drops the dead end `{end.key}`: a dead end leaves only to make room, when `dead_ends` is "
                "full or the round must prune"
            )
    for candidate in previous.candidates:
        if candidate.key not in candidates and candidate.key not in dead:
            return (
                f"the brief drops the candidate `{candidate.key}`: a candidate stays, or moves to `dead_ends` with why"
            )
    return None


def _text_refusal(new: Brief) -> str | None:
    for where, text in _texts(new):
        problem = text_problem(text)
        if problem is not None:
            return f"the brief's {where} cannot be kept: {problem}"
    return None


def _texts(brief: Brief) -> Iterator[tuple[str, str]]:
    """Find each text of `brief` a model wrote freely.

    Yields:
        Where the text is, as a refusal names it, and the text.
    """
    yield "`thinking`", brief.thinking
    for candidate in brief.candidates:
        yield f"candidate `{candidate.key}`, in its `title`,", candidate.title
        yield f"candidate `{candidate.key}`, in its `claim`,", candidate.claim
        for side, evidence in (("supports", candidate.supports), ("against", candidate.against)):
            for i, piece in enumerate(evidence):
                yield f"candidate `{candidate.key}`, in `{side}[{i}].text`,", piece.text
    for question in brief.open_questions:
        yield f"open question `{question.key}`", question.text
    for end in brief.dead_ends:
        yield f"dead end `{end.key}`, in its `title`,", end.title
        yield f"dead end `{end.key}`, in its `why`,", end.why


def _size_refusal(new: Brief) -> str | None:
    chars = size(new)
    if chars <= MAX_BRIEF_CHARS:
        return None
    return (
        f"the brief is {chars:,} characters as canopy renders it, over the {MAX_BRIEF_CHARS:,} a brief may be: prune it"
    )


def _new(now: Sequence[Evidence], before: Sequence[Evidence]) -> int:
    return sum(evidence not in before for evidence in now)


def _leading_change(keys: tuple[str | None, str | None], titles: tuple[str | None, str | None]) -> str:
    was, now = (title if title is not None else key for key, title in zip(keys, titles, strict=True))
    if now is None:
        return f"No leading idea, was {was}"
    return f"Leading idea: {now}, was {was}" if was is not None else f"Leading idea: {now}, where there was none"
