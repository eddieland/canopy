"""Reconcile (DESIGN §6 step 3): close runs whose process is gone and return leases no running run holds.

In a workspace, every repository with a clone has its own pool, and each is read and cleaned up in turn. A joint run
holds a slot in several pools, and all of them are returned, and its desk removed, when its process is gone
(DESIGN §18). A one-off task's run is closed as a worker's is, and its slot returned (DESIGN §36), and so is an
epic's plan run, its slots returned and its desk removed (§43). A run of any of the three whose close was cut short,
its row closed but not all it held let go, is finished first.

While treehouse makes the pools, reconcile also classifies each idle treehouse slot with canopy's own pool's checks and
logs a `pool_shadow_mismatch` line wherever the two disagree twice in a row (ROADMAP M45, stage 2). The shadow changes
nothing.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal, assert_never

from canopy.core import cards, conversation, db, dead_runs, definitions, pool, pools, records, workspace
from canopy.core.vocab import PoolKind, RunStatus
from canopy.infra import cwds, lock, logs, procs
from canopy.runs import desks, dispatch, ended_slots, epic_runs, task_run, task_starts, tasks, tidy

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence
    from collections.abc import Set as AbstractSet

    from canopy.core.context import Context
    from canopy.core.workspace import Workspace

#: The note a ticket's run ended by the operator's `canopy stop --now` is closed with, by the stop or, should the stop
#: not live to close it, by reconcile.
STOP_NOTE: Final = "the operator stopped the ticket with `canopy stop --now`"
#: The row that names a slot a worker's, a plan's, or a task's run leased.
type _RunSlot = records.RunSlot | records.EpicRunSlot | records.TaskRun


@dataclass(frozen=True)
class Capacity:
    """How many workers may run, and how many are running."""

    max_workers: int
    running: int

    @property
    def available(self) -> int:
        """Workers that may still start."""
        return max(0, self.max_workers - self.running)


@dataclass(frozen=True)
class Reconciled:
    """What reconcile leaves: the capacity, and each cloned repository's leased slots, by repository name."""

    capacity: Capacity
    leased: Mapping[str, Sequence[pools.Slot]] = field(default_factory=dict[str, list[pools.Slot]])
    #: Each repository's slots an ended run still leases because canopy could not tidy or return them, by its name: they
    #: wait on the operator, so the tick raises `slot_kept` for each repository here (DESIGN §14).
    kept: Mapping[str, Sequence[pools.Slot]] = field(default_factory=dict[str, list[pools.Slot]])


