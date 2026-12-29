"""An exploration round's result: what its agent reports, what the round started from, and the rules between (§47).

A round's agent reports with its `result` call (`core.run_result`): how the round ended, the step it chose and why, the
files it read, how it tried to refute the assigned idea, its answer to each piece of the operator's advice, and the
brief as it revised it (`core.exploration_brief`). The report is the round's only output, and a model's text written
after reading sources nobody vetted, so it is untrusted (TRUST_MODEL T1): bounded field by field, and changing nothing
until it passes `refusal`.

`Standing` is what the round started from, which canopy fixed before the agent ran: the brief's last version, the key of
every idea ruled out so far, each named source's files as canopy copied them for the round, the files earlier rounds
read, and the round's duties (`duties`).
`refusal` holds a report to it, first failure first:

- no text of it holds a character that hides text from a person, or anything that looks like a secret;
- each read names a file that is there, so the record of reads holds only real files;
- each piece of the operator's advice that waits is answered, and nothing else is;
- its status carries what that status needs, and `failed` no brief, so canopy keeps no brief it did not check;
  `done` says the operator's stopping rule is met, and carries the brief's final version, so the last version is the
  conclusion;
- the assigned idea was put to a refutation, and one refuted no longer leads;
- its brief may follow the last version (`exploration_brief.refusal`, with what canopy remembers as ruled out), cites
  only files some round read, and is smaller than the last when the round had to prune.

The check runs twice. While the agent runs, its `result` tool refuses with the reason, so the agent can put the report
right (`check`, which reads `Standing` from the file the run's environment names). Once the run ends, the harness holds
the result it read to the same `refusal`. A report that is refused changes nothing: the brief stays as it was.

This module is pure but for `check`'s one bounded read.
"""

from __future__ import annotations

import json
import os
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Final, Literal, assert_never

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StrictInt, StrictStr, ValidationError

from canopy.core import contract, exploration_brief, run_result
from canopy.core.contract import bounded, one_line
from canopy.core.exploration_brief import FILLED, Brief, Key, Line, SourceName, SourcePath
from canopy.core.vocab import ExplorationSourceKind  # noqa: TC001  (Pydantic schema)

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Mapping, Sequence
    from collections.abc import Set as AbstractSet

MAX_SUMMARY: Final = 600
MAX_GIST: Final = 200
MAX_ATTEMPT: Final = 600
MAX_ANSWER: Final = 600
MAX_QUESTION: Final = 600
MAX_CONCLUSION: Final = 1200
#: The most files one round may report it read.
MAX_READS: Final = 20
#: The most pieces of advice one round answers; `duties` leaves the rest for the next.
MAX_ANSWERS: Final = 20
#: The variable that tells a round's `result` tool where its `Standing` is (`check`): a file's path.
STANDING_ENV: Final = "CANOPY_EXPLORATION_STANDING"
#: The most of that file `check` reads: more than a round's snapshot and its record of reads come to.
MAX_STANDING_BYTES: Final = 16 * 1024 * 1024

#: The model's text of a few sentences: trimmed, and cut to its bound.
Summary = Annotated[StrictStr, AfterValidator(str.strip), bounded(MAX_SUMMARY)]
Question = Annotated[StrictStr, AfterValidator(str.strip), bounded(MAX_QUESTION)]
Conclusion = Annotated[StrictStr, AfterValidator(str.strip), bounded(MAX_CONCLUSION)]


# Each model comes after the ones its fields hold, as the brief's do (`exploration_brief`).


class Step(BaseModel):
    """The one step a round chose to take, and why it was the most valuable one."""

    model_config = ConfigDict(extra="forbid", frozen=True, defer_build=True)

    kind: Literal["read", "refute", "compare", "prune", "answer", "conclude"] = Field(
        description="What the step was: `read` a source for something new, `refute` the leading idea, `compare` "
        "candidates against each other, `prune` the brief, `answer` the operator's advice, or `conclude`.",
    )
    why: Line = Field(
        description="Why this step was worth more than the others open to you, in one line of at most "
        f"{exploration_brief.MAX_LINE} characters.",
    )


class Read(BaseModel):
    """One file of a named source a round read."""

    model_config = ConfigDict(extra="forbid", frozen=True, defer_build=True)

    source: SourceName = Field(description="The source the file is in, by the name your message gives it.")
    path: SourcePath = Field(description="The file, by its path in that source as your message lists it.")
    gist: Annotated[StrictStr, one_line, FILLED, bounded(MAX_GIST)] = Field(
        description="What the file holds that matters to the question, or that it holds nothing that does, in one "
        f"line of at most {MAX_GIST} characters: what a later round needs to know to not read it again.",
    )


