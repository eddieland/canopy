"""A slot an ended run still leases, tidied before anything returns it (DESIGN §8 step 6, §15).

A run tidies its slot before it returns it, so one still leased to a run that has ended is a slot the run could not
tidy, or could not return, or one whose end was cut short. A return runs git in the slot, which may name a git directory
the worker made or objects only the run's object directory holds. So reconcile, before it returns a lease no running run
holds, and `canopy workspace release`, before it does the same for the operator, tidy the slot again from what the
journal recorded of it, and leave it leased, its run's objects kept, while that fails.

Only a worker's, a task's, and an epic's plan run have a slot to tidy: a reviewer's, and a lease no run was recorded
for, have none.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from canopy.core import db, hostgit, pools, records
from canopy.core.vocab import RunStatus
from canopy.runs import dispatch, epic_runs, task_starts, tidy

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from canopy.core.context import Context
    from canopy.core.vocab import PoolKind
    from canopy.infra import logs


@dataclass(frozen=True)
class Lease:
    """A lease a run took, with the pool it took it from and the slot it holds."""

    pool: PoolKind
    repo: str
    lease_id: str
    path: Path
    #: What the slot's `.git` file held when the run started; None when the run never read it.
    link: bytes | None


@dataclass(frozen=True)
class EndedSlot:
    """A slot leased to a run that has ended, with what tidying it needs."""

    path: Path
    #: What its `.git` file held when the run started; None when the run never read it.
    link: bytes | None
    base: str
    #: The run's object directory, which every slot of the run shares.
    objects: Path
    #: The lease that holds it.
    lease_id: str
    #: The leases of every slot of the run, this one's too.
    leases: Sequence[Lease]
    #: The run and the slot, for the log.
    fields: Mapping[str, object]


def find(ctx: Context, lease_id: str) -> EndedSlot | None:
    """Return the slot lease `lease_id` holds, if a run that has ended took it.

    Returns:
        The slot, or None when the run is still running, or no run that tidies its slot took the lease.
    """
    if slot := records.select(records.RunSlot).where("lease_id = ?", lease_id).one(ctx.conn):
        run = db.get_run(ctx.conn, slot.run_id)
        if run is None or run.status is RunStatus.RUNNING:
            return None
        objects = tidy.objects_dir(dispatch.runs_dir(ctx), run.id)
        return _of(slot, objects, db.run_slots(ctx.conn, run.id), {"run_id": run.id, "ticket": run.ticket_key})
    if planned := records.select(records.EpicRunSlot).where("lease_id = ?", lease_id).one(ctx.conn):
        plan_run = epic_runs.get_run(ctx.conn, planned.run_id)
        if plan_run is None or plan_run.status is RunStatus.RUNNING:
            return None
        objects = epic_runs.objects_dir(Path(plan_run.log_path))
        return _of(planned, objects, epic_runs.slots_of(ctx.conn, plan_run.id), {"epic_run_id": plan_run.id})
    task_run = records.select(records.TaskRun).where("lease_id = ?", lease_id).one(ctx.conn)
    if task_run is None or task_run.status is RunStatus.RUNNING:
        return None
    objects = task_starts.objects_dir(Path(task_run.log_path))
    return _of(task_run, objects, [task_run], {"task_run_id": task_run.id, "task": task_run.task_id})


def untidied(ctx: Context, lease_id: str) -> bool:
    """Whether lease `lease_id` holds a slot its run ended without tidying, for a note to the operator.

    A run's object directory goes once each of its slots is tidied, so one still there says so, and no git runs.

    Returns:
        True if so; False for a lease `find` finds no slot for.
    """
    slot = find(ctx, lease_id) if lease_id else None
    return slot is not None and slot.objects.is_dir()


def tidied(ctx: Context, slot: EndedSlot, log: logs.TickAdapter) -> bool:
    """Tidy `slot` as its run would have, or find that nothing is left of it to tidy.

    Nothing is left once the slot's directory is gone, as when the operator gives it up. One whose parent is gone too is
    kept: the pool may be on a volume that is not mounted now. git's own directory for a slot that is gone may still
    name the run's objects, which would fail a `git gc` once they are removed, so it goes too. The caller holds the
    dispatch lock, under which slots are leased, and has found the lease still holding the slot.

    Returns:
        Whether it may be returned. If not, the log says why, and the slot is left leased.
    """
    if not slot.path.exists():
        if not slot.path.parent.is_dir():
            log.error("slot and the directory that holds it are not there; slot kept", extra={**slot.fields})
            return False
        if slot.link is not None and tidy.used(slot.objects):
            try:
                hostgit.forget_gone(slot.path, slot.link)
            except OSError as e:
                failed = {**slot.fields, "error": str(e)}
                log.error("git's directory for a slot that is gone was not removed; slot kept", extra=failed)  # noqa: TRY400
                return False
        return True
    return tidy.tidy(
        ctx.runner,
        slot.path,
        link=slot.link,
        base=slot.base,
        objects=slot.objects,
        log=log,
        fields=slot.fields,
    )


def remove_objects(ctx: Context, slot: EndedSlot, log: logs.TickAdapter) -> None:
    """Remove the object directory of the run that held `slot`, tidied and returned, unless another slot needs it.

    A joint run's other slot that is still leased to it may name the objects, and so may one whose pool cannot be read,
    a slot of the run that is another's now, which nothing says was tidied first, and a worktree the operator moved out
    of the pool, which may be all that names the run's commits.
    """
    for lease in slot.leases:
        try:
            slots = ctx.pool_of(lease.pool, lease.repo).status()
        except pools.PoolError as e:
            log.warning("run's object directory kept", extra={**slot.fields, "repo": lease.repo, "error": str(e)})
            return
        if lease.lease_id != slot.lease_id and any(s.lease_id == lease.lease_id for s in slots):
            return
        another = pools.leased_to_another(slots, lease.path, lease.lease_id)
        if another and tidy.keep_objects(slot.objects, log, slot.fields):
            return
        moved = hostgit.named_by_git_dir(lease.path, lease.link) if lease.link is not None else None
        # A slot of the pool there is not this one moved, but one made since, given the name of its git directory.
        known = {lease.path.resolve(), *(s.path.resolve() for s in slots)}
        # `Path.exists` raises for a name too long, which whoever wrote the `gitdir` could give.
        there = moved is not None and os.path.exists(moved)  # noqa: PTH110
        if moved is not None and there and moved.resolve() not in known and tidy.used(slot.objects):
            kept = {**slot.fields, "moved_to": str(moved), "objects": str(slot.objects)}
            log.warning("run's object directory kept for a slot moved out of its pool", extra=kept)
            return
    tidy.remove_objects(slot.objects, log)


def _of(
    slot: records.RunSlot | records.EpicRunSlot | records.TaskRun,
    objects: Path,
    all_slots: Sequence[records.RunSlot | records.EpicRunSlot | records.TaskRun],
    run: Mapping[str, object],
) -> EndedSlot:
    return EndedSlot(
        path=Path(slot.slot_path),
        link=slot.git_link,
        base=str(slot.base_branch),
        objects=objects,
        lease_id=slot.lease_id,
        leases=[Lease(s.pool, str(s.repo), s.lease_id, Path(s.slot_path), s.git_link) for s in all_slots],
        fields={**run, "slot": slot.slot_path, "repo": slot.repo, "lease_id": slot.lease_id},
    )
