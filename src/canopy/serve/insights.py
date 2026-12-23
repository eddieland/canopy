"""What changed: the last days' figures against the four times as many days before them (DESIGN §11).

Reads only, and says only what a difference proves. Every figure here is one another report has too, read for two
windows of whole local days that meet: how worker and plan runs ended, as `canopy health` counts them, what each landed
ticket took, as the months count it, and what it was sent back for, how long a worker's question waited on the operator,
and the failures the harness explained alike. Each is tested (`canopy.core.compare`), every one of them together, so a
panel that reads them all does not find something in every quiet week; a new failure alone is counted instead, by a
stricter rule than how often it came. A figure of too few samples on either side is `thin`,
and one that moved less than the tests ask for is `steady`: only a `moved` one is worth a sentence.

Beside each side's figure are the runs it was read from, as the run explorer finds them (`canopy.core.evidence`): by
the filters it counted by where filters say exactly which, and by id where they are a set of their own.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import timedelta
from enum import StrEnum
from typing import TYPE_CHECKING, Final

from canopy.core import compare, contract, conversation, db, records, samples, spend, sql
from canopy.core.vocab import ResumeReason, RunKind, RunStatus
from canopy.serve import monthly

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Collection, Iterable, Mapping, Sequence
    from collections.abc import Set as AbstractSet
    from datetime import date, datetime

    from canopy.core.compare import Tally
    from canopy.serve.monthly import Landed

#: The windows a comparison may read, in local days, today's so far included, the shortest first.
WINDOWS: Final = (7, 14, 30)
#: How many times as long the days before are: four weeks for a week, so what is usual is read from more than one.
BEFORE: Final = 4
#: On how many tickets a failure has to be seen in the window to be new: one is that ticket's, and two a coincidence.
SIGNATURE_TICKETS: Final = 3
#: The kinds of run the health report counts as workers', and of those, a worker's attempts at a ticket's code.
WORKER_KINDS: Final = tuple(k for k in RunKind if k not in {RunKind.PLAN, RunKind.NEEDS_PLAN})
WORK_KINDS: Final = (RunKind.IMPLEMENT, RunKind.FIX_CI, RunKind.RESUME)
_RESUMES: Final = (RunKind.FIX_CI, RunKind.RESUME)
#: The kinds whose failures are a figure of their own beside the workers' together: those canopy still dispatches.
_KINDS_ALONE: Final = (RunKind.IMPLEMENT, RunKind.RESUME, RunKind.PLAN, RunKind.FEEDBACK_PLAN)
FAILED: Final = tuple(s for s in RunStatus if s in spend.FAILED["workers"])
ENDED: Final = tuple(s for s in RunStatus if s is not RunStatus.RUNNING)
_HOUR: Final = timedelta(hours=1)
#: What differs between two notes of one failure: where, on which ticket, and how much, each named for what it was.
_VARIES: Final = (
    (re.compile(r"https?://\S+"), "<url>"),
    (re.compile(r"(?<![\w<])[\w.~-]*/[\w./~-]+"), "<path>"),
    (re.compile(r"\b[A-Z][A-Z0-9]+-\d+\b"), "<ticket>"),
    (re.compile(r"\b(?=[0-9a-f-]*\d)[0-9a-f]{7,}(?:-[0-9a-f]{4,})*\b"), "<id>"),
    (re.compile(r"\d+(?:[.,:]\d+)*"), "<n>"),
)
#: How many runs of both sides together a failure seen before has to have ended for it to be tested: chosen by its
#: total, not by how often it came of late, so that being picked says nothing of which way it moved.
KNOWN_RUNS: Final = 5
#: How many times as often a failure seen before has to come, or as rarely, to matter: a share of all runs, it is small.
_FAILURE_CHANGE: Final = 2
#: What a failure's note is cut to, as the health report cuts one.
_NOTE_LIMIT: Final = 300


class Metric(StrEnum):
    """What a figure is of."""

    #: The share of runs that ended which failed, of the workers' or of one kind.
    FAILED = "failed"
    #: The share of a worker's attempts at a ticket's code that were resumes, for any reason.
    RESUMED = "resumed"
    #: The share of landed tickets that needed a resume for one reason before they landed, however many it took. Of
    #: tickets and not of runs: as a share of runs, more resumes for one reason are fewer for each other.
    RESUMED_FOR = "resumed_for"
    #: The share of landed tickets that took one worker run.
    ONE_RUN = "one_run"
    #: What a landed ticket cost, the median.
    COST_TO_LAND = "cost_to_land"
    #: How long a landed ticket took from its first worker run, the median.
    TIME_TO_LAND = "time_to_land"
    #: How long a worker's question waited for the operator's answer, the median.
    ANSWER_WAIT = "answer_wait"
    #: Failures the harness explained alike, on several tickets and none of them in the days before.
    NEW_FAILURE = "new_failure"
    #: The share of runs that ended which failed as the harness explained alike, one seen in the days before.
    KNOWN_FAILURE = "known_failure"


class Verdict(StrEnum):
    """What a comparison may say of a figure."""

    #: It changed, as surely as the tests ask, and by enough to matter.
    MOVED = "moved"
    #: Nothing the tests can tell from chance, or too little to matter.
    STEADY = "steady"
    #: One side or the other has too few samples to say anything of (`samples.thin`).
    THIN = "thin"


@dataclass(frozen=True)
class Span:
    """A window of whole local days: its first and its last, and the journal times it is read between."""

    first: date
    last: date
    since: str
    until: str


@dataclass(frozen=True)
class Behind:
    """The runs a figure was read from, as the run explorer finds them.

    By id, at most `evidence.MAX_IDS` of them, the latest, whatever `total` is; or by the filters it was counted by,
    over its side's days.
    """

    total: int
    ids: Sequence[int] | None = None
    kinds: Sequence[RunKind] = ()
    statuses: Sequence[RunStatus] = ()


@dataclass(frozen=True)
class Side:
    """A figure in one window."""

    #: How many samples it is read from: runs, tickets, or questions.
    n: int
    #: A share from 0 to 1, or a median, in the figure's own unit; None of too few samples.
    value: float | None = None
    #: How many of the samples a share counts; None for a median.
    hits: int | None = None
    #: The runs those are; None for a median.
    counted: Behind | None = None
    #: The runs the samples are, or are of; None where there are none.
    of: Behind | None = None


@dataclass(frozen=True)
class Figure:
    """One figure in both windows, and what may be said of the difference."""

    metric: Metric
    before: Side
    after: Side
    #: Whether less of it is better; None where neither way is.
    lower_better: bool | None
    #: What it is of, where that is not every run the metric counts: a kind, a reason, or a failure's status and note.
    kind: RunKind | None = None
    reason: ResumeReason | None = None
    status: RunStatus | None = None
    note: str | None = None
    #: How likely a difference as large is when nothing changed.
    p: float = 1.0
    #: Whether it moved by enough to matter, were it sure.
    enough: bool = False
    verdict: Verdict = Verdict.STEADY

    @property
    def score(self) -> float:
        """Where it ranks among those that moved, the surest first: the digits before its `p` says anything."""
        return abs(math.log10(max(self.p, 1e-300)))

    @property
    def good(self) -> bool | None:
        """Whether the way it moved is the better one; None where it did not move, or neither way is."""
        if self.verdict is not Verdict.MOVED or self.lower_better is None:
            return None
        if self.metric is Metric.NEW_FAILURE:
            return False
        return ((self.after.value or 0) < (self.before.value or 0)) == self.lower_better


@dataclass(frozen=True)
class Changes:
    """Every figure of the window, compared with the days before it."""

    #: The window's local days, today's so far included.
    days: int
    before: Span
    after: Span
    #: Those that moved, the surest first, then those that did not, then those too thin to say.
    figures: Sequence[Figure]

    def of(self, verdict: Verdict) -> int:
        """How many figures came to `verdict`.

        Returns:
            The count.
        """
        return sum(1 for f in self.figures if f.verdict is verdict)


def changes(conn: sqlite3.Connection, now: datetime, days: int | None = None) -> Changes:
    """Compare the last `days` local days, today's so far included, with the `BEFORE` times as many before them.

    With no `days`, the shortest of `WINDOWS` in which most figures have enough samples to say something of, or the
    longest: a workspace of a few tickets a week has too few in a week, and may have enough in a month.

    Returns:
        Every figure, each with its verdict.
    """
    with db.read_snapshot(conn):
        if days is not None:
            return _changes(conn, now, days)
        *shorter, longest = WINDOWS
        for window in shorter:
            found = _changes(conn, now, window)
            if found.of(Verdict.THIN) * 2 <= len(found.figures):
                return found
        return _changes(conn, now, longest)


def signature(note: str) -> str:
    """A failure's note with what differs between two of one failure taken out: a path, a ticket, an id, a number.

    Returns:
        The note, each of those named for what it was.
    """
    for pattern, name in _VARIES:
        note = pattern.sub(name, note)
    return note


def compared(
    conn: sqlite3.Connection,
    before: Span,
    after: Span,
    *,
    count_new: bool = True,
) -> Sequence[Figure]:
    """Read every figure in two windows that meet, and test them all together.

    Args:
        conn: The journal, in a snapshot.
        before: The earlier window, which ends where `after` starts.
        after: The later window.
        count_new: Whether a failure the days before had none of is counted, by the rule for a new one, rather than
            tested as one seen before is: right where the days before are many more, not where both sides are as long.

    Returns:
        Those that moved, the surest first, then those that did not, then those too thin to say.
    """
    drawn = [
        *_from_runs(conn, before, after),
        *_from_landed(conn, before, after),
        _answer_wait(conn, before, after),
        *_failures(conn, before, after, count_new=count_new),
    ]
    # A kind or a reason with no run on either side is nothing to compare, such as plans where the policy asks for none.
    drawn = [f for f in drawn if (f.kind is None and f.reason is None) or _seen(f)]
    order = list(Verdict)
    return sorted(
        _judged(drawn),
        key=lambda f: (order.index(f.verdict), -f.score if f.verdict is Verdict.MOVED else 0),
    )


def span(start: datetime, end: datetime) -> Span:
    """The window from one local midnight to another.

    Returns:
        Its days, and the journal times it is read between.
    """
    first, after = start.astimezone().date(), end.astimezone().date()
    return Span(first, after - timedelta(days=1), db.format_time(start), db.format_time(end))


def _changes(conn: sqlite3.Connection, now: datetime, days: int) -> Changes:
    start, end = spend.window(now, days)
    since = db.format_time(start)
    earlier, _ = spend.window_before(since, days * BEFORE)
    before, after = span(earlier, start), span(start, end)
    return Changes(days=days, before=before, after=after, figures=compared(conn, before, after))


def _seen(figure: Figure) -> bool:
    if figure.metric is Metric.RESUMED_FOR:
        return bool(figure.before.hits or figure.after.hits)
    return bool(figure.before.n or figure.after.n)


# Every figure's verdict: those of enough samples are tested as one set, a new failure aside, which is counted and not
# inferred, so it spends none of the odds the rest share.
def _judged(drawn: Sequence[Figure]) -> list[Figure]:
    thin = [_too_few(f) for f in drawn]
    tested = [i for i, f in enumerate(drawn) if not thin[i] and f.metric is not Metric.NEW_FAILURE]
    passed = dict(zip(tested, compare.sure([drawn[i].p for i in tested]), strict=True))
    return [
        replace(
            f,
            verdict=Verdict.THIN if thin[i] else Verdict.MOVED if passed.get(i, True) and f.enough else Verdict.STEADY,
        )
        for i, f in enumerate(drawn)
    ]


# Whether a side has too few samples to say anything of. Of a new failure, also whether fewer runs ended before the
# window than in it: having none in fewer runs than it now came in says little of whether it is new.
def _too_few(figure: Figure) -> bool:
    before, after = figure.before.n, figure.after.n
    return samples.thin(before) or samples.thin(after) or (figure.metric is Metric.NEW_FAILURE and before < after)


# A share's figure from its two tallies, each side's runs named by `of` it and by those `counted` in it.
def _share(
    metric: Metric,
    before: tuple[Tally, Behind, Behind],
    after: tuple[Tally, Behind, Behind],
    *,
    lower_better: bool | None,
    kind: RunKind | None = None,
    reason: ResumeReason | None = None,
) -> Figure:
    was, now = before[0].share, after[0].share
    return Figure(
        metric=metric,
        before=_share_side(*before),
        after=_share_side(*after),
        lower_better=lower_better,
        kind=kind,
        reason=reason,
        p=compare.shares_differ(before[0], after[0]),
        enough=was is not None and now is not None and abs(now - was) >= compare.MIN_SHARE_CHANGE,
    )


def _share_side(tally: Tally, counted: Behind, of: Behind) -> Side:
    return Side(
        n=tally.n,
        value=None if samples.thin(tally.n) else tally.share,
        hits=tally.hits,
        counted=counted if tally.hits else None,
        of=of if tally.n else None,
    )


# A median's figure from each side's values, each with the runs it is of.
def _median(
    metric: Metric,
    before: Sequence[tuple[float, Sequence[int]]],
    after: Sequence[tuple[float, Sequence[int]]],
    *,
    lower_better: bool | None = True,
) -> Figure:
    was, now = ([value for value, _ in side] for side in (before, after))
    middle, moved = samples.median(was), samples.median(now)
    return Figure(
        metric=metric,
        before=_median_side(before),
        after=_median_side(after),
        lower_better=lower_better,
        p=compare.medians_differ(was, now),
        enough=middle is not None
        and moved is not None
        and moved != middle
        and abs(moved - middle) >= compare.MIN_MEDIAN_CHANGE * abs(middle),
    )


def _median_side(side: Sequence[tuple[float, Sequence[int]]]) -> Side:
    return Side(
        n=len(side),
        value=None if samples.thin(len(side)) else samples.median(value for value, _ in side),
        of=_named([run for _, runs in side for run in runs]),
    )


# Runs named by id, each once; the latest of them where there are more than a link holds, which the caller caps.
def _named(runs: Iterable[int]) -> Behind | None:
    ids = sorted(set(runs))
    return Behind(total=len(ids), ids=ids) if ids else None


@dataclass(frozen=True)
class _TicketRuns(records.View):
    """One ticket's runs of one kind that started in a window."""

    ticket_key: str
    kind: RunKind
    runs: int
    ended: int
    failed: int


