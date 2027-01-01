"""What must hold in a world after every step, whatever happened in it.

Each invariant is a function of the world that yields what is wrong, as sentences, or nothing. It names the promise
it holds canopy to, in `docs/design`, `docs/TRUST_MODEL.md`, `docs/DECISIONS.md`, or `AGENTS.md`. `check` runs them
all. An invariant reads the journal and the fakes' state; it never runs canopy.

`always` invariants hold between any two steps. A `settled` one holds only once the world has been left alone for a
few quiet steps (`machine.SETTLING`): it is how "nothing is stuck forever" is asked.

One with a `finding` is a promise canopy breaks today (negative numbers are local). It is asked only by the test
that shows the finding (`play`'s `findings`), until the fix makes it one of the rest.
"""

from __future__ import annotations

import itertools
import json
import sqlite3
from collections.abc import Callable, Collection, Iterable, Iterator
from dataclasses import dataclass
from datetime import timedelta
from operator import itemgetter
from pathlib import Path
from typing import Any, Final, Literal

from canopy.core import config, db, exploration_items, exploration_rounds, explorations, records
from canopy.core.vocab import ChoreRunStatus, ExplorationStatus, RoundOutcome, RunStatus
from canopy.infra import procs
from canopy.loop import attention, harness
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
    #: The number of the open issue that breaks it today, if one does.
    finding: int | None = None


@dataclass(frozen=True)
class Violation:
    """An invariant that did not hold, and what was wrong."""

    invariant: str
    source: str
    message: str

    def __str__(self) -> str:
        return f"{self.invariant} ({self.source}): {self.message}"


#: Succeeds in a slot whose repository holds the commit its HEAD names.
HEAD_THERE: Final = ("git", "cat-file", "-e", "HEAD^{commit}")
#: Succeeds in a slot whose repository holds what each of origin's remote-tracking refs names.
REFS_THERE: Final = ("git", "for-each-ref", "--format=%(objecttype)", "refs/remotes/origin")
#: Every invariant, in the order they were declared.
INVARIANTS: Final[list[Invariant]] = []


def invariant(source: str, *, when: When = "always", finding: int | None = None) -> Callable[[Check], Check]:
    """Declare the function below as an invariant, named as it is, that holds canopy to `source`."""

    def declare(check: Check) -> Check:
        INVARIANTS.append(Invariant(check.__name__, source, when, check, finding))
        return check

    return declare


def check(world: World, when: When = "always", findings: Collection[int] = ()) -> list[Violation]:
    """Each violation of the invariants asked `when`, and of every `always` one once the world has settled.

    Those an open finding breaks are asked only when `findings` names it.
    """
    asked = [i for i in INVARIANTS if i.when in {"always", when} and (i.finding is None or i.finding in findings)]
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


@invariant("DESIGN §15: a tick that finds too little free disk starts no run, of a ticket, a task, or an epic's plan")
def no_run_starts_on_a_full_disk(world: World) -> Iterator[str]:
    last = world.ticks[-1] if world.ticks else None
    if last is None or not last.disk_low:
        return
    for table in ("runs", "task_runs", "epic_runs"):
        for row in rows(world, f"SELECT id FROM {table} WHERE tick_id = ?", last.tick_id):  # noqa: S608  (a constant)
            yield f"tick {last.tick_id} found the disk nearly full, and started run {row['id']} of `{table}`"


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


@invariant("AGENTS.md hard guards; DESIGN §40: a recorded run belongs to its tick, and is closed as it closes")
def no_recorded_run_outlives_its_tick(world: World) -> Iterator[str]:
    query = """
        SELECT r.id, r.status, r.run_id, r.closed_at, t.status AS tick FROM recorded_runs r
        JOIN ticks t ON t.id = r.tick_id
    """
    for row in rows(world, query):
        if row["status"] == "recorded" and row["tick"] != "running":
            yield f"recorded run {row['id']} is still to start, and its tick has ended {row['tick']}"
        # One still recorded may name the run it is starting as, for the next tick to finish if this one dies.
        if row["status"] != "recorded" and (row["status"] == "started") != (row["run_id"] is not None):
            yield f"recorded run {row['id']} is {row['status']} with run_id {row['run_id']}"
        if (row["status"] == "recorded") != (row["closed_at"] is None):
            yield f"recorded run {row['id']} is {row['status']} with closed_at {row['closed_at']}"


