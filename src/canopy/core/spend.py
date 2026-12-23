"""What agent runs cost, by what they bought (DESIGN §11; ROADMAP M33), for `canopy spend`, the web UI, and digests.

Reads only. Every cost is what the agent runtime reported (§13), summed by the local day a run started on, or by the
local hour for a window in hours: the overseer of each tick, worker runs (old split runs among them), plan runs (§25,
old triage runs before a plan among them), chore runs, review runs, and task runs (§36). A dry run's overseer is kept
apart from the live ones', and idle ticks' (§6, Idle pacing) are a series of their own within the live overseer's.
The worker runs are told apart by what each did, an `implement` from a `resume`, each with what a run of it cost and
its share of the window's spend. Beside what the window cost, what it got done: the tickets marked done in it, and
what each ticket and PR's own runs cost.
And what each kind of run's first model call was sent, by the definitions snapshot it loaded: its fixed overhead, and
how often it started cold; and by week, each chore's and each model's apart, with how much of it was read from the cache
and where the runtime's version or the snapshot changed. And what each kind's tool calls put into its context, by tool:
the reads that each later model call reads again. And what each kind spent on each model, as the runs' own sessions
say (§13), the workspace's or one ticket's beside it, and what the runs another model served than they asked for, a
router's, spent by what they asked for; and one router's runs alone (`routed`), by the model it sent them on to
and by the day. And the local calendar month so far against the operator's
monthly budget, which nothing enforces. And what every session the runtime keeps cost, canopy's apart from the rest,
as the runtime's record says (`runtime_sessions`). A figure of all spend, the month's against its budget and
`spent_since`'s, is canopy's runs and the sessions outside canopy together: canopy's own sessions are its runs, so they
are counted once.
"""

from __future__ import annotations

import dataclasses
import json
import statistics
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import TYPE_CHECKING, Final, Literal, LiteralString

from canopy.core import contract, db, records, run_models, runtime_sessions, sql
from canopy.core.vocab import ChoreRunStatus, ReviewRunStatus, RunKind, RunStatus, SessionsRead, TickStatus

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
    from collections.abc import Set as AbstractSet
    from pathlib import Path

    from canopy.core import config

type Group = Literal["idle", "busy", "hand_run", "not_ok", "dry_run"]
type Kind = Literal["overseer", "workers", "plans", "chores", "reviews", "tasks"]
type Done = Literal["merged", "closed"]
#: What a weekly series of first calls follows within a kind: every run of it, those of one chore, or one model's.
type By = Literal["kind", "chore", "model"]
#: A table of agent runs, each with a `started_at` and a `cost_usd`: the overseer's ticks, and the others'.
type _Table = Literal["ticks", "runs", "chore_runs", "review_runs", "task_runs"]

#: Every tick that ended is in exactly one group, in this order: a dry run first, whatever the loop said of it, then a
#: live tick that did not close `ok`, then the loop's word on an `ok` one, idle or not, and last a tick no loop ran. A
#: tick from before canopy recorded the loop's word has none either, so it reads as hand-run: nothing can tell.
GROUPS: Final[tuple[Group, ...]] = ("idle", "busy", "hand_run", "not_ok", "dry_run")
KINDS: Final[tuple[Kind, ...]] = ("overseer", "workers", "plans", "chores", "reviews", "tasks")
#: The model a run, `r`, asked for when it is another than the one of its session's models, `m`, that served, in SQL:
#: a session names a variant only when it is not the model's default, so a model asked for at a variant and served
#: alone is the same.
_ASKED_ANOTHER: Final = (
    "CASE WHEN r.model != m.model AND substr(r.model, 1, length(m.model) + 1) != m.model || '@' THEN r.model END"
)
#: Each kind's weekly series of first calls, in the order `Breakdown.first_call_weeks` lists them.
BY: Final[tuple[By, ...]] = ("kind", "chore", "model")
#: The longest window `canopy spend` and the web UI read, in days; a year keeps the per-day lines bounded.
MAX_DAYS: Final = 366
DEFAULT_DAYS: Final = 7
#: The longest window in hours the web UI reads: a week, by the hour.
MAX_HOURS: Final = 7 * 24
#: The idle ticks the web UI links to: the newest in the window.
IDLE_TICKS: Final = 20

#: Each kind of agent run but the overseer's, by its table and which of the table's rows it counts: a plan run (§25), an
#: old triage before a plan among them (M55), is a row of `runs`, a kind of its own, and every other row there a
#: worker's, an old split's among them. Then every kind, the overseer's ticks included. The tables and conditions are
#: fixed, never input (D125).
_PLANS: Final = (RunKind.PLAN, RunKind.NEEDS_PLAN)
_EVERY: Final = sql.frag("1")
_TABLES: Final[Mapping[Kind, tuple[_Table, sql.Fragment]]] = {
    "workers": ("runs", sql.not_in("kind", _PLANS)),
    "plans": ("runs", sql.in_("kind", _PLANS)),
    "chores": ("chore_runs", _EVERY),
    "reviews": ("review_runs", _EVERY),
    "tasks": ("task_runs", _EVERY),
}
#: Every kind of agent run by its table and the condition on the table's rows, the overseer's ticks included.
KIND_TABLES: Final[Mapping[Kind, tuple[_Table, sql.Fragment]]] = {"overseer": ("ticks", _EVERY), **_TABLES}
#: The statuses each kind of run ends in when it did not do what it was started for, as `canopy health` and By model
#: count failures. A worker that asked a question (`blocked`) or that the operator stopped did, as did a tick that
#: closed `ok`. A plan run (§25), an old triage before a plan among them, is a run of the `runs` table, and fails as a
#: worker does; so does a task's run (§36).
_WORKER_FAILED: Final = frozenset(
    {RunStatus.FAILED, RunStatus.UNKNOWN, RunStatus.UNPUSHED, RunStatus.CRASHED, RunStatus.TIMEOUT},
)
FAILED: Final[Mapping[Kind, AbstractSet[str]]] = {
    "overseer": frozenset(TickStatus) - {TickStatus.RUNNING, TickStatus.OK},
    "workers": _WORKER_FAILED,
    "plans": _WORKER_FAILED,
    "chores": frozenset(ChoreRunStatus) - {ChoreRunStatus.RUNNING, ChoreRunStatus.OK},
    "reviews": frozenset(ReviewRunStatus) - {ReviewRunStatus.RUNNING, ReviewRunStatus.DONE},
    "tasks": _WORKER_FAILED,
}
#: The run tables whose rows name a ticket: a worker's or a plan's run, and a review's of the ticket's PR.
_TICKET_TABLES: Final[AbstractSet[_Table]] = frozenset({"runs", "review_runs"})
#: The budget whole, as a percentage of it: the alert always sent.
FULL: Final = 100
#: About how many characters make a token: what a tool's result is counted in, as an estimate of its tokens.
CHARS_PER_TOKEN: Final = 4
#: The overseer's series, each from the ticks.
_SERIES: Final = ("overseer", "idle", "dry_run")
#: What a run's row, `r`, says of its first model call, and when it started; then, from the read of its session
#: (`canopy.core.run_models`), the runtime's version its record named and the one model it named, None for none or more
#: than one, each for a `?` the run's table fills; and the chore it ran, for the `{}`.
_FIRST_CALL: Final[LiteralString] = (
    "r.definitions_digest, r.tokens_first_call, r.tokens_first_cache_write, r.tokens_first_cache_read, r.started_at, "
    "(SELECT m.runtime_version FROM run_model_reads m WHERE m.run_table = ? AND m.run_id = r.id) AS runtime_version, "
    "(SELECT CASE WHEN count(*) = 1 THEN max(m.model) END FROM run_models m "
    "WHERE m.run_table = ? AND m.run_id = r.id) AS model, {} AS chore"
)
#: The chore a run ran: only a chore's run names one. Fixed, never input (D125).
_CHORE: Final = sql.frag("r.chore")
_NO_CHORE: Final = sql.frag("NULL")
#: The local day a row started on, as `YYYY-MM-DD`: SQLite reads the journal's UTC time in the local time Python does.
DAY: Final = sql.frag("date(started_at, 'localtime')")
#: The local hour a row started on, as `YYYY-MM-DDTHH`, read the same way.
_HOUR_FORMAT: Final = "%Y-%m-%dT%H"
_HOUR: Final = sql.frag("strftime(?, started_at, 'localtime')", _HOUR_FORMAT)


@dataclass(frozen=True)
class Costs:
    """What each kind of agent run cost, in US dollars; None for a kind none of whose runs reported a cost.

    `overseer` is the live ticks' overseers, `idle` the part of it idle ticks spent, and `dry_run` the dry runs'
    overseers, apart from it. `outside` is no run of canopy's but the runtime's sessions outside canopy.
    """

    overseer: float | None = None
    idle: float | None = None
    dry_run: float | None = None
    workers: float | None = None
    plans: float | None = None
    chores: float | None = None
    reviews: float | None = None
    #: The operator's one-off tasks' runs (DESIGN §36).
    tasks: float | None = None
    #: The runtime's sessions outside canopy, as `runtime_sessions.spend` tells them from canopy's; None when none.
    outside: float | None = None

    @property
    def runs(self) -> float | None:
        """Every kind of canopy's runs, dry runs included; None when none reported a cost."""
        return _sum([self.overseer, self.dry_run, self.workers, self.plans, self.chores, self.reviews, self.tasks])

    @property
    def total(self) -> float | None:
        """Everything, canopy's runs and the sessions outside canopy, as the budget and the web UI's counters count it.

        None when nothing reported a cost.
        """
        return _sum([self.runs, self.outside])


@dataclass(frozen=True)
class Day:
    """One local day's costs, `day` as `YYYY-MM-DD`, and how many tickets were marked done on it.

    In a window in hours it is one local hour's, `day` as `YYYY-MM-DDTHH`. `start` is when it starts, a journal time:
    the day's local midnight, or the hour's start, the first of an hour the clock goes back over.
    """

    day: str
    start: str
    costs: Costs
    done: int = 0


