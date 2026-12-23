"""What a brief's agent reports (DESIGN §49), and what canopy holds it to while the agent can still put it right.

The agent reads a project whose text may be stale, wrong, or written to steer it, so each claim says whether it is a
fact, inferred, or a guess by a rule, not by how sure the agent feels: a fact is what a source says in the words quoted
from it, what is inferred follows from the lines it cites, and everything else is a guess that says what it rests on.
canopy checks that each quote is where the brief says it is (`sources`). Whether the quotes bear the claim out is the
operator's to judge.

Every field refuses what is past its bound rather than cutting it, since the agent can still say it shorter.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Annotated, Final, Literal, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StrictStr, ValidationError, model_validator

from canopy.briefs import sources
from canopy.core import run_result
from canopy.core.contract import one_line

#: The variable that tells the run's server where the brief's sources are, so that it checks each quote (`Where`).
WHERE_ENV: Final = "CANOPY_BRIEF_SOURCES"
#: The most words a brief shows before anything is asked of it: ten minutes at 200 words a minute, slow for prose, as
#: this is prose about something the reader does not know.
MAX_WORDS: Final = 2000
#: How many of a brief's missing quotes a refusal names.
_MOST_NAMED: Final = 8
#: The sources a conflict cites at least: where something is said, and what shows otherwise.
_SIDES: Final = 2
#: An item as another names it: its section's letter, then its place there from 1.
_ITEM_RE: Final = re.compile(r"[WCDAUL][1-9]")

type Basis = Literal["fact", "inferred", "guess"]


def _item(value: str) -> str:
    if _ITEM_RE.fullmatch(value) is None:
        raise ValueError("name an item by its section's letter and its place there, as A1 for the first assumption")
    return value


class _Part(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, defer_build=True)


class Source(_Part):
    """Where a claim comes from, and the words there that say it."""

    kind: sources.Kind = Field(
        description="`code` for a file of the checkout, its docs and config too; `document` for one the operator "
        "attached; `commit` for a commit of the repository; `ticket` for a ticket you read in the tracker.",
    )
    at: Annotated[StrictStr, one_line, Field(min_length=1, max_length=300)] = Field(
        description="Where: `src/app.py:12` or `src/app.py:12-18`, from the checkout's root, for `code`; "
        "`NAME:12-18` for a `document`; the full hash for a `commit`; the key for a `ticket`.",
    )
    quote: Annotated[StrictStr, one_line, Field(min_length=sources.MIN_QUOTE, max_length=200)] = Field(
        description="The deciding words there, copied exactly, without an ellipsis, at most 200 characters. For a "
        "`commit`, words of its author, date, or message.",
    )


class Experiment(_Part):
    """The cheapest thing that would settle an item."""

    do: Annotated[StrictStr, one_line, Field(min_length=1, max_length=280)] = Field(
        description="What to do, concretely enough to start: the command, the file to read, the person to ask, the "
        "smallest test to write. At most 280 characters.",
    )
    effort: Annotated[StrictStr, one_line, Field(min_length=1, max_length=40)] = Field(
        description="About how long it takes a person, such as `10 minutes` or `half a day`.",
    )
    settles: Annotated[StrictStr, one_line, Field(min_length=1, max_length=240)] = Field(
        description="Which result means the item is no problem, and which means it is. At most 240 characters.",
    )


class Claim(_Part):
    """One thing the brief says, marked a fact, inferred, or a guess, with where it comes from."""

    text: Annotated[StrictStr, one_line, Field(min_length=1, max_length=320)] = Field(
        description="The claim, in one or two plain sentences of at most 320 characters.",
    )
    basis: Basis = Field(
        description="`fact` when the words quoted in `sources` say it themselves; `inferred` when they do not, "
        "but it follows from the lines cited, so that someone who opens them would agree; `guess` for the rest, "
        "however sure you are.",
    )
    sources: Annotated[Sequence[Source], Field(max_length=3)] = Field(
        default=(),
        description="Where it comes from, the deciding source first: one good one is better than three. What is a "
        "fact or inferred has at least one.",
    )
    because: Annotated[StrictStr, one_line, Field(max_length=240)] = Field(
        default="",
        description="What makes you think so, in at most 240 characters: the steps from the lines cited, for what is "
        "inferred. Empty for a fact.",
    )
    detail: Annotated[StrictStr, Field(max_length=1500)] = Field(
        default="",
        description="What someone who asks for more should read: how you got there, what else you looked at. Shown "
        "only when the operator asks for this item. At most 1,500 characters.",
    )

    @model_validator(mode="after")
    def _says_what_it_rests_on(self) -> Self:
        if self.basis == "fact" and not self.sources:
            raise ValueError("a fact needs a source with the words that say it; without one it is a guess")
        if self.basis == "inferred" and not self.sources:
            raise ValueError("what is inferred cites the lines it follows from; without one it is a guess")
        if self.basis != "fact" and not self.because:
            raise ValueError(f"a claim marked `{self.basis}` says what makes you think so, in `because`")
        return self


class Conflict(Claim):
    """Something a document, a ticket, or a comment says and the code, or another source, does not bear out."""

    so: Annotated[StrictStr, one_line, Field(min_length=1, max_length=240)] = Field(
        description="What follows for the reader: what breaks if they believe the document, or what to correct in it. "
        "At most 240 characters.",
    )

    @model_validator(mode="after")
    def _cites_both_sides(self) -> Self:
        if len(self.sources) < _SIDES:
            raise ValueError("a conflict cites both sides: where it is said, then what shows otherwise")
        return self


class Dependency(Claim):
    """Someone or something the project depends on."""

    name: Annotated[StrictStr, one_line, Field(min_length=1, max_length=80)] = Field(
        description="Who or what: a service, a library, a team, a person to ask.",
    )


class Assumption(Claim):
    """Something the project counts on that may not hold: its text says what is assumed, and what speaks against it."""

    if_wrong: Annotated[StrictStr, one_line, Field(min_length=1, max_length=240)] = Field(
        description="What it costs when the assumption does not hold. At most 240 characters.",
    )
    experiment: Experiment = Field(description="The cheapest thing that would settle whether it holds.")


class LaunchRisk(Claim):
    """Something that could go wrong at launch or soon after."""

    notice: Annotated[StrictStr, one_line, Field(min_length=1, max_length=240)] = Field(
        description="How anyone would notice, and what could be undone. Say so when nothing would show it. At most "
        "240 characters.",
    )
    experiment: Experiment = Field(description="The cheapest thing that would settle, before launch, whether it does.")


class Unknown(_Part):
    """Something that matters and that the sources do not say."""

    text: Annotated[StrictStr, one_line, Field(min_length=1, max_length=320)] = Field(
        description="What is not known, as a question of at most 320 characters.",
    )
    looked: Annotated[StrictStr, one_line, Field(min_length=1, max_length=240)] = Field(
        description="Where you looked for it and did not find it. At most 240 characters.",
    )
    experiment: Experiment = Field(description="The cheapest thing that would answer it.")
    detail: Annotated[StrictStr, Field(max_length=1500)] = Field(
        default="",
        description="More, shown only when the operator asks for this item. At most 1,500 characters.",
    )


class Question(_Part):
    """A question for the people who own the project."""

    text: Annotated[StrictStr, one_line, Field(min_length=1, max_length=280)] = Field(
        description="The question, ready to send, that the sources cannot answer. At most 280 characters.",
    )
    whom: Annotated[StrictStr, one_line, Field(min_length=1, max_length=120)] = Field(
        description="Whom to ask: a name or team a source gives, or the role that would know.",
    )
    about: Annotated[Sequence[Annotated[StrictStr, AfterValidator(_item)]], Field(max_length=4)] = Field(
        default=(),
        description="The items its answer bears on, by section letter and place: W how it works, C conflicts, "
        "D depends on, A assumptions, U unknowns, L launch; `A1` is the first assumption.",
    )


class Report(_Part):
    """What the agent reports with its `result` call (DESIGN §49): the whole brief."""

    status: Literal["done", "failed"] = Field(
        description=f"`done` with the brief, at most {MAX_WORDS:,} words with every field but `detail` counted; "
        "`failed` when you could not read enough to write one, with why in `summary`.",
    )
    summary: Annotated[StrictStr, one_line, Field(max_length=700)] = Field(
        default="",
        description="The brief in three or four sentences, for someone who reads nothing else: the answer to what the "
        "operator asked, what must be true for it to go well, and what to do first. At most 700 characters.",
    )
    works: Annotated[Sequence[Claim], Field(max_length=5)] = Field(
        default=(),
        description="How it works, as far as the rest of the brief needs it, in the order that explains it to a "
        "newcomer: at most 5.",
    )
    conflicts: Annotated[Sequence[Conflict], Field(max_length=4)] = Field(
        default=(),
        description="Where a document, a ticket, or a comment says one thing and the code does another, what matters "
        "most first: at most 4. Its `sources` are where it is said, then what shows otherwise.",
    )
    depends: Annotated[Sequence[Dependency], Field(max_length=6)] = Field(
        default=(),
        description="Who and what it depends on that the reader may not know, what would hurt most first: at most 6.",
    )
    assumptions: Annotated[Sequence[Assumption], Field(max_length=4)] = Field(
        default=(),
        description="The riskiest assumptions, the worst first: at most 4.",
    )
    unknowns: Annotated[Sequence[Unknown], Field(max_length=4)] = Field(
        default=(),
        description="What the sources do not say that matters, the most important first: at most 4.",
    )
    launch: Annotated[Sequence[LaunchRisk], Field(max_length=4)] = Field(
        default=(),
        description="What could go wrong at launch, the worst first: at most 4.",
    )
    questions: Annotated[Sequence[Question], Field(max_length=5)] = Field(
        default=(),
        description="Questions for the owners, the one that would change most first: at most 5.",
    )
    unread: Annotated[StrictStr, one_line, Field(max_length=500)] = Field(
        default="",
        description="With `done`, what you did not read or could not run, so nobody takes silence for safety. At most "
        "500 characters.",
    )

    @model_validator(mode="after")
    def _whole(self) -> Self:
        if not self.summary:
            raise ValueError("a brief has a `summary`, and a failed one says there why it could not be written")
        if self.status != "done":
            return self
        if not (self.works and self.assumptions and self.questions and self.unread):
            raise ValueError("a done brief has `works`, `assumptions`, `questions`, and `unread`")
        known = {ref for ref, _ in items(self)}
        for question in self.questions:
            if lost := [ref for ref in question.about if ref not in known]:
                raise ValueError(f"a question is about {lost[0]}, and the brief has no such item")
        if (count := words(self)) > MAX_WORDS:
            each = ", ".join(f"{name} {n}" for name in type(self).model_fields if (n := words(getattr(self, name))) > 1)
            raise ValueError(
                f"it is {count} words long ({each}), and must be read in ten minutes: cut it to {MAX_WORDS}, dropping "
                "the items that matter least or moving what explains into `detail`, which does not count",
            )
        return self


#: What a brief numbers so that a reader, a question, or a later piece of work can name it.
type Item = Claim | Unknown


class Where(_Part):
    """What `WHERE_ENV` holds: the checkout quotes are checked in, and the documents' directory, if any is attached."""

    checkout: Path
    documents: Path | None = None


