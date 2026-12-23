"""What a brief's second reader reports (DESIGN §49), and what canopy holds it to while it can still put it right.

The second reader did not write the brief. It says of every item, question, and sentence of the summary whether it
holds, so that nothing is passed over in silence, and an objection quotes words of the code, a document, or the brief,
which canopy looks for as it does for the brief's own. Whether the objection is right is the operator's to judge: it
changes no word of the brief, and can only lower a claim's mark.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Annotated, Final, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StrictStr, ValidationError, model_validator

from canopy.briefs import result, sources
from canopy.core import run_result
from canopy.core.contract import one_line

#: The variable that tells the run's server where the brief and its sources are (`Where`).
WHERE_ENV: Final = "CANOPY_BRIEF_SECOND"
#: How many faults of a reading a refusal names.
_MOST_NAMED: Final = 8
#: Where a sentence of a summary ends: a stop, then the capital, digit, or quote mark that opens the next.
_SENTENCE_END: Final = re.compile(r"(?<=[.!?])\s+(?=[\"'`(A-Z0-9])")

type Holds = Literal["holds", "overstated", "wrong", "cannot tell"]


class _Part(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, defer_build=True)


class Reason(_Part):
    """The words an objection rests on."""

    kind: Literal["brief", "code", "document"] = Field(
        description="`brief` for words of the brief itself: those its source does not say, or another item that says "
        "otherwise; `code` for a file of the checkout, its docs and config too; `document` for one the operator "
        "attached.",
    )
    at: Annotated[StrictStr, one_line, Field(min_length=1, max_length=300)] = Field(
        description="Where: the item, such as `A2` or `S1`, for `brief`; `src/app.py:12` or `src/app.py:12-18`, from "
        "the checkout's root, for `code`; `NAME:12-18` for a `document`.",
    )
    quote: Annotated[StrictStr, one_line, Field(min_length=sources.MIN_QUOTE, max_length=200)] = Field(
        description="The deciding words there, copied exactly, without an ellipsis, at most 200 characters.",
    )


class Verdict(_Part):
    """What the second reader found of one item, question, or sentence of the summary."""

    item: Annotated[StrictStr, Field(max_length=4)] = Field(description="Its name in the brief, such as `A1`.")
    verdict: Holds = Field(
        description="`holds` when every part of it is borne out as worded; `overstated` when a part says more than "
        "the source, the code, or the item it rests on, or would mislead someone who acts on it; `wrong` when what it "
        "says is not so; `cannot tell` when nothing you can read settles it.",
    )
    basis: result.Basis | None = Field(
        default=None,
        description="For an item that has a `basis`, the one it has earned: `fact` when the words quoted say the "
        "whole claim by themselves; `inferred` when it takes the lines around them, or a step; `guess` when someone "
        "who opened those lines would not have to agree.",
    )
    why: Annotated[StrictStr, one_line, Field(max_length=400)] = Field(
        default="",
        description="Unless it holds with the basis the brief gave it: which part fails and what is so instead, for "
        "someone who has only the brief's page, in at most 400 characters. The worst fault first.",
    )
    sources: Annotated[Sequence[Reason], Field(max_length=2)] = Field(
        default=(),
        description="What shows it, the deciding words first. `overstated` and `wrong` have at least one.",
    )

    @model_validator(mode="after")
    def _shows_why(self) -> Self:
        if self.verdict != "holds" and not self.why:
            raise ValueError(f"`{self.verdict}` says what fails, in `why`")
        if self.verdict in {"overstated", "wrong"} and not self.sources:
            raise ValueError(f"`{self.verdict}` quotes the words that show it, in `sources`")
        return self


class Reading(_Part):
    """What the second reader reports with its `result` call: a verdict on everything the brief says."""

    status: Literal["done", "failed"] = Field(
        description="`done` with a verdict on every item; `failed` when you could not check the brief, with why in "
        "`summary`.",
    )
    summary: Annotated[StrictStr, one_line, Field(max_length=500)] = Field(
        default="",
        description="With `failed`, why the brief could not be checked, in at most 500 characters. Empty otherwise.",
    )
    verdicts: Annotated[Sequence[Verdict], Field(max_length=60)] = Field(
        default=(),
        description="One for each item, question, and sentence of the summary, those that hold too.",
    )

    @model_validator(mode="after")
    def _says_why_it_failed(self) -> Self:
        if self.status == "failed" and not self.summary:
            raise ValueError("a failed reading says why in `summary`")
        return self


class Where(result.Where):
    """What `WHERE_ENV` holds: what the brief's quotes are checked in, and the file `given` was written to."""

    brief: Path


