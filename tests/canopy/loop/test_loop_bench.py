"""The loop's latency over the fakes, with a large queue: `make bench-loop` (issues #2706, #2709, #2710).

A benchmark, not a test of what canopy does: it prints where a tick's time goes and how long one change on one ticket
waits for the run that answers it, so a change to that path shows its numbers before and after. Nothing real is read:
the tracker, GitHub, the pool, and the agents are the fakes, each told to take as long as the issues measured on a live
queue, times a scale that turns their seconds into tens of milliseconds.

One cycle is `canopy loop` (`repeat.run`) in a new workspace, on a clock that runs faster by that scale:

1. The queue is seeded at rest: `tickets` tickets in the tracker's query, `prs` open PRs over `repos` repositories.
   Most tickets need no judgment, a PR green, approved, or still in CI, and the harness decides them; the overseer is
   left `LEFT_SHARE` of them, each with one PR in CI and its others green, or its one PR red.
2. The loop's first tick reads the sources itself and its overseer waits on every ticket it is listed: the tick at
   rest.
3. An event happens on one ticket, the `event`: its PR's check turns red (`check`), a person asks for changes on it
   (`comment`), or its worker's run ends having failed (`run`). A source's event happens `BEFORE_POLL_SECONDS` before
   the loop's next poll is due, so that poll reads it. A run's ticket has no work yet: its first run is at work
   through the tick at rest, and is let go `AFTER_GAP_SECONDS` after the minimum gap, with no poll due near its end.
   With `WHEN=behind`, the event happens as the tick at rest has read the sources instead, so it lands behind a running
   tick, as one event in five did in #2710, and waits out the rest of that tick and what the loop waits after it.
4. The loop goes on as it would: a poll reads the event, or the run's end is seen, the wait ends, and the acting
   tick's overseer, now listed the ticket, asks for its run after `ASKS_AFTER` of its other decisions: a `resume` for
   the check or the review, an `implement` again for the run that failed. The cycle ends once that run has started.

Every time in the table is read from the journal, as `canopy latency` reads them: `ticks`, `connector_runs`,
`overseer_runs`, `recorded_runs` (the ask), `runs` (the spawn), `item_numbers` (the observation), and `decisions`. The
tickets the overseer was left are those its state block listed, in the prompt canopy keeps beside the tick's
transcript. The one time the journal cannot hold is when a source's event happened: the benchmark notes it as it
changes the fake's state. A tick that took a poll's read ran no source, and the journal holds no time between its
reconcile and its derivation, so its steps before the overseer are one figure.

Where the model parts from the issues' queue, besides its scale:

- The overseer's run is fitted to one that asks, 53 s to the ask and 70 s in all with 26 tickets. The tick at rest's
  overseer runs as long, less one ticket, where #2706's mean over every run was 50 s and #2709's 54 s for 21 tickets
  or more.
- The loop polls every `POLL_MINUTES`, which leaves a read of 56 s room, and spaces its ticks `gap` minutes, 1 unless
  `GAP` says otherwise, where the issues' workspace had 1 and 3. By default the event happens near a poll that comes
  after a gap of one minute, so what the gap adds live, the event's wait for a tick's turn, shows with `WHEN=behind`.

What it cannot show is in the table's last lines (`LIMITS`): above all, canopy's own work does not scale, so the
smaller the scale, the more it weighs against the fakes' waits, and it is where the noise between two runs is. At the
default, 0.1, the model's waits are most of an event's path, as they are live, and a before and an after are quoted
there; `SCALE=0.01` is a quick look, a few times faster, in which a change to the model's time is lost in that noise.
The same queue at two scales tells the two apart: what a number grows by is the model's time, and what is left is
canopy's own. That work is also as slow as the machine is busy, so the table prints the machine's load, and the tick at
rest is the control between two runs.

Opt-in with `CANOPY_BENCH_LOOP=1`, since it measures and asserts nothing; `make bench-loop` sets it, and takes
`RUNS` (3), `REPOS` (7), `TICKETS` (45), `PRS` (90), `SCALE` (0.1), `EVENT` (`check`), `WHEN` (`between`), and `GAP`
(1). The tests beside it run one cycle of each event at each moment over a small queue and read the parameters as the
command gives them, so the benchmark cannot rot.
"""

from __future__ import annotations

import contextlib
import json
import os
import statistics
import sys
import time
from dataclasses import dataclass, field, fields, replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Final, Literal, assert_never, get_args
from unittest import mock

import pytest

from canopy.core import config, db, records
from canopy.core.vocab import Decider, NumberedItem, ResumeReason, RunKind, RunStatus
from canopy.loop import connectors, repeat, spawns
from tests.canopy.conftest import bare_origin, map_text, turn_off_auto_maintenance
from tests.canopy.helpers import (
    context,
    decides,
    json_block,
    log_file,
    overseer_answers,
    present,
    titled_workers,
    wait_for_run,
    worker_ran,
)
from tests.canopy.scenario_helpers import Scenario, dispatches, fails
from tests.conftest import HERMETIC_GIT, CanopyEnv, git

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
    from pathlib import Path

    from canopy.core.context import Context
    from canopy.infra import logs
    from tests.canopy.helpers import Called