class Refutation(BaseModel):
    """How a round tried to refute the assigned idea, and how that came out."""

    model_config = ConfigDict(extra="forbid", frozen=True, defer_build=True)

    target: Key = Field(description="The `key` of the idea you tried to refute: the one your message names.")
    attempt: Annotated[StrictStr, one_line, FILLED, bounded(MAX_ATTEMPT)] = Field(
        description="What would have to be true for the idea to be wrong, where you looked for it, and what you "
        f"found, in at most {MAX_ATTEMPT} characters.",
    )
    outcome: Literal["held", "weakened", "refuted"] = Field(
        description="`held` when you found nothing against it; `weakened` when you found something, which the brief "
        "then lists among its `against`; `refuted` when it cannot be right, and then it no longer leads the brief.",
    )


class Answer(BaseModel):
    """A round's answer to one piece of the operator's advice."""

    model_config = ConfigDict(extra="forbid", frozen=True, defer_build=True)

    advice: StrictInt = Field(description="The piece of advice, by the number your message lists it under.")
    answer: Annotated[StrictStr, one_line, FILLED, bounded(MAX_ANSWER)] = Field(
        description="What you did with the advice and what came of it, or why you did not follow it, in at most "
        f"{MAX_ANSWER} characters. The operator reads it beside their advice.",
    )


class Suggestion(BaseModel):
    """One resource the operator may decide to provide. No source text or decision."""

    model_config = ConfigDict(extra="forbid", frozen=True, defer_build=True)

    name: SourceName = Field(description="A fresh short lowercase name for citations.")
    kind: ExplorationSourceKind = Field(description="The proposed kind of source, file, directory or page.")
    path: Annotated[StrictStr, Field(min_length=1, max_length=1000)] = Field(
        description="Exact absolute local path or public HTTPS address. Never put private information into a URL.",
    )
    reason: Annotated[StrictStr, one_line, FILLED, Field(max_length=400)] = Field(
        description="What this source would establish and why it matters.",
    )


class ScopeDraft(BaseModel):
    """Proposed work for the operator to review before research starts."""

    model_config = ConfigDict(extra="forbid", frozen=True, defer_build=True)

    question: Annotated[StrictStr, one_line, FILLED, Field(max_length=600)] = Field(
        description="One answerable question.",
    )
    until: Annotated[StrictStr, one_line, FILLED, Field(max_length=600)] = Field(description="A test for when to stop.")
    missing: Annotated[StrictStr, one_line, FILLED, Field(max_length=600)] = Field(
        description="What is missing, or why nothing else is needed.",
    )
    sources: tuple[Suggestion, ...] = Field(
        max_length=8,
        description="Specific new sources to propose, if any. Each waits for the operator.",
    )


class Option(BaseModel):
    """One likely answer from the operator and what would follow from it."""

    model_config = ConfigDict(extra="forbid", frozen=True, defer_build=True)

    answer: Annotated[StrictStr, one_line, FILLED, Field(max_length=200)] = Field(
        description="One plausible answer the operator might give.",
    )
    effect: Annotated[StrictStr, one_line, FILLED, Field(max_length=400)] = Field(
        description="What this answer would change in your next step or conclusion.",
    )


class Decision(BaseModel):
    """What a stuck round needs the operator to decide. The possibilities confer no authority."""

    model_config = ConfigDict(extra="forbid", frozen=True, defer_build=True)

    why: Annotated[StrictStr, one_line, FILLED, Field(max_length=400)] = Field(
        description="What the sources cannot settle and why this matters to the question.",
    )
    options: tuple[Option, ...] = Field(
        min_length=2,
        max_length=4,
        description="Distinct likely answers and their consequences.",
    )