# How runs ended, and how many of them were resumes, each a share of runs whose clusters are tickets.
def _from_runs(conn: sqlite3.Connection, before: Span, after: Span) -> Iterable[Figure]:
    runs = [_ticket_runs(conn, span) for span in (before, after)]
    for kind in (None, *_KINDS_ALONE):
        kinds = WORKER_KINDS if kind is None else (kind,)
        sides = [_failed(side, kinds) for side in runs]
        # Of all kinds together, neither way is better: more of the kind that fails most raises it with no kind failing
        # more. Each kind's own share says which way it went.
        yield _share(Metric.FAILED, *sides, lower_better=None if kind is None else True, kind=kind)
    # Neither way is better: the implements come from the days' new tickets and the resumes from earlier ones, so fewer
    # new tickets alone raise it. Whether tickets needed more resumes is `RESUMED_FOR`'s and `ONE_RUN`'s to say.
    yield _share(Metric.RESUMED, *[_resumed(side) for side in runs], lower_better=None)


def _ticket_runs(conn: sqlite3.Connection, span: Span) -> list[_TicketRuns]:
    return (
        records.view(
            _TicketRuns,
            "ticket_key, kind, count(*) AS runs, count(*) FILTER (WHERE status != 'running') AS ended, "
            "count(*) FILTER (WHERE {}) AS failed",
            sql.in_("status", FAILED),
        )
        .from_("runs")
        .where("started_at >= ? AND started_at < ?", span.since, span.until)
        .group_by("ticket_key, kind")
        .all(conn)
    )