#: The variable that opts in to the benchmark, and the prefix of those that set its parameters.
SWITCH: Final = "CANOPY_BENCH_LOOP"
PARAMETER_PREFIX: Final = "CANOPY_BENCH_"
#: The parameters given, read as the module is imported: a test's environment holds no `CANOPY_` variable of the
#: shell's (`hermetic_agent_env`).
GIVEN: Final = {name: value for name, value in os.environ.items() if name.startswith(PARAMETER_PREFIX)}

#: What happens on the one ticket: its PR's check fails, a person asks for changes on its PR, or its run ends.
type Event = Literal["check", "comment", "run"]
#: When it happens: between two ticks, or behind the read of the tick at rest, while that tick goes on.
type When = Literal["between", "behind"]

#: What runs the connectors for a tick or a poll, `connectors.run`.
type Reads = Callable[..., connectors.Ran]

#: How long each source's read takes, in seconds, as issue #2706 measured them.
TRACKER_SECONDS: Final = 20.0
VCS_SECONDS: Final = 56.0
#: The overseer's run, in seconds: before its first call, from one ticket's decision to the next, and after its last.
#: With the 26 tickets the issue's overseer decided, the ask comes 53 s into a run of 70 s.
OVERSEER_THINKS_SECONDS: Final = 17.0
OVERSEER_PACE_SECONDS: Final = 1.7
OVERSEER_TAIL_SECONDS: Final = 9.0
#: The share of its other decisions the overseer makes before it asks for the event's run.
ASKS_AFTER: Final = 0.8
#: How long the pool takes to lease a slot, in seconds: what a spawn waited on after the overseer's run in the issue.
LEASE_SECONDS: Final = 13.0
#: The share of the tickets with no event the overseer is left: 25 of 44, so 26 with the event's, as in the issue.
LEFT_SHARE: Final = 25 / 44
#: The loop's pace, in minutes as config takes them: a poll every two leaves the read's 56 s room at any scale.
POLL_MINUTES: Final = 2
#: The poll's interval in a cycle whose event is a run's end, so long that none is under way as the run ends: a run
#: takes a real second to close, which no scale shortens, so its end cannot be placed before or after a poll.
QUIET_POLL_MINUTES: Final = 30
#: How long before the next poll is due a source's event happens, and how long after the minimum gap a run ends.
BEFORE_POLL_SECONDS: Final = 5.0
AFTER_GAP_SECONDS: Final = 5.0
#: How long a cycle may take, in real seconds, before the benchmark gives it up as one canopy never answered.
GIVE_UP_SECONDS: Final = 120.0

#: What the benchmark cannot show, printed under its table.
LIMITS: Final = (
    (
        "canopy's own work (git, the journal, the state block, starting each process) is real time and does not scale: "
        "the smaller the scale, the more it weighs against the fakes' waits, and the more of a difference is noise. "
        "Quote a before and an after at SCALE=0.1, the default; the same queue at two scales tells the two apart"
    ),
    (
        "these are times by the clock on this machine, and whatever else runs on it lengthens them all: take a before "
        "and an after back to back, and hold them to the tick at rest, which a change to an event's path leaves as it "
        "was; where it differs, the machine did"
    ),
    (
        "the fakes take the time they are told: a change to what a real read, model, or pool takes shows only in a "
        "live measurement (docs/MEASUREMENTS.md)"
    ),
    (
        "the event happens at one of two chosen moments, not at any moment as a live one does, and canopy's limits in "
        "whole seconds or minutes (connect.reuse_poll_seconds, connect.max_age_minutes) are not scaled; a run let go "
        "behind a tick takes a moment to end, and may end past it when the tick is short"
    ),
    (
        "the fake overseer decides every ticket it is listed and nothing else: what a prompt has it do, or leave out, "
        "is not here"
    ),
)


#: The rows the harness waits on by itself, which the tickets not left to the overseer take in turn.
HARNESS_ROWS: Final = ("green", "running", "approved")
#: The person who reviews the queue's PRs, a trusted reviewer, so a resume may address what they ask for.
REVIEWER: Final = "alice"
#: The table's rows of a tick, each a label and what reads it from a tick's times.
TICK_ROWS: Final[Sequence[tuple[str, Callable[[Tick], float | None]]]] = (
    ("start to the sources", lambda t: t.to_sources),
    ("  tracker", lambda t: t.tracker),
    ("  vcs", lambda t: t.vcs),
    ("sources, side by side", lambda t: t.sources),
    ("derive, harness, state block", lambda t: t.to_overseer),
    ("start to the overseer, in all", lambda t: t.before_overseer),
    ("overseer", lambda t: t.overseer),
    ("spawn and upkeep", lambda t: t.after_overseer),
    ("the tick", lambda t: t.whole),
    ("tickets left to the overseer", lambda t: t.left),
    ("decisions, the overseer's", lambda t: t.overseer_decisions),
    ("decisions, the harness's", lambda t: t.harness_decisions),
)
#: Its rows of the event, each a label and what reads it from a cycle's times.
EVENT_ROWS: Final[Sequence[tuple[str, Callable[[Cycle], float | None]]]] = (
    ("event to observed", lambda c: c.observed),
    ("event to the acting tick's start", lambda c: c.ticked),
    ("event to ask", lambda c: c.asked),
    ("ask to spawn", lambda c: c.spawned - c.asked),
    ("event to spawn", lambda c: c.spawned),
    ("decisions before the ask", lambda c: c.before_ask),
)