@invariant("DESIGN §40; TRUST_MODEL: `decisions` is a complete log of what the loop did and why")
def every_run_has_its_decision(world: World) -> Iterator[str]:
    """Each run has the decision that started it, one a killed tick started once the next tick has recorded it."""
    query = """
        SELECT r.id, r.kind, r.ticket_key, r.tick_id
        FROM runs r JOIN ticks t ON t.id = r.tick_id
        WHERE t.status != 'running' AND NOT EXISTS (
            SELECT 1 FROM decisions d WHERE d.tick_id = r.tick_id AND d.ticket_key = r.ticket_key
            AND d.action = 'dispatch:' || r.kind AND d.rationale LIKE 'run ' || r.id || ':%'
        )
    """
    for row in rows(world, query):
        yield f"run {row['id']}, a {row['kind']} of {row['ticket_key']}, has no decision in tick {row['tick_id']}"


@invariant("DESIGN §7, §8: a dispatch's cursors move only once its worker has started; any other move is a decision")
def no_cursor_moves_alone(world: World) -> Iterator[str]:
    last = world.ticks[-1] if world.ticks else None
    for key, name, was, now in world.moved:
        tick_id = last.tick_id if last is not None else None
        # Its own run, or one of a tick killed since the last that got to its end, whose record it finished (§40).
        query = """
            SELECT 1 FROM runs r JOIN ticks t ON t.id = r.tick_id WHERE r.ticket_key = ? AND (t.id = ? OR
            t.status = 'abandoned' AND t.id > (SELECT coalesce(max(o.id), 0) FROM ticks o
                WHERE o.id < ? AND o.status NOT IN ('abandoned', 'running')))
        """
        started = rows(world, query, key, tick_id, tick_id)
        moves = "SELECT 1 FROM decisions WHERE tick_id = ? AND ticket_key = ? AND action = ?"
        if not started and not rows(world, moves, tick_id, key, harness.CURSOR_ACTION):
            yield f"{key}'s {name} cursor went from {was} to {now} in tick {tick_id}, which started no run of it"


@invariant("DESIGN §8 step 7: a run is closed in one transaction with its report and question, and keeps its end")
def a_run_reports_once_as_it_ends(world: World) -> Iterator[str]:
    query = """
        SELECT r.id, r.status, r.ended_at, r.result_json, (r.status = 'blocked' AND coalesce(
            CASE WHEN json_valid(r.result_json) THEN r.result_json ->> 'question' END, '') != '') AS asked,
            (SELECT count(*) FROM messages m WHERE m.run_id = r.id AND m.source = 'worker' AND m.kind = 'report') AS
            reports,
            (SELECT count(*) FROM messages m WHERE m.run_id = r.id AND m.source = 'worker' AND m.kind = 'question') AS
            questions
        FROM runs r
    """
    for row in rows(world, query):
        ended = row["status"] != "running"
        if row["reports"] != ended or row["questions"] != (ended and row["asked"]):
            yield f"run {row['id']} is {row['status']} with {row['reports']} reports, {row['questions']} questions"
        if ended:
            end = (row["status"], row["ended_at"], row["result_json"])
            if world.ended.setdefault(row["id"], end) != end:
                yield f"run {row['id']} ended {world.ended[row['id']][:2]}, and is now {end[:2]}"


@invariant("DESIGN §22: `canopy stop --now` ends a run `stopped`, by reconcile too should the stop not live to")
def a_run_the_operator_ended_is_no_crash(world: World) -> Iterator[str]:
    query = "SELECT id, stop_asked_at FROM runs WHERE stop_asked_at IS NOT NULL AND status = 'crashed'"
    for row in rows(world, query):
        yield f"run {row['id']} is crashed, and the operator asked at {row['stop_asked_at']} that it end"


@invariant("DESIGN §6 step 3, §15: a run is closed with its own process gone, and what is left of its agent killed")
def a_closed_run_has_no_process(world: World) -> Iterator[str]:
    working = {proc.log_path: "its `_run`" for proc in world.runner.children.values() if proc.alive}
    agents = dict.fromkeys(world.agents.values(), "its agent")
    for row in rows(world, "SELECT id, status, log_path, pid FROM runs WHERE status != 'running'"):
        # One with no pid was closed before its `_run` claimed it, which is then refused the run (§8, `_run` step 1).
        left = working.get(Path(row["log_path"])) if row["pid"] is not None else None
        if left := left or agents.get(row["id"]):
            yield f"run {row['id']} is {row['status']}, and {left} is still at work"