def _failed(runs: Iterable[_TicketRuns], kinds: Collection[RunKind]) -> tuple[Tally, Behind, Behind]:
    clusters: dict[str, tuple[int, int]] = {}
    for of in runs:
        if of.kind in kinds:
            hits, size = clusters.get(of.ticket_key, (0, 0))
            clusters[of.ticket_key] = hits + of.failed, size + of.ended
    tally = compare.tally(clusters.values())
    return (
        tally,
        Behind(tally.hits, kinds=tuple(kinds), statuses=FAILED),
        Behind(tally.n, kinds=tuple(kinds), statuses=ENDED),
    )


# The share of the window's attempts at tickets' code that were resumes.
def _resumed(runs: Iterable[_TicketRuns]) -> tuple[Tally, Behind, Behind]:
    clusters: dict[str, tuple[int, int]] = {}
    for of in runs:
        if of.kind in WORK_KINDS:
            hits, size = clusters.get(of.ticket_key, (0, 0))
            clusters[of.ticket_key] = hits + (of.runs if of.kind in _RESUMES else 0), size + of.runs
    tally = compare.tally(clusters.values())
    return tally, Behind(tally.hits, kinds=_RESUMES), Behind(tally.n, kinds=WORK_KINDS)


# What each ticket that landed took, by the window it landed in.
def _from_landed(conn: sqlite3.Connection, before: Span, after: Span) -> Iterable[Figure]:
    # One read for both windows, which meet.
    found = monthly.landed_in(conn, before.since, after.until)
    sides = [[t for t in found if t.landed_at < after.since], [t for t in found if t.landed_at >= after.since]]
    yield _share(Metric.ONE_RUN, *[_first_pass(side) for side in sides], lower_better=False)
    why = _reasons(conn, [run for t in found for run in t.work_run_ids])
    for reason in ResumeReason:
        # What a person said, or a blocker's merge, sends a resume that says nothing against the run before it.
        neither = reason in {ResumeReason.REPLY, ResumeReason.RETARGET}
        yield _share(
            Metric.RESUMED_FOR,
            *[_resumed_for(side, why.get(reason, frozenset())) for side in sides],
            lower_better=None if neither else True,
            reason=reason,
        )
    yield _median(
        Metric.COST_TO_LAND,
        *[[(t.cost_usd, t.run_ids) for t in side if t.cost_usd is not None] for side in sides],
        # Whether more of it bought enough is the operator's to say, as on every report.
        lower_better=None,
    )
    yield _median(
        Metric.TIME_TO_LAND,
        *[[(t.to_land / _HOUR, t.work_run_ids) for t in side if t.to_land is not None] for side in sides],
    )