class Report(BaseModel):
    """What a round's agent reports with its `result` call (DESIGN §47), and what the harness reads of it after."""

    model_config = ConfigDict(extra="forbid", frozen=True, defer_build=True)

    status: Literal["revised", "unchanged", "stuck", "done", "failed"] = Field(
        description="How the round ended: `revised` when you changed the brief, which `brief` then carries whole; "
        "`unchanged` when you did your step and nothing in the brief needs to change; `stuck` when you cannot get "
        "further without the operator, which `question` asks; `done` when the operator's stopping rule is met, with "
        "`rule_met`, the answer in `conclusion`, and the brief's final version in `brief`; `failed` when you could "
        "not do the round, with why in `summary`.",
    )
    draft: ScopeDraft | None = Field(
        default=None,
        description="Only for a scoping round. With unchanged, propose the question, stopping rule, gaps and sources.",
    )
    summary: Summary = Field(
        default="",
        description="What this round did and what came of it, for the operator, in a few sentences of at most "
        f"{MAX_SUMMARY} characters. Needed with `revised` and `failed`.",
    )
    step: Step | None = Field(
        default=None,
        description="The one step you chose for this round. Needed with `revised`.",
    )
    reads: tuple[Read, ...] = Field(
        default=(),
        max_length=MAX_READS,
        description=f"Every file of the sources you read this round, at most {MAX_READS}. Evidence in the brief may "
        "cite only a file listed here or read by an earlier round.",
    )
    refutation: Refutation | None = Field(
        default=None,
        description="How you tried to refute the assigned candidate. Needed with `revised`, "
        "`unchanged`, and `done`, and with `stuck` when it revises the brief, whenever your message names an idea to "
        "refute.",
    )
    answers: tuple[Answer, ...] = Field(
        default=(),
        max_length=MAX_ANSWERS,
        description="One answer for each piece of the operator's advice your message lists as waiting, and none for "
        "anything else. Needed with every status but `failed`.",
    )
    brief: Brief | None = Field(
        default=None,
        description="The whole brief as it stands after this round, not only what changed. Needed with `revised`, "
        "and with `done`, its conclusion written into `thinking`; leave it out when nothing changed, and with "
        "`failed`.",
    )
    question: Question | None = Field(
        default=None,
        description="Only with `stuck`: what you need from the operator to go on, in at most "
        f"{MAX_QUESTION} characters.",
    )
    decision: Decision | None = Field(
        default=None,
        description="Required with `stuck` only. Explain your question and how the answers differ.",
    )
    conclusion: Conclusion | None = Field(
        default=None,
        description="Only with `done`: the answer to the exploration's question and what it rests on, in at most "
        f"{MAX_CONCLUSION:,} characters.",
    )
    rule_met: bool | None = Field(
        default=None,
        description="Needed with `done`: whether the operator's stopping rule, every part of it as they wrote it, is "
        "met by what the sources show. True when they gave none and the question is answered as well as the sources "
        "allow. Their advice does not change the rule.",
    )


@dataclass(frozen=True)
class Standing:
    """What a round starts from, fixed before its agent runs: what `refusal` holds the round's report to."""

    #: The brief's last version; `exploration_brief.EMPTY` before the first round.
    brief: Brief
    #: Each named source as this round was given it: the path inside it of every file whose text its message holds,
    #: with the file's sha256.
    sources: Mapping[str, Mapping[str, str]]
    #: The `(source, path)` of each file an earlier round read.
    read: AbstractSet[tuple[str, str]]
    #: The operator's advice the round must answer, each by its message's id, oldest first: at most `MAX_ANSWERS`, as
    #: `duties` gives them, since a report holds no more answers.
    advice: Sequence[int]
    #: The key of the idea the round must try to refute, if any.
    refute: str | None
    #: Whether the round must leave the brief smaller than it found it.
    prune: bool
    #: The key of every dead end any version of the brief held, which canopy remembers once the dead end has left the
    #: brief: no candidate takes one (`exploration_brief.refusal`).
    ruled_out: AbstractSet[str]
    scoping: bool = False

    def to_json(self) -> str:
        """Write it as the file `STANDING_ENV` names holds it.

        Returns:
            One line of JSON, which `from_json` reads back.
        """
        whole = {
            "brief": self.brief.model_dump(mode="json"),
            "sources": {name: dict(files) for name, files in self.sources.items()},
            "read": sorted([source, path] for source, path in self.read),
            "advice": list(self.advice),
            "refute": self.refute,
            "prune": self.prune,
            "ruled_out": sorted(self.ruled_out),
            "scoping": self.scoping,
        }
        return json.dumps(whole, sort_keys=True)

    @classmethod
    def from_json(cls, text: str) -> Standing | None:
        """Read what `to_json` wrote.

        Returns:
            What the round starts from, or None when `text` is not it.
        """
        try:
            found = _StandingFile.model_validate_json(text)
        except ValidationError:
            return None
        return cls(
            brief=found.brief,
            sources=found.sources,
            read=frozenset(found.read),
            advice=found.advice,
            refute=found.refute,
            prune=found.prune,
            ruled_out=frozenset(found.ruled_out),
            scoping=found.scoping,
        )