def run(ctx: Context, log: logs.TickAdapter) -> Reconciled:
    """Close runs whose process is gone and return canopy leases no running run holds, except a slot canopy cannot tidy.

    A repository in the map with no clone has no pool to read; the tick raises `repo_missing` for it instead.

    Returns:
        The capacity left, and each cloned repository's slots still leased, for the state block.

    Raises:
        pools.PoolError: the configured backend's pool could not be read, or the slot of a ticket's run closed here
            could not be returned. The tick stops.
    """
    ws = ctx.workspace
    found: list[tuple[str, pools.Pool, Sequence[pools.Slot]]] = []
    for repo in ws.repos:
        if repo.cloned:
            ours = ctx.pool(repo.name)
            found.append((repo.name, ours, ours.status()))
    if ctx.config.pools.backend is PoolKind.TREEHOUSE:
        ours_by_repo = {name: ours for name, ours, _ in found}
        shadow(ctx.runner, ws, log, {n: slots for n, _, slots in found}, lambda name: ours_by_repo[name].status())
    found += _other_pools(ctx, log)
    returned = _close_dead_runs(ctx, log) | _close_dead_task_runs(ctx, log) | _close_dead_epic_runs(ctx, log)
    # Before the stale leases go back: a task's report is still in its slot.
    _finish_closed_runs(ctx, log)
    running = db.running_runs(ctx.conn, "runs")
    running_slots = db.all_run_slots(ctx.conn, [r.id for r in running])
    held = {s.lease_id for slots in running_slots.values() for s in slots}
    # A running review holds a slot too (DESIGN §21); its own reconcile returns it if its `_review` is gone.
    reviews = db.running_runs(ctx.conn, "review_runs")
    held |= {r.lease_id for r in reviews if r.lease_id}
    # So does a task's run (DESIGN §36).
    task_runs = tasks.running(ctx.conn)
    held |= {r.lease_id for r in task_runs}
    # And an epic's plan run, one per repository it names (DESIGN §43).
    plan_runs = epic_runs.running(ctx.conn)
    held |= {s.lease_id for r in plan_runs for s in epic_runs.slots_of(ctx.conn, r.id)}
    leased: dict[str, list[pools.Slot]] = {}
    kept: dict[str, list[pools.Slot]] = {}
    for name, pool_, slots in found:
        still, untidied = _return_stale(ctx, log, name, pool_, slots, held=held, returned=returned)
        leased.setdefault(name, []).extend(still)
        if untidied:
            kept.setdefault(name, []).extend(untidied)
    in_use = {r.ticket_key for r in running} | {epic_runs.desk_key(r.epic_id) for r in plan_runs}
    for desk in desks.prune(ws.root, in_use):
        log.warning("desk with no running run; removed", extra={"desk": str(desk)})
    # Every kind of run loads a snapshot, and OpenCode 2 reads its agent from it again while the run goes on, so a
    # live run of any kind keeps every snapshot. A chore whose `_chore` is gone, closed after this, holds one tick more.
    if not any(db.running_runs(ctx.conn, table) for table in db.RUN_TABLES):
        _prune_definitions(ctx, log)
    busy = len(running) + len(reviews) + len(task_runs) + len(plan_runs)
    capacity = Capacity(max_workers=ctx.config.capacity.max_workers, running=busy)
    log.info("reconciled", extra={"running": capacity.running, "available": capacity.available})
    return Reconciled(capacity, leased, kept)


def shadow(
    runner: procs.Runner,
    ws: Workspace,
    log: logs.TickAdapter,
    slots: Mapping[str, Sequence[pools.Slot]],
    reread: Callable[[str], Sequence[pools.Slot]],
) -> int:
    """Classify each unleased treehouse slot with canopy's own checks, and log each one where they disagree.

    `slots` is what treehouse said of each cloned repository's pool, by repository name, and `reread` asks it again
    about one. The two never read a slot at the same moment, so a process that comes or goes between them looks like a
    disagreement (MEASUREMENTS "2026-12-22: M45, the shadow's mismatches"). So a pool with one is read again by both,
    one right after the other, and only a slot they still disagree about is a mismatch; one they now agree about is
    logged `pool_shadow_settled`. Each line names the processes either found. Nothing is changed, and a check that
    fails is logged, never raised: the shadow must not stop a tick (ROADMAP M45, stage 2).

    Returns:
        How many slots it logged a mismatch for.
    """
    mismatches = 0
    # One read of the process table for every slot: on macOS each read is a full `lsof`.
    processes = _processes(runner)
    for name, found in slots.items():
        repo = ws.repo(name)
        if repo is None:
            continue
        first = _disagreements(runner, repo.path, found, processes)
        if not first:
            continue
        try:
            second = _disagreements(runner, repo.path, reread(name), _processes(runner))
        except pools.PoolError as e:
            # With no second read, nothing says the first was a race, so each disagreement of it stands.
            log.warning("pool_shadow_unread", extra={"repo": name, "error": str(e)})
            second = first
        for path, said in second.items():
            mismatches += 1
            log.warning("pool_shadow_mismatch", extra={"repo": name, "slot": str(path), **said})
        for path, said in first.items():
            if path not in second:
                log.info("pool_shadow_settled", extra={"repo": name, "slot": str(path), **said})
    return mismatches