# Each ticket is its first worker run here: one run, which was the ticket's only one or was not.
def _first_pass(landed: Iterable[Landed]) -> tuple[Tally, Behind, Behind]:
    worked = [t.work_run_ids for t in landed if t.work_run_ids]
    alone = [runs for runs in worked if len(runs) == 1]
    none = Behind(0, ids=())
    return (
        compare.tally((int(len(runs) == 1), 1) for runs in worked),
        _named(runs[0] for runs in alone) or none,
        _named(runs[0] for runs in worked) or none,
    )


@dataclass(frozen=True)
class _RunReason(records.View):
    """One worker run, and one reason it ran for; None for a run of none."""

    id: int
    kind: RunKind
    reason: ResumeReason | None


# Which of `runs` ran for each reason. A retired `fix-ci` run is a resume for `ci`, as the run explorer finds it.
def _reasons(conn: sqlite3.Connection, runs: Sequence[int]) -> Mapping[ResumeReason, AbstractSet[int]]:
    named = records.view(_RunReason, "r.id, r.kind, w.reason").from_(
        "json_each(?) j CROSS JOIN runs r ON r.id = j.value LEFT JOIN run_reasons w ON w.run_id = r.id",
        json.dumps(runs),
    )
    found: dict[ResumeReason, set[int]] = defaultdict(set)
    for run in named.all(conn):
        if run.reason is not None:
            found[run.reason].add(run.id)
        if run.kind is RunKind.FIX_CI:
            found[ResumeReason.CI].add(run.id)
    return found