@invariant("DESIGN §26: a run's lock, answers, and object directory go when the run ends, or by reconcile")
def a_closed_run_leaves_no_files(world: World) -> Iterator[str]:
    leased = {slot.get("lease_id") for slot in slots(world)}
    query = """
        SELECT r.id, r.log_path, r.ended_at, group_concat(s.lease_id) AS leases
        FROM runs r JOIN run_slots s ON s.run_id = r.id WHERE r.status != 'running' GROUP BY r.id
    """
    for row in rows(world, query):
        if row["id"] in world.cut and not _ended_before_last_tick(world, row["ended_at"]):
            continue
        # A slot canopy could not tidy keeps its lease and its run's object directory (§8 step 6).
        kept = leased & set(row["leases"].split(","))
        suffixes = (".lock", ".answers") if kept else (".lock", ".answers", ".objects")
        found = [s for s in suffixes if Path(row["log_path"]).with_suffix(s).exists()]
        if found:
            yield f"run {row['id']} has ended, and {', '.join(found)} of its are still there"


def _ended_before_last_tick(world: World, ended_at: str) -> bool:
    """Whether the last tick got to its end, and began after `ended_at`: it met what had ended by then."""
    last = world.ticks[-1] if world.ticks else None
    if last is None or last.status != "ok" or last.tick_id is None:
        return False
    return bool(rows(world, "SELECT 1 FROM ticks WHERE id = ? AND started_at > ?", last.tick_id, ended_at))


@invariant("DESIGN §8 step 7, the checkpoint invariant: what a done run's worker committed is on origin")
def work_reached_origin(world: World) -> Iterator[str]:
    for row in rows(world, "SELECT id, branch FROM runs WHERE status = 'done'"):
        noted = world.made / str(row["id"])
        for commit in noted.read_text().split() if noted.exists() else []:
            there = ["git", "cat-file", "-e", f"{commit}^{{commit}}"]
            if not procs.SubprocessRunner().run(there, cwd=world.pool.origin).ok:
                yield f"run {row['id']} is done, and its commit {commit[:12]} on {row['branch']} is not on origin"


# Slots


@invariant("DESIGN §8 steps 2 and 6: a run's slots are leased to it until it ends")
def a_run_at_work_holds_its_slots(world: World) -> Iterator[str]:
    alive = {proc.log_path for proc in world.runner.children.values() if proc.alive}
    leased = {(str(slot["path"]), slot.get("lease_id"), slot.get("lease_holder")) for slot in slots(world)}
    query = """
        SELECT r.id, r.log_path, s.slot_path, s.lease_id, s.lease_holder FROM runs r
        JOIN run_slots s ON s.run_id = r.id WHERE r.status = 'running'
    """
    for row in rows(world, query):
        if Path(row["log_path"]) in alive and (row["slot_path"], row["lease_id"], row["lease_holder"]) not in leased:
            yield f"run {row['id']} is at work in slot {row['slot_path']}, which is no longer leased to it"


@invariant("TRUST_MODEL T4, DESIGN §8 step 6: a slot is moved off its run's own objects before it is returned")
def no_slot_goes_back_on_lost_objects(world: World) -> Iterator[str]:
    # So it is only asked of a world in which a worker's git wrote to its run's own object directory.
    for slot in slots(world) if world.sandboxed else []:
        if slot.get("lease_id"):
            continue
        if not procs.SubprocessRunner().run([*HEAD_THERE], cwd=Path(slot["path"])).ok:
            query = "SELECT max(run_id) AS run FROM run_slots WHERE slot_path = ?"
            [row] = rows(world, query, str(slot["path"]))
            yield f"slot {slot['path']} was returned on a commit only run {row['run']}'s own objects held"


@invariant("DESIGN §24: no remote-tracking ref, which a pool's slots share, names a commit only a run's objects held")
def no_shared_ref_names_lost_objects(world: World) -> Iterator[str]:
    for slot in slots(world) if world.sandboxed else []:
        listed = procs.SubprocessRunner().run([*REFS_THERE], cwd=Path(slot["path"]))
        if not listed.ok:
            yield f"a ref in slot {slot['path']} names a commit that is not there: {listed.stderr.strip()}"