class Given(BaseModel):
    """The brief as its second reader is given it: each thing it says, by the name a verdict is on."""

    model_config = ConfigDict(extra="forbid", frozen=True, defer_build=True)

    #: Each sentence of the summary, `S1` the first.
    summary: Mapping[str, str]
    #: Each item's fields, those left empty dropped.
    items: Mapping[str, Mapping[str, object]]
    #: Each question for the owners, `Q1` the first.
    questions: Mapping[str, Mapping[str, object]]

    def named(self) -> Mapping[str, object]:
        """Everything a verdict is owed on.

        Returns:
            What each says, by its name, in the brief's order.
        """
        return {**self.summary, **self.items, **self.questions}


def given(report: result.Report) -> Given:
    """The brief as its second reader is given it, without what canopy found of its quotes.

    Returns:
        The summary by sentence, the items, and the questions, each by name.
    """
    return Given(
        summary={f"S{n}": said for n, said in enumerate(_SENTENCE_END.split(report.summary), 1)},
        items={ref: item.model_dump(mode="json", exclude_defaults=True) for ref, item in result.items(report)},
        questions={
            f"Q{n}": question.model_dump(mode="json", exclude_defaults=True)
            for n, question in enumerate(report.questions, 1)
        },
    )


def check(reading: BaseModel, environ: Mapping[str, str]) -> str | None:
    """Whether a `done` reading is refused while its agent runs, as `faults` finds.

    Returns:
        What is wrong with it and what to do; None when it is taken.
    """
    named = environ.get(WHERE_ENV)
    if named is None or not isinstance(reading, Reading):
        return None
    try:
        where = Where.model_validate_json(named)
        brief = Given.model_validate_json(where.brief.read_bytes())
    except (OSError, ValidationError):
        return None
    found = faults(reading, brief, sources.Roots(where.checkout, where.documents))
    if not found:
        return None
    more = f"; and {len(found) - _MOST_NAMED} more" if len(found) > _MOST_NAMED else ""
    return f"{'; '.join(found[:_MOST_NAMED])}{more}. Put these right, then call this again with every verdict"


def faults(reading: Reading, brief: Given, roots: sources.Roots) -> list[str]:
    """What keeps a `done` reading from being one of `brief`: a verdict missing or doubled, or a quote not found.

    Returns:
        Each fault, none for a reading that is taken.
    """
    if reading.status != "done":
        return []
    named = brief.named()
    counts = Counter(verdict.item for verdict in reading.verdicts)
    found = [f"{ref} has no verdict" for ref in named if ref not in counts]
    found += [f"the brief has no {ref}" for ref in counts if ref not in named]
    found += [f"{ref} has {n} verdicts" for ref, n in counts.items() if n > 1]
    for verdict in reading.verdicts:
        claimed = brief.items.get(verdict.item, {}).get("basis")
        if claimed is not None and verdict.basis is None:
            found.append(f"{verdict.item} is a claim, so its verdict says the `basis` it has earned")
        if claimed is not None and verdict.basis is not None and lower(claimed, verdict.basis) and not verdict.why:
            found.append(f"{verdict.item} earned less than `{claimed}`, so its verdict says why")
        for reason in verdict.sources:
            if why := _missing(reason, named, roots):
                found.append(f"{verdict.item}'s quote at {reason.at}: {why}")
    return found


def lower(claimed: object, earned: result.Basis) -> bool:
    """Whether a claim earned a weaker basis than the one the brief gave it.

    Returns:
        True for a fact that is inferred, say; never for one that earned more.
    """
    order = ("guess", "inferred", "fact")
    return claimed in order and order.index(earned) < order.index(str(claimed))


def _missing(reason: Reason, named: Mapping[str, object], roots: sources.Roots) -> str:
    """Why `reason`'s words are not where it says; "" when they are.

    Returns:
        The reason, for the agent.
    """
    if reason.kind != "brief":
        return sources.check(roots, reason.kind, reason.at, reason.quote).why
    if reason.at not in named:
        return "the brief has no such item"
    # The agent read the brief as JSON, so it may copy a quote mark with the backslash JSON put before it.
    return (
        ""
        if any(reason.quote.replace('\\"', '"') in text for text in _texts(named[reason.at]))
        else "it says otherwise"
    )


def _texts(value: object) -> list[str]:
    if isinstance(value, str):
        return [" ".join(value.split())]
    if isinstance(value, Mapping):
        return [text for part in value.values() for text in _texts(part)]
    return [text for part in value for text in _texts(part)] if isinstance(value, Sequence) else []


#: What a brief's second reader reports.
CONTRACT: Final = run_result.Contract(
    "brief-second",
    f"Report what you found of the brief, whole: a verdict on everything in it. {run_result.REPORTING}",
    Reading,
    check=check,
)