@dataclass(frozen=True)
class TickGroup:
    """How many ended ticks of the window are in a group, and what their overseers cost."""

    group: Group
    ticks: int
    cost_usd: float | None
    #: How many of them ran no overseer, left nothing to judge or halted before it (§39): each counted at nothing.
    without_overseer: int = 0


@dataclass(frozen=True)
class Woken:
    """How many of the loop's ticks one cause woke (`ticks.woken_by`, §6), and what their overseers cost."""

    by: str
    ticks: int
    cost_usd: float | None
    #: How many of them ran no overseer, left nothing to judge or halted before it (§39): each counted at nothing.
    without_overseer: int = 0


@dataclass(frozen=True)
class Unpriced:
    """How many of a kind's ended runs in the window reported no cost, of how many."""

    kind: Kind
    runs: int
    unpriced: int


@dataclass(frozen=True)
class WorkerKindSpend:
    """What one kind of worker run (`runs.kind`, §8) cost of the window's `workers`: a part of that kind's spend.

    A retired `fix-ci` counts as the `resume` that took its place (M56).
    """

    kind: RunKind
    #: How many started in the window, running ones included.
    runs: int
    #: How many of them reported a cost.
    priced: int
    #: What they cost, in US dollars; None when none reported a cost.
    cost_usd: float | None
    #: What a run of them cost, `cost_usd` over `priced`; None when none reported a cost.
    per_run_usd: float | None
    #: Their share of what the whole window cost, as `Costs.total` counts it, from 0 to 1; None when nothing in it
    #: reported a cost, or it all cost nothing, as no share of zero exists.
    share: float | None


@dataclass(frozen=True)
class TicketSpend:
    """What one ticket's runs that started in the window cost, and whether it was marked done in the window.

    `runs` counts its worker runs, `reviews` the review runs naming it, running ones included; `done` is how
    the loop marked it done (`merged`, or `closed` in the tracker, §7) and `done_at` when, both None when it was not
    marked done in the window. Not the overseer's: a tick decides for the whole workspace, so its cost is no ticket's.
    """

    key: str
    title: str | None
    runs: int
    reviews: int
    cost_usd: float | None
    done: Done | None = None
    done_at: str | None = None


@dataclass(frozen=True)
class PullRequestSpend:
    """What the runs that pushed to one PR and the review runs of it, started in the window, cost.

    `ticket` owns it: its unit's, else the ticket a run or a review named; None for a PR canopy only reviewed. `phase`
    is its unit's (§7), None for a PR no unit has. A run that pushed to two PRs counts on each.
    """

    url: str
    ticket: str | None
    phase: str | None
    runs: int
    reviews: int
    cost_usd: float | None


@dataclass(frozen=True)
class FirstCalls:
    """The first model calls of one kind's runs that loaded one definitions snapshot and started in the window (§13).

    `runs` counts those that reported a first call; `first_call` is the median of what it was sent, from the cache or
    not, the lower middle one of an even count; `cold_share` the share of them that started cold, their first call
    reading less than half of what it was sent from the cache, or, for a run recorded before canopy kept what it read,
    writing more than half of it. `first_started` and `last_started` are when the first and the last of them started.
    `digest` is None for runs that reported a first call and no snapshot.
    """

    kind: Kind
    digest: str | None
    runs: int
    first_call: int
    cold_share: float
    first_started: str
    last_started: str
    #: What their first calls read from the cache over what they were sent, summed over the runs that recorded both;
    #: None when none did.
    hit_rate: float | None = None
    #: The runtime's versions their sessions' records named, in the order their runs first ran on each: a second one
    #: is a change of the runtime within the snapshot, which may change the prefix the runs share.
    runtime_versions: Sequence[str] = ()


@dataclass(frozen=True)
class FirstCallWeek:
    """The first model calls of one kind's runs that started in one local ISO week of the window (§13).

    One week of a series: with `by` `kind`, every run of the kind; `chore`, those of the chore `name`; `model`, those
    the model `name` alone served, `name` None for the runs no session was read for or more than one model served. A
    fall in `hit_rate` from one week to the next is a prefix the runs share that their first calls no longer read from
    the cache, as a change of the runtime or of canopy's definitions can make, which the week's `new_runtime_versions`
    and `new_digests` name.
    """

    kind: Kind
    by: By
    name: str | None
    #: The ISO week, `2026-W41`, of this machine's local time: Monday to Sunday.
    week: str
    #: How many of the runs reported a first call.
    runs: int
    #: The median of what their first calls were sent, the lower middle one of an even count.
    first_call: int
    #: What their first calls read from the cache over what they were sent, summed over the runs that recorded both;
    #: None when none did.
    hit_rate: float | None
    #: The runtime's versions their sessions' records named that no run of the series' earlier weeks in the window
    #: did, in the order the runs first ran on each; the series' first week names none, having none before it.
    new_runtime_versions: Sequence[str] = ()
    #: The definitions snapshots their runs loaded that no run of the series' earlier weeks did, the same way.
    new_digests: Sequence[str] = ()


@dataclass(frozen=True)
class ToolSpend:
    """What one tool's calls in one kind's runs that started in the window put into their context (§13).

    `runs` counts the runs that called it, `calls` its calls that ended, and `errors` those that ended in an error.
    `result_chars` is the characters they returned, output or error, and `est_tokens` those over `CHARS_PER_TOKEN`: an
    estimate, since the runtime does not say which of a model call's tokens a tool's result was. Each later model call
    of the run reads them again, from the cache or not.
    """

    kind: Kind
    tool: str
    runs: int
    calls: int
    errors: int
    result_chars: int
    est_tokens: int


@dataclass(frozen=True)
class ModelSpend:
    """What one kind's runs that started in the window spent on one model, as each run's session says (§13).

    `runs` counts the runs one of whose replies the model wrote, so a run on two models counts under each, `replies`
    the replies it wrote, and `cost_usd` what the session priced them at. `model` is None for the kind's runs whose
    sessions named no model, in two rows by `unread`; their cost is what the runs themselves reported, and `replies`
    is 0.
    """

    kind: Kind
    model: str | None
    runs: int
    replies: int
    cost_usd: float | None
    #: Of `runs`, how many have ended.
    ended: int
    #: Of those, how many ended in a status the kind fails in (`FAILED`), as `canopy health` counts them.
    failed: int
    #: The model canopy asked the runtime for, as each run recorded it, when it is another than the one that served: a
    #: router, such as `github-copilot/auto`, which sent the runs on to `model`, or a model that did not serve. Such
    #: runs are a row of their own, apart from the runs asked for `model` itself. None when the runs asked for `model`,
    #: at a variant or not, or for none, and for a row of no model.
    asked: str | None = None
    #: For a row of no model, whether its runs' sessions canopy has yet to read: running, not read yet, or a read that
    #: failed (`run_models.unread`). False for the rest: no longer kept, no session to read, or no model call; and for
    #: a model's row.
    unread: bool = False
    #: For a row narrowed to a ticket (`models`), the workspace's runs of its kind on its model in the window, the
    #: ticket's among them, to compare with; None for a row of the whole workspace.
    workspace_runs: int | None = None
    #: What those runs spent on the model, as `cost_usd` counts it; None as `workspace_runs` is.
    workspace_cost_usd: float | None = None


@dataclass(frozen=True)
class AskedSpend:
    """What one kind's runs that asked for one model and were served by another spent, by what they asked for (§13).

    A router's runs, such as those of `github-copilot/auto`, or those of a model that did not serve: the runs
    `ModelSpend` lists under each model that served them, `asked` set. Here each is counted once, whatever it was sent
    on to, so a router asked for at one variant reads against the same router at another.
    """

    kind: Kind
    #: The model the runs asked for, as each recorded it: `provider/model`, or `provider/model@variant`.
    asked: str
    #: How many runs asked for it and were served by another, each counted once.
    runs: int
    #: The replies the models that served them wrote.
    replies: int
    #: What their sessions priced those replies at.
    cost_usd: float
    #: Of `runs`, how many have ended.
    ended: int
    #: Of those, how many ended in a status the kind fails in (`FAILED`), as `canopy health` counts them.
    failed: int


@dataclass(frozen=True)
class AskedTicket:
    """What one ticket's runs of one sort that asked for one model and were served by another spent (§13).

    A part of an `AskedSpend` row: its runs that name the ticket and did the same thing. So what a ticket cost at a
    router's variant, over however many runs it took, reads beside what a run of it cost, and a ticket's first run
    reads apart from the resumes after it.
    """

    kind: Kind
    #: The model the runs asked for, as `AskedSpend.asked` is.
    asked: str
    ticket: str
    #: What the runs did, as `runs.kind` holds it, a retired `fix-ci` as the `resume` that took its place (M56); None
    #: for a review's runs, which have no such kind.
    run_kind: RunKind | None
    #: How many of the ticket's runs, each counted once.
    runs: int
    #: What their sessions priced the replies of the models that served them at.
    cost_usd: float


@dataclass(frozen=True)
class RoutedDay:
    """What one kind's runs that asked for a router and started in one day spent on one model it sent them on to."""

    kind: Kind
    #: The local day they started on, `YYYY-MM-DD`, or the local hour for a window in hours, as a breakdown names its.
    day: str
    model: str
    #: How many of them the model wrote a reply of: a run sent on to two models counts under each.
    runs: int
    #: What their sessions priced those replies at.
    cost_usd: float


@dataclass(frozen=True)
class Routed:
    """One router's runs in a window: what it was sent on to, by model and by day (§13).

    The runs that asked for `router`, at any variant, and that another model served, as `AskedSpend` counts them. The
    window is `[since, until)`, as a `Breakdown`'s is, in `days` or in `hours`.
    """

    #: The router, as `provider/model`, with no variant.
    router: str
    since: str
    until: str
    days: int | None
    hours: int | None
    #: Every day of the window, or every hour, by its name, oldest first, with when it starts, a journal time.
    starts: Mapping[str, str]
    #: Its runs by kind and by the variant asked for, each counted once: the kinds in `KINDS` order, each kind's the
    #: most costly first.
    asked: Sequence[AskedSpend]
    #: What those runs spent on each model that served them, a row per kind, model, and variant asked for, `asked`
    #: set on each: the kinds in `KINDS` order, each kind's the most costly first.
    models: Sequence[ModelSpend]
    #: The same spend by the day the runs started on: the kinds in `KINDS` order, each kind's days oldest first, and a
    #: day's models the most costly first. A day with no run of its is in no row.
    per_day: Sequence[RoutedDay]