def _processes(runner: procs.Runner) -> cwds.Table | None:
    try:
        return cwds.table(runner)
    except cwds.CwdError:
        return None


def _disagreements(
    runner: procs.Runner,
    clone: Path,
    found: Iterable[pools.Slot],
    processes: cwds.Table | None,
) -> dict[Path, dict[str, object]]:
    """The unleased slots of `clone`'s pool that canopy's checks, over `processes`, call other than treehouse does.

    Returns:
        By the slot's path, what each calls it and the processes each found in it, as a log line's fields.
    """
    differ: dict[Path, dict[str, object]] = {}
    for slot in found:
        if slot.lease_holder or slot.lease_id:
            continue
        inside = processes.inside(slot.path) if processes is not None else []
        try:
            ours = pool.UNVERIFIED if processes is None else pool.classify(runner, clone, slot.path, found=inside)
        except OSError as e:
            ours = f"error: {e}"
        if ours != slot.status:
            differ[slot.path] = {
                "treehouse": slot.status,
                "canopy": ours,
                "treehouse_processes": [f"{p.name} ({p.pid})" for p in slot.processes],
                "canopy_processes": [f"{p.name} ({p.pid})" for p in inside],
            }
    return differ


def _finish_closed_runs(ctx: Context, log: logs.TickAdapter) -> None:
    """Let go of what a closed run left beside its log, where the process that closed it died first (DESIGN §15, §26).

    A slot such a run still leases is left to `_return_stale`, which tidies it and removes the run's objects with it. A
    run whose slot was kept for the operator is not among these: its close was not cut short.
    """
    tables: tuple[tuple[Literal["runs", "task_runs", "epic_runs"], str], ...] = (
        ("runs", dispatch.RUNS_DIR),
        ("task_runs", task_starts.RUNS_DIR),
        ("epic_runs", epic_runs.RUNS_DIR),
    )
    for table, logs_dir in tables:
        for run in dead_runs.unfinished(ctx.conn, table, (ctx.state_dir / logs_dir).glob("*.lock")):
            _finish(ctx, run, _slots_of(ctx, table, run.id), log, {"table": table, "run_id": run.id})


def _slots_of(ctx: Context, table: Literal["runs", "task_runs", "epic_runs"], run_id: int) -> Sequence[_RunSlot]:
    match table:
        case "runs":
            return db.run_slots(ctx.conn, run_id)
        case "task_runs":
            run = tasks.get_run(ctx.conn, run_id)
            return [run] if run is not None else []
        case "epic_runs":
            return epic_runs.slots_of(ctx.conn, run_id)
        case _:
            assert_never(table)


def _finish(
    ctx: Context,
    run: dead_runs.Unfinished,
    slots: Sequence[_RunSlot],
    log: logs.TickAdapter,
    fields: Mapping[str, object],
) -> None:
    """Finish closing `run`, which leased `slots`: remove what lies beside its log, its lifelock's file last.

    Its objects go only once every slot went back to its pool: until then a slot may need them, and for one the pool no
    longer lists they stay, as it may hold the only commits that name them. A task's report is kept from a slot only
    while the run's own lease holds it, since the slot may be another run's now. Slots are leased under the dispatch
    lock, so it is held throughout. What cannot be read or removed is logged and left for the next tick.
    """
    log_path = Path(run.log_path)
    with lock.hold(ctx.dispatch_lock_path, wait=True):
        try:
            listed = [(s, ctx.pool_of(s.pool, s.repo).status()) for s in slots]
            held = [s for s, there in listed if any(s.lease_id == p.lease_id for p in there)]
            # A worker's and a task's run keep one beside their log.
            cards.remove_answers(log_path.with_suffix(".answers"))
            for slot in held:
                if isinstance(slot, records.TaskRun):
                    if slot.report_sha256 is None:
                        task_run.keep_report(ctx, slot, log)
                    task_run.drop_report(slot, log)
            back = all(pools.gone_back(there, Path(s.slot_path), s.lease_id) for s, there in listed)
            ended = ended_slots.find(ctx, slots[0].lease_id) if slots and back else None
            if ended is not None:
                ended_slots.remove_objects(ctx, ended, log)
        except (pools.PoolError, OSError) as e:
            log.exception("closed run not finished", extra={**fields, "error": str(e)})
            return
        procs.drop_lifelock(log_path)
    log.warning(
        "finished closing a run whose close was cut short",
        extra={**fields, "still_leased": [s.slot_path for s in held], "slots_back": back},
    )