# Each ticket is one run here too: its first worker run, and, of one resumed for the reason, its first resume for it.
def _resumed_for(landed: Iterable[Landed], why: AbstractSet[int]) -> tuple[Tally, Behind, Behind]:
    worked = [t.work_run_ids for t in landed if t.work_run_ids]
    sent = [next((run for run in runs if run in why), None) for runs in worked]
    none = Behind(0, ids=())
    return (
        compare.tally((int(run is not None), 1) for run in sent),
        _named(run for run in sent if run is not None) or none,
        _named(runs[0] for runs in worked) or none,
    )


@dataclass(frozen=True)
class _Answered(records.View):
    """A worker's question, and when the operator's first message after it that answers questions came."""

    run_id: int
    asked_at: str
    answered_at: str


# How long each question answered in a window had waited. One still waiting is in neither: it has no length yet, and
# counting it by when it was asked would make the days just gone look quick.
def _answer_wait(conn: sqlite3.Connection, before: Span, after: Span) -> Figure:
    sides = [
        [
            ((db.parse_time(a.answered_at) - db.parse_time(a.asked_at)) / _HOUR, [a.run_id])
            for a in _answered(conn, span)
        ]
        for span in (before, after)
    ]
    return _median(Metric.ANSWER_WAIT, *sides)