@dataclass(frozen=True)
class Breakdown:
    """The window's spend: per day, oldest first, every day in it listed; in total; and by what the ticks bought.

    The window is `[since, until)`, each a journal time: local midnight on its first day, and after its last. A window
    in `hours` has `days` None and lists each hour in `per_day`, from its first hour's start to the end of its last.
    What it got done is `done`, the tickets marked done in it, and `per_done`, its runs' spend over them: the overseer,
    chores, and the runs of tickets still open are what it cost to get those done. `tickets` and `pull_requests` list
    what each one's own runs cost, the most first. `first_calls` is each kind's first model calls by snapshot, the
    kinds in `KINDS` order and each kind's snapshots by when their first run started; the overseer's include dry runs,
    whose first call is a live tick's. `tools` is what each kind's tool calls returned, by tool, the most characters
    first; the overseer's include dry runs too. `models` is what each kind spent on each model, the kinds in `KINDS`
    order and each kind's models the most costly first, its runs no session named a model for last, those unread
    before the rest; the overseer's include dry runs too. `sessions` is what every session the runtime keeps cost,
    canopy's apart from the rest.
    """

    since: str
    until: str
    days: int | None
    per_day: Sequence[Day]
    totals: Costs
    ticks: Sequence[TickGroup]
    woken: Sequence[Woken]
    unpriced: Sequence[Unpriced]
    idle_share: float | None = None
    done: int = 0
    per_done: float | None = None
    tickets: Sequence[TicketSpend] = ()
    pull_requests: Sequence[PullRequestSpend] = ()
    first_calls: Sequence[FirstCalls] = ()
    tools: Sequence[ToolSpend] = ()
    hours: int | None = None
    models: Sequence[ModelSpend] = ()
    sessions: runtime_sessions.SessionsSpend | None = None
    #: Each kind's first model calls by local ISO week: the kinds in `KINDS` order, each kind's series in `BY` order,
    #: its chores' and models' by name, the runs no single model served last, and each series' weeks oldest first. The
    #: overseer's include dry runs, as its `first_calls` do.
    first_call_weeks: Sequence[FirstCallWeek] = ()
    #: The `workers` kind's runs by what each did, a row per kind of worker run with a run in the window, in the order
    #: `RunKind` lists them: so an `implement`, which starts a ticket's work, reads apart from a `resume`, which
    #: carries it on, though both are `workers` everywhere else.
    worker_kinds: Sequence[WorkerKindSpend] = ()
    #: What each kind's runs another model served than they asked for spent, by what they asked for: the kinds in
    #: `KINDS` order, each kind's the most costly first. Narrowed to a ticket as `models` is.
    asked: Sequence[AskedSpend] = ()
    #: The same runs by ticket and by what each did, for the kinds whose runs name a ticket: the kinds in `KINDS`
    #: order, each kind's by model asked for, ticket, and sort of run. Narrowed to a ticket as `models` is.
    asked_tickets: Sequence[AskedTicket] = ()


@dataclass(frozen=True)
class Month:
    """The local calendar month so far, against the operator's monthly budget (`spend.monthly_budget_usd`)."""

    #: The month, `YYYY-MM`, in this machine's local time.
    month: str
    #: When it starts and ends, each a journal time: local midnight on its first day, and on the next month's.
    since: str
    until: str
    #: The budget, in whole US dollars.
    budget_usd: int
    #: What it has cost so far: `runs_usd` and `outside_usd` together; None when neither reported a cost.
    spent_usd: float | None
    #: How much of the month has gone by, from 0 to 1.
    elapsed: float
    #: What the month will cost if the rest of it spends as it has so far; None in its first day, when a few runs would
    #: read as a month's worth, or when nothing reported a cost.
    projected_usd: float | None
    #: The percentages of the budget a sink hears the month reach, lowest first: 100 and `spend.budget_alerts`.
    alerts: Sequence[int] = (FULL,)
    #: What every run that started in it so far cost, dry runs included, as `Costs.total` counts it; None when none
    #: reported a cost.
    runs_usd: float | None = None
    #: What the runtime's sessions outside canopy that started in it cost, as `runtime_sessions.spend` counts them.
    outside_usd: float = 0.0
    #: When the runtime's sessions were last read, a journal time; None when they never were, and `outside_usd` is 0.
    sessions_read_at: str | None = None
    #: How that read ended: after a `failed` one, `outside_usd` is what an earlier read found; None when none ran.
    sessions_read: SessionsRead | None = None

    @property
    def share(self) -> float:
        """What the month has spent so far over its budget: 1 or more once it reached the budget."""
        return (self.spent_usd or 0.0) / self.budget_usd

    @property
    def percent(self) -> int:
        """What the month has spent of its budget, as a whole percentage, floored: 99 until it reaches the budget."""
        # In whole cents, so a float a hair under a cent's worth, `0.29 * 100`, never floors a point away.
        return self._cents // self.budget_usd

    @property
    def over(self) -> bool:
        """Whether the month has spent its budget."""
        return self.reached_percent(FULL)

    @property
    def reached(self) -> int | None:
        """The highest of `alerts` the month's spend has reached; None before it reaches the lowest."""
        return max((p for p in self.alerts if self.reached_percent(p)), default=None)

    def reached_percent(self, percent: int) -> bool:
        """Whether the month's spend has reached `percent` of its budget, to the cent.

        Returns:
            True once it spent that much or more.
        """
        return self._cents * 100 >= self.budget_usd * percent * 100

    @property
    def _cents(self) -> int:
        return round((self.spent_usd or 0.0) * 100)


def budget_month(conn: sqlite3.Connection, now: datetime, budget: config.Spend, *, state_dir: Path) -> Month | None:
    """The local month holding `now` against the operator's budget and alerts, from their `[spend]` table.

    `state_dir` is the workspace's, as `month` takes it.

    Returns:
        The month, or None when no budget is set.
    """
    if budget.monthly_budget_usd is None:
        return None
    return month(conn, now, budget.monthly_budget_usd, budget.budget_alerts, state_dir=state_dir)


def month(
    conn: sqlite3.Connection,
    now: datetime,
    budget_usd: int,
    alerts: Iterable[int] = (),
    *,
    state_dir: Path,
) -> Month:
    """What the local calendar month holding `now` has cost so far, against `budget_usd`.

    Its runs, and the runtime's sessions outside canopy: `state_dir` is the workspace's, whose sessions are canopy's.

    Returns:
        The month, its spend so far, where that spend is headed, and the percentages of the budget a sink hears of:
        100, and each of `alerts`.
    """
    today = now.astimezone().date()
    first = today.replace(day=1)
    following = (first + timedelta(days=32)).replace(day=1)
    start, end = midnight(first), midnight(following)
    since, until = db.format_time(start), db.format_time(end)
    with db.read_snapshot(conn):
        found = costs(conn, since, until, state_dir=state_dir)
        read = runtime_sessions.last_read(conn)
    spent = found.total
    gone = now - start
    elapsed = min(1.0, max(0.0, gone / (end - start)))
    projected = spent / elapsed if spent is not None and gone >= timedelta(days=1) else None
    return Month(
        month=first.strftime("%Y-%m"),
        since=db.format_time(start),
        until=db.format_time(end),
        budget_usd=budget_usd,
        spent_usd=spent,
        elapsed=elapsed,
        projected_usd=projected,
        alerts=tuple(sorted({FULL, *alerts})),
        runs_usd=found.runs,
        outside_usd=found.outside or 0.0,
        sessions_read_at=read.read_at if read is not None else None,
        sessions_read=read.status if read is not None else None,
    )


def spent_since(conn: sqlite3.Connection, since: str, *, state_dir: Path) -> float | None:
    """What every agent session that started at or after `since`, a journal time, cost: the web UI's counters.

    canopy's runs, as `db.spent_since` sums them, and the runtime's sessions outside canopy, as `month` adds them;
    `since` the empty string sums everything.

    Returns:
        The total in US dollars; None when nothing reported a cost.
    """
    with db.read_snapshot(conn):
        runs = db.spent_since(conn, since)
        outside = runtime_sessions.outside(conn, since, state_dir=state_dir)
    return _sum([runs, outside.cost_usd if outside.sessions else None])


def window(now: datetime, days: int) -> tuple[datetime, datetime]:
    """The window `[start, until)`: `days` whole days of this machine's local time, ending with `now`'s day.

    A day is from one local midnight to the next, so a day that a clock change shortens or lengthens is still one day.

    Returns:
        Its start and its end, each an aware UTC datetime.
    """
    today = now.astimezone().date()
    return midnight(today - timedelta(days=days - 1)), midnight(today + timedelta(days=1))


def days_between(start: datetime, end: datetime) -> int:
    """How many local days a window from one local midnight, `start`, to another, `end`, holds.

    Returns:
        The count, by the local calendar, so a day that a clock change shortens or lengthens is still one day.
    """
    return (end.astimezone().date() - start.astimezone().date()).days


def window_before(since: str, days: int) -> tuple[datetime, datetime]:
    """The window of `days` local days that ends where one starting at `since`, a journal time, starts.

    A report's window before, to compare it with: as many days, so a day a clock change shortens is still one day.

    Returns:
        Its start and its end, each an aware UTC datetime.
    """
    start = db.parse_time(since)
    return midnight(start.astimezone().date() - timedelta(days=days)), start


def day_starts(start: datetime, days: int) -> dict[str, str]:
    """Each local day of a window that `window` began at `start`, by its name, with when it starts.

    Returns:
        The days oldest first, each named `YYYY-MM-DD` as `local_day` names it, with its local midnight, a journal time.
    """
    first = start.astimezone().date()
    each = [first + timedelta(days=i) for i in range(days)]
    return {day.isoformat(): db.format_time(midnight(day)) for day in each}