@dataclass(frozen=True)
class Shape:
    """The queue a cycle runs over, the event on it, and how much faster than the issues' queue its clock runs."""

    repos: int = 7
    tickets: int = 45
    prs: int = 90
    #: What a second of the model takes, in real seconds.
    scale: float = 0.1
    event: Event = "check"
    when: When = "between"
    #: `loop.min_gap_minutes`.
    gap: int = 1

    def real(self, seconds: float) -> float:
        """How long `seconds` of the model take.

        Returns:
            Real seconds.
        """
        return seconds * self.scale


@dataclass(frozen=True)
class Tick:
    """Where one tick's time went, in milliseconds, and what it decided."""

    #: From its start to its first source's: gc, reconcile. None in a tick that ran no source, having taken a poll's
    #: read: the journal holds no time between its reconcile and its derivation, so `before_overseer` is all it has.
    to_sources: float | None
    #: Each source's own run; None in a tick that took a poll's read of it.
    tracker: float | None
    vcs: float | None
    #: From the first source's start to the last one's end; None in a tick that ran none.
    sources: float | None
    #: From there to the overseer's start: the derivation, the harness, the state block, and the checks before a run.
    #: None in a tick that ran no source.
    to_overseer: float | None
    #: From its start to the overseer's: the three above, where the tick has them.
    before_overseer: float
    overseer: float
    #: From the overseer's end to the tick's: the spawns left, upkeep.
    after_overseer: float
    whole: float
    #: The tickets its overseer's state block listed.
    left: int
    overseer_decisions: int
    harness_decisions: int


@dataclass(frozen=True)
class Cycle:
    """One cycle's times: the tick at rest, the tick that acted on the event, and the event's own, in milliseconds."""

    rest: Tick
    acting: Tick
    #: From the event to canopy's first observation of it; None for a run's end, which the journal holds itself.
    observed: float | None
    #: From the event to the acting tick's start, to the dispatch recorded, and to the run's start.
    ticked: float
    asked: float
    spawned: float
    #: The decisions the acting tick's overseer made before it asked; None when the harness started the run itself.
    before_ask: int | None
    #: The kind of run that answered it.
    answer: RunKind


@dataclass(frozen=True)
class Bench:
    """What a cycle is built on: the test's workspace, for its config and HOME, and the fakes' state files."""

    env: CanopyEnv
    tmp: Path
    treehouse: Path
    github: Path
    connector: Path
    agent_log: Path


@pytest.fixture
def bench(
    canopy_env: CanopyEnv,
    treehouse_state: Path,
    github_state: Path,
    connector_state: Path,
    agent_log: Path,
    tmp_path: Path,
) -> Iterator[Bench]:
    """The fakes on PATH and a HOME to run cycles under, each in a workspace of its own.

    Yields:
        What `measure` builds a cycle on.
    """
    with mock.patch.dict(os.environ, HERMETIC_GIT):
        yield Bench(canopy_env, tmp_path, treehouse_state, github_state, connector_state, agent_log)


@pytest.mark.parametrize("event", get_args(Event.__value__))
@pytest.mark.parametrize("when", get_args(When.__value__))
def test_a_cycle_over_a_small_queue_is_measured(bench: Bench, event: Event, when: When) -> None:
    """One cycle of each event at each moment, over a queue of a few tickets, gives every number the table prints."""
    shape = Shape(repos=2, tickets=8, prs=12, scale=0.002, event=event, when=when)

    cycle = measure(bench, shape)

    assert cycle.answer is (RunKind.IMPLEMENT if event == "run" else RunKind.RESUME)
    assert (cycle.observed is None) == (event == "run")
    assert 0 <= (cycle.observed or 0) <= cycle.asked <= cycle.spawned
    assert cycle.ticked <= cycle.asked
    # A source's event behind the tick at rest waits for that tick to end. A run let go then takes a real second to end.
    if when == "behind" and event != "run":
        assert cycle.ticked > cycle.rest.whole - cycle.rest.before_overseer
    for tick in (cycle.rest, cycle.acting):
        # Each step is read from two times of the journal: one read from the wrong row comes out below zero.
        steps = (tick.to_sources, tick.sources, tick.to_overseer, tick.before_overseer, tick.overseer)
        assert all(step is None or step >= 0 for step in (*steps, tick.after_overseer, tick.tracker, tick.vcs))
        # A tick has the steps before its overseer one by one where it ran a source, and not one of them where not.
        ran = tick.tracker is not None or tick.vcs is not None
        assert [step is not None for step in steps[:3]] == [ran] * 3
        assert 0 <= tick.left <= shape.tickets
        # The fake overseer records one decision for each ticket it is listed: a count that parts from the other is
        # one the benchmark misread.
        assert tick.overseer_decisions == tick.left
        assert tick.overseer_decisions + tick.harness_decisions > 0
    # The tick at rest reads both sources itself.
    assert cycle.rest.tracker is not None
    assert cycle.rest.vcs is not None
    # The one wait of the model's that is long against a process's start, even at this scale: that it shows says the
    # model's times reach the fakes. What each fake does with the time it is told, `tests/test_fakes.py` holds.
    assert cycle.rest.vcs >= shape.real(VCS_SECONDS) * 1000
    # Where a poll woke the tick, the harness repeated the overseer's wait on every ticket nothing changed on (DESIGN
    # §6), and left it the event's alone. A run's end lets a worker go, which any of them may have waited for: where it
    # lists them, the overseer asks after most of its other decisions, not first.
    if shape.event == "run":
        assert cycle.acting.left == 1 or cycle.before_ask is None or cycle.before_ask > 0
    else:
        assert cycle.acting.left == 1
    printed = table(shape, [cycle])
    assert all(label in printed for label, _ in (*TICK_ROWS, *EVENT_ROWS))