# The operator's messages of the window lead, by when each came, and each finds the questions on its ticket that no
# message of theirs before it had answered: the harness's own rule of what a question waits for (DESIGN §22).
def _answered(conn: sqlite3.Connection, span: Span) -> list[_Answered]:
    instruction = f"{conversation.INSTRUCTION}*"
    return (
        records.view(_Answered, "q.run_id, q.at AS asked_at, o.at AS answered_at")
        .from_(
            "messages o CROSS JOIN messages q "
            "ON q.subject_kind = o.subject_kind AND q.subject_id = o.subject_id AND q.id < o.id",
        )
        .where("o.subject_kind = ? AND o.at >= ? AND o.at < ?", conversation.TICKET, span.since, span.until)
        .where("o.source = 'operator' AND coalesce(o.submission, '') NOT GLOB ?", instruction)
        .where("q.kind = 'question' AND q.run_id IS NOT NULL")
        .where(
            "NOT EXISTS (SELECT 1 FROM messages e WHERE e.subject_kind = o.subject_kind "
            "AND e.subject_id = o.subject_id AND e.id > q.id AND e.id < o.id AND e.source = 'operator' "
            "AND coalesce(e.submission, '') NOT GLOB ?)",
            instruction,
        )
        .order_by("q.id")
        .all(conn)
    )


@dataclass(frozen=True)
class _Failure(records.View):
    """One worker or plan run that failed, with its stored result."""

    id: int
    ticket_key: str
    status: RunStatus
    result_json: str | None


@dataclass(frozen=True)
class _Noted:
    """One failed run the harness explained: which, on what ticket, and its note as it was written."""

    id: int
    ticket_key: str
    note: str