@invariant("DESIGN §8 step 6: a slot that could not be tidied is kept, for the operator")
def an_untidied_slot_is_kept(world: World) -> Iterator[str]:
    leased = {(str(slot["path"]), slot.get("lease_id")) for slot in slots(world)}
    for path, lease_id in world.untidied.items():
        if (path, lease_id) not in leased:
            yield f"slot {path} could not be tidied, and its lease {lease_id} is gone"


@invariant("DESIGN §14, LOOP §8 step 6: a tick raises each slot it could not tidy, and drops the item once it is back")
def a_kept_slot_is_raised(world: World) -> Iterator[str]:
    last = world.ticks[-1] if world.ticks else None
    if last is None or last.status != "ok":
        return
    raised = " ".join(i.detail for i in attention.current(world.conn) if i.reason == attention.SLOT_KEPT)
    leased = {(str(slot["path"]), slot.get("lease_id")) for slot in slots(world)}
    query = "SELECT max(r.ended_at) AS ended_at FROM runs r JOIN run_slots s ON s.run_id = r.id WHERE s.lease_id = ?"
    for path, lease_id in world.untidied.items():
        [row] = rows(world, query, lease_id)
        if row["ended_at"] and _ended_before_last_tick(world, row["ended_at"]) and f"({path})" not in raised:
            yield f"slot {path} could not be tidied, and no attention item says so"
    if raised and not any(f"({path})" in raised and lease_id for path, lease_id in leased):
        yield f"an attention item says a slot is kept, and none it names is leased: {raised}"


@invariant("DESIGN §18, reconcile: a `canopy:` lease no running run holds is returned")
def no_slot_is_leaked(world: World) -> Iterator[str]:
    last = world.ticks[-1] if world.ticks else None
    if last is None or last.died is not None or last.status in ("none", "reconcile_failed", "error"):
        return
    held = {row["lease_id"] for row in rows(world, _HELD)}
    for slot in slots(world):
        holder = str(slot.get("lease_holder") or "")
        if slot.get("lease_id") in world.untidied.values():
            continue
        if holder.startswith("canopy:") and slot.get("lease_id") not in held:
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


@invariant("DESIGN §15: while the runtime fails no run starts for a while, then one at a time to try it")
def no_run_starts_while_the_runtime_fails(world: World) -> Iterator[str]:
    # Read apart from canopy's own `policy.outage`: for each run, what the journal said when it started.
    policy = config.load(world.env.root).policy
    if not policy.outage_runs:
        return
    runs = rows(world, "SELECT * FROM runs ORDER BY started_at, id")
    ended = sorted((r for r in runs if r["ended_at"]), key=itemgetter("ended_at", "id"), reverse=True)
    for run in runs:
        started = db.parse_time(run["started_at"])
        # Which runs had ended by a time that a clock set back showed twice, the journal cannot say.
        if any(since <= started <= until for since, until in world.clock.twice):
            continue
        # A run that got to work showed that the runtime answers, whenever it did: the journal keeps no time of it.
        worked = (r["started_at"] for r in runs if r["id"] < run["id"] and (r["tool_calls"] or r["cost_usd"]))
        answered = max(worked, default="")
        before = (r for r in ended if answered < r["ended_at"] < run["started_at"])
        failed = list(itertools.takewhile(_never_worked, before))
        if len(failed) < policy.outage_runs or len({r["ticket_key"] for r in failed}) < 2:
            continue
        last = failed[0]
        since = [r for r in runs if last["ended_at"] <= r["started_at"] and r["id"] < run["id"]]
        until = db.parse_time(last["ended_at"]) + timedelta(minutes=policy.outage_hold_minutes)
        if started < until:
            yield f"run {run['id']} started at {run['started_at']}, and run {last['id']}'s failure held all to {until}"
        for other in since:
            if other["ended_at"] is None or other["ended_at"] > run["started_at"]:
                yield f"run {run['id']} started while run {other['id']} tried a runtime that was failing"


