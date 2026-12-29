"""How the derivation agreed with the overseer over a window, per row of §7's table (DESIGN §30, §37; ROADMAP M38).

A row of the phase table moves into the harness only on a measurement showing the derivation right on it: at least three
situations, and every pattern of its disagreements ruled on or fixed (§37, SCENARIOS S68). Each tick already records
what it derived and the phase the overseer left each subject at, and `phases.compare` reads one tick's agreement from
them; this reads every tick of a window so, per row, and lists each disagreement with the overseer's own rationale
beside it, so the operator can say which side was right. The operator's review requests are one more row,
`review_request`, compared by `requested_reviews.compare` from what each tick derived for them (§21), each counted as a
ticket is, by its PR's URL. What the harness would do about a red build is two more, `ci_red_resume` and `ci_red_wait`,
over the tickets only `ci_red` held for (`red_builds.compare`): that row allows either, so its own count cannot say
whether the move was the right one. It also counts what the connectors cost, in runs and seconds, which S68 records
beside the agreement.

Only live ticks that closed `ok` and ran their overseer are read: a failed run's decisions may stop partway, a dry run
moves no phase, and a tick that ran no overseer left it nothing to compare. A ticket counts under every row that held
for it or one of its units; one with no row is counted under `closed` when the tracker said it was closed, else under
`none`. A situation is a ticket under a row: the same PR decided again each tick is one situation, however many ticks
decided it (MEASUREMENTS 2026-10-15 F26), so the count is a floor. A disagreement is grouped by its ticket and the
comparison's words, with the ticks it held across and the overseer's latest rationale.

Judging each disagreement alone does not scale, so each row's are grouped again into patterns, for the operator to rule
on once each: what they share, the decision the overseer took that the rows did not allow, or what a guard refused it
when it took none, and the phase it left a subject at that no row held for, with their count, their distinct tickets,
and a few of the overseer's rationales. A pattern already ruled on carries its ruling (`rulings`).

Two things make a row's count read for what the harness would take. A ticket under several rows counts against each,
whichever the disagreement was about, so each row is counted again over the tickets it alone held for, the only ones
the harness takes whole (§37). And a disagreement about the phase alone, the overseer's decision one the rows that held
allow, is counted apart from one about what it did (`phases.Mismatch`), and never against the row. What is left, neither
that nor of a pattern ruled on, is what the operator has yet to rule on.
"""

from __future__ import annotations

import itertools
import json
import statistics
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final, NamedTuple

from canopy.core import db, records, spend, sql
from canopy.core.vocab import BuildAction, BuildHold, ConnectorRunStatus, Decider, Phase, TickStatus
from canopy.loop import phases, red_builds, requested_reviews, rulings

if TYPE_CHECKING:
    import sqlite3
    from datetime import datetime

#: The row each of the operator's open review requests counts under (DESIGN §21, §37).
REQUEST: Final = "review_request"
#: The rows a ticket only `ci_red` held for counts under besides, by what the harness would do about it (§37).
MOVES: Final[Mapping[BuildAction, str]] = {
    BuildAction.RESUME: f"{Phase.CI_RED}_resume",
    BuildAction.WAIT: f"{Phase.CI_RED}_wait",
}
#: A wait on one hold supplies no evidence about another. Only the CI waits replay uses these rows.
WAITS: Final = {hold: f"{MOVES[BuildAction.WAIT]}:{hold}" for hold in BuildHold}
#: The row a ticket with no row held counts under: `closed` when the tracker said it was closed, else `none`.
CLOSED: Final = "closed"
NONE: Final = "none"
#: The rows in the order the report lists them: the vocabulary's, then those above.
ROW_ORDER: Final[Sequence[str]] = (*(str(p) for p in Phase), *MOVES.values(), REQUEST, CLOSED, NONE, *WAITS.values())
#: How many of the overseer's rationales a pattern gives as examples, each a different ticket's.
EXAMPLES: Final = 3


