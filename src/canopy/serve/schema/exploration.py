"""The API's types for explorations (DESIGN §47): the list, one's page, a version of its brief, and the writes.

Built on `schema.Model`, as every API type is (schema/__init__.py). An exploration's question, its stopping rule, and
its advice are the operator's; its brief, the digest's titles, and everything a round reported are a model's reading
of sources no one vetted: untrusted text, which the UI renders as text.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field

from canopy.core.vocab import ExplorationSourceKind, SourceState
from canopy.serve.schema import Model, ReplyRequest

type ExplorationStanding = Annotated[
    Literal["open", "stuck", "done", "spent", "stopped"],
    Field(
        description="Where an exploration stands (DESIGN §47): `open` while a round starts when one is due; `stuck` "
        "once its rounds brought nothing new or one asked the operator a question; `done` once a round met its "
        "stopping rule; `spent` once its rounds used its budget; `stopped` once the operator stopped it.",
    ),
]
type ExplorationConfidence = Annotated[
    Literal["low", "medium", "high"],
    Field(description="How sure a version of an exploration's brief says it is of its leading idea (DESIGN §47)."),
]
type ExplorationOutcome = Annotated[
    Literal["revised", "unchanged", "refused", "stuck", "done", "failed"],
    Field(
        description="How a round of an exploration ended (DESIGN §47): `revised` made a version of the brief, "
        "`unchanged` found nothing that changes it, `refused` reported a revision canopy's rules turned down, "
        "`stuck` and `done` are what the round claimed, and `failed` left no result canopy could use.",
    ),
]


class ExplorationSummary(Model):
    """An exploration as the list shows it: where it stands, what it used, and what its brief holds now."""

    id: int
    """The exploration's id, as `exploration:N` names it."""
    question: str
    """The operator's question, on one line."""
    waiting: str | None = None
    """Why no new round starts until the operator acts."""
    standing: ExplorationStanding
    """Where it stands."""
    running: bool
    """Whether a round of it runs now."""
    rounds: int
    """How many rounds it has started, a running one included."""
    max_rounds: int
    """The most rounds its budget allows."""
    cost_usd: float
    """What its rounds cost in dollars, as the runtime reported it; a round that reported none counts as nothing."""
    max_cost_usd: float | None = None
    """The most dollars its budget allows; None for no bound in dollars."""
    version: int
    """The newest version of its brief; 0 while no round has made one."""
    leading: str | None = None
    """The title of its brief's leading idea, a model's text; None while it has none."""
    confidence: ExplorationConfidence | None = None
    """How sure its brief says it is of that idea; None while it has no brief."""
    unread: bool
    """Whether its brief has a version newer than the one the operator last read."""
    opened_at: datetime
    """When the operator opened it."""
    last_round_at: datetime | None = None
    """When its newest ended round ended; None while none has."""


class ExplorationList(Model):
    """The operator's explorations, and whether any round starts."""

    enabled: bool
    """Whether `capacity.max_explorations` is above 0: at 0 an exploration is recorded and no round of it starts."""
    explorations: list[ExplorationSummary]
    """Every exploration, the newest first."""


class ExplorationSource(Model):
    """A source proposed for an exploration, its decision and its newest round's copy."""

    id: int
    """The immutable proposal being decided."""
    kind: ExplorationSourceKind
    """What accepting this proposal would make available."""
    state: SourceState
    """Whether the proposal still needs a decision."""
    origin: str
    """Where the proposal came from."""
    proposer: str
    """Who asked to use it."""
    reason: str
    """Why they asked. Untrusted text."""
    fetched_at: datetime | None = None
    """When the latest usable text was fetched."""
    sha256: str | None = None
    """The SHA-256 of that text."""
    fetch_note: str | None = None
    """The latest outcome, including whether the text changed."""
    refresh_at: datetime | None = None
    """The next daily check, if enabled."""
    host: str | None = None
    """The page's host, without making a request."""
    name: str
    """What a round cites it by."""
    path: str
    """The exact page address or absolute local path."""
    age: str | None = None
    """The oldest file's age in UTC days, its dates and any reminder, as shown by the CLI."""
    files: int | None = None
    """How many files the newest round's copy of it held; None while no round has copied it."""
    left_out: int | None = None
    """How many files that copy left out: past a bound, not text, hidden, or behind a link. None as `files` is."""
    given: int | None = None
    """How many of `files` that round was given the text of; the rest wait for later rounds. None as `files` is."""
    too_large: int | None = None
    """How many of `files` no round can be given, each past what one round holds alone. None as `files` is."""
    problem: str | None = None
    """Why that round could not read it, in canopy's words; None when it could."""