@dataclass(frozen=True)
class Duties:
    """What a round owes besides its step, derived in code from where the exploration stands."""

    #: The operator's advice to answer, each by its message's id, oldest first.
    answer: Sequence[int]
    #: The key of the idea to try to refute, if any.
    refute: str | None
    #: Whether to leave the brief smaller than it is.
    prune: bool

    def to_json(self, *, scoping: bool = False) -> str:
        """Write them as the journal keeps a round's duties.

        Returns:
            One line of JSON: `answer`, `refute`, and `prune`.
        """
        fields: dict[str, object] = {"answer": list(self.answer), "refute": self.refute, "prune": self.prune}
        if scoping:
            fields["scoping"] = True
        return json.dumps(fields)


def duties(previous: Brief, advice: Iterable[int], *, held: AbstractSet[str] = frozenset()) -> Duties:
    """Derive the duties of the round that follows `previous`, with the operator's `advice` waiting, oldest first.

    Returns:
        The oldest `MAX_ANSWERS` pieces of advice, the first idea yet to hold against these files (leader
        first, then brief order), and whether the brief needs pruning. Without a leader no test is owed.
    """
    target = previous.leading
    if target is not None and target in held:
        target = next((idea.key for idea in previous.candidates if idea.key not in held), None)
    return Duties(
        answer=tuple(advice)[:MAX_ANSWERS],
        refute=target,
        prune=exploration_brief.size(previous) > exploration_brief.PRUNE_AT * exploration_brief.MAX_BRIEF_CHARS,
    )


def refusal(report: Report, standing: Standing) -> str | None:
    """Why the round that started from `standing` may not report `report`; None when it may.

    The rules are the module's, in its order, and the first one broken is the one named. A `failed` report is held to
    less: its text, its reads, answering nothing that does not wait, and saying why in `summary`. It carries no brief:
    a failed round's never follows the last version, so canopy takes none that it would keep without checking.

    Returns:
        The reason, in canopy's words: it names the field or the key and the rule, and never quotes the report's text.
    """
    return (
        _text_refusal(report)
        or _reads_refusal(report, standing)
        or _answers_refusal(report, standing)
        or _scope_refusal(report, standing)
        or _question_refusal(report)
        or _status_refusal(report, standing)
        or _refutation_refusal(report, standing)
        or _brief_refusal(report, standing)
    )


def check(report: BaseModel, environ: Mapping[str, str]) -> str | None:
    """Whether a round's report is refused while its agent runs, so the agent can put it right (DESIGN §47).

    The file `STANDING_ENV` names is read without following a link, and at most `MAX_STANDING_BYTES` of it. One that
    is missing, or that canopy cannot read as what it wrote, refuses nothing here: the harness holds the result to
    `refusal` itself once the run ends.

    Returns:
        `refusal`'s reason; None for a report that passes, or an environment that names no file canopy can read.
    """
    named = environ.get(STANDING_ENV)
    if not named or not isinstance(report, Report):
        return None
    standing = _read(Path(named))
    return refusal(report, standing) if standing is not None else None


#: What a round's agent reports.
CONTRACT: Final = run_result.Contract(
    "exploration",
    "Report how this round of the exploration ended: your step, what you read, and the brief as you revised it. "
    f"{run_result.REPORTING}",
    Report,
    check=check,
)


def parse(stdout: str) -> Report | None:
    """Parse `stdout`'s result line (DESIGN §13) as a round's report. None if it is missing or invalid.

    Returns:
        The validated report, or None when no line starts with `{` or the last one does not validate.
    """
    return contract.last_line(Report, stdout)


def rejected(stdout: str) -> str | None:
    """Why `stdout`'s result line is no round's report, naming the field and the rule, as `parse` refused it.

    Returns:
        Why, bounded and with no value of the report's; None when there is no result line, or it validates.
    """
    return contract.rejection(Report, stdout)


def stored(result_json: object) -> Report | None:
    """Read a report the journal stored, or None if there is none (a round that ended without a valid one).

    Returns:
        The validated report, or None when `result_json` is not a non-empty string or does not validate.
    """
    return contract.stored(Report, result_json)


class _StandingFile(BaseModel):
    """A `Standing` as `to_json` writes it."""

    model_config = ConfigDict(extra="forbid", frozen=True, defer_build=True)

    brief: Brief
    sources: dict[str, dict[str, str]]
    read: tuple[tuple[str, str], ...]
    advice: tuple[int, ...]
    refute: str | None
    prune: bool
    ruled_out: tuple[str, ...]
    scoping: bool = False