def _close_dead_runs(ctx: Context, log: logs.TickAdapter) -> set[str]:
    """Mark running runs whose `_run` is gone `crashed`, or `stopped` if a stop killed them, and return their slots.

    Returns:
        The lease ids returned, or kept for the operator.
    """
    returned: set[str] = set()
    for run in dead_runs.find(ctx.conn, "runs"):
        if run.stop_asked_at is not None:
            returned |= end_run(ctx, run, RunStatus.STOPPED, STOP_NOTE, log)
        else:
            returned |= end_run(ctx, run, RunStatus.CRASHED, "the worker process is gone", log)
    return returned


def _close_dead_task_runs(ctx: Context, log: logs.TickAdapter) -> set[str]:
    """Mark running task runs whose `_task` is gone `crashed`, or `stopped` if a stop killed them (DESIGN §36).

    Returns:
        The lease ids returned, or kept for the operator.
    """
    returned: set[str] = set()
    for row in dead_runs.find(ctx.conn, "task_runs"):
        run = tasks.get_run(ctx.conn, row.id)
        if run is not None and run.stop_asked_at is not None:
            returned |= task_run.end(ctx, run, RunStatus.STOPPED, task_run.STOP_NOTE, log)
        elif run is not None:
            returned |= task_run.end(ctx, run, RunStatus.CRASHED, "the task's process is gone", log)
    return returned


def _close_dead_epic_runs(ctx: Context, log: logs.TickAdapter) -> set[str]:
    """Mark running epic plan runs whose process is gone `crashed`, or `stopped` if a stop killed them (DESIGN §43).

    Returns:
        The lease ids returned, or kept for the operator.
    """
    returned: set[str] = set()
    for row in dead_runs.find(ctx.conn, "epic_runs"):
        run = epic_runs.get_run(ctx.conn, row.id)
        if run is not None and run.stop_asked_at is not None:
            returned |= epic_runs.end(ctx, run, RunStatus.STOPPED, epic_runs.STOP_NOTE, log)
        elif run is not None:
            returned |= epic_runs.end(ctx, run, RunStatus.CRASHED, "the plan run's process is gone", log)
    return returned