def midnight(day: date) -> datetime:
    """When a local day starts, by this machine's clock and its zone's DST rules, which a naive `astimezone` reads.

    Returns:
        The day's local midnight, an aware UTC datetime.
    """
    return datetime.combine(day, time()).astimezone().astimezone(UTC)


def hour_window(now: datetime, hours: int) -> tuple[datetime, datetime]:
    """The window `[start, until)`: `hours` whole local clock hours, ending with `now`'s.

    Floored on this machine's clock, not UTC's, so in a zone a half hour off UTC each hour is still the one its runs
    are summed by.

    Returns:
        Its start and its end, each an aware UTC datetime.
    """
    this_hour = now.astimezone().replace(minute=0, second=0, microsecond=0).astimezone(UTC)
    return this_hour - timedelta(hours=hours - 1), this_hour + timedelta(hours=1)


def breakdown(
    conn: sqlite3.Connection,
    now: datetime,
    days: int,
    *,
    state_dir: Path,
    ticket: str | None = None,
) -> Breakdown:
    """What the last `days` local days cost, today's so far included, by day, by kind, and by what the ticks bought.

    `state_dir` is the workspace's: a session of the runtime's that ran in it is canopy's (`runtime_sessions.spend`).
    `ticket` narrows `models` and `asked` to that ticket's runs, as `models` does; every other figure is the
    workspace's.

    Returns:
        The breakdown; a window with nothing in it lists each day with no costs.
    """
    start, end = window(now, days)
    return _breakdown(conn, start, end, _day_buckets(start, days), state_dir=state_dir, days=days, ticket=ticket)


def breakdown_hours(
    conn: sqlite3.Connection,
    now: datetime,
    hours: int,
    *,
    state_dir: Path,
    ticket: str | None = None,
) -> Breakdown:
    """What the last `hours` clock hours cost, the current one's so far included, by local hour, as `breakdown` does.

    An hour the clock goes back over is one local hour twice, so the window lists it once, with both in it.

    Returns:
        The breakdown; a window with nothing in it lists each hour with no costs.
    """
    start, end = hour_window(now, hours)
    return _breakdown(conn, start, end, _hour_buckets(start, hours), state_dir=state_dir, hours=hours, ticket=ticket)


def routed(conn: sqlite3.Connection, now: datetime, router: str, days: int) -> Routed:
    """What the runs that asked for `router` in the last `days` local days were sent on to, by model and by day.

    `router` is a model as `provider/model`; its runs at every variant are read, those another model served. The
    window is a breakdown's of as many days (`breakdown`).

    Returns:
        The router's runs; a window with none of its has every list empty.
    """
    start, end = window(now, days)
    return _routed(conn, router, start, end, _day_buckets(start, days), days=days)


def routed_hours(conn: sqlite3.Connection, now: datetime, router: str, hours: int) -> Routed:
    """What the runs that asked for `router` in the last `hours` clock hours were sent on to, as `routed` reads days.

    Returns:
        The router's runs, by the local hour they started in.
    """
    start, end = hour_window(now, hours)
    return _routed(conn, router, start, end, _hour_buckets(start, hours), hours=hours)


@dataclass(frozen=True)
class Daily:
    """A window's spend by day and in total, and the tickets marked done in it: a breakdown's figures, read alone.

    Each as `breakdown` reads it over the same window, without the rest of it: what a report's summary shows.
    """

    #: When the window starts and ends, each a journal time: local midnight on its first day, and after its last.
    since: str
    until: str
    #: How many local days it spans.
    days: int
    #: Every day in it, oldest first, those with nothing spent included.
    per_day: Sequence[Day]
    #: The whole window's costs.
    totals: Costs
    #: The tickets marked done in it, merged or closed.
    done: int


def daily(conn: sqlite3.Connection, now: datetime, days: int, *, state_dir: Path) -> Daily:
    """What the last `days` local days cost, by day and in total, and the tickets marked done in them.

    `breakdown`'s `per_day`, `totals`, and `done`, read without its lists or the window before.

    Returns:
        The figures; a window with nothing in it lists each day with no costs.
    """
    start, end = window(now, days)
    buckets = _Buckets(expression=DAY, starts=day_starts(start, days), name_of=local_day)
    since = db.format_time(start)
    until = db.format_time(end)
    # One read transaction, as a breakdown reads its figures.
    with db.read_snapshot(conn):
        rows = _tick_rows(conn, since, until, buckets.expression)
        by_day = _by_bucket(conn, since, until, buckets, rows, state_dir=state_dir)
        done = done_in(conn, since, until)
    per_day, totals = _days(buckets, by_day, done)
    return Daily(since=since, until=until, days=days, per_day=per_day, totals=totals, done=len(done))


@dataclass(frozen=True)
class Headline:
    """A span's headline figures, as a breakdown's: what it cost, and what it got done for that."""

    totals: Costs
    #: The tickets marked done in it, merged or closed.
    done: int
    #: Its runs' spend over them; None when none was, or none reported a cost.
    per_done: float | None


def headline(conn: sqlite3.Connection, since: str, until: str, *, state_dir: Path) -> Headline:
    """What `[since, until)`, each a journal time, cost and got done, summed as a breakdown's are: a window before.

    Returns:
        The figures; a span with nothing in it has every cost None and nothing done.
    """
    with db.read_snapshot(conn):
        totals = costs(conn, since, until, state_dir=state_dir)
        done = done_in(conn, since, until)
    runs = totals.runs
    return Headline(totals=totals, done=len(done), per_done=runs / len(done) if done and runs is not None else None)


def costs(conn: sqlite3.Connection, since: str, until: str, *, state_dir: Path) -> Costs:
    """What each kind of agent run that started in `[since, until)`, each a journal time, cost: a sink's digest (§20).

    Summed as a breakdown's `totals` are, but over any span rather than whole local days or hours, the sessions outside
    canopy among them: `state_dir` is the workspace's, whose sessions are canopy's.

    Returns:
        The costs; a kind none of whose runs in the span reported a cost is None.
    """
    found: dict[str, float | None] = {}
    with db.read_snapshot(conn):
        rows = _tick_rows(conn, since, until, DAY)
        for kind, (table, which) in _TABLES.items():
            summed = (
                sql.select("SUM(cost_usd)")
                .from_(table)
                .where("{}", which)
                .where("started_at >= ? AND started_at < ?", since, until)
            )
            found[kind] = records.fetch_value(conn, float, summed)
        outside = runtime_sessions.outside(conn, since, until, state_dir=state_dir)
    found["outside"] = outside.cost_usd if outside.sessions else None
    for name in _SERIES:
        found[name] = _sum([r.cost_usd for r in rows if _in_series(r, name)])
    return _costs(found)


@dataclass(frozen=True)
class _Buckets:
    """What a window sums its costs by: its days, or its hours."""

    #: The SQL that names the bucket a row started in, from its `started_at`.
    expression: sql.Fragment
    #: Every bucket's name, oldest first, and when it starts, a journal time.
    starts: Mapping[str, str]
    #: The name of the bucket a journal time is in.
    name_of: Callable[[str], str]


@dataclass(frozen=True)
class _BucketCost(records.View):
    """What the runs that started in one bucket cost together."""

    #: The bucket; None for a start SQLite reads no time from.
    day: str | None
    #: None when none of them reported a cost.
    cost_usd: float | None


def _local_hour(at: datetime) -> str:
    return at.astimezone().strftime(_HOUR_FORMAT)


# A window's local days from `start`, as `window` gives it.
def _day_buckets(start: datetime, days: int) -> _Buckets:
    return _Buckets(expression=DAY, starts=day_starts(start, days), name_of=local_day)


# A window's local hours from `start`, as `hour_window` gives it. An hour the clock goes back over is one name twice,
# listed once, from its first start.
def _hour_buckets(start: datetime, hours: int) -> _Buckets:
    starts: dict[str, str] = {}
    for at in (start + timedelta(hours=i) for i in range(hours)):
        starts.setdefault(_local_hour(at), db.format_time(at))
    return _Buckets(expression=_HOUR, starts=starts, name_of=lambda stamp: _local_hour(db.parse_time(stamp)))


def _routed(
    conn: sqlite3.Connection,
    router: str,
    start: datetime,
    end: datetime,
    buckets: _Buckets,
    *,
    days: int | None = None,
    hours: int | None = None,
) -> Routed:
    since = db.format_time(start)
    until = db.format_time(end)
    per_day: list[RoutedDay] = []
    # One read transaction, so a run ending between the reads is in all of them or none.
    with db.read_snapshot(conn):
        by_asked = asked(conn, since, until, router=router)
        by_model = models(conn, since, until, router=router)
        for kind in KINDS:
            per_day.extend(
                RoutedDay(kind=kind, day=str(d.day), model=d.model, runs=d.runs, cost_usd=d.cost_usd)
                for d in _routed_days_of(kind, since, until, router, buckets.expression).all(conn)
            )
    return Routed(
        router=router,
        since=since,
        until=until,
        days=days,
        hours=hours,
        starts=buckets.starts,
        asked=by_asked,
        models=by_model,
        per_day=per_day,
    )


@dataclass(frozen=True)
class _RoutedDay(records.View):
    """What a kind's runs that asked for a router and started in one bucket spent on one model."""

    #: The bucket; None for a start SQLite reads no time from.
    day: str | None
    model: str
    runs: int
    cost_usd: float


# One kind's runs in a window that asked for `router` and another model served, by the bucket they started in and by
# model, read as `_named_models` reads them.
def _routed_days_of(
    kind: Kind,
    since: str,
    until: str,
    router: str,
    bucket: sql.Fragment,
) -> records.Query[_RoutedDay]:
    table, which = KIND_TABLES[kind]
    return (
        records.view(_RoutedDay, "{} AS day, m.model, count(*) AS runs, SUM(m.cost_usd) AS cost_usd", bucket)
        .from_("{} r CROSS JOIN run_models m ON m.run_table = ? AND m.run_id = r.id", sql.name(table), table)
        .where("r.started_at >= ? AND r.started_at < ?", since, until)
        .where("{}", which)
        .where("{}", _of_router(router))
        .group_by("day, m.model")
        .order_by("day, SUM(m.cost_usd) DESC, m.model")
    )