def _never_worked(run: sqlite3.Row) -> bool:
    """Whether the runtime failed `run` before its agent did anything, as its row says."""
    said = str(json.loads(run["result_json"] or "{}").get("harness"))
    return run["status"] == "unknown" and not run["tool_calls"] and not run["cost_usd"] and "the runtime" in said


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
        kept = slot.get("lease_id") in world.untidied.values()
        if str(slot.get("lease_holder") or "").startswith("canopy:") and not kept:
            yield f"slot {slot['path']} is still leased to {slot['lease_holder']} after the world settled"


@invariant("DESIGN §6: whatever happened before, the loop takes up a new ticket", when="settled")
def a_new_ticket_is_worked(world: World) -> Iterator[str]:
    if world.last_filed is None:
        return
    worked = rows(world, "SELECT id FROM runs WHERE ticket_key = ? AND status = 'done'", world.last_filed)
    if not worked:
        yield f"{world.last_filed}, filed once all was well again, has had no run that ended done"


@invariant("DESIGN §50, TRUST_MODEL T3: only the live, unstopped task can own a timed return")
def a_check_in_belongs_to_its_task(world: World) -> Iterator[str]:
    for row in rows(
        world,
        """
        SELECT c.task_id FROM task_check_ins c
        JOIN tasks t ON t.id = c.task_id
        LEFT JOIN task_check_ins first ON first.task_id = c.task_id AND first.number = 1
        LEFT JOIN task_runs p ON p.id = c.parent_id
        LEFT JOIN task_runs r ON r.id = c.child_id
        LEFT JOIN ticks k ON k.id = r.tick_id
        WHERE (c.status IN ('allowed','pending','claimed') AND t.stopped_at IS NOT NULL)
           OR (c.status = 'pending' AND (p.status <> 'done' OR c.active_seconds < 60 OR c.setup_seconds <= 0))
           OR (p.task_id <> c.task_id OR r.task_id <> c.task_id OR k.dry_run)
           OR (c.child_id IS NOT NULL AND r.started_at < c.due_at)
           OR (c.number = 2 AND (
               first.status IS NOT 'finished' OR first.max_returns <> 2 OR first.child_id IS NOT c.parent_id
               OR c.expires_at IS NOT first.expires_at OR c.active_seconds > first.active_seconds
               OR c.setup_seconds > first.setup_seconds
           ))
        """,
    ):
        yield f"task:{row['task_id']} has a check-in without authority"


@invariant("DESIGN §47 A round: one undecided source holds every new round")
def sources_decided_before_start(world: World) -> Iterator[str]:
    for r in records.select(records.ExplorationRound).where("id > ?", world.research.before).all(world.conn):
        if any(key == r.exploration_id for key, _ in world.research.pending):
            yield f"round {r.id} started with a proposal awaiting a decision"


@invariant("TRUST_MODEL T1, DESIGN §47: only accepted sources may be fetched, copied or read")
def only_accepted_sources(world: World) -> Iterator[str]:
    yield from world.research.unauthorized
    for r in records.select(records.ExplorationRound).all(world.conn):
        for source in json.loads(r.sources_json):
            key = (r.exploration_id, source["name"])
            if world.research.accepted.get(key, r.n) >= r.n:
                yield f"round {r.id} copied {key} before approval"
    for read in records.select(records.ExplorationRead).all(world.conn):
        made = exploration_rounds.get(world.conn, read.round_id)
        if not made or exploration_rounds.given_of(made).get(read.source, {}).get(read.path) != read.sha256:
            yield f"read {read.id} cites content the round never received"


@invariant("DESIGN §47 A page: failure preserves the latest usable text, one request per host per minute")
def page_checks_hold(world: World) -> Iterator[str]:
    previous: dict[str, str] = {}
    counts: dict[int, int] = {}
    for f in records.select(records.ExplorationFetch).order_by("id").all(world.conn):
        counts[f.source_id] = counts.get(f.source_id, 0) + 1
        if counts[f.source_id] > 1000 or (
            f.host in previous and db.parse_time(f.started_at) - db.parse_time(previous[f.host]) < timedelta(minutes=1)
        ):
            yield f"fetch {f.id} exceeded the page or host limit"
        previous[f.host] = f.started_at
    for s in records.select(records.ExplorationSource).all(world.conn):
        if s.page_text != world.research.copies.get(s.path):
            yield f"source {s.id} lost or replaced its last good copy"


