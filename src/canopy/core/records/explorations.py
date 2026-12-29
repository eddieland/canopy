"""Explorations: a question the operator hands canopy to work on over weeks (DESIGN §47).

Each exploration, its rounds, the versions of its brief, the files its rounds read, and their answers to the
operator's advice.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar, LiteralString

from canopy.core.orm import Row

# Imported for real, not under TYPE_CHECKING: `typing.get_type_hints` resolves a row type's fields when it is read.
from canopy.core.vocab import Confidence, ExplorationSourceKind, ExplorationStatus, RoundOutcome, SourceState


@dataclass(frozen=True)
class Exploration(Row):
    """An exploration the operator opened (DESIGN §47): their question, its sources, its pace, and where it stands."""

    TABLE: ClassVar[LiteralString] = "explorations"

    id: int
    #: The operator's words: what its rounds work on.
    question: str
    #: The operator's words on when it is done, its stopping rule; None for none.
    until: str | None
    #: The sources the operator named, a JSON array of `{"name", "path"}`, each path absolute on their machine.
    sources_json: str
    #: Its cadence: a round is due this long after the one before it started.
    every_minutes: int
    #: Its budget: the most rounds it runs, and the most dollars they may cost; None for no limit in dollars.
    max_rounds: int
    max_cost_usd: float | None
    status: ExplorationStatus
    #: Why it stands as it does, in canopy's words; None while it is open, and once the operator stopped it.
    status_reason: str | None
    status_at: str
    #: The channel the operator opened it through: `cli`, their shell or local MCP session.
    channel: str
    opened_at: str
    #: The newest version of its brief the operator has read; 0 for none.
    seen_version: int
    #: When they last read it, or found there was none to read; None until they looked.
    seen_at: str | None
    #: The round number whose question waits, or after which canopy stopped a repeat. None before migration 0072.
    waiting_after: int | None = None


@dataclass(frozen=True)
class ExplorationScope(Row):
    """An opening prompt, the one draft a round returned and the operator's acceptance, if any."""

    TABLE: ClassVar[LiteralString] = "exploration_scopes"

    exploration_id: int
    prompt: str
    round_id: int | None
    question: str | None
    until: str | None
    missing: str | None
    accepted_at: str | None


@dataclass(frozen=True)
class ExplorationSource(Row):
    """A resource and its one decision, with provenance independent of its round snapshots."""

    TABLE: ClassVar[LiteralString] = "exploration_sources"

    id: int
    exploration_id: int
    name: str
    kind: ExplorationSourceKind
    path: str
    origin: str
    proposer: str
    reason: str
    proposed_at: str
    state: SourceState
    decided_at: str | None
    after_round: int | None
    fetched_at: str | None
    sha256: str | None
    page_text: str | None
    fetch_note: str | None
    refresh_at: str | None


@dataclass(frozen=True)
class ExplorationFetch(Row):
    """One attempt, reserved before the first request for the host."""

    TABLE: ClassVar[LiteralString] = "exploration_fetches"

    id: int
    source_id: int
    host: str
    started_at: str
    ended_at: str | None
    before_sha: str | None
    after_sha: str | None
    note: str | None


@dataclass(frozen=True)
class ExplorationFreshness(Row):
    """How long the operator trusts one source, and when to remind them again about this copy."""

    TABLE: ClassVar[LiteralString] = "exploration_freshness"

    id: int
    exploration_id: int
    source: str
    days: int
    set_at: str
    snoozed_until: str | None
    snoozed_digest: str | None


@dataclass(frozen=True)
class ExplorationRound(Row):
    """A round of an exploration (DESIGN §47): the run that did it, what it was given, and what came of it."""

    TABLE: ClassVar[LiteralString] = "exploration_rounds"

    id: int
    exploration_id: int
    #: Which round of its exploration it is, counted from 1.
    n: int
    #: Its run, a row of `chore_runs`: its process, its log, and what it cost.
    run_id: int
    #: The tick that started it.
    tick_id: int | None
    #: The newest of the operator's advice when it started; None when there was none.
    message_id: int | None
    #: The snapshot of its sources, a JSON array of `{"name", "digest", "files", "bytes", "left_out", "problem",
    #: "hashes", "given", "too_large", "dates", "skipped"}`: what canopy copied and the text given to the round.
    sources_json: str
    #: What it had to do beside its own next step, `{"answer": [message ids], "refute": key or null, "prune": bool}`.
    duties_json: str
    #: How it ended; None while it runs.
    outcome: RoundOutcome | None
    #: The step it chose and why, and its summary, as it reported them; None when it reported none.
    step_kind: str | None
    step_why: str | None
    summary: str | None
    #: Why canopy's rules turned its revision down, in canopy's words; None unless its outcome is `refused`.
    refused_reason: str | None
    #: The version of the brief it made; None when it made none.
    version: int | None
    started_at: str
    ended_at: str | None
    #: What it asked the operator, when it ended `stuck`, or concluded, when it ended `done`, as it reported it: the
    #: round's words, never canopy's. None for any other round.
    said: str | None = None
    #: Digest of the files given when the idea assigned in duties_json held. None without such a result.
    held_against: str | None = None
    #: A stuck round's explanation and alternatives, if any, as exploration_result.Decision.
    decision_json: str | None = None
    #: The operator's first reply to the question that waited after this round, if any.
    reply_message_id: int | None = None
    #: An unfinished report accepted on a previous test of the leading idea.
    carried_hold: bool = False
    #: Canopy stopped early. Continuing allows one follow-up within the budget.
    early_pause: bool = False


@dataclass(frozen=True)
class ExplorationBrief(Row):
    """A version of an exploration's brief (DESIGN §47): what it thought then, kept whole, and the round it came of."""

    TABLE: ClassVar[LiteralString] = "exploration_briefs"

    id: int
    exploration_id: int
    #: Which version of its exploration's brief it is, counted from 1.
    version: int
    round_id: int
    #: The brief as canopy checked and stored it, and its hash.
    brief_json: str
    sha256: str
    #: The key of its leading idea; None when it has none.
    leading: str | None
    confidence: Confidence
    #: The characters of the brief as canopy renders it.
    size: int
    created_at: str


@dataclass(frozen=True)
class ExplorationRead(Row):
    """A file a round of an exploration read (DESIGN §47): what a brief's evidence may cite."""

    TABLE: ClassVar[LiteralString] = "exploration_reads"

    id: int
    exploration_id: int
    round_id: int
    #: The source it is in, by the name the operator gave it, and its path inside that source.
    source: str
    path: str
    #: The file's hash in the round's snapshot of the source.
    sha256: str
    #: The round's own line on what the file held.
    gist: str
    #: Whether an earlier round of the exploration had read the same file with the same hash.
    repeat: bool
    read_at: str


@dataclass(frozen=True)
class ExplorationAnswer(Row):
    """A round's answer to one message of the operator's advice to its exploration (DESIGN §47)."""

    TABLE: ClassVar[LiteralString] = "exploration_answers"

    id: int
    exploration_id: int
    round_id: int
    #: The advice it answers, a message of the operator's.
    message_id: int
    #: The round's text: shown beneath the advice, and no instruction to anyone.
    answer: str
    answered_at: str


@dataclass(frozen=True)
class ExplorationChange(Row):
    """The wording an operator replaced, when, and after which round started (0 before the first)."""

    TABLE: ClassVar[LiteralString] = "exploration_changes"

    id: int
    exploration_id: int
    after_round: int
    question_was: str
    until_was: str | None
    changed_at: str