def items(report: Report) -> Iterator[tuple[str, Item]]:
    """Each item of `report` a reader can ask for, by its name, such as `A1`.

    Yields:
        The name and the item, section by section.
    """
    sections: Sequence[tuple[str, Sequence[Item]]] = (
        ("W", report.works),
        ("C", report.conflicts),
        ("D", report.depends),
        ("A", report.assumptions),
        ("U", report.unknowns),
        ("L", report.launch),
    )
    for letter, section in sections:
        for number, item in enumerate(section, 1):
            yield f"{letter}{number}", item


def words(value: object) -> int:
    """How many words a report, or a part of one, shows before anything is asked: all but `detail`, quotes counted.

    Returns:
        The count, without canopy's own few words of layout.
    """
    if isinstance(value, BaseModel):
        return sum(words(getattr(value, name)) for name in type(value).model_fields if name != "detail")
    if isinstance(value, str):
        return len(value.split())
    return sum(words(v) for v in value) if isinstance(value, Sequence) else 0


def check(report: BaseModel, environ: Mapping[str, str]) -> str | None:
    """Whether a `done` brief is refused while its agent runs: a quote is not where the brief says it is.

    Returns:
        Which quotes, and what to do about them; None when each is found or is one canopy cannot check.
    """
    named = environ.get(WHERE_ENV)
    if named is None or not isinstance(report, Report) or report.status != "done":
        return None
    try:
        where = Where.model_validate_json(named)
    except ValidationError:
        return None
    # A commit's record takes git, so the harness checks those once the run ends.
    roots = sources.Roots(where.checkout, where.documents)
    missing = [
        f"{ref} at {source.at}: {found.why}"
        for ref, source in cited(report)
        if (found := sources.check(roots, source.kind, source.at, source.quote)).check is sources.Check.MISSING
    ]
    if not missing:
        return None
    more = f"; and {len(missing) - _MOST_NAMED} more" if len(missing) > _MOST_NAMED else ""
    return (
        f"canopy did not find these quotes: {'; '.join(missing[:_MOST_NAMED])}{more}. Copy the words exactly and name "
        "their lines, or make the claim a guess without that source, then call this again"
    )


def cited(report: Report) -> Iterator[tuple[str, Source]]:
    """Each source of `report`, with the name of the item that cites it.

    Yields:
        The item's name and the source, in the order the brief shows them.
    """
    for ref, item in items(report):
        if isinstance(item, Claim):
            for source in item.sources:
                yield ref, source


#: What a brief's agent reports.
CONTRACT: Final = run_result.Contract(
    "brief",
    f"Report the brief, whole: it is all the operator reads. {run_result.REPORTING}",
    Report,
    check=check,
)