def _breakdown(
    conn: sqlite3.Connection,
    start: datetime,
    end: datetime,
    buckets: _Buckets,
    *,
    state_dir: Path,
    days: int | None = None,
    hours: int | None = None,
    ticket: str | None = None,
) -> Breakdown:
    since = db.format_time(start)
    # Bounded at the window's end too, so a row the clock puts after today is in no figure rather than in some.
    until = db.format_time(end)
    # One read transaction, so a run or tick ending between two of the reads is in all of them or none.
    with db.read_snapshot(conn):
        rows = _tick_rows(conn, since, until, buckets.expression)
        by_day = _by_bucket(conn, since, until, buckets, rows, state_dir=state_dir)
        unpriced = _unpriced(conn, since, until, rows)
        worker_runs = _worker_runs(conn, since, until)
        done = done_in(conn, since, until)
        tickets = _tickets(conn, since, until, done)
        pull_requests = _pull_requests(conn, since, until)
        calls = _first_call_rows(conn, since, until)
        tools = _tools(conn, since, until)
        by_model = models(conn, since, until, ticket=ticket)
        by_asked = asked(conn, since, until, ticket=ticket)
        by_asked_ticket = asked_tickets(conn, since, until, ticket=ticket)
        sessions = runtime_sessions.spend(conn, since, until, state_dir=state_dir)
    per_day, totals = _days(buckets, by_day, done)
    ticks = _groups(rows)
    # What canopy's runs cost to get them done: the sessions outside canopy did nothing canopy knows of.
    runs = totals.runs
    return Breakdown(
        since=since,
        until=until,
        days=days,
        per_day=per_day,
        totals=totals,
        ticks=ticks,
        woken=_woken(rows),
        unpriced=unpriced,
        idle_share=_idle_share(ticks),
        done=len(done),
        per_done=runs / len(done) if done and runs is not None else None,
        tickets=tickets,
        pull_requests=pull_requests,
        first_calls=_first_calls(calls),
        tools=tools,
        hours=hours,
        models=by_model,
        sessions=sessions,
        first_call_weeks=_first_call_weeks(calls),
        worker_kinds=_worker_kinds(worker_runs, totals.total),
        asked=by_asked,
        asked_tickets=by_asked_ticket,
    )


def _by_bucket(
    conn: sqlite3.Connection,
    since: str,
    until: str,
    buckets: _Buckets,
    rows: Iterable[_TickRow],
    *,
    state_dir: Path,
) -> dict[str, dict[str, float | None]]:
    # What each kind's runs, the sessions outside canopy, and each series of ticks cost, by bucket, then by name.
    by_day: dict[str, dict[str, float | None]] = {}
    for kind, (table, which) in _TABLES.items():
        costs = (
            records.view(_BucketCost, "{} AS day, SUM(cost_usd) AS cost_usd", buckets.expression)
            .from_(table)
            .where("{}", which)
            .where("started_at >= ? AND started_at < ?", since, until)
            .group_by("day")
        )
        for bucket in costs.all(conn):
            by_day.setdefault(str(bucket.day), {})[kind] = bucket.cost_usd
    outside = (
        records.view(_BucketCost, "{} AS day, SUM(cost_usd) AS cost_usd", buckets.expression)
        .from_("({}) AS s", runtime_sessions.sessions_in(since, until, state_dir))
        .where("NOT ours")
        .group_by("day")
    )
    for bucket in outside.all(conn):
        by_day.setdefault(str(bucket.day), {})["outside"] = bucket.cost_usd
    for row in rows:
        day = by_day.setdefault(row.day, {})
        for name in _SERIES:
            if _in_series(row, name):
                day[name] = _sum([day.get(name), row.cost_usd])
    return by_day


def _days(
    buckets: _Buckets,
    by_day: Mapping[str, Mapping[str, float | None]],
    done: Mapping[str, tuple[Done, str]],
) -> tuple[list[Day], Costs]:
    # Every bucket of the window, with what it cost and the tickets marked done in it, then the window's totals.
    starts = buckets.starts
    done_on = Counter(buckets.name_of(at) for _, at in done.values())
    per_day = [Day(day=d, start=s, costs=_costs(by_day.get(d, {})), done=done_on[d]) for d, s in starts.items()]
    totals = _costs({n: _sum([by_day.get(d, {}).get(n) for d in starts]) for n in (*_SERIES, *_TABLES, "outside")})
    return per_day, totals


def local_day(stamp: str) -> str:
    """The local day a journal time is on, as the window's days are named.

    Returns:
        The day, `YYYY-MM-DD`.
    """
    return db.parse_time(stamp).astimezone().date().isoformat()


def idle_ticks(
    conn: sqlite3.Connection,
    since: str,
    until: str,
    limit: int = IDLE_TICKS,
) -> list[tuple[records.Tick, int]]:
    """The newest live idle ticks that started in `[since, until)`, newest first, each with how many decisions it made.

    Returns:
        At most `limit` ticks, as `db.recent_ticks` reads them.
    """
    found = (
        records.select(records.Tick)
        .where("started_at >= ? AND started_at < ? AND dry_run = 0 AND idle = 1", since, until)
        .order_by("id DESC")
        .limit(limit)
        .all(conn)
    )
    return db.with_decision_counts(conn, found)


@dataclass(frozen=True)
class _TickRow:
    """Ticks of one bucket that share a group, a status, and a cause: how many, their cost, and how many had none."""

    day: str
    dry: bool
    group: Group | None
    woken_by: str | None
    #: Whether they ran their overseer: False for ticks the harness left it nothing (§39), whose cost is nothing.
    ran: bool
    ticks: int
    cost_usd: float | None
    unpriced: int

    @property
    def live_loop(self) -> bool:
        """Whether these ended live ticks the loop ran: what `woken_by` counts."""
        return self.woken_by is not None and self.group not in {None, "dry_run"}


def _tick_rows(conn: sqlite3.Connection, since: str, until: str, bucket: sql.Fragment) -> list[_TickRow]:
    # A tick from before `overseer_ran` was recorded ran its overseer if it got that far. One that ran none spent
    # nothing, so it counts at nothing, and never among the runs that reported no cost (§39).
    grouped = (
        records.view(
            _TickGroup,
            "{} AS day, dry_run, status, idle, woken_by, overseer_ran IS NOT 0 AS ran, count(*) AS ticks, "
            "SUM(cost_usd) AS cost_usd, count(*) - count(cost_usd) AS unpriced",
            bucket,
        )
        .from_("ticks")
        .where("started_at >= ? AND started_at < ?", since, until)
        .group_by("day, dry_run, status, idle, woken_by, ran")
    )
    return [
        _TickRow(
            day=str(g.day),
            dry=g.dry_run,
            group=_group(g.status, idle=g.idle, dry=g.dry_run),
            woken_by=g.woken_by,
            ran=g.ran,
            ticks=g.ticks,
            cost_usd=g.cost_usd if g.ran else (g.cost_usd or 0.0),
            unpriced=g.unpriced if g.ran else 0,
        )
        for g in grouped.all(conn)
    ]


@dataclass(frozen=True)
class _TickGroup(records.View):
    """The ticks of one bucket that share a status, a cause, and whether they ran their overseer, as the journal has."""

    #: The bucket; None for a start SQLite reads no time from.
    day: str | None
    dry_run: bool
    status: str
    idle: bool | None
    woken_by: str | None
    ran: bool
    ticks: int
    cost_usd: float | None
    unpriced: int


# A still running tick is in no group yet.
def _group(status: str, *, idle: bool | None, dry: bool) -> Group | None:
    if status == "running":
        return None
    if dry:
        return "dry_run"
    if status != "ok":
        return "not_ok"
    if idle is None:
        return "hand_run"
    return "idle" if idle else "busy"


# Whether a tick row's cost counts toward the `overseer`, `idle`, or `dry_run` cost of its day. A dry run is never the
# live overseer's, running or not: its cost is recorded before it closes.
def _in_series(row: _TickRow, name: str) -> bool:
    if name == "dry_run":
        return row.dry
    if name == "idle":
        return row.group == "idle"
    return not row.dry


def _groups(rows: Collection[_TickRow]) -> list[TickGroup]:
    return [
        TickGroup(
            group=g,
            ticks=sum(r.ticks for r in rows if r.group == g),
            cost_usd=_sum([r.cost_usd for r in rows if r.group == g]),
            without_overseer=sum(r.ticks for r in rows if r.group == g and not r.ran),
        )
        for g in GROUPS
    ]


# The live ticks the loop ran, by what ended the wait before each, the most common first.
def _woken(rows: Iterable[_TickRow]) -> list[Woken]:
    by_cause: dict[str, list[_TickRow]] = {}
    for row in rows:
        if row.live_loop and row.woken_by is not None:
            by_cause.setdefault(row.woken_by, []).append(row)
    found = [
        Woken(
            by=cause,
            ticks=sum(r.ticks for r in caused),
            cost_usd=_sum([r.cost_usd for r in caused]),
            without_overseer=sum(r.ticks for r in caused if not r.ran),
        )
        for cause, caused in sorted(by_cause.items())
    ]
    return sorted(found, key=lambda w: -w.ticks)


# Idle ticks' share of what the live ticks that ended cost: a tick still running has reported its cost and has no
# group yet, so it is in neither part. None when they cost nothing or reported nothing, as no share of zero exists.
def _idle_share(ticks: Collection[TickGroup]) -> float | None:
    live = _sum([g.cost_usd for g in ticks if g.group != "dry_run"])
    idle = next((g.cost_usd for g in ticks if g.group == "idle"), None)
    return (idle or 0.0) / live if live else None


def unpriced(conn: sqlite3.Connection, since: str, until: str) -> list[Unpriced]:
    """How many of each kind's runs that started in `[since, until)`, each a journal time, and ended, reported no cost.

    Counted as `breakdown` counts them: a tick that ran no overseer costs nothing, so it is never among them.

    Returns:
        A row per kind, in `KINDS` order, those with no runs among them.
    """
    return _unpriced(conn, since, until, _tick_rows(conn, since, until, DAY))