def end_run(ctx: Context, run: db.ShownRun, status: RunStatus, note: str, log: logs.TickAdapter) -> set[str]:
    """Close a run whose `_run` is gone, or was killed, as `status`: stop its worker, tidy and return its slots.

    Its desk and its object directory are removed too. Reconcile closes a crashed run this way, and `canopy stop --now`
    a stopped one (DESIGN §22). Each slot is tidied as `_run` would have (DESIGN §8): its `.git` file checked against
    what `_run` recorded, and the slot moved off the run's own objects. One that cannot be tidied is not returned, and
    the object directory is kept. A close cut short after the row closed is finished by the next tick's reconcile.

    Returns:
        The lease ids it dealt with, returned or kept, which reconcile then leaves alone.

    Raises:
        pools.PoolError: a slot could not be returned.
    """
    returned: set[str] = set()
    slots = db.run_slots(ctx.conn, run.id)
    fields = {
        "run_id": run.id,
        "ticket": run.ticket_key,
        "pid": run.pid,
        "slots": [s.slot_path for s in slots],
        "repos": [s.repo for s in slots],
    }
    # `_run` is gone, but a worker it started may not be. Stop it before its slots go back to their pools.
    dead_runs.kill_agent("runs", run, log, fields)
    # A tick returns an ended run's slots, and leases them to others, under the same lock, so none of them changes hands
    # between the close and the last return. One its own process had returned already may be another run's now.
    with lock.hold(ctx.dispatch_lock_path, wait=True):
        dead_runs.kill_started_since(ctx.conn, "runs", run, log, fields)
        if not conversation.close_run(ctx.conn, ctx.config, run, status, json.dumps({"harness": note})):
            # A stop, a tick, or its own `_run` closed it first, and lets go of the rest.
            return returned
        outcomes: list[str] = []
        cards.remove_answers(cards.answers_dir(ctx.state_dir, str(run.id)))
        objects = tidy.objects_dir(dispatch.runs_dir(ctx), run.id)
        tidied = True
        # Again: a `_run` that started while this waited for the lock recorded each slot's `.git` file since.
        slots = db.run_slots(ctx.conn, run.id)
        for slot in slots:
            where = {**fields, "slot": slot.slot_path, "repo": slot.repo}
            link = slot.git_link
            pool_ = ctx.pool_of(slot.pool, slot.repo)
            if pools.held_by_another(pool_, Path(slot.slot_path), slot.lease_id):
                tidy.restore_git_file(Path(slot.slot_path), bytes(link) if link is not None else None, log, where)
                tidied = tidied and not tidy.keep_objects(objects, log, where)
                returned.add(slot.lease_id)
                outcomes.append("another's now")
                continue
            if not tidy.tidy(
                ctx.runner,
                Path(slot.slot_path),
                link=bytes(link) if link is not None else None,
                base=str(slot.base_branch),
                objects=objects,
                log=log,
                fields=where,
            ):
                tidied = False
                returned.add(slot.lease_id)  # kept for the operator: not returned as a stale lease either
                outcomes.append("kept")
                continue
            outcome = pool_.return_slot(
                Path(slot.slot_path),
                lease_id=slot.lease_id,
                lease_holder=slot.lease_holder,
            )
            returned.add(slot.lease_id)
            outcomes.append(outcome.value)
        if tidied:
            tidy.remove_objects(objects, log)
        if dispatch.in_desk(run.kind, slots):
            desks.remove(desks.path(ctx.workspace.root, run.ticket_key))
    # Last, so `_finish_closed_runs` finds a run whose close was cut short here.
    procs.drop_lifelock(Path(run.log_path))
    log.warning("run closed without its `_run`", extra={**fields, "status": status, "note": note, "returned": outcomes})
    return returned


def _return_stale(
    ctx: Context,
    log: logs.TickAdapter,
    name: str,
    pool_: pools.Pool,
    slots: Sequence[pools.Slot],
    *,
    held: AbstractSet[str],
    returned: AbstractSet[str],
) -> tuple[list[pools.Slot], list[pools.Slot]]:
    """Return repository `name`'s canopy leases in `pool_` that no running run holds.

    One a run that has ended took is tidied first, and stays leased while it cannot be, for the operator (DESIGN §8
    step 6). Slots are leased under the dispatch lock, so it is held while a lease is confirmed, tidied, and returned.

    `returned` holds the leases of the runs reconcile just closed, each returned, or still leased as one that could not
    be.

    Returns:
        The slots still leased, and those of them canopy could not tidy or return.
    """
    leased: list[pools.Slot] = []
    kept: list[pools.Slot] = []
    closed = [s for s in slots if s.lease_id and s.lease_id in returned]
    if closed:
        now = {s.lease_id for s in pool_.status()}
        kept += [s for s in closed if s.lease_id in now]
        leased += kept
    for slot in slots:
        if not slot.lease_id or slot.lease_id in returned:
            continue
        if slot.canopy_key is None or slot.lease_id in held:
            leased.append(slot)
            continue
        with lock.hold(ctx.dispatch_lock_path, wait=True):
            ended = ended_slots.find(ctx, slot.lease_id)
            if ended is not None:
                # `slots` was read before the runs were: the run may have returned it since, and another leased it.
                if not pools.holds(pool_, slot.lease_id):
                    continue
                if not ended_slots.tidied(ctx, ended, log):
                    leased.append(slot)
                    kept.append(slot)
                    continue
            outcome = _give_back(pool_, slot, name, log)
            if ended is not None:
                ended_slots.remove_objects(ctx, ended, log)
            if outcome is not pools.ReturnOutcome.RETURNED and pools.holds(pool_, slot.lease_id):
                leased.append(slot)
                kept.append(slot)
        log.warning(
            "canopy lease with no running worker; returned",
            extra={
                "slot": str(slot.path),
                "repo": name,
                "lease_holder": slot.lease_holder,
                "lease_id": slot.lease_id,
                "returned": outcome.value,
            },
        )
    return leased, kept