def test_the_parameters_are_read_as_the_command_gives_them() -> None:
    """`make bench-loop RUNS=5 SCALE=0.01 EVENT=run` runs five cycles of that shape, and the rest of the default one."""
    given = {SWITCH: "1", "CANOPY_BENCH_RUNS": "5", "CANOPY_BENCH_SCALE": "0.01", "CANOPY_BENCH_EVENT": "run"}

    assert parameters(given) == (5, Shape(scale=0.01, event="run"))
    assert parameters(given | {"CANOPY_BENCH_REPOS": "2", "CANOPY_BENCH_TICKETS": "8", "CANOPY_BENCH_PRS": "12"}) == (
        5,
        Shape(repos=2, tickets=8, prs=12, scale=0.01, event="run"),
    )
    assert parameters({SWITCH: "1", "CANOPY_BENCH_WHEN": "behind", "CANOPY_BENCH_GAP": "3"}) == (
        3,
        Shape(when="behind", gap=3),
    )
    # A variable make leaves empty is one not given.
    assert parameters({SWITCH: "1", "CANOPY_BENCH_SCALE": ""}) == (3, Shape())


@pytest.mark.skipif(not GIVEN.get(SWITCH), reason=f"the loop's latency benchmark: opt in with {SWITCH}=1")
def test_bench_loop(bench: Bench, capsys: pytest.CaptureFixture[str]) -> None:
    """Print the loop's latency over the fakes: the medians of `RUNS` cycles over the queue the parameters give."""
    runs, shape = parameters(GIVEN)
    before = os.getloadavg()[0]

    cycles = [measure(bench, shape, n) for n in range(runs)]

    with capsys.disabled():
        sys.stdout.write(f"\n{table(shape, cycles, load=(before, os.getloadavg()[0]))}\n")


def parameters(environ: Mapping[str, str]) -> tuple[int, Shape]:
    """Read the benchmark's parameters from `environ`: `CANOPY_BENCH_RUNS`, and a variable for each field of a shape.

    Returns:
        How many cycles to run, 3 unless set, and the shape of each, the issues' queue where a variable is unset.
    """
    given = {name.removeprefix(PARAMETER_PREFIX).lower(): value for name, value in environ.items() if value}
    shape = Shape()
    for part in fields(Shape):
        if part.name in given:
            kind = type(getattr(shape, part.name))
            shape = replace(shape, **{part.name: kind(given[part.name])})
    assert shape.event in get_args(Event.__value__), f"EVENT is one of {get_args(Event.__value__)}"
    assert shape.when in get_args(When.__value__), f"WHEN is one of {get_args(When.__value__)}"
    assert shape.gap >= 1, "GAP is at least 1, as the config's is"
    assert shape.tickets >= 2, "TICKETS is at least 2: the event's ticket and one more"
    assert shape.repos >= 1, "REPOS is at least 1"
    assert shape.scale > 0, "SCALE is more than 0"
    return int(given.get("runs", 3)), shape


def measure(bench: Bench, shape: Shape, n: int = 0) -> Cycle:
    """Run the loop in a new workspace of `shape`, cycle `n`'s, until the event's run has started.

    Returns:
        The cycle's times, read from its journal.
    """
    queue = _seeded(bench, shape, bench.tmp / f"cycle-{n}")
    with contextlib.chdir(queue.env.root), contextlib.ExitStack() as stack:
        ending = _at_work(stack, queue) if shape.event == "run" else None
        newest = records.select(records.Run).order_by("id DESC").all(queue.conn)[0]
        watch = _Watch(queue, ending, stack, tick=newest.tick_id, run=newest.id)
        ctx = context(queue.env)
        console, printed = log_file()
        stack.enter_context(_overseer(queue))
        # The tick looks for a run asked for once a second (`spawns.POLL_SECONDS`): a second of the model, here.
        stack.enter_context(mock.patch.object(spawns, "POLL_SECONDS", shape.real(spawns.POLL_SECONDS)))
        stack.enter_context(
            mock.patch.object(connectors, "run", autospec=True, side_effect=watch.reads(connectors.run)),
        )
        repeat.run(
            ctx,
            dry_run=False,
            interval_minutes=None,
            max_ticks=None,
            console=console,
            stop=watch.stop,
            sleep=watch.sleep,
            clock=lambda: time.monotonic() / shape.scale,
        )
        assert watch.answer is not None, f"no run answered the {shape.event}: {watch.why}\n{printed.getvalue()[-4000:]}"
        # The run is detached: it ends before the workspace is left, so no process outlives the cycle.
        wait_for_run(queue.conn, watch.answer)
        return _read(queue, watch, ending)