@dataclass(frozen=True)
class RowCounts:
    """How one row's tickets compared with the overseer over the window."""

    row: str
    #: Each ticket in each tick the row held for, compared: its decisions.
    decisions: int
    agrees: int
    disagrees: int
    #: Of `disagrees`, those about the phase alone: the overseer's decision was one the rows that held allow.
    phase_only: int
    #: Of `disagrees`, those neither about the phase alone nor of a pattern ruled on: what still counts against the row.
    to_rule: int
    #: The distinct tickets the row held for, and those of them that disagreed in some tick.
    situations: int
    disagreeing: int
    #: Of `disagreeing`, those whose every disagreement was about the phase alone.
    disagreeing_phase_only: int


@dataclass(frozen=True)
class Disagreement:
    """One subject's disagreement, grouped across the ticks it held in by the comparison's words."""

    #: The ticket, or for a review request, its PR's URL.
    ticket_key: str
    #: The rows that held for it in its latest tick.
    rows: Sequence[str]
    #: The comparison's words: what the overseer set or decided, and what the rows allowed.
    why: str
    #: What it is about: the phase alone, the decision, or both.
    mismatch: phases.Mismatch
    #: What the overseer decided, and what the rows allowed, in the latest tick: `why`'s words as lists, there even
    #: when `why` names only the phase. For a review request, its moves about the PR, and the one move derived.
    decided: Sequence[str]
    allowed: Sequence[str]
    ticks: int
    first_tick: int
    last_tick: int
    #: The overseer's rationale for its decisions on the subject in the latest tick; empty when it recorded none.
    rationale: str


@dataclass(frozen=True)
class Example:
    """One of a pattern's disagreements, as an example: a ticket's latest, with the overseer's rationale."""

    #: The ticket, or for a review request, its PR's URL.
    ticket_key: str
    tick: int
    #: Empty when the overseer recorded none.
    rationale: str


@dataclass(frozen=True)
class Pattern:
    """What some of one row's disagreements share, for the operator to rule on once.

    Two disagreements share a pattern when they are about the same thing (`phases.Mismatch`), the overseer took the
    same decision the rows did not allow, or took none and was refused the same, and it left a subject at the same
    phases no row held for.
    """

    row: str
    mismatch: phases.Mismatch
    #: The overseer's decision the rows did not allow, its distinct actions sorted; empty when it was one they allow,
    #: the disagreement being about the phase alone, or when it decided nothing.
    decided: Sequence[str]
    #: The phases it left a subject at that no row held for, distinct and sorted (`phases.NO_PHASE` for none); empty
    #: when the disagreement is about the decision alone.
    left: Sequence[str]
    #: What guards refused the overseer when it decided nothing, distinct and sorted (`phases.Compared.refused`).
    refused: Sequence[str]
    #: The operator's ruling on it; None while it waits on one, or needs none, being about the phase alone.
    ruling: rulings.Ruling | None
    #: Each subject in each tick that disagreed so, as a row counts its `disagrees`.
    decisions: int
    #: The distinct tickets, or for a review request PRs' URLs, sorted: its situations.
    tickets: Sequence[str]
    #: Up to `EXAMPLES`, each a different ticket's latest disagreement, newest first, one with a rationale before one
    #: without.
    examples: Sequence[Example]


@dataclass(frozen=True)
class SourceCost:
    """What one connector source cost over the window."""

    source: str
    kind: str
    #: Its runs in the window's ticks, and in the loop's polls between them (DESIGN §6).
    tick_runs: int
    poll_runs: int
    failed: int
    #: The median run's seconds, and the seconds its runs took per tick of the window that ran it; None with no run.
    median_seconds: float | None
    seconds_per_tick: float | None