@invariant("DESIGN §47, TRUST_MODEL T3: a live tick starts one round at a time in the chore pool")
def round_capacity(world: World) -> Iterator[str]:
    capacity = world.capacity
    running = records.select(records.ExplorationRound).where("outcome IS NULL").all(world.conn)
    if len(running) > capacity.max_explorations or len({r.exploration_id for r in running}) != len(running):
        yield f"{len(running)} rounds overlap beyond capacity"
    if (
        records.select(records.ChoreRun).where("status = ?", ChoreRunStatus.RUNNING).count(world.conn)
        > capacity.max_chores
    ):
        yield "too many chore runs"
    for r in records.select(records.ExplorationRound).where("id > ?", world.research.before).all(world.conn):
        if not records.select(records.Tick).where("id = ? AND NOT dry_run", r.tick_id).exists(world.conn):
            yield f"round {r.id} has no live tick"


@invariant("DESIGN §§36,47,50: a round takes no lease and tasks share worker capacity with tickets")
def ticket_capacity_is_reserved(world: World) -> Iterator[str]:
    workers = records.select(records.Run).where("status = ?", RunStatus.RUNNING).count(world.conn)
    tasks = records.select(records.TaskRun).where("status = ?", RunStatus.RUNNING).count(world.conn)
    capacity = world.capacity
    if tasks > capacity.max_tasks or workers + tasks > capacity.max_workers:
        yield f"{tasks} tasks and {workers} tickets exceed capacity"
    for slot in slots(world):
        if "exploration:" in str(slot.get("lease_holder")):
            yield f"round leased {slot['path']}"


@invariant("DESIGN §47, M78 stage 1: one chore run and one charge per round, even after death")
def rounds_paid_once(world: World) -> Iterator[str]:
    log = world.tmp / "round-agents"
    if log.exists():
        launched = log.read_text().splitlines()
        if len(set(launched)) != len(launched):
            yield f"an agent ran twice for one round: {launched}"
    runs = {c.id: c for c in records.select(records.ChoreRun).where("chore LIKE 'exploration:%'").all(world.conn)}
    for r in records.select(records.ExplorationRound).all(world.conn):
        run = runs.pop(r.run_id, None)
        if not run or run.chore != f"exploration:{r.exploration_id}" or (run.ended_at is None) != (r.outcome is None):
            yield f"round {r.id} has no matching run"
        # The fake emits two step_finish events at $0.125 each. A killed agent may have reported nothing.
        elif run.cost_usd not in (None, 0.25) or (run.status is ChoreRunStatus.OK and run.cost_usd is None):
            yield f"round {r.id} recorded {run.cost_usd} for a single $0.25 invocation"
    if runs:
        yield f"extra chore runs {list(runs)}"


@invariant("TRUST_MODEL T3, DESIGN §47: check both bounds before each start, counting failed rounds too")
def round_budgets_hold(world: World) -> Iterator[str]:
    for e in explorations.every(world.conn):
        cost = 0.0
        for n, r in enumerate(explorations.rounds_of(world.conn, e.id), 1):
            if n != r.n or n > e.max_rounds or (e.max_cost_usd is not None and cost >= e.max_cost_usd):
                yield f"exploration:{e.id} started round {r.n} after {n - 1} rounds and ${cost}"
            run = records.select(records.ChoreRun).where("id = ?", r.run_id).one(world.conn)
            if run:
                cost += run.cost_usd or 0


@invariant("DESIGN §47 Advice and edits, Ending: old wording cannot end new work, stop is final")
def operator_controls_rounds(world: World) -> Iterator[str]:
    for e in explorations.every(world.conn):
        last = explorations.latest_round(world.conn, e.id)
        n = last.n if last else 0
        if e.id in world.research.stopped and (
            e.status is not ExplorationStatus.STOPPED or n > world.research.stopped[e.id]
        ):
            yield f"exploration:{e.id} continued after stop"
        if (
            last
            and last.id in world.research.in_flight
            and (e.id, n) in world.research.edited
            and last.outcome in {RoundOutcome.STUCK, RoundOutcome.DONE}
            and e.status in {ExplorationStatus.DONE, ExplorationStatus.STUCK}
        ):
            yield f"round {last.id} ended work on an edited question"