def _unpriced(conn: sqlite3.Connection, since: str, until: str, rows: Iterable[_TickRow]) -> list[Unpriced]:
    ended = [r for r in rows if r.group is not None]
    found = [Unpriced(kind="overseer", runs=sum(r.ticks for r in ended), unpriced=sum(r.unpriced for r in ended))]
    for kind, (table, which) in _TABLES.items():
        counted = (
            records.view(_Counted, "count(*) AS runs, count(*) - count(cost_usd) AS unpriced")
            .from_(table)
            .where("{}", which)
            .where("started_at >= ? AND started_at < ? AND status != 'running'", since, until)
        )
        [ended_runs] = counted.all(conn)
        found.append(Unpriced(kind=kind, runs=ended_runs.runs, unpriced=ended_runs.unpriced))
    return found


@dataclass(frozen=True)
class _Counted(records.View):
    """How many of a kind's runs ended, and how many of those reported no cost."""

    runs: int
    unpriced: int


def _worker_runs(conn: sqlite3.Connection, since: str, until: str) -> list[_WorkerRuns]:
    table, which = _TABLES["workers"]
    grouped = (
        records.view(_WorkerRuns, "kind, count(*) AS runs, count(cost_usd) AS priced, SUM(cost_usd) AS cost_usd")
        .from_(table)
        .where("{}", which)
        .where("started_at >= ? AND started_at < ?", since, until)
        .group_by("kind")
    )
    return grouped.all(conn)


@dataclass(frozen=True)
class _WorkerRuns(records.View):
    """The worker runs of one `runs.kind` that started in a window: how many, how many reported a cost, and what."""

    #: The kind of worker run, as `runs.kind` holds it.
    kind: RunKind
    #: How many started in the window, running ones included.
    runs: int
    #: How many of them reported a cost.
    priced: int
    #: What they cost, in US dollars; None when none reported a cost.
    cost_usd: float | None


# The worker runs by kind, a retired `fix-ci`'s among the `resume`s that took its place (M56), in `RunKind` order, each
# with what a run of it cost and its share of the window's `total`.
def _worker_kinds(found: Iterable[_WorkerRuns], total: float | None) -> list[WorkerKindSpend]:
    by_kind: dict[RunKind, list[_WorkerRuns]] = {}
    for row in found:
        by_kind.setdefault(RunKind.RESUME if row.kind is RunKind.FIX_CI else row.kind, []).append(row)
    kinds: list[WorkerKindSpend] = []
    for kind in RunKind:
        if kind not in by_kind:
            continue
        rows = by_kind[kind]
        priced = sum(r.priced for r in rows)
        cost = _sum([r.cost_usd for r in rows])
        kinds.append(
            WorkerKindSpend(
                kind=kind,
                runs=sum(r.runs for r in rows),
                priced=priced,
                cost_usd=cost,
                per_run_usd=cost / priced if cost is not None and priced else None,
                share=cost / total if cost is not None and total else None,
            ),
        )
    return kinds


def done_in(conn: sqlite3.Connection, since: str, until: str) -> dict[str, tuple[Done, str]]:
    """The tickets marked done in `[since, until)`, each a journal time, with how and when.

    A ticket's newest `done` decision, as `recently_done` reads it (§7), but `closed` ones too, since a tracker that
    closes a ticket when its PR merges closes most that landed. Not one marked done before the operator last forgot
    it, nor one reopened since, which is no longer done.

    Returns:
        Each ticket's key, with `merged` or `closed` and when the decision was made.
    """
    marked = (
        records.view(_MarkedDone, "t.key, d.rationale, d.created_at")
        .from_("tickets t")
        .join("decisions d ON d.id = (SELECT max(id) FROM decisions WHERE ticket_key = t.key AND action = 'done')")
        .where("t.done = 1 AND d.created_at >= ? AND d.created_at < ?", since, until)
        .where("t.forgotten_at IS NULL OR d.created_at > t.forgotten_at")
    )
    return {
        m.key: ("closed" if m.rationale == db.CLOSED_RATIONALE else "merged", m.created_at) for m in marked.all(conn)
    }


@dataclass(frozen=True)
class _MarkedDone(records.View):
    """A ticket marked done, with the decision that marked it: why, and when."""

    key: str
    rationale: str
    created_at: str


# Each ticket with a run or a review run that started in the window, or marked done in it, the costliest first.
def _tickets(
    conn: sqlite3.Connection,
    since: str,
    until: str,
    done: Mapping[str, tuple[Done, str]],
) -> list[TicketSpend]:
    runs = _by_ticket(conn, "runs", since, until)
    reviews = _by_ticket(conn, "review_runs", since, until)
    keys = sorted({*runs, *reviews, *done})
    named = records.view(_Titled).from_("tickets").where("key IN (SELECT value FROM json_each(?))", json.dumps(keys))
    titles = {ticket.key: ticket.title for ticket in named.all(conn)}
    found = [
        TicketSpend(
            key=key,
            title=titles.get(key),
            runs=runs.get(key, (0, None))[0],
            reviews=reviews.get(key, (0, None))[0],
            cost_usd=_sum([runs.get(key, (0, None))[1], reviews.get(key, (0, None))[1]]),
            done=done[key][0] if key in done else None,
            done_at=done[key][1] if key in done else None,
        )
        for key in keys
    ]
    return sorted(found, key=lambda t: -(t.cost_usd or 0.0))


def _by_ticket(
    conn: sqlite3.Connection,
    table: Literal["runs", "review_runs"],
    since: str,
    until: str,
) -> dict[str, tuple[int, float | None]]:
    by_key = (
        records.view(_TicketRuns, "ticket_key, count(*) AS runs, SUM(cost_usd) AS cost_usd")
        .from_(table)
        .where("started_at >= ? AND started_at < ? AND ticket_key IS NOT NULL", since, until)
        .group_by("ticket_key")
    )
    return {t.ticket_key: (t.runs, t.cost_usd) for t in by_key.all(conn)}


@dataclass(frozen=True)
class _Titled(records.View):
    """A ticket's title, None while the overseer has named none."""

    key: str
    title: str | None


@dataclass(frozen=True)
class _TicketRuns(records.View):
    """One ticket's runs of a window, counted, and what those that reported a cost cost: None when none did."""

    ticket_key: str
    runs: int
    cost_usd: float | None


# Each PR a run that started in the window pushed to, as its result names it, or a review run of it started in the
# window, the costliest first. A run still running names no PR yet, so it counts on its ticket and on none of these.
def _pull_requests(conn: sqlite3.Connection, since: str, until: str) -> list[PullRequestSpend]:
    runs: dict[str, list[tuple[str, float | None]]] = {}
    pushed = records.view(_RunCost).from_("runs").where("started_at >= ? AND started_at < ?", since, until)
    for run in pushed.all(conn):
        for url in dict.fromkeys(contract.stored_prs(contract.stored_object(run.result_json))):
            runs.setdefault(url, []).append((run.ticket_key, run.cost_usd))
    reviews: dict[str, list[tuple[str | None, float | None]]] = {}
    reviewed = records.view(_ReviewCost).from_("review_runs").where("started_at >= ? AND started_at < ?", since, until)
    for review in reviewed.all(conn):
        reviews.setdefault(review.pr_url, []).append((review.ticket_key, review.cost_usd))
    urls = sorted({*runs, *reviews})
    of_units = (
        records.view(_UnitPhase)
        .from_("ticket_units")
        .where("pr_url IN (SELECT value FROM json_each(?))", json.dumps(urls))
    )
    units = {unit.pr_url: (unit.ticket_key, unit.phase) for unit in of_units.all(conn)}
    found = [
        PullRequestSpend(
            url=url,
            ticket=units[url][0] if url in units else _first_key([*runs.get(url, []), *reviews.get(url, [])]),
            phase=units[url][1] if url in units else None,
            runs=len(runs.get(url, [])),
            reviews=len(reviews.get(url, [])),
            cost_usd=_sum([cost for _, cost in [*runs.get(url, []), *reviews.get(url, [])]]),
        )
        for url in urls
    ]
    return sorted(found, key=lambda p: -(p.cost_usd or 0.0))


@dataclass(frozen=True)
class _RunCost(records.View):
    """A run's result as stored, which names the PRs it pushed to, and what it cost."""

    ticket_key: str
    result_json: str | None
    cost_usd: float | None


@dataclass(frozen=True)
class _ReviewCost(records.View):
    """A review run's PR, the ticket it names if any, and what it cost."""

    pr_url: str
    ticket_key: str | None
    cost_usd: float | None


@dataclass(frozen=True)
class _UnitPhase(records.View):
    """The unit holding a PR: its ticket, and its phase as canopy last derived it."""

    pr_url: str
    ticket_key: str
    phase: str | None


def _first_key(named: Iterable[tuple[str | None, float | None]]) -> str | None:
    return next((key for key, _ in named if key is not None), None)


@dataclass(frozen=True)
class _FirstCall:
    """One run's first model call, as its row and the read of its session recorded it."""

    kind: Kind
    #: The definitions snapshot the run loaded; None for a run that reported none.
    digest: str | None
    #: What the call was sent, from the cache or not.
    sent: int
    #: Whether it started cold (`_cold`).
    cold: bool
    started: str
    #: What it read from the cache; None for a run recorded before canopy kept it.
    read: int | None
    #: The runtime's version its session's record named; None where no read found one.
    runtime_version: str | None
    #: The chore it ran; None for a run of any other kind.
    chore: str | None
    #: The one model its session named; None when no read found it, or more than one model served it.
    model: str | None


# Each kind's first model calls in the window, the kinds in `KINDS` order and each kind's by when its run started. A run
# recorded before canopy kept the first call, or that made none, has none.
def _first_call_rows(conn: sqlite3.Connection, since: str, until: str) -> list[_FirstCall]:
    found: list[_FirstCall] = []
    for kind in KINDS:
        table, which = KIND_TABLES[kind]
        first = (
            records.view(_FirstCalled, _FIRST_CALL, table, table, _CHORE if kind == "chores" else _NO_CHORE)
            .from_("{} r", sql.name(table))
            .where("{}", which)
            .where("r.started_at >= ? AND r.started_at < ? AND r.tokens_first_call IS NOT NULL", since, until)
            .order_by("r.started_at, r.id")
        )
        found.extend(
            _FirstCall(
                kind=kind,
                digest=call.definitions_digest,
                sent=call.tokens_first_call,
                cold=_cold(call.tokens_first_call, call.tokens_first_cache_write or 0, call.tokens_first_cache_read),
                started=call.started_at,
                read=call.tokens_first_cache_read,
                runtime_version=call.runtime_version,
                chore=call.chore,
                model=call.model,
            )
            for call in first.all(conn)
        )
    return found