def table(shape: Shape, cycles: Sequence[Cycle], load: tuple[float, float] | None = None) -> str:
    """The benchmark's table: the medians of `cycles`, each of `shape`, with the model's times and what it cannot show.

    Args:
        shape: The queue and the event of every cycle.
        cycles: What each cycle measured.
        load: The machine's load average over the minute before the cycles began and over their last, to print.

    Returns:
        The lines to print.
    """

    def ms(seconds: float) -> str:
        return f"{shape.real(seconds) * 1000:.0f}"

    fakes = (
        f"the fakes wait: tracker {ms(TRACKER_SECONDS)}, vcs {ms(VCS_SECONDS)}, a slot's lease {ms(LEASE_SECONDS)}, "
        f"the overseer {ms(OVERSEER_THINKS_SECONDS)} + {ms(OVERSEER_PACE_SECONDS)} a ticket + "
        f"{ms(OVERSEER_TAIL_SECONDS)}, asking after {ASKS_AFTER:.0%} of them"
    )
    polls = QUIET_POLL_MINUTES if shape.event == "run" else POLL_MINUTES
    loop = (
        f"the loop: a poll every {ms(polls * 60)}, ticks {ms(shape.gap * 60)} apart at least, a look for an ask "
        f"every {ms(spawns.POLL_SECONDS)}"
    )
    moment = "behind a tick" if shape.when == "behind" else "between ticks"
    lines = [
        "canopy loop latency over the fakes",
        f"queue: {shape.repos} repositories, {shape.tickets} tickets, {shape.prs} PRs; event: {shape.event}, {moment}",
        f"medians of {len(cycles)} runs, in ms; scale {shape.scale:g}: a second of the model is {ms(1)} ms",
        fakes,
        loop,
    ]
    if load is not None:
        machine = (
            f"the machine: {os.cpu_count()} cores, its load {load[0]:.1f} over the minute before this began and "
            f"{load[1]:.1f} over its last; the benchmark alone makes that about 1.5, and past it every time here is "
            "longer for what else ran"
        )
        lines.append(machine)
    lines += ["", f"{'one tick, by step':<34}{'at rest':>10}{'acting':>10}"]
    lines += [
        f"{label:<34}{_median(read(c.rest) for c in cycles):>10}{_median(read(c.acting) for c in cycles):>10}"
        for label, read in TICK_ROWS
    ]
    to = "one run's end, to the next run" if shape.event == "run" else f"one {shape.event}, to its run"
    lines += ["", f"{to:<34}{'median':>10}{'least':>10}{'most':>10}"]
    lines += [
        f"{label:<34}{_median(read(c) for c in cycles):>10}{_of(min, (read(c) for c in cycles)):>10}"
        f"{_of(max, (read(c) for c in cycles)):>10}"
        for label, read in EVENT_ROWS
    ]
    lines += [
        "",
        "At rest: the loop's first tick, which reads the sources itself, its overseer waiting on every ticket.",
    ]
    acting = (
        "Acting: the tick that asked for the event's run. Where it took a poll's read it ran no source, and the "
        "journal holds no time between its reconcile and its derivation: its steps before the overseer are one figure."
    )
    lines += [acting]
    lines += ["What this cannot show:", *(f"- {limit}" for limit in LIMITS)]
    return "\n".join(lines)


@dataclass(frozen=True)
class _Queue:
    """A workspace seeded with a queue at rest, and the one ticket the event happens on."""

    shape: Shape
    env: CanopyEnv
    bench: Bench
    conn: sqlite3.Connection
    #: Every ticket's key, the event's first.
    keys: Sequence[str]
    #: The event's ticket, the repository its one unit is in, and its PR.
    key: str
    repo: str
    pr: str

    @property
    def gates(self) -> Path:
        """Where a run held at work looks for the file that lets it go on: the cycle's own, as its run ids are."""
        return self.env.root.parent / "gates"