def _give_back(pool_: pools.Pool, slot: pools.Slot, name: str, log: logs.TickAdapter) -> pools.ReturnOutcome:
    """Return `slot`, which nothing holds, to repository `name`'s pool; one that cannot be is logged, never raised.

    The pool itself was read, so only this slot is wrong, and no other repository, nor the rest of this one's slots,
    waits for it: the next tick tries it again.

    Returns:
        What the pool said, `FAILED` for a slot it could not put back.
    """
    try:
        return pool_.return_slot(slot.path, lease_id=slot.lease_id, lease_holder=slot.lease_holder)
    except pools.PoolError as e:
        failed = {"slot": str(slot.path), "repo": name, "lease_id": slot.lease_id, "error": str(e)}
        log.error("canopy lease with no running worker was not returned; slot kept", extra=failed)  # noqa: TRY400
        return pools.ReturnOutcome.FAILED


def _other_pools(ctx: Context, log: logs.TickAdapter) -> list[tuple[str, pools.Pool, Sequence[pools.Slot]]]:
    """Read the pools of the backend `pools.backend` does not name, where the workspace has any (DESIGN §18).

    After a switch, their leases still go back to them: a run's when it ends, and one no run holds here. canopy's are
    read whenever `pools/` holds one, treehouse's whenever `.treehouse/` exists. Either that cannot be read is logged
    rather than stopping the tick: only the pools `pools.backend` names are the tick's to stop for.

    Returns:
        Each repository's name, its pool of the other backend, and that pool's slots.
    """
    ws = ctx.workspace
    found: list[tuple[str, pools.Pool, Sequence[pools.Slot]]] = []
    match ctx.config.pools.backend:
        case PoolKind.TREEHOUSE:
            for repo in ws.repos:
                if not (ws.root / pool.POOLS_DIR / repo.name).is_dir():
                    continue
                other = ctx.pool_of(PoolKind.CANOPY, repo.name)
                try:
                    found.append((repo.name, other, other.status()))
                except pools.PoolError as e:
                    log.warning("canopy pool not read", extra={"repo": repo.name, "error": str(e)})
        case PoolKind.CANOPY:
            if not (ws.root / workspace.POOLS_DIR).is_dir():
                return found
            for repo in ws.repos:
                if not repo.cloned:
                    continue
                other = ctx.pool_of(PoolKind.TREEHOUSE, repo.name)
                try:
                    found.append((repo.name, other, other.status()))
                except pools.PoolError as e:
                    log.warning("treehouse pool not read", extra={"repo": repo.name, "error": str(e)})
        case unknown:
            assert_never(unknown)
    return found


def _prune_definitions(ctx: Context, log: logs.TickAdapter) -> None:
    try:
        current = definitions.ensure(ctx.state_dir, ctx.config)
    except definitions.DefinitionsError as e:
        # The overseer's run refuses it too and fails the tick with this message.
        log.error("definitions snapshot not usable", extra={"error": str(e)})  # noqa: TRY400
        return
    for removed in definitions.prune(ctx.state_dir, current):
        log.info("removed an old definitions snapshot", extra={"path": str(removed)})