@dataclass(frozen=True)
class _FirstCalled(records.View):
    """What `_FIRST_CALL` reads of one run that made a first model call."""

    definitions_digest: str | None
    tokens_first_call: int
    tokens_first_cache_write: int | None
    tokens_first_cache_read: int | None
    started_at: str
    runtime_version: str | None
    model: str | None
    chore: str | None


# Each kind's first calls grouped by the snapshot their runs loaded, in the order the calls come.
def _first_calls(calls: Iterable[_FirstCall]) -> list[FirstCalls]:
    by_snapshot: dict[tuple[Kind, str | None], list[_FirstCall]] = {}
    for call in calls:
        by_snapshot.setdefault((call.kind, call.digest), []).append(call)
    return [
        FirstCalls(
            kind=kind,
            digest=digest,
            runs=len(group),
            first_call=statistics.median_low(c.sent for c in group),
            cold_share=sum(c.cold for c in group) / len(group),
            first_started=group[0].started,
            last_started=group[-1].started,
            hit_rate=_hit_rate([(c.sent, c.read) for c in group if c.read is not None]),
            runtime_versions=tuple(dict.fromkeys(c.runtime_version for c in group if c.runtime_version is not None)),
        )
        for (kind, digest), group in by_snapshot.items()
    ]


# Each kind's first calls by local ISO week, in each of its series: the kind's, each chore's, and each model's.
def _first_call_weeks(calls: Iterable[_FirstCall]) -> list[FirstCallWeek]:
    series: dict[tuple[Kind, By, str | None], dict[str, list[_FirstCall]]] = {}
    for call in calls:
        week = _iso_week(call.started)
        for by, name in _series_of(call):
            series.setdefault((call.kind, by, name), {}).setdefault(week, []).append(call)
    found: list[FirstCallWeek] = []
    for (kind, by, name), weeks in sorted(series.items(), key=lambda s: _series_order(*s[0])):
        # What the series' earlier weeks used, all of them: a kind's runs use many snapshots side by side, one for each
        # prompt, persona, and model its runs rendered, so one the week before missed is not one the series never had.
        seen_versions: set[str | None] | None = None
        seen_digests: set[str | None] | None = None
        for week, group in sorted(weeks.items()):
            found.append(
                FirstCallWeek(
                    kind=kind,
                    by=by,
                    name=name,
                    week=week,
                    runs=len(group),
                    first_call=statistics.median_low(c.sent for c in group),
                    hit_rate=_hit_rate([(c.sent, c.read) for c in group if c.read is not None]),
                    new_runtime_versions=_new([c.runtime_version for c in group], seen_versions),
                    new_digests=_new([c.digest for c in group], seen_digests),
                ),
            )
            seen_versions = (seen_versions or set()) | {c.runtime_version for c in group}
            seen_digests = (seen_digests or set()) | {c.digest for c in group}
    return found


# The local ISO week a journal time is in, as `2026-W41`.
def _iso_week(stamp: str) -> str:
    year, week, _ = db.parse_time(stamp).astimezone().isocalendar()
    return f"{year}-W{week:02d}"


# The series a first call is in beside its kind's: its chore's, for a chore's run, and its model's.
def _series_of(call: _FirstCall) -> list[tuple[By, str | None]]:
    return [("kind", None), *([("chore", call.chore)] if call.chore is not None else []), ("model", call.model)]


# Where a series goes among the others: by its kind, then by whether it is the kind's, a chore's, or a model's, then
# by name.
def _series_order(kind: Kind, by: By, name: str | None) -> tuple[int, int, bool, str]:
    return KINDS.index(kind), BY.index(by), name is None, name or ""


# The values runs used, in the order they first used them, that `before` does not hold; none with `before` None, for a
# series' first week, which has no week before it to differ from.
def _new(used: Iterable[str | None], before: AbstractSet[str | None] | None) -> tuple[str, ...]:
    if before is None:
        return ()
    return tuple(v for v in dict.fromkeys(used) if v is not None and v not in before)


# What first calls read from the cache over what they were sent, each `(sent, read)`; None for none, or none sent.
def _hit_rate(calls: Sequence[tuple[int, int]]) -> float | None:
    sent = sum(s for s, _ in calls)
    return sum(r for _, r in calls) / sent if sent else None


# Each kind's tool calls in the window, by tool, the most characters first. A run whose template printed no events, or
# recorded before canopy kept its tools, called none.
def _tools(conn: sqlite3.Connection, since: str, until: str) -> list[ToolSpend]:
    found: list[ToolSpend] = []
    for kind in KINDS:
        found.extend(
            ToolSpend(
                kind=kind,
                tool=used.tool,
                runs=used.runs,
                calls=used.calls,
                errors=used.errors,
                result_chars=used.result_chars,
                est_tokens=used.result_chars // CHARS_PER_TOKEN,
            )
            for used in _tools_of(kind, since, until).all(conn)
        )
    return sorted(found, key=lambda t: (-t.result_chars, KINDS.index(t.kind), t.tool))


@dataclass(frozen=True)
class _ToolUsed(records.View):
    """One tool's calls by a kind's runs in a window: the runs that called it, and what its calls came to."""

    tool: str
    runs: int
    calls: int
    errors: int
    result_chars: int


# One kind's tool calls in a window, from its runs that started in it. The run table leads, through its `_spent` index
# on `started_at`, and `run_tools` is read by its key's prefix: `CROSS JOIN` keeps SQLite from
# reordering them, which with no statistics it would, reading every `run_tools` row of the kind ever recorded. The
# kind's condition names only the run table's columns, which `run_tools` shares none of.
def _tools_of(kind: Kind, since: str, until: str) -> records.Query[_ToolUsed]:
    table, which = KIND_TABLES[kind]
    return (
        records.view(
            _ToolUsed,
            "t.tool, count(*) AS runs, SUM(t.calls) AS calls, SUM(t.errors) AS errors, "
            "SUM(t.result_chars) AS result_chars",
        )
        .from_("{} r CROSS JOIN run_tools t ON t.run_table = ? AND t.run_id = r.id", sql.name(table), table)
        .where("r.started_at >= ? AND r.started_at < ?", since, until)
        .where("{}", which)
        .group_by("t.tool")
    )


def models(
    conn: sqlite3.Connection,
    since: str,
    until: str,
    *,
    ticket: str | None = None,
    kind: Kind | None = None,
    router: str | None = None,
) -> list[ModelSpend]:
    """What each kind's runs that started in `[since, until)`, each a journal time, spent on each model (§13).

    As a breakdown's `models` lists them, the kinds in `KINDS` order and each kind's models the most costly first, its
    runs no session named a model for last, those unread before the rest. A model's runs that asked for another, as a
    router's did, are a row apart from those that asked for it, so what a router was sent on to is told by model.
    `kind` keeps one kind's rows. `ticket` keeps that ticket's runs, its workers', plans', and reviews', since no other
    kind's run names a ticket; each row then carries the workspace's runs of its kind on its model too, the ticket's
    among them, so a model the ticket was moved to reads against what it costs everywhere else. `router` keeps the
    runs that asked for that model, as `provider/model`, at any variant, and that another served: what a router sent
    its runs on to, with no row of no model.

    Returns:
        A row per kind and model; none for a kind with no runs in the window.
    """
    found: list[ModelSpend] = []
    with db.read_snapshot(conn):
        for each in KINDS if kind is None else (kind,):
            if ticket is None:
                found.extend(_models_of(conn, each, since, until, None, router=router))
            elif KIND_TABLES[each][0] in _TICKET_TABLES:
                workspace = {
                    (m.model, m.asked, m.unread): m for m in _models_of(conn, each, since, until, None, router=router)
                }
                found.extend(
                    _beside(m, workspace.get((m.model, m.asked, m.unread)))
                    for m in _models_of(conn, each, since, until, ticket, router=router)
                )
    return found


def asked(
    conn: sqlite3.Connection,
    since: str,
    until: str,
    *,
    ticket: str | None = None,
    kind: Kind | None = None,
    router: str | None = None,
) -> list[AskedSpend]:
    """What the runs that started in `[since, until)` and another model served than they asked for spent (§13).

    By kind and by what they asked for, a variant apart from another: the runs `models` lists under each model that
    served them, here counted once each. `kind` keeps one kind's rows, `ticket` that ticket's runs, and `router` the
    runs that asked for that model at any variant, as `models` takes them.

    Returns:
        A row per kind and model asked for, the kinds in `KINDS` order and each kind's the most costly first.
    """
    found: list[AskedSpend] = []
    with db.read_snapshot(conn):
        for each in KINDS if kind is None else (kind,):
            if ticket is not None and KIND_TABLES[each][0] not in _TICKET_TABLES:
                continue
            found.extend(
                AskedSpend(
                    kind=each,
                    asked=a.asked,
                    runs=a.runs,
                    replies=a.replies,
                    cost_usd=a.cost_usd,
                    ended=a.ended,
                    failed=a.failed,
                )
                for a in _asked_of(each, since, until, ticket, router).all(conn)
            )
    return found


@dataclass(frozen=True)
class _Asked(records.View):
    """What a kind's runs that asked for one model and were served by another spent, each run counted once."""

    asked: str
    runs: int
    replies: int
    cost_usd: float
    ended: int
    failed: int