def _text_refusal(report: Report) -> str | None:
    for where, text in _texts(report):
        problem = exploration_brief.text_problem(text)
        if problem is not None:
            return f"`{where}` cannot be kept: {problem}"
    return None


def _texts(report: Report) -> Iterator[tuple[str, str]]:
    """Find each text of `report` a model wrote freely, outside its brief.

    Yields:
        The field the text is in, as a refusal names it, and the text.
    """
    if report.draft:
        yield "draft.question", report.draft.question
        yield "draft.until", report.draft.until
        yield "draft.missing", report.draft.missing
        for s in report.draft.sources:
            yield "draft.path", s.path
            yield "draft.reason", s.reason
    yield "summary", report.summary
    if report.step is not None:
        yield "step.why", report.step.why
    for i, read in enumerate(report.reads):
        yield f"reads[{i}].gist", read.gist
    if report.refutation is not None:
        yield "refutation.attempt", report.refutation.attempt
    for i, answer in enumerate(report.answers):
        yield f"answers[{i}].answer", answer.answer
    yield "question", report.question or ""
    if report.decision is not None:
        yield "decision.why", report.decision.why
        for i, option in enumerate(report.decision.options):
            yield f"decision.options[{i}].answer", option.answer
            yield f"decision.options[{i}].effect", option.effect
    yield "conclusion", report.conclusion or ""


def _reads_refusal(report: Report, standing: Standing) -> str | None:
    for i, read in enumerate(report.reads):
        files = standing.sources.get(read.source)
        if files is None:
            named = ", ".join(f"`{name}`" for name in sorted(standing.sources)) or "it has none this round"
            return f"`reads[{i}].source` names none of this exploration's sources: {named}"
        if read.path not in files:
            return (
                f"`reads[{i}].path` names no file of the source `{read.source}` this round was given: a read is a "
                "file whose text your message holds, by its path there"
            )
    return None


def _answers_refusal(report: Report, standing: Standing) -> str | None:
    answered = [answer.advice for answer in report.answers]
    waiting = ", ".join(str(advice) for advice in standing.advice) or "none"
    for i, advice in enumerate(answered):
        if advice not in standing.advice:
            return f"`answers[{i}].advice` is no advice waiting for an answer: what waits is {waiting}"
        if advice in answered[:i]:
            return f"`answers[{i}]` answers advice {advice} a second time: one answer for each"
    missing = [advice for advice in standing.advice if advice not in answered]
    if missing and report.status != "failed":
        return (
            f"the operator's advice {', '.join(str(advice) for advice in missing)} has no answer: `answers` holds "
            "one for each piece that waits, saying what you did with it"
        )
    return None


def _scope_refusal(report: Report, standing: Standing) -> str | None:
    if standing.scoping and report.status != "failed":
        if report.status != "unchanged" or report.draft is None or report.brief is not None:
            return "a scoping round reports unchanged with a draft and no brief"
    elif report.draft is not None:
        return "only a successful scoping round can propose a draft"
    return None


def _question_refusal(report: Report) -> str | None:
    if report.status != "stuck":
        # Older reports can include an unused question, even with done. Only stuck displays it.
        return "only `stuck` carries a `decision`" if report.decision is not None else None
    if not report.question:
        return "`stuck` asks the operator in `question` what you need to go on"
    if report.decision is None:
        # A round already running at upgrade knew only the question. Refusing it would buy more attempts
        # where the old contract stopped immediately. Keep the question and wait.
        return None
    options = report.decision.options
    if len({o.answer.casefold() for o in options}) != len(options):
        return "give distinct answers in `decision.options`"
    if len({o.effect.casefold() for o in options}) != len(options):
        return "show how each answer changes the outcome in `decision.options`"
    return None


def _status_refusal(report: Report, standing: Standing) -> str | None:
    match report.status:
        case "revised":
            return _revised_refusal(report, standing)
        case "unchanged":
            if report.brief is None or report.brief == standing.brief:
                return None
            return "`unchanged` carries no brief that differs from the last: report `revised`, or leave `brief` out"
        case "stuck":
            return None
        case "done":
            return _done_refusal(report, standing)
        case "failed":
            return _failed_refusal(report)
        case _:
            assert_never(report.status)