class ExplorationFiles(Model):
    """One source in a round. Paths are untrusted text. A missing list means the journal has no record of it."""

    name: str
    """The source's name."""
    summary: str
    """How much was left out and why, or why the source was unavailable."""
    given: list[str] | None
    """The paths whose text the round received."""
    used: list[str] | None
    """The paths the round itself reported reading, including repeats from earlier rounds."""
    waiting: list[str] | None
    """Paths whose text could fit a later round."""
    too_large: list[str] | None
    """Paths whose text could fit no round."""


class ExplorationBrief(Model):
    """One version of an exploration's brief, as canopy renders it: a model's text, untrusted."""

    version: int
    """Which version of the brief it is, counted from 1."""
    created_at: datetime
    """When its round made it."""
    markdown: str
    """The brief as Markdown, rendered by canopy from the structure it checked, so no text of it is markup."""
    size: int
    """Its characters as counted for the size limit, before adding claim numbers and ages."""
    max_size: int
    """The most characters a brief may hold."""


class ExplorationDigest(Model):
    """What an exploration's brief changed since the version the operator last read."""

    since: int
    """The version the operator last read; 0 for none."""
    version: int
    """The newest version; 0 while none."""
    lines: list[str]
    """A short line for each kind of change, then the advice answered and the rounds that ended since: canopy's words
    around the brief's titles, which are a model's. Empty when nothing is new."""


class ExplorationVersion(Model):
    """A version of an exploration's brief in its history, without its text."""

    version: int
    """Which version it is, counted from 1."""
    round: int | None = None
    """The round that made it, by its number; None when canopy has no record of that round."""
    at: datetime
    """When it was made."""
    leading: str | None = None
    """The title of its leading idea, a model's text; None when it had none."""
    confidence: ExplorationConfidence
    """How sure it said it was of that idea."""
    size: int
    """Its characters as counted for the size limit, before adding claim numbers and ages."""


class ExplorationOption(Model):
    """One possible answer and its consequence, both text for the operator to consider."""

    answer: str
    """What the operator might say."""
    effect: str
    """How that would change the next step or the conclusion."""


class ExplorationDecision(Model):
    """What hinges on the question."""

    why: str
    """Why this information matters."""
    options: list[ExplorationOption]
    """Possible answers, not instructions or actions."""


class ExplorationQuestion(Model):
    """A question for the operator, asked by a round or by canopy itself."""

    question_id: int
    """The journal id of the round after which it was asked, unique even when two questions read alike."""
    round: int | None
    """The round asking, or None for canopy's own question when it stopped a repeat."""
    question: str
    """What is missing, in full."""
    decision: ExplorationDecision | None
    """Why and what would change. Older questions have no explanation."""


class ExplorationRound(Model):
    """A round of an exploration: what it did, as it reported it, and how canopy judged it."""

    n: int
    """Which round of its exploration it is, counted from 1."""
    outcome: ExplorationOutcome | None = None
    """How it ended; None while it runs."""
    step_kind: str | None = None
    """The step it chose, in a word, as it reported it; None when it reported none."""
    step_why: str | None = None
    """Why it chose that step, the round's text; None when it reported none."""
    summary: str | None = None
    """What it says it did, the round's text; None when it reported none."""
    said: str | None = None
    """What the round itself said when it ended stuck or done: its question for the operator, or its conclusion. A
    model's words, data; None for any other round."""
    decision: ExplorationDecision | None = None
    """What hangs on the round's question. Absent before migration 0072."""
    refused_reason: str | None = None
    """Why canopy's rules turned its revision down, in canopy's words; None unless it was refused."""
    version: int | None = None
    """The version of the brief it made; None when it made none."""
    started_at: datetime
    """When it started."""
    ended_at: datetime | None = None
    """When it ended; None while it runs."""
    cost_usd: float | None = None
    """What its run cost in dollars; None when the runtime reported none."""
    run_id: int
    """Its run, a chore run's id: its log and its session are that run's."""


class ExplorationAnswer(Model):
    """A round's answer to one piece of the operator's advice: a model's text, and no instruction to anyone."""

    round: int | None = None
    """The round that gave it, by its number; None when canopy has no record of that round."""
    at: datetime
    """When canopy recorded it."""
    text: str
    """The answer."""


