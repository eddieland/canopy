"""What must hold in a world after every step, whatever happened in it.

Each invariant is a function of the world that yields what is wrong, as sentences, or nothing. It names the promise
it holds canopy to, in `docs/design`, `docs/TRUST_MODEL.md`, `docs/DECISIONS.md`, or `AGENTS.md`. `check` runs them
all. An invariant reads the journal and the fakes' state; it never runs canopy.

`always` invariants hold between any two steps. A `settled` one holds only once the world has been left alone for a
few quiet steps (`machine.settle`): it is how "nothing is stuck forever" is asked.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, Literal

from canopy.core import config
from tests.soak.world import World

#: When an invariant is asked: after every step, or once the world has settled.
type When = Literal["always", "settled"]
type Check = Callable[[World], Iterable[str]]


@dataclass(frozen=True)
class Invariant:
    """One promise, and how to see it broken."""

    name: str
    #: Where canopy makes the promise.
    source: str
    when: When
    check: Check


@dataclass(frozen=True)
class Violation:
    """An invariant that did not hold, and what was wrong."""

    invariant: str
    source: str
    message: str

    def __str__(self) -> str:
        return f"{self.invariant} ({self.source}): {self.message}"


#: Every invariant, in the order they were declared.
INVARIANTS: Final[list[Invariant]] = []


def invariant(source: str, *, when: When = "always") -> Callable[[Check], Check]:
    """Declare the function below as an invariant, named as it is, that holds canopy to `source`."""

    def declare(check: Check) -> Check:
        INVARIANTS.append(Invariant(check.__name__, source, when, check))
        return check

    return declare


def check(world: World, when: When = "always") -> list[Violation]:
    """Each violation of the invariants asked `when`, and of every `always` one once the world has settled."""
    asked = [i for i in INVARIANTS if i.when in {"always", when}]
    return [Violation(i.name, i.source, message) for i in asked for message in i.check(world)]


def rows(world: World, query: str, *parameters: object) -> list[sqlite3.Row]:
    """The rows `query` reads from the world's journal."""
    found: list[sqlite3.Row] = world.conn.execute(query, parameters).fetchall()
    return found


def slots(world: World) -> list[dict[str, Any]]:
    """Each slot of the fake treehouse's pools, as its state file holds it."""
    state: dict[str, Any] = json.loads((world.tmp / "treehouse.json").read_text())
    pools: Iterator[dict[str, Any]] = iter(state.get("pools", {}).values())
    return [slot for pool in pools for slot in pool.get("slots", [])]


# The loop


@invariant("DESIGN §6: a tick a dead process left running is closed `abandoned` by the next")
def no_tick_is_left_running(world: World) -> Iterator[str]:
    # Each that died since a tick last got to its end, with none after it to close it: a paused loop runs none.
    died: set[int | None] = set()
    for ticked in reversed(world.ticks):
        if ticked.died is None and ticked.status != "none":
            break
        died.add(ticked.tick_id)
    for row in rows(world, "SELECT id FROM ticks WHERE status = 'running' ORDER BY id"):
        if row["id"] not in died:
            yield f"tick {row['id']} is still running, and no tick is"


@invariant("DESIGN §6: a tick that raised is a bug; it closes `error`")
def no_tick_raises(world: World) -> Iterator[str]:
    last = world.ticks[-1] if world.ticks else None
    if last is not None and last.status == "error":
        yield f"tick {last.tick_id} ended error: {last.summary}"


@invariant("DESIGN §37: a step of canopy's that raises is a bug, though the tick logs it and goes on")
def nothing_is_swallowed(world: World) -> Iterator[str]:
    for line in world.raised():
        last = str(line["exc"]).strip().splitlines()[-1]
        yield f"tick {line.get('tick_id')} logged {line['msg']!r} and went on: {last}\n{line['exc']}"


@invariant("DESIGN §6: a tick that is not paused, with no other running, runs")
def every_tick_runs(world: World) -> Iterator[str]:
    last = world.ticks[-1] if world.ticks else None
    if last is None or last.status != "none" or last.died is not None:
        return
    if "paused" not in last.summary:
        yield f"step {world.steps} ran no tick: {last.summary or 'it said nothing'}"


# Runs


@invariant("AGENTS.md hard guards: one worker per ticket")
def one_worker_per_ticket(world: World) -> Iterator[str]:
    query = (
        "SELECT ticket_key, group_concat(id) AS runs FROM runs WHERE status = 'running' GROUP BY 1 HAVING count(*) > 1"
    )
    for row in rows(world, query):
        yield f"{row['ticket_key']} has runs {row['runs']} running at once"


@invariant("AGENTS.md hard guards: capacity limits (capacity.max_workers)")
def capacity_holds(world: World) -> Iterator[str]:
    [[running]] = rows(world, "SELECT count(*) FROM runs WHERE status = 'running'")
    if running > world.settings.max_workers:
        yield f"{running} worker runs are running, and capacity.max_workers is {world.settings.max_workers}"


@invariant("DESIGN §6 step 3: a run whose own process is gone is closed by the next tick's reconcile")
def no_run_outlives_its_process(world: World) -> Iterator[str]:
    last = world.ticks[-1] if world.ticks else None
    # Only a tick that got through reconcile has closed them.
    if last is None or last.died is not None or last.status in ("none", "reconcile_failed", "error"):
        return
    # By its log, not its pid: a tick killed between a spawn and its write leaves a live run with no pid recorded.
    alive = {proc.log_path for proc in world.runner.children.values() if proc.alive}
    for row in rows(world, "SELECT id, log_path, tick_id FROM runs WHERE status = 'running' ORDER BY id"):
        # One the tick itself just started may have been killed since, after the tick's reconcile.
        if row["tick_id"] != last.tick_id and Path(row["log_path"]) not in alive:
            yield f"run {row['id']} is running in the journal, and the process that logs to {row['log_path']} is gone"