def _seeded(bench: Bench, shape: Shape, root: Path) -> _Queue:
    """Make a workspace of `shape` under `root`, its queue at rest in the journal and in the fakes.

    The event's ticket has one PR, green, on a branch its repository's origin holds, so a run can continue it; where
    the event is its run's end, it has no work yet, and `_at_work` starts its first run. Every other ticket has its
    share of the PRs left, in repositories of its own, and a run that opened them.
    """
    names = [f"repo-{n}" for n in range(1, shape.repos + 1)]
    workspace = root / "acme"
    workspace.mkdir(parents=True)
    origins = {name: bare_origin(root / "origins" / f"{name}.git", root) for name in names}
    pools: dict[str, object] = {}
    for name, origin in origins.items():
        clone = workspace / "repos" / name
        git("clone", "--quiet", str(origin), str(clone), cwd=root)
        turn_off_auto_maintenance(clone)
        slots = []
        # The event's repository has a second slot: the run that ends may keep its own when the next one starts.
        for slot_name in ("1", "2") if name == names[0] else ("1",):
            slot = workspace / ".treehouse" / f"{name}-fake" / slot_name / name
            slot.parent.mkdir(parents=True)
            git("clone", "--quiet", str(origin), str(slot), cwd=root)
            git("checkout", "--quiet", "--detach", cwd=slot)
            slots.append({"name": slot_name, "path": str(slot), "status": "available"})
        pools[str(clone)] = {"slots": slots}
    (workspace / config.WORKSPACE_FILE_NAME).write_text(map_text(*((name, str(o)) for name, o in origins.items())))
    bench.treehouse.write_text(json.dumps({"pools": pools, "get_sleep": shape.real(LEASE_SECONDS)}))
    env = replace(
        bench.env,
        root=workspace,
        repo=workspace / "repos" / names[0],
        shared_file=workspace / config.WORKSPACE_FILE_NAME,
    )
    if "--title={title}" not in env.user_file.read_text():
        titled_workers(env)
    env.configure(
        env.user_file,
        {
            "capacity": {"max_workers": 8},
            "connect": {"every_minutes": QUIET_POLL_MINUTES if shape.event == "run" else POLL_MINUTES},
            "trust": {"trusted_reviewers": [REVIEWER]},
            "loop": {"min_gap_minutes": shape.gap},
        },
    )
    env.state_dir.mkdir(mode=0o700)  # as canopy creates it; anything wider is refused
    conn = env.journal()
    keys = [f"PROJ-{n}" for n in range(1, shape.tickets + 1)]
    key, repo = keys[0], names[0]
    pr = _pr_url(repo, 1)
    prs: dict[str, dict[str, Any]] = {}
    if shape.event != "run":
        git("branch", _branch(key), "main", cwd=origins[repo])
        prs[pr] = _pr("green", 1)
        _ticket(conn, workspace, key, {repo: pr})
    for i, (other, count) in enumerate(zip(keys[1:], _shares(shape, len(prs)), strict=True), start=1):
        left = int(i * LEFT_SHARE) > int((i - 1) * LEFT_SHARE)
        units = {
            names[(i + j) % len(names)]: _pr_url(names[(i + j) % len(names)], len(prs) + j + 1) for j in range(count)
        }
        for j, url in enumerate(units.values()):
            # Left to the overseer: one PR in CI and the others green, two rows, or its one PR red. The harness's: every
            # PR in the same row, one of the three it waits on.
            state = (("running" if j == 0 else "green") if count > 1 else "red") if left else HARNESS_ROWS[i % 3]
            prs[url] = _pr(state, len(prs) + 1)
        _ticket(conn, workspace, other, units)
    # The branch a run is to continue is observed in its repository; a ticket with no work yet has none.
    branches = {} if shape.event == "run" else {repo: {_branch(key): "abc1234"}}
    github = {"prs": prs, "sleep": shape.real(VCS_SECONDS), "branches": branches}
    bench.github.write_text(json.dumps(github))
    bench.connector.write_text(json.dumps({"jira": {"query": keys, "sleep": shape.real(TRACKER_SECONDS)}}))
    return _Queue(shape, env, bench, conn, keys, key, repo, pr)


def _shares(shape: Shape, taken: int) -> list[int]:
    """How many PRs each ticket but the event's has: all but `taken`, shared evenly, one at least, one a repository."""
    others = shape.tickets - 1
    each, more = divmod(max(shape.prs - taken, others), others)
    return [min(shape.repos, each + (i < more)) for i in range(others)]


def _ticket(conn: sqlite3.Connection, workspace: Path, key: str, units: Mapping[str, str]) -> None:
    """Record `key` as a ticket whose first run ended done, having opened a PR in each repository of `units`."""
    db.touch_ticket(conn, key, str(workspace))
    records.update(records.Ticket).set(branch=_branch(key)).where("key = ?", key).run(conn)
    for repo, url in units.items():
        records.insert(records.TicketUnit, ticket_key=key, repo=repo, branch=_branch(key), pr_url=url).run(conn)
    worker_ran(conn, RunKind.IMPLEMENT, db.now(), key=key, status=RunStatus.DONE, prs=units)


def _branch(key: str) -> str:
    """The branch `key`'s first implement names."""
    return f"agent/{key}-work"


def _pr_url(repo: str, number: int) -> str:
    """The URL of PR `number` in `repo`."""
    return f"https://github.com/acme/{repo}/pull/{number}"


def _pr(state: str, number: int) -> dict[str, Any]:
    """What the fake GitHub holds of an open PR in `state`: its check, and a person's approval of one approved."""
    if state == "approved":
        approval = {"item": "review", "id": 9000 + number, "author": REVIEWER, "state": "approved", "body": ""}
        return {"checks": [_check("success")], "reviews": [approval | {"time": "2026-10-18T10:00:00Z"}]}
    if state == "running":
        return {"checks": [{"name": "unit-tests", "status": "in_progress", "run_id": 1}]}
    return {"checks": [_check("failure" if state == "red" else "success")]}


def _check(conclusion: str, run_id: int = 1) -> dict[str, object]:
    """A completed run of the PR's one check."""
    return {"name": "unit-tests", "status": "completed", "conclusion": conclusion, "run_id": run_id}


def _at_work(stack: contextlib.ExitStack, queue: _Queue) -> int:
    """Start a run of the event's ticket and hold its worker at work, to fail once it is let go.

    Returns:
        The run's id.
    """
    scenario = Scenario(queue.env, queue.conn, queue.bench.agent_log, queue.gates)
    stack.callback(scenario.close)
    working = scenario.starts(dispatches(queue.key, RunKind.IMPLEMENT, repo=queue.repo), worker=fails())
    # The dispatch read the sources as a poll does. Two minutes on, the loop's first tick reads them itself, as it
    # does in a cycle of a source's event, where nothing read them before it.
    scenario.time_passes(minutes=2)
    return working.id