class ExplorationAdvice(Model):
    """One piece of the operator's advice to an exploration, with the answer a round gave it."""

    message_id: int
    """The message the advice is."""
    at: datetime
    """When the operator sent it."""
    channel: str
    """The channel it came through, such as `cli` or `web`; empty when none was recorded."""
    text: str
    """The operator's words."""
    canopy_question: ExplorationQuestion | None = None
    """The question canopy itself asked that this advice answers. A round's own question stays with the round."""
    answer: ExplorationAnswer | None = None
    """The answer a round gave it; None while none has."""


class AcceptDraft(Model):
    """The exact draft shown and the operator's final wording."""

    round_id: int = Field(ge=1, le=2**53 - 1)
    """The scoping round that supplied the draft the operator reviewed."""
    question: str = Field(min_length=1, max_length=4000)
    """The question to explore, including any edits by the operator."""
    until: str = Field(min_length=1, max_length=600)
    """The operator's stopping rule."""


class ExplorationDraft(AcceptDraft):
    """A scoping round's suggestions for the operator to review."""

    missing: str
    """What the scoping round found missing from the evidence."""


class ExplorationDetail(Model):
    """One exploration, as `canopy show exploration:N` prints it, with its brief and its history."""

    waiting: ExplorationQuestion | None = None
    """The question to answer now, if any. Earlier questions remain on their rounds or with the replies."""
    draft: ExplorationDraft | None = None
    """The draft awaiting the operator. Accepting it decides no source."""
    exploration: ExplorationSummary
    """Its line in the list."""
    question: str
    """The operator's question, whole, with its line breaks."""
    until: str | None = None
    """The operator's words on when it is done, its stopping rule; None for none."""
    cadence: str
    """How often a round is due, as `--every` takes it: `1d`."""
    status_reason: str | None = None
    """Why it stands as it does, in canopy's words; None while it is open, and once the operator stopped it.

    What a stuck round asked or a done one concluded is that round's `said`, never here.
    """
    sources: list[ExplorationSource]
    """The sources the operator named, in the order they gave them."""
    brief: ExplorationBrief | None = None
    """The brief in force, its newest version; None while no round has made one."""
    digest: ExplorationDigest
    """What the brief changed since the version the operator last read."""
    ended_unread: bool
    """Whether it concluded or spent its budget and the operator has not read it since, as the attention list says."""
    versions: list[ExplorationVersion]
    """Every version of the brief, the newest first."""
    rounds: list[ExplorationRound]
    """Its rounds, the newest first."""
    advice: list[ExplorationAdvice]
    """The operator's advice, the oldest first, each with its answer."""


class ExplorationReplyRequest(ReplyRequest):
    """Advice, or an answer to the exact question the operator saw."""

    question_id: int | None = Field(default=None, strict=True, ge=1, le=2**53 - 1)
    """Required when a question waits. Omit for ordinary advice."""


class ExplorationReplied(Model):
    """What advice recorded, as `canopy reply exploration:N` says: the message, and the round that reads it."""

    message_id: int
    """The message the advice is."""
    answers: int | None = None
    """The message this answers. None, since exploration questions are recorded on rounds."""
    new: bool
    """Whether it was recorded now, rather than by an earlier submission with the same id."""
    running_round: int | None = None
    """A round still running, by its number, which started without the advice: the round after it reads it."""
    spent: bool = False
    """Whether the exploration's budget is spent, so the advice waits until the operator gives it more."""


class ExplorationRead(Model):
    """The mark that the operator has read an exploration's brief, with the version the page showed them."""

    version: Annotated[int, Field(ge=0, le=1_000_000)]
    """The newest version the page showed, as its digest names it: a mark of any other is refused `stale`."""


class ExplorationMarked(Model):
    """What marking an exploration read recorded."""

    version: int
    """The version of its brief now read; 0 while no round has made one."""


class ExplorationStopped(Model):
    """What a stop did, as `canopy stop exploration:N` says: no round of it starts again."""

    already: bool
    """Whether the exploration was already stopped."""
    running_round: int | None = None
    """A round of it still running, by its number, if one is: it finishes."""


class SourceDecision(Model):
    """One explicit decision on the proposal in the URL."""

    answer: Literal["yes", "no"]
    """Yes permits use of this one resource."""


class PageAction(Model):
    """What to do with an already accepted page."""

    action: Literal["refresh", "daily", "manual"]
    """Check it now, check it each day or stop scheduling checks."""


class SourcePreview(Model):
    """A bounded local preview for the operator alone."""

    size: int
    """The file size in bytes."""
    lines: str
    """Up to five lines from its first 2 KiB."""