@dataclass(frozen=True)
class Agreement:
    """The derivation against the overseer over a window, `[since, until)`."""

    since: str
    until: str
    days: int
    #: The ticks compared: live, closed `ok`, and with their overseer run.
    ticks: int
    #: Each ticket and review request in each tick compared.
    decisions: int
    #: Each ticket or request in each tick with a stale subject, counted apart, never as a disagreement.
    stale: int
    #: The distinct tickets among them.
    stale_tickets: int
    #: The distinct review requests among them, by their PRs' URLs.
    stale_requests: int
    #: Per row, in `ROW_ORDER`, those that held at least once.
    rows: Sequence[RowCounts] = ()
    #: The same, over the tickets each row alone held for: no other row held for the ticket or one of its units.
    alone: Sequence[RowCounts] = ()
    #: Newest first.
    disagreements: Sequence[Disagreement] = ()
    #: Each row's disagreements grouped, by row in `ROW_ORDER`; in a row, those about the decision before those about
    #: the phase alone, each most frequent first.
    patterns: Sequence[Pattern] = ()
    sources: Sequence[SourceCost] = field(default_factory=tuple)

    def as_json(self) -> dict[str, object]:
        """Return the agreement as one JSON object.

        Returns:
            `since`, `until`, `days`, `ticks`, `decisions`, `stale`, `stale_tickets`, `stale_requests`, then `rows`,
            `alone`, `patterns`, `disagreements`, and `sources`, each a list of objects with its dataclass's fields,
            each of their sequences a list: a pattern's `examples` too, each an object, and its `ruling` an object of
            the day it was `ruled` and its MEASUREMENTS `section`, or null.
        """
        return {
            "since": self.since,
            "until": self.until,
            "days": self.days,
            "ticks": self.ticks,
            "decisions": self.decisions,
            "stale": self.stale,
            "stale_tickets": self.stale_tickets,
            "stale_requests": self.stale_requests,
            "rows": [vars(r) for r in self.rows],
            "alone": [vars(r) for r in self.alone],
            "patterns": [
                {
                    **vars(p),
                    "decided": list(p.decided),
                    "left": list(p.left),
                    "refused": list(p.refused),
                    "ruling": None if p.ruling is None else {"ruled": p.ruling.ruled, "section": p.ruling.section},
                    "tickets": list(p.tickets),
                    "examples": [vars(e) for e in p.examples],
                }
                for p in self.patterns
            ],
            "disagreements": [
                {**vars(d), "rows": list(d.rows), "decided": list(d.decided), "allowed": list(d.allowed)}
                for d in self.disagreements
            ],
            "sources": [vars(s) for s in self.sources],
        }


def agreement(conn: sqlite3.Connection, now: datetime, days: int, *, ci_waits: bool = False) -> Agreement:
    """Read how the derivation agreed with the overseer in the ticks that started in the last `days` local days.

    The window is `canopy spend`'s (`spend.window`), and a tick is in it by when it started. With `ci_waits`, replay
    only the waits recorded in shadow, by hold, keeping each disagreement's tick and rationale for review.

    Returns:
        The counts per row and the disagreements. The full report includes what each source cost.
    """
    start, end = spend.window(now, days)
    since, until = db.format_time(start), db.format_time(end)
    ticks = (
        records.select(records.Tick)
        .where(
            "started_at >= ? AND started_at < ? AND status = ? AND NOT dry_run AND overseer_ran",
            since,
            until,
            TickStatus.OK,
        )
        .order_by("id")
        .all(conn)
    )
    tally = _Tally(ci_waits=ci_waits)
    for tick in ticks:
        tally.read(conn, tick.id)
    return Agreement(
        since=since,
        until=until,
        days=days,
        ticks=len(ticks),
        decisions=tally.decisions,
        stale=tally.stale,
        stale_tickets=len(tally.stale_tickets),
        stale_requests=len(tally.stale_requests),
        rows=tally.every.rows(),
        alone=tally.alone.rows(),
        disagreements=tally.grouped(),
        patterns=tally.patterns(),
        sources=() if ci_waits else _sources(conn, since, until),
    )