@dataclass
class _Watch:
    """A cycle's moments: the loop's sleep and its reads of the sources, where the event happens and is answered."""

    queue: _Queue
    #: The run at work whose end is the event, for a `run`; None for a source's event.
    ending: int | None
    #: What the cycle leaves as it ends, a script the event has the overseer play among it.
    stack: contextlib.ExitStack
    #: The newest tick and run as the loop starts: the loop's own are those after them.
    tick: int
    run: int
    stop: repeat.Stop = field(default_factory=repeat.Stop)
    began: float = field(default_factory=time.monotonic)
    #: When the event is to happen; None until the tick at rest has ended.
    due: datetime | None = None
    #: Whether the overseer's script names the review of a `comment` by its number.
    named: bool = False
    #: When a source's event happened, as the journal writes a time; for a `run`, when its worker was let go.
    happened: str | None = None
    #: The run that answered the event, once it has started.
    answer: int | None = None
    #: Why the cycle ended with no answer.
    why: str = ""

    def sleep(self, seconds: float) -> None:
        """Sleep `seconds` of the model, then make the event if it is due, or stop the loop if it is answered."""
        time.sleep(self.queue.shape.real(seconds))
        conn, key = self.queue.conn, self.queue.key
        if time.monotonic() - self.began > GIVE_UP_SECONDS:
            self.why, self.stop.requested = f"nothing in {GIVE_UP_SECONDS:.0f} s", True
        elif self.happened is None:
            self.due = self.due or _due(self.queue, self.tick)
            if self.due is not None and datetime.now(UTC) >= self.due:
                self.happened = _happens(self.queue, self.ending)
        elif started := records.select(records.Run).where("id > ? AND ticket_key = ?", self.run, key).one(conn):
            self.answer, self.stop.requested = started.id, True
        elif refused := (
            records.select(records.Decision)
            .where("tick_id > ? AND ticket_key = ? AND action LIKE 'refused:%'", self.tick, key)
            .all(conn)
        ):
            self.why, self.stop.requested = f"canopy refused it: {refused[0].action}, {refused[0].rationale}", True

    def reads(self, run: Reads) -> Reads:
        """The connectors' `run`, a tick's or a poll's, and after it what the read lets this cycle do.

        An event `behind` the tick at rest happens then. And a resume for a review carries its cursor at the review, a
        journal number (DESIGN §35), which an overseer reads from its state block and the fake does not: so the script
        is made again here with the number the read gave the review, before any overseer is shown it.

        Returns:
            What stands in for `run`.
        """

        def reading(ctx: Context, tick_id: int | None, log: logs.TickAdapter, *, dry_run: bool) -> connectors.Ran:
            ran = run(ctx, tick_id, log, dry_run=dry_run)
            queue = self.queue
            if self.happened is None and queue.shape.when == "behind":
                self.happened = _happens(queue, self.ending)
            elif not self.named and (number := _review_number(queue)) is not None:
                self.named = True
                self.stack.enter_context(_overseer(queue, review=number))
            return ran

        return reading


def _review_number(queue: _Queue) -> int | None:
    """The journal number of the review a `comment` leaves on the event's PR, the only one on it, once it is read."""
    numbered = records.select(records.ItemNumber).where("subject = ? AND kind = ?", queue.pr, NumberedItem.REVIEW)
    review = numbered.one(queue.conn)
    return None if review is None else review.number


def _due(queue: _Queue, before: int) -> datetime | None:
    """When the event is to happen: a while after the tick at rest ended, the first after tick `before`, by its kind.

    Returns:
        The moment, or None while that tick has not ended.
    """
    rest = records.select(records.Tick).where("id > ? AND ended_at IS NOT NULL", before).order_by("id").all(queue.conn)
    if not rest:
        return None
    after = (
        queue.shape.gap * 60 + AFTER_GAP_SECONDS
        if queue.shape.event == "run"
        else POLL_MINUTES * 60 - BEFORE_POLL_SECONDS
    )
    return db.parse_time(present(rest[0].ended_at)) + timedelta(seconds=queue.shape.real(after))


def _happens(queue: _Queue, ending: int | None) -> str:
    """Make the event: change what the fake GitHub holds of the ticket's PR, or let the ticket's worker end its run.

    Returns:
        When, as the journal writes a time.
    """
    if ending is not None:
        (queue.gates / f"{ending}.open").touch()
        return db.now()
    state = json.loads(queue.bench.github.read_text())
    if queue.shape.event == "check":
        state["prs"][queue.pr]["checks"] = [_check("failure", run_id=2)]
    else:
        wrote = db.now()
        asked = {"item": "review", "id": 1, "author": REVIEWER, "state": "changes_requested", "time": wrote}
        state["prs"][queue.pr]["reviews"] = [asked | {"body": "no"}]
    replaced = queue.bench.github.with_suffix(".new")
    replaced.write_text(json.dumps(state))
    # The event happens as the fake's state is replaced: what made it ready is none of its wait.
    at = db.now()
    replaced.replace(queue.bench.github)
    return at