def _revised_refusal(report: Report, standing: Standing) -> str | None:
    if report.brief is None:
        return "`revised` carries the whole revised brief in `brief`"
    if report.step is None:
        return "`revised` says in `step` which step the round took, and why"
    if not report.summary:
        return "`revised` says in `summary` what the round did and what came of it"
    if report.brief == standing.brief:
        return (
            "`revised` carries a brief that differs from the last version: this one is the same, so report `unchanged`"
        )
    return None


def _done_refusal(report: Report, standing: Standing) -> str | None:
    if report.rule_met is None:
        return "`done` needs `rule_met`: say in `rule_met` whether the operator's stopping rule is met"
    if not report.rule_met:
        return (
            "`done` is for a stopping rule that is met: report `revised` or `unchanged` and say in the brief what is "
            "still missing, or `stuck` with your question if only the operator can supply it. Advice to wrap up does "
            "not change the rule; the operator can stop the exploration themselves."
        )
    if not report.conclusion:
        return "`done` gives the answer in `conclusion`"
    if report.brief is None:
        return "a round that concludes writes the conclusion into the brief: send the whole brief with `done`"
    if report.brief == standing.brief:
        return "`done` carries a brief that differs from the one in force: put the conclusion at the top of `thinking`"
    return None


def _failed_refusal(report: Report) -> str | None:
    if report.brief is not None:
        return "`failed` carries no brief: leave `brief` out, and say in `summary` why the round could not be done"
    return None if report.summary else "`failed` says why in `summary`"


def _refutation_refusal(report: Report, standing: Standing) -> str | None:
    target = standing.refute
    leader = standing.brief.leading
    if report.status == "failed" or (target is None and leader is None):
        return None
    made = report.refutation
    if made is None:
        # A stuck round took no step to refute in, but one that revises the brief owes what any revision does.
        if target is None or (report.status == "stuck" and (report.brief is None or report.brief == standing.brief)):
            return None
        return f"the assigned idea, `{target}`, has no `refutation`: say how you tested it and what you found"
    # A report testing the leader under the original contract can still end the exploration.
    # It never discharges a different candidate's duty.
    if made.target not in (target, leader):
        return (
            f"`refutation.target` is `{made.target}`: try to refute the assigned idea, `{target}`"
            if target is not None
            else "no new test is due: leave out `refutation` or report how you tested the leader"
        )
    now = report.brief if report.brief is not None else standing.brief
    if made.outcome == "refuted" and now.leading == made.target:
        return (
            f"`refutation` says `{made.target}` is refuted, and the brief still leads with it: a refuted idea no "
            "longer leads, so revise the brief"
        )
    return None


def _brief_refusal(report: Report, standing: Standing) -> str | None:
    new = report.brief
    # The last version again is no revision, so it has nothing to hold: it was held when canopy took it.
    if new is None or new == standing.brief:
        return None
    refused = exploration_brief.refusal(new, standing.brief, ruled_out=standing.ruled_out, prune=standing.prune)
    if refused is not None:
        return refused
    read = standing.read | {(read.source, read.path) for read in report.reads}
    uncited = exploration_brief.uncited(new, read)
    if uncited:
        key = next(c.key for c in new.candidates if any(e in uncited for e in (*c.supports, *c.against)))
        return (
            f"{len(uncited)} of the brief's pieces of evidence cite{'s' if len(uncited) == 1 else ''} a file no round "
            f"has read, the first under candidate `{key}`: read the file this round and list it in `reads`, or drop "
            "the evidence"
        )
    was, now = exploration_brief.size(standing.brief), exploration_brief.size(new)
    if standing.prune and now >= was:
        return (
            f"the brief is {now:,} characters as canopy renders it, and the last version was {was:,}: it is past "
            f"{exploration_brief.PRUNE_AT:.0%} of the {exploration_brief.MAX_BRIEF_CHARS:,} a brief may be, so this "
            "round leaves it smaller"
        )
    return None


def _read(path: Path) -> Standing | None:
    """Read the `Standing` at `path`, bounded, without following a link at it.

    Returns:
        What the round starts from, or None for a file that is missing, not a regular file, over the bound, or not
        what `Standing.to_json` writes.
    """
    try:
        # Non-blocking, so a FIFO in the file's place cannot hold the read open; it is refused below.
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        return None
    with os.fdopen(fd, "rb") as f:
        try:
            raw = f.read(MAX_STANDING_BYTES + 1)
        except OSError:
            return None
    if len(raw) > MAX_STANDING_BYTES:
        return None
    try:
        return Standing.from_json(raw.decode("utf-8"))
    except UnicodeDecodeError:
        return None