@dataclass
class _Counts:
    """The subjects compared under each row, as they are read."""

    verdicts: Counter[tuple[str, phases.Verdict]] = field(default_factory=Counter[tuple[str, phases.Verdict]])
    phase_only: Counter[str] = field(default_factory=Counter[str])
    to_rule: Counter[str] = field(default_factory=Counter[str])
    situations: dict[str, set[str]] = field(default_factory=dict[str, set[str]])
    disagreeing: dict[str, set[str]] = field(default_factory=dict[str, set[str]])
    #: Of the disagreeing, those with a disagreement about what the overseer did, not its phase alone.
    acted: dict[str, set[str]] = field(default_factory=dict[str, set[str]])

    def add(self, key: str, rows: Sequence[str], compared: phases.Compared) -> None:
        """Count subject `key`'s comparison under each of `rows`."""
        for row in rows:
            self.verdicts[row, compared.verdict] += 1
            self.situations.setdefault(row, set()).add(key)
            if compared.mismatch is None:
                continue
            self.disagreeing.setdefault(row, set()).add(key)
            if compared.mismatch == "phase":
                self.phase_only[row] += 1
            else:
                self.acted.setdefault(row, set()).add(key)
                self.to_rule[row] += _shared(row, compared.mismatch, compared).ruling() is None

    def rows(self) -> list[RowCounts]:
        """Return the counts of each row that held, in `ROW_ORDER`."""
        return [
            RowCounts(
                row=row,
                decisions=self.verdicts[row, "agrees"] + self.verdicts[row, "disagrees"],
                agrees=self.verdicts[row, "agrees"],
                disagrees=self.verdicts[row, "disagrees"],
                phase_only=self.phase_only[row],
                to_rule=self.to_rule[row],
                situations=len(self.situations[row]),
                disagreeing=len(self.disagreeing.get(row, ())),
                disagreeing_phase_only=len(self.disagreeing.get(row, set()) - self.acted.get(row, set())),
            )
            for row in ROW_ORDER
            if row in self.situations
        ]


class _Shared(NamedTuple):
    """What a row's disagreements share: the row, and a `Pattern`'s fields of the same names."""

    row: str
    mismatch: phases.Mismatch
    decided: tuple[str, ...]
    left: tuple[str, ...]
    refused: tuple[str, ...]

    def ruling(self) -> rulings.Ruling | None:
        """Return the operator's ruling on the pattern; None for one about the phase alone, which needs none."""
        if self.mismatch == "phase":
            return None
        return rulings.ruling(self.row, decided=self.decided, refused=self.refused, left=self.left)


def _shared(row: str, mismatch: phases.Mismatch, compared: phases.Compared) -> _Shared:
    # A decision the rows allow is not part of what a phase's disagreement shares: any of them would do.
    decided = () if mismatch == "phase" else tuple(sorted(set(compared.decided)))
    return _Shared(row, mismatch, decided, tuple(sorted(set(compared.left))), tuple(compared.refused))