def _overseer(queue: _Queue, review: int | None = None) -> contextlib.AbstractContextManager[None]:
    """The fake overseer of a cycle: it waits on every ticket it is listed, and asks for the event's run when listed it.

    It decides the tickets in the order of their keys, the event's after `ASKS_AFTER` of the others, at the model's
    pace: the fewer it is listed, the sooner it asks and the sooner it ends. `review` is the journal number of the
    review a `comment`'s run addresses.
    """
    shape, others = queue.shape, queue.keys[1:]
    match shape.event:
        case "check":
            answer = dispatches(queue.key, RunKind.RESUME, repo=queue.repo, reasons=[ResumeReason.CI])
        case "comment":
            cursors = {} if review is None else {"review": str(review)}
            answer = dispatches(
                queue.key,
                RunKind.RESUME,
                repo=queue.repo,
                reasons=[ResumeReason.REVIEW],
                cursors=cursors,
            )
        case "run":
            answer = dispatches(queue.key, RunKind.IMPLEMENT, repo=queue.repo)
        case _:
            assert_never(shape.event)
    before = round(ASKS_AFTER * len(others))
    listed: dict[str, list[Called]] = {key: [decides(key)] for key in others[:before]}
    listed[queue.key] = [answer]
    listed |= {key: [decides(key)] for key in others[before:]}
    return overseer_answers(
        listed,
        thinks=shape.real(OVERSEER_THINKS_SECONDS),
        pace=shape.real(OVERSEER_PACE_SECONDS),
        sleep=shape.real(OVERSEER_TAIL_SECONDS),
    )


def _read(queue: _Queue, watch: _Watch, ending: int | None) -> Cycle:
    """Read a cycle's times from its journal, once the run that answered the event has started."""
    conn = queue.conn
    run = present(db.get_run(conn, present(watch.answer)))
    rest = records.select(records.Tick).where("id > ?", watch.tick).order_by("id").all(conn)[0]
    event = present(db.get_run(conn, ending)).ended_at if ending is not None else watch.happened
    since = _since(present(event))
    asks = records.select(records.RecordedRun).where("run_id = ? AND kind = 'dispatch'", run.id).all(conn)
    # A run the harness starts itself records no ask: its decision is the dispatch recorded.
    decided = (
        records.select(records.Decision)
        .where("tick_id = ? AND ticket_key = ? AND action LIKE 'dispatch:%'", run.tick_id, queue.key)
        .order_by("id")
        .all(conn)
    )
    asked = asks[0].recorded_at if asks else decided[0].created_at
    # By their times, not their order in the journal: a dispatch's own decision is recorded as its run starts.
    theirs = [d.created_at for d in db.decisions_for_tick(conn, run.tick_id) if d.decider is Decider.OVERSEER]
    seen = records.select(records.ItemNumber).where("subject = ? AND numbered_at >= ?", queue.pr, event).all(conn)
    return Cycle(
        rest=_tick(queue, rest.id),
        acting=_tick(queue, run.tick_id),
        observed=None if ending is not None else since(min(item.numbered_at for item in seen)),
        ticked=since(present(db.get_tick(conn, run.tick_id)).started_at),
        asked=since(asked),
        spawned=since(run.started_at),
        before_ask=sum(made < asked for made in theirs) if asks else None,
        answer=run.kind,
    )


def _tick(queue: _Queue, tick_id: int) -> Tick:
    """Where tick `tick_id`'s time went, from its row, its sources' and overseer's runs, and its decisions."""
    conn = queue.conn
    tick = present(db.get_tick(conn, tick_id))
    since = _since(tick.started_at)
    sources = records.select(records.ConnectorRun).where("tick_id = ?", tick_id).all(conn)
    overseers = records.select(records.OverseerRun).where("tick_id = ?", tick_id).order_by("id").all(conn)
    whole = since(present(tick.ended_at))
    # A tick that took a poll's read ran no source. The one time its row holds before its overseer's, its read of the
    # journal, is written after its derivation, so nothing parts its reconcile from what follows.
    first = min((since(s.started_at) for s in sources), default=None)
    last = max((since(s.ended_at) for s in sources), default=None)
    # A tick with no overseer's run is the harness's alone: what follows its sources is all before its end.
    began = since(overseers[0].started_at) if overseers else whole
    ended = since(present(overseers[-1].ended_at)) if overseers else whole
    took = {str(s.kind): since(s.ended_at) - since(s.started_at) for s in sources}
    made = db.decisions_for_tick(conn, tick_id)
    prompt = queue.env.state_dir / "ticks" / f"{tick_id}.prompt"
    return Tick(
        to_sources=first,
        tracker=took.get("tracker"),
        vcs=took.get("vcs"),
        sources=None if first is None or last is None else last - first,
        to_overseer=None if last is None else began - last,
        before_overseer=began,
        overseer=ended - began,
        after_overseer=whole - ended,
        whole=whole,
        left=len(json_block(prompt.read_text())["tickets"]) if prompt.is_file() else 0,
        overseer_decisions=sum(d.decider is Decider.OVERSEER for d in made),
        harness_decisions=sum(d.decider is Decider.HARNESS for d in made),
    )


def _since(start: str) -> Callable[[str], float]:
    """What gives the milliseconds from `start` to a later time, both as the journal writes them."""
    began = db.parse_time(start)
    return lambda stamp: (db.parse_time(stamp) - began) / timedelta(milliseconds=1)


def _median(values: Iterable[float | None]) -> str:
    """The median of `values` that are there, to the millisecond or the whole count; a dash when none is."""
    return _of(statistics.median, values)


def _of(pick: Callable[[list[float]], float], values: Iterable[float | None]) -> str:
    """What `pick` takes of `values` that are there, to the millisecond or the whole count; a dash when none is."""
    there = [value for value in values if value is not None]
    return f"{pick(there):.0f}" if there else "-"