# Each failure the harness explained: how much more or less often one seen before came, tested as every share is, and
# each new one, counted and not tested: the days before have none of it, and the window has it on at least
# `SIGNATURE_TICKETS` tickets, since one ticket fails the same way over again.
# An agent's own words are left out, as the health report's causes leave them: no two of them are alike.
def _failures(conn: sqlite3.Connection, before: Span, after: Span, *, count_new: bool) -> Iterable[Figure]:
    was, now = _signatures(conn, before), _signatures(conn, after)
    ended = [_ended(conn, span) for span in (before, after)]
    n, m = (sum(side.values()) for side in ended)
    sides = [Side(n=count, of=Behind(count, statuses=ENDED) if count else None, hits=0) for count in (n, m)]
    for key in was if count_new else dict.fromkeys((*was, *now)):
        earlier, lately = was.get(key, ()), now.get(key, ())
        if len(earlier) + len(lately) >= KNOWN_RUNS:
            yield _known_failure(earlier, lately, ended, key[0])
    if not count_new:
        return
    none = Figure(metric=Metric.NEW_FAILURE, before=sides[0], after=sides[1], lower_better=True)
    new = {
        key: runs
        for key, runs in now.items()
        if key not in was and len({run.ticket_key for run in runs}) >= SIGNATURE_TICKETS
    }
    if _too_few(none) or not new:
        yield none
        return
    for (status, _), runs in new.items():
        yield Figure(
            metric=Metric.NEW_FAILURE,
            before=sides[0],
            after=replace(sides[1], hits=len(runs), counted=_named(run.id for run in runs)),
            lower_better=True,
            status=status,
            note=runs[-1].note,
            p=compare.fisher(0, n, len(runs), m),
            enough=True,
        )


# A failure seen before, as a share of the runs that ended on each side: how often it came, by ticket.
def _known_failure(
    before: Sequence[_Noted],
    after: Sequence[_Noted],
    ended: Sequence[Mapping[str, int]],
    status: RunStatus,
) -> Figure:
    sides: list[tuple[Tally, Behind, Behind]] = []
    for runs, sizes in zip((before, after), ended, strict=True):
        hits = Counter(run.ticket_key for run in runs)
        tally = compare.tally((hits[key], size) for key, size in sizes.items())
        ids = sorted(run.id for run in runs)
        sides.append((tally, Behind(len(ids), ids=ids), Behind(tally.n, statuses=ENDED)))
    was, now = (tally.share or 0 for tally, _, _ in sides)
    return replace(
        _share(Metric.KNOWN_FAILURE, *sides, lower_better=True),
        status=status,
        note=(after or before)[-1].note,
        enough=max(was, now) >= _FAILURE_CHANGE * min(was, now),
    )


# The window's failures by status and signature, the earliest run first.
def _signatures(conn: sqlite3.Connection, span: Span) -> Mapping[tuple[RunStatus, str], Sequence[_Noted]]:
    failed = (
        records.view(_Failure)
        .from_("runs")
        .where("started_at >= ? AND started_at < ?", span.since, span.until)
        .where_in("status", FAILED)
        .order_by("started_at, id")
    )
    found: dict[tuple[RunStatus, str], list[_Noted]] = defaultdict(list)
    for run in failed.all(conn):
        note = contract.stored_object(run.result_json).get("harness")
        if isinstance(note, str) and (line := contract.cut(" ".join(note.split()), _NOTE_LIMIT)):
            found[run.status, signature(line)].append(_Noted(run.id, run.ticket_key, line))
    return found


@dataclass(frozen=True)
class _TicketEnded(records.View):
    """How many of one ticket's worker and plan runs that started in a window ended."""

    ticket_key: str
    ended: int


# Each ticket's worker and plan runs of the window that ended: what a failure is counted among.
def _ended(conn: sqlite3.Connection, span: Span) -> Mapping[str, int]:
    counted = (
        records.view(_TicketEnded, "ticket_key, count(*) AS ended")
        .from_("runs")
        .where("started_at >= ? AND started_at < ? AND status != 'running'", span.since, span.until)
        .group_by("ticket_key")
    )
    return {row.ticket_key: row.ended for row in counted.all(conn)}