@dataclass
class _Tally:
    """The window's comparisons as they are read, tick by tick, oldest first."""

    ci_waits: bool
    decisions: int = 0
    stale: int = 0
    stale_tickets: set[str] = field(default_factory=set[str])
    stale_requests: set[str] = field(default_factory=set[str])
    #: Each subject under every row that held for it, and under its row when that was its only one.
    every: _Counts = field(default_factory=_Counts)
    alone: _Counts = field(default_factory=_Counts)
    #: By ticket and the comparison's words, and in the CI waits replay by tick too. Each but the ticks is the latest.
    found: dict[tuple[str, str, int], tuple[Sequence[str], list[int], str, phases.Compared]] = field(
        default_factory=dict[tuple[str, str, int], tuple[Sequence[str], list[int], str, phases.Compared]],
    )
    #: Each row's disagreements by what they share: how many, and each ticket's latest tick and rationale.
    shared: dict[_Shared, tuple[int, dict[str, tuple[int, str]]]] = field(
        default_factory=dict[_Shared, tuple[int, dict[str, tuple[int, str]]]],
    )

    def read(self, conn: sqlite3.Connection, tick_id: int) -> None:
        """Add tick `tick_id`'s comparisons: its tickets', its red builds' moves, then its review requests'."""
        moves = red_builds.compare(conn, tick_id)
        if self.ci_waits and not moves:
            return
        rationale = _rationales(conn, tick_id)
        if not self.ci_waits:
            held = _rows_held(conn, tick_id)
            for compared in phases.compare(conn, tick_id):
                key = compared.ticket_key
                self.decisions += 1
                self.add(tick_id, key, held.get(key, (NONE,)), compared, rationale=rationale.get(key, ""))
        for move in moves:
            # The full report counts the ticket under ci_red already. The replay counts only the recorded waits.
            row = MOVES[move.action]
            if self.ci_waits:
                if move.action is not BuildAction.WAIT or move.held_by is None:
                    continue
                row = WAITS[move.held_by]
                self.decisions += 1
            compared = phases.Compared(
                move.ticket_key,
                "agrees" if move.why is None else "disagrees",
                move.why,
                None if move.why is None else "action",
                decided=move.decided,
                allowed=move.allowed,
                refused=move.refused,
            )
            self.add(
                tick_id,
                move.ticket_key,
                (row,),
                compared,
                rationale=rationale.get(move.ticket_key, ""),
            )
        if self.ci_waits:
            return
        for asked in requested_reviews.compare(conn, tick_id):
            # A request has no phase the overseer sets: a disagreement on one is about what it did.
            mismatch: phases.Mismatch | None = "action" if asked.verdict == "disagrees" else None
            compared = phases.Compared(
                asked.pr_url,
                asked.verdict,
                asked.why,
                mismatch,
                decided=asked.decided,
                allowed=asked.allowed,
            )
            self.decisions += 1
            self.add(tick_id, asked.pr_url, (REQUEST,), compared, rationale=rationale.get(asked.pr_url, ""))

    def add(
        self,
        tick_id: int,
        key: str,
        rows: Sequence[str],
        compared: phases.Compared,
        *,
        rationale: str,
    ) -> None:
        """Add one subject's comparison in tick `tick_id`: a ticket's, or a request's, keyed by its PR's URL."""
        if compared.verdict == "stale":
            self.stale += 1
            (self.stale_requests if REQUEST in rows else self.stale_tickets).add(key)
            return
        self.every.add(key, rows, compared)
        if len(rows) == 1:
            self.alone.add(key, rows, compared)
        if compared.mismatch is not None:
            said = compared.why or ""
            group = key, said, tick_id if self.ci_waits else 0
            _, seen, _, _ = self.found.get(group, ((), [], "", compared))
            self.found[group] = (rows, [*seen, tick_id], rationale, compared)
            for row in rows:
                self.share(_shared(row, compared.mismatch, compared), tick_id, key, rationale)

    def share(self, shared: _Shared, tick_id: int, key: str, rationale: str) -> None:
        """Count subject `key`'s disagreement in tick `tick_id` under the pattern it `shared`."""
        count, latest = self.shared.get(shared, (0, {}))
        latest[key] = (tick_id, rationale)
        self.shared[shared] = (count + 1, latest)

    def patterns(self) -> list[Pattern]:
        """Return each row's patterns: by row, those about the decision first, each most frequent first."""
        found = [
            Pattern(
                row=shared.row,
                mismatch=shared.mismatch,
                decided=shared.decided,
                left=shared.left,
                refused=shared.refused,
                ruling=shared.ruling(),
                decisions=count,
                tickets=tuple(sorted(latest)),
                examples=tuple(
                    Example(key, tick, rationale)
                    for key, (tick, rationale) in sorted(
                        latest.items(),
                        key=lambda item: (not item[1][1], -item[1][0], item[0]),
                    )[:EXAMPLES]
                ),
            )
            for shared, (count, latest) in self.shared.items()
        ]
        return sorted(
            found,
            key=lambda p: (ROW_ORDER.index(p.row), p.mismatch == "phase", -p.decisions, p.decided, p.left, p.refused),
        )

    def grouped(self) -> list[Disagreement]:
        """Return each disagreement, the one held in the newest tick first."""
        found = [
            Disagreement(
                ticket_key=key,
                rows=rows,
                why=why,
                mismatch=compared.mismatch,
                decided=compared.decided,
                allowed=compared.allowed,
                ticks=len(seen),
                first_tick=seen[0],
                last_tick=seen[-1],
                rationale=rationale,
            )
            for (key, why, _), (rows, seen, rationale, compared) in self.found.items()
            if compared.mismatch is not None
        ]
        return sorted(found, key=lambda d: (-d.last_tick, d.ticket_key, d.why))