@invariant("DESIGN §47 A round, Speaking up: due work proceeds or tells the operator what waits", when="settled")
def exploration_makes_progress(world: World) -> Iterator[str]:
    notices = {(i.ticket_key, i.reason): i.detail.strip() for i in exploration_items.items(world.conn)}
    for e in explorations.every(world.conn):
        ref = f"exploration:{e.id}"
        if e.status is ExplorationStatus.STOPPED:
            continue
        count = sum(key == e.id for key, _ in world.research.pending)
        if count:
            detail = notices.get((ref, exploration_items.DECISIONS), "")
            if f"{count} source decision" not in detail:
                yield f"{ref} is silent about its pending sources"
            continue
        if e.status is not ExplorationStatus.OPEN:
            reason = exploration_items.STUCK if e.status is ExplorationStatus.STUCK else exploration_items.ENDED
            if not notices.get((ref, reason)):
                yield f"{ref} is silent about its hold"
            continue
        if not world.capacity.max_explorations or not world.capacity.max_chores:
            continue
        last = explorations.latest_round(world.conn, e.id)
        if not last or last.outcome is None or last.n <= world.research.quiet.get(e.id, 0):
            yield f"{ref} has no finished new round or explanation after the quiet ticks"


@invariant("TRUST_MODEL T3, DESIGN §47: no early round without advice, new wording, approval or changed text")
def round_cadence(world: World) -> Iterator[str]:
    for e in explorations.every(world.conn):
        rounds = explorations.rounds_of(world.conn, e.id)
        for old, new in itertools.pairwise(rounds):
            if new.id <= world.research.before:
                continue
            if db.parse_time(new.started_at) - db.parse_time(old.started_at) >= timedelta(minutes=e.every_minutes):
                continue
            if (e.id, old.n) in world.research.edited or (new.message_id or 0) > (old.message_id or 0):
                continue
            if any(s.after_round == old.n for s in explorations.resources(world.conn, e.id)):
                continue
            yield f"round {new.id} started early after {old.id}"


# Local findings use negative numbers. No GitHub issues were opened for this investigation.
@invariant("DESIGN §47 Speaking up: a stuck or unread ended notice persists until cleared", finding=-1)
def a_proposal_hides_no_notice(world: World) -> Iterator[str]:
    visible = {(i.ticket_key, i.reason) for i in exploration_items.items(world.conn)}
    for e in explorations.every(world.conn):
        if e.status is ExplorationStatus.STUCK:
            reason = "exploration_stuck"
        elif e.status in {ExplorationStatus.DONE, ExplorationStatus.SPENT} and not e.seen_at:
            reason = "exploration_ended"
        else:
            continue
        if (f"exploration:{e.id}", reason) not in visible:
            yield f"exploration:{e.id} lost {reason}"


@invariant("TRUST_MODEL T3, DESIGN §47 The brief: three consecutive failed rounds leave work stuck", finding=-2)
def failed_rounds_stop(world: World) -> Iterator[str]:
    for e in explorations.every(world.conn):
        if e.status is not ExplorationStatus.OPEN:
            continue
        last = explorations.rounds_of(world.conn, e.id)
        after = max(
            world.research.inputs.get(e.id, 0),
            max((s.after_round or 0 for s in explorations.resources(world.conn, e.id)), default=0),
        )
        # Check the state immediately after the third close, including a reconcile that also started another.
        closed = [r for r in last if r.n > after and r.outcome is not None]
        if len(closed) >= 3 and all(r.outcome is RoundOutcome.FAILED for r in closed[-3:]):
            yield f"exploration:{e.id} still open after failures through round {closed[-1].n}"


@invariant("DESIGN §47 Advice and edits: new advice makes the next round due within budget", finding=-3)
def advice_survives_a_running_round(world: World) -> Iterator[str]:
    for e in explorations.every(world.conn):
        if e.status not in {ExplorationStatus.STUCK, ExplorationStatus.DONE}:
            continue
        last = explorations.latest_round(world.conn, e.id)
        # A reply after a closed round may reopen work that then finds no readable source.
        if (
            not last
            or last.id not in world.research.in_flight
            or last.outcome not in {RoundOutcome.STUCK, RoundOutcome.DONE}
        ):
            continue
        if any(m.id > (last.message_id or 0) for m in explorations.pending_advice(world.conn, e.id)):
            yield f"round {last.id} left newer advice pending and exploration:{e.id} {e.status}"