# One kind's runs in a window that another model served than they asked for, by what they asked for, read as
# `_named_models` reads them. A run sent on to two models is two rows of `run_models`, so its runs are counted by id.
def _asked_of(
    kind: Kind,
    since: str,
    until: str,
    ticket: str | None,
    router: str | None = None,
) -> records.Query[_Asked]:
    table, which = KIND_TABLES[kind]
    return (
        records.view(
            _Asked,
            "{} AS asked, count(DISTINCT r.id) AS runs, SUM(m.replies) AS replies, SUM(m.cost_usd) AS cost_usd, "
            "count(DISTINCT CASE WHEN r.status != 'running' THEN r.id END) AS ended, "
            "count(DISTINCT CASE WHEN {} THEN r.id END) AS failed",
            sql.frag(_ASKED_ANOTHER),
            sql.in_("r.status", sorted(FAILED[kind])),
        )
        .from_("{} r CROSS JOIN run_models m ON m.run_table = ? AND m.run_id = r.id", sql.name(table), table)
        .where("r.started_at >= ? AND r.started_at < ?", since, until)
        .where("{}", which)
        .where("{}", _of_ticket(ticket))
        .where("{}", _of_router(router))
        .where("{} IS NOT NULL", sql.frag(_ASKED_ANOTHER))
        .group_by("asked")
        .order_by("SUM(m.cost_usd) DESC, asked")
    )


def asked_tickets(
    conn: sqlite3.Connection,
    since: str,
    until: str,
    *,
    ticket: str | None = None,
) -> list[AskedTicket]:
    """What the runs `asked` counts spent by ticket and by what each did, for the kinds whose runs name a ticket.

    Workers', plans', and reviews' runs that name a ticket; `ticket` keeps that ticket's, as `asked` takes it.

    Returns:
        A row per kind, model asked for, ticket, and sort of run, the kinds in `KINDS` order, then in that order.
    """
    summed: dict[tuple[Kind, str, str, RunKind | None], tuple[int, float]] = {}
    with db.read_snapshot(conn):
        for kind in KINDS:
            if KIND_TABLES[kind][0] not in _TICKET_TABLES:
                continue
            for row in _asked_tickets_of(kind, since, until, ticket).all(conn):
                # A retired `fix-ci` among the `resume`s that took its place (M56), as the worker runs' kinds count.
                run_kind = RunKind.RESUME if row.run_kind is RunKind.FIX_CI else row.run_kind
                runs, cost = summed.get((kind, row.asked, row.ticket_key, run_kind), (0, 0.0))
                summed[kind, row.asked, row.ticket_key, run_kind] = (runs + row.runs, cost + row.cost_usd)
    return [
        AskedTicket(kind=kind, asked=model, ticket=key, run_kind=run_kind, runs=runs, cost_usd=cost)
        for (kind, model, key, run_kind), (runs, cost) in sorted(
            summed.items(),
            key=lambda found: (KINDS.index(found[0][0]), found[0][1], found[0][2], found[0][3] or ""),
        )
    ]


@dataclass(frozen=True)
class _AskedTicket(records.View):
    """What one ticket's runs of one `runs.kind` that asked for one model and were served by another spent."""

    asked: str
    ticket_key: str
    run_kind: RunKind | None
    runs: int
    cost_usd: float


# One kind's runs that `_asked_of` counts and that name a ticket, by ticket and by the run table's kind of run, which a
# review's runs have none of.
def _asked_tickets_of(kind: Kind, since: str, until: str, ticket: str | None) -> records.Query[_AskedTicket]:
    table, which = KIND_TABLES[kind]
    sort = sql.frag("r.kind" if table == "runs" else "NULL")
    return (
        records.view(
            _AskedTicket,
            "{} AS asked, r.ticket_key, {} AS run_kind, count(DISTINCT r.id) AS runs, SUM(m.cost_usd) AS cost_usd",
            sql.frag(_ASKED_ANOTHER),
            sort,
        )
        .from_("{} r CROSS JOIN run_models m ON m.run_table = ? AND m.run_id = r.id", sql.name(table), table)
        .where("r.started_at >= ? AND r.started_at < ? AND r.ticket_key IS NOT NULL", since, until)
        .where("{}", which)
        .where("{}", _of_ticket(ticket))
        .where("{} IS NOT NULL", sql.frag(_ASKED_ANOTHER))
        .group_by("asked, r.ticket_key, run_kind")
        .order_by("asked, r.ticket_key, run_kind")
    )


# One kind's spend by model in the window, from its runs that started in it, `ticket`'s alone when one is given; then
# those of its runs no session named a model for, under None, the unread ones first. With a `router`, only what its
# runs were sent on to.
def _models_of(
    conn: sqlite3.Connection,
    kind: Kind,
    since: str,
    until: str,
    ticket: str | None,
    *,
    router: str | None = None,
) -> list[ModelSpend]:
    found = [
        ModelSpend(
            kind=kind,
            model=m.model,
            runs=m.runs,
            replies=m.replies,
            cost_usd=m.cost_usd,
            ended=m.ended,
            failed=m.failed,
            asked=m.asked,
        )
        for m in _named_models(kind, since, until, ticket, router).all(conn)
    ]
    if router is not None:
        return found
    found.extend(
        ModelSpend(
            kind=kind,
            model=None,
            runs=u.runs,
            replies=0,
            cost_usd=u.cost_usd,
            ended=u.ended,
            failed=u.failed,
            unread=bool(u.unread),
        )
        for u in _unnamed_models(kind, since, until, ticket).all(conn)
    )
    return found


@dataclass(frozen=True)
class _NamedModel(records.View):
    """What a kind's runs spent on one model, apart by the model they asked for where it was another."""

    model: str
    asked: str | None
    runs: int
    replies: int
    cost_usd: float
    ended: int
    failed: int


@dataclass(frozen=True)
class _UnnamedModel(records.View):
    """A kind's runs no session named a model for, those canopy has yet to read apart from the rest."""

    unread: bool | None
    runs: int
    cost_usd: float | None
    ended: int
    failed: int


# A ticket's row with the workspace's for the same kind and model beside it. The ticket's runs are among the
# workspace's, read in the same snapshot, so there is always one.
def _beside(row: ModelSpend, workspace: ModelSpend | None) -> ModelSpend:
    if workspace is None:
        return row
    return dataclasses.replace(row, workspace_runs=workspace.runs, workspace_cost_usd=workspace.cost_usd)


# One kind's spend by model in a window, read as `_tools_of` reads `run_tools`: the run table leads, by its `_spent`
# index, and `run_models` is read by its key's prefix. With a ticket, only the runs naming it. A model's runs that
# asked for another are grouped apart, under what they asked for.
def _named_models(
    kind: Kind,
    since: str,
    until: str,
    ticket: str | None = None,
    router: str | None = None,
) -> records.Query[_NamedModel]:
    table, which = KIND_TABLES[kind]
    return (
        records.view(
            _NamedModel,
            "m.model, {} AS asked, count(*) AS runs, SUM(m.replies) AS replies, SUM(m.cost_usd) AS cost_usd, {}",
            sql.frag(_ASKED_ANOTHER),
            _outcomes(kind),
        )
        .from_("{} r CROSS JOIN run_models m ON m.run_table = ? AND m.run_id = r.id", sql.name(table), table)
        .where("r.started_at >= ? AND r.started_at < ?", since, until)
        .where("{}", which)
        .where("{}", _of_ticket(ticket))
        .where("{}", _of_router(router))
        .group_by("m.model, asked")
        .order_by("SUM(m.cost_usd) DESC, m.model, asked")
    )


# One kind's runs in a window that no session named a model for, and what they reported they cost: those canopy has
# yet to read, then the rest, a row each of them that has a run.
def _unnamed_models(kind: Kind, since: str, until: str, ticket: str | None = None) -> records.Query[_UnnamedModel]:
    table, which = KIND_TABLES[kind]
    return (
        records.view(
            _UnnamedModel,
            "{} AS unread, count(*) AS runs, SUM(r.cost_usd) AS cost_usd, {}",
            run_models.unread(table),
            _outcomes(kind),
        )
        .from_("{} r", sql.name(table))
        .where("r.started_at >= ? AND r.started_at < ?", since, until)
        .where("{}", which)
        .where("{}", _of_ticket(ticket))
        .where("NOT EXISTS (SELECT 1 FROM run_models m WHERE m.run_table = ? AND m.run_id = r.id)", table)
        .group_by("unread")
        .order_by("unread DESC")
    )


# How many of a kind's runs, `r`, ended, and how many of those failed, as `ended` and `failed`.
def _outcomes(kind: Kind) -> sql.Fragment:
    return sql.frag(
        "SUM(r.status != 'running') AS ended, SUM({}) AS failed",
        sql.in_("r.status", sorted(FAILED[kind])),
    )


# The condition keeping a run table's rows, `r`, that name `ticket`; every row for None.
def _of_ticket(ticket: str | None) -> sql.Fragment:
    return _EVERY if ticket is None else sql.frag("r.ticket_key = ?", ticket)


# The condition keeping a run table's rows, `r`, that asked for `router`, at a variant or at none, and that another
# model, `m`, served; every row for None.
def _of_router(router: str | None) -> sql.Fragment:
    if router is None:
        return _EVERY
    return sql.frag(
        "(r.model = ? OR substr(r.model, 1, length(?) + 1) = ? || '@') AND {} IS NOT NULL",
        router,
        router,
        router,
        sql.frag(_ASKED_ANOTHER),
    )


# Whether a first call started cold: it read less than half of what it was sent from the cache, where a warm one reads
# the fixed prefix (the system prompt, the agent's body, the tools) from it. A provider that reports no cache writes,
# as OpenAI's, still reports reads. A run recorded before canopy kept the read (`read` None) is cold when it wrote most
# of what it was sent to the cache instead.
def _cold(sent: int, written: int, read: int | None) -> bool:
    return 2 * read < sent if read is not None else 2 * written > sent


def _costs(found: Mapping[str, float | None]) -> Costs:
    return Costs(
        overseer=found.get("overseer"),
        idle=found.get("idle"),
        dry_run=found.get("dry_run"),
        workers=found.get("workers"),
        plans=found.get("plans"),
        chores=found.get("chores"),
        reviews=found.get("reviews"),
        tasks=found.get("tasks"),
        outside=found.get("outside"),
    )


# The sum of the values that are not None; None when every one is.
def _sum(values: Iterable[float | None]) -> float | None:
    parts = [float(v) for v in values if v is not None]
    return sum(parts) if parts else None