def _rows_held(conn: sqlite3.Connection, tick_id: int) -> dict[str, tuple[str, ...]]:
    """Each ticket's rows in tick `tick_id`: every phase that held for it or a unit, in the vocabulary's order.

    Returns:
        By ticket, its rows, or `closed` or `none` when none held.
    """
    held: dict[str, set[str]] = {}
    closed: set[str] = set()
    for row in records.select(records.Derivation).where("tick_id = ?", tick_id).all(conn):
        held.setdefault(row.ticket_key, set()).update(json.loads(row.phases))
        if row.closed:
            closed.add(row.ticket_key)
    return {
        key: tuple(r for r in ROW_ORDER if r in found) or ((CLOSED,) if key in closed else (NONE,))
        for key, found in held.items()
    }


def _rationales(conn: sqlite3.Connection, tick_id: int) -> dict[str, str]:
    """The rationale of each ticket's decisions in tick `tick_id` that are not the harness's, joined, and each PR's.

    A decision about a PR is the PR's, and its ticket's too when it names one: a review the operator asked for of a
    ticket's own PR is compared by the PR (`requested_reviews.compare`).

    Returns:
        By ticket, and by the PR's URL, its rationales in the order recorded, each once.
    """
    found: dict[str, list[str]] = {}
    for d in db.decisions_for_tick(conn, tick_id):
        if d.decider is Decider.HARNESS or not d.rationale:
            continue
        for subject in (d.ticket_key, d.pr):
            if subject is None:
                continue
            said = found.setdefault(subject, [])
            if d.rationale not in said:
                said.append(d.rationale)
    return {key: "; ".join(said) for key, said in found.items()}


@dataclass(frozen=True)
class _Run(records.View):
    """A connector run's source, kind, tick, status, and how long it took."""

    source: str
    kind: str
    tick_id: int | None
    status: ConnectorRunStatus
    seconds: float


def _sources(conn: sqlite3.Connection, since: str, until: str) -> list[SourceCost]:
    """What each source cost in the runs that started in `[since, until)`, a tick's and a poll's.

    Returns:
        One per source, by name.
    """
    query = (
        sql.select(
            "source, kind, tick_id, status, (julianday(ended_at) - julianday(started_at)) * 86400.0 AS seconds",
        )
        .from_("connector_runs")
        .where("started_at >= ? AND started_at < ?", since, until)
        .order_by("source, id")
    )
    by_source: dict[str, list[_Run]] = {}
    for run in records.fetch_all(conn, _Run, query):
        by_source.setdefault(run.source, []).append(run)
    return list(itertools.starmap(_cost, by_source.items()))


def _cost(source: str, runs: Sequence[_Run]) -> SourceCost:
    in_ticks = [r for r in runs if r.tick_id is not None]
    totals: dict[int, float] = {}
    for r in in_ticks:
        if r.tick_id is not None:
            totals[r.tick_id] = totals.get(r.tick_id, 0.0) + r.seconds
    return SourceCost(
        source=source,
        kind=runs[-1].kind,
        tick_runs=len(in_ticks),
        poll_runs=len(runs) - len(in_ticks),
        failed=sum(r.status is not ConnectorRunStatus.OK for r in runs),
        median_seconds=round(statistics.median(r.seconds for r in runs), 1) if runs else None,
        seconds_per_tick=round(sum(totals.values()) / len(totals), 1) if totals else None,
    )