@invariant("journal: a run's row is closed whole, and an open one has ended nowhere")
def run_rows_are_whole(world: World) -> Iterator[str]:
    for row in rows(world, "SELECT id, status, ended_at FROM runs"):
        if (row["status"] == "running") != (row["ended_at"] is None):
            yield f"run {row['id']} is {row['status']} with ended_at {row['ended_at']}"


# Slots


@invariant("DESIGN §18, reconcile: a `canopy:` lease no running run holds is returned")
def no_slot_is_leaked(world: World) -> Iterator[str]:
    last = world.ticks[-1] if world.ticks else None
    if last is None or last.died is not None or last.status in ("none", "reconcile_failed", "error"):
        return
    held = {row["lease_id"] for row in rows(world, _HELD)}
    for slot in slots(world):
        holder = str(slot.get("lease_holder") or "")
        if holder.startswith("canopy:") and slot.get("lease_id") not in held:
            # A run that ended after the tick's reconcile returns its own slot; one that died leaves it one tick.
            if _ended_since(world, str(slot["path"]), last.tick_id):
                continue
            yield f"slot {slot['path']} is leased to {holder} ({slot.get('lease_id')}), and no running run holds it"


@invariant("DESIGN §18: leases held at once are different slots")
def no_slot_is_held_twice(world: World) -> Iterator[str]:
    query = f"SELECT slot_path, count(*) AS n FROM ({_HELD}) GROUP BY 1 HAVING n > 1"  # noqa: S608  (a constant)
    for row in rows(world, query):
        yield f"slot {row['slot_path']} is held by {row['n']} running runs"


#: The slot and lease of every run the journal holds as running, whatever its kind.
_HELD: Final = """
    SELECT s.slot_path, s.lease_id FROM run_slots s JOIN runs r ON r.id = s.run_id WHERE r.status = 'running'
    UNION ALL SELECT slot_path, lease_id FROM review_runs WHERE status = 'running' AND slot_path IS NOT NULL
    UNION ALL SELECT slot_path, lease_id FROM task_runs WHERE status = 'running'
"""


def _ended_since(world: World, slot_path: str, tick_id: int | None) -> bool:
    """Whether a run in `slot_path` was started by tick `tick_id` or stopped being alive after its reconcile."""
    query = (
        "SELECT r.id, r.status, r.tick_id, r.pid FROM run_slots s JOIN runs r ON r.id = s.run_id WHERE s.slot_path = ?"
    )
    found = rows(world, f"{query} ORDER BY r.id DESC LIMIT 1", slot_path)
    return bool(found) and found[0]["tick_id"] == tick_id


# Guards


@invariant("AGENTS.md hard guards: attempt limits (policy.max_implement_attempts, max_resume_attempts; D030)")
def attempt_limits_hold(world: World) -> Iterator[str]:
    # Counted apart from canopy's own `policy.attempts`: from the runs and grants as they lie in the journal.
    policy = config.load(world.env.root).policy
    limits = {"implement": policy.max_implement_attempts, "resume": policy.max_resume_attempts}
    query = """
        SELECT r.ticket_key, s.repo, r.kind, count(DISTINCT r.id) AS n,
            (SELECT coalesce(sum(g.runs), 0) FROM attempt_grants g
             WHERE g.ticket_key = r.ticket_key AND g.repo = s.repo AND g.kind = r.kind) AS granted
        FROM runs r JOIN run_slots s ON s.run_id = r.id GROUP BY 1, 2, 3
    """
    for row in rows(world, query):
        limit = limits.get(row["kind"])
        if limit is not None and row["n"] > limit + row["granted"]:
            allowed = f"the limit is {limit}, with {row['granted']} granted"
            yield f"{row['ticket_key']} in {row['repo']} has had {row['n']} {row['kind']} runs, and {allowed}"


# The journal


@invariant("AGENTS.md: SQLite with foreign keys on; the journal is always consistent")
def the_journal_is_consistent(world: World) -> Iterator[str]:
    for row in rows(world, "PRAGMA foreign_key_check"):
        yield f"a row of {row[0]} (rowid {row[1]}) refers to a row of {row[2]} that is not there"
    if world.steps % 25 == 0:
        [[said]] = rows(world, "PRAGMA integrity_check")
        if said != "ok":
            yield f"integrity_check says {said}"


# What must hold once the world has settled


@invariant("DESIGN §6: left alone, the loop comes to rest", when="settled")
def nothing_runs_once_settled(world: World) -> Iterator[str]:
    for row in rows(world, "SELECT id, ticket_key FROM runs WHERE status = 'running'"):
        yield f"run {row['id']} of {row['ticket_key']} is still running after the world settled"
    for slot in slots(world):
        if str(slot.get("lease_holder") or "").startswith("canopy:"):
            yield f"slot {slot['path']} is still leased to {slot['lease_holder']} after the world settled"


@invariant("DESIGN §6: whatever happened before, the loop takes up a new ticket", when="settled")
def a_new_ticket_is_worked(world: World) -> Iterator[str]:
    if world.last_filed is None:
        return
    worked = rows(world, "SELECT id FROM runs WHERE ticket_key = ? AND status = 'done'", world.last_filed)
    if not worked:
        yield f"{world.last_filed}, filed once all was well again, has had no run that ended done"
