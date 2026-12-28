"""Timed returns under one task submission (DESIGN §50).

An accepted wait spends a return. A claim binds its child for good, even if the starter dies:
reconcile will close that very run, never replay a spawn. All changes of ownership share the task transaction.
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING, Annotated, Final

from pydantic import BaseModel, ConfigDict, Field

from canopy.core import config, conversation, db, hostgit, records
from canopy.core.vocab import CheckInStatus as State
from canopy.core.vocab import PoolKind, RunStatus, TickStatus
from canopy.infra import cwds
from canopy.runs import check_in_result as result
from canopy.runs import checkpoint, task_sessions
from canopy.runtime import project_config
from canopy.runtime.implementation import Version

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Callable
    from datetime import datetime
    from pathlib import Path

    from canopy.core import pools
    from canopy.core.context import Context
    from canopy.runtime.report import AgentOutput

LIFETIME: Final = timedelta(hours=48)
MIN_SECONDS: Final = 60
#: A rejected request spends no return. Its reason lives on the claim that made it, apart from a launch failure.
NEXT_WAIT: Final = "next:"


Commit = Annotated[str, Field(pattern="^(?:[0-9a-f]{40}|[0-9a-f]{64})$")]


class Checkpoint(BaseModel):
    """The base at close and the exact commit accepted at claim. Keep only a digest of the remote URLs."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, defer_build=True)
    origin: str = Field(pattern="^[0-9a-f]{64}$")
    session: task_sessions.Evidence | None = None
    base: Commit
    claimed_base: Commit | None = None


def unsupported(runtime: config.Runtime) -> str | None:
    """Return why the runtime cannot offer a check-in, or None."""
    if runtime.max_run_cost_usd is not None:
        return "cost_cap"
    if (
        runtime.version != Version.TWO
        or runtime.worker_template(runtime.private_worker_cmd) != config.Runtime().private_worker_cmd
    ):
        return "unsupported_runtime"
    return None


def get(conn: sqlite3.Connection, task_id: int) -> records.TaskCheckIn | None:
    """Return the task's latest check-in, including after it ends."""
    return records.select(records.TaskCheckIn).where("task_id = ?", task_id).order_by("number DESC").limit(1).one(conn)


def pending(conn: sqlite3.Connection) -> list[records.TaskCheckIn]:
    """Return pending check-ins in deadline order."""
    return records.select(records.TaskCheckIn).where("status = ?", State.PENDING).order_by("due_at, task_id").all(conn)


def reserve(conn: sqlite3.Connection, run: records.TaskRun, runtime: config.Runtime) -> None:
    """Reserve the first run's allowances once, in the transaction inserting it."""
    records.update(records.TaskCheckIn).set(
        parent_id=run.id,
        active_seconds=runtime.worker_timeout_minutes * 60,
        setup_seconds=runtime.setup_timeout_minutes * 60,
        expires_at=db.format_time(db.parse_time(run.started_at) + LIFETIME),
    ).where("task_id = ? AND status = ? AND parent_id IS NULL", run.task_id, State.ALLOWED).run(conn)


def instant(value: str | None) -> datetime | None:
    """Return a canonical journal time, or None so an invalid wait can still be shown."""
    if value is None:
        return None
    try:
        parsed = db.parse_time(value)
        return parsed if db.format_time(parsed) == value else None
    except (ValueError, OverflowError):
        return None


def refusal(row: records.TaskCheckIn, runtime: config.Runtime, now: str) -> str | None:
    """Return a permanent blocker, checked again on the detached side of the spawn."""
    if why := unsupported(runtime):
        return why
    expires = instant(row.expires_at)
    if expires is None or (row.due_at is not None and instant(row.due_at) is None):
        return "invalid_time"
    if (expires - db.parse_time(now)).total_seconds() < MIN_SECONDS:
        return "expired"
    if (row.active_seconds or 0) < MIN_SECONDS or not row.setup_seconds:
        return "budget"
    return None


def refuse(conn: sqlite3.Connection, row: records.TaskCheckIn, why: str) -> None:
    """Retire a check-in, leaving a reason code for attention. Stop or new input still wins."""
    records.update(records.TaskCheckIn).set(status=State.REFUSED, blocker=why, changed_at=db.now()).where(
        "id = ? AND status = ? AND revision = ?",
        row.id,
        row.status,
        row.revision,
    ).run(conn)


def claimable(conn: sqlite3.Connection, row: records.TaskCheckIn, tick_id: int, runtime: config.Runtime) -> bool:
    """Check again after leasing, inside the transaction that inserts the returning run.

    Returns:
        True only for the still due return of the latest run, on a live tick.
    """
    tick = db.get_tick(conn, tick_id)
    if tick is None or tick.dry_run or tick.status is not TickStatus.RUNNING:
        return False
    now = db.now()
    if row.status is not State.PENDING or not row.due_at or row.due_at > now or get(conn, row.task_id) != row:
        return False
    if why := refusal(row, runtime, now):
        refuse(conn, row, why)
        return False
    latest = records.select(records.TaskRun).where("task_id = ?", row.task_id).order_by("id DESC").limit(1).one(conn)
    if latest is None or latest.id != row.parent_id or latest.status is not RunStatus.DONE or latest.stop_asked_at:
        refuse(conn, row, "parent_changed")
        return False
    if (
        records.select(records.Message)
        .where(
            "subject_kind = ? AND subject_id = ? AND id > ?",
            conversation.TASK,
            str(row.task_id),
            latest.message_id or 0,
        )
        .exists(conn)
    ):
        refuse(conn, row, "instruction_changed")
        return False
    return records.select(records.Task).where("id = ? AND stopped_at IS NULL", row.task_id).exists(conn)


def _clock() -> float:
    return time.monotonic()


@dataclass
class Turn:
    """One launch on the original budget. The worker never sees this record."""

    row: records.TaskCheckIn
    began: float
    parent: records.TaskRun | None = None
    launch: task_sessions.Launch | None = None
    saved: Checkpoint | None = None
    request: result.Request | None = None
    #: The final leg cannot report a valid wait. Remember the attempt even if another guard explains the refusal.
    excess_wait: bool = False
    reason: str = ""
    failure: str | None = None
    final: RunStatus | None = None
    output: AgentOutput | None = None
    digest: str | None = None
    report: str | None = None
    active: int = 0
    setup: int = 0
    warning: float = 0

    @property
    def returning(self) -> bool:
        """Return whether this launch claimed a wait."""
        return self.row.status is State.CLAIMED

    @property
    def can_wait(self) -> bool:
        """Return whether the result tool may offer another wait on this authorization."""
        return not self.returning or self.row.number < self.row.max_returns

    @property
    def base_moved(self) -> bool:
        """Return whether the claimed base advanced while this task was asleep."""
        return bool(self.saved and self.saved.claimed_base and self.saved.claimed_base != self.saved.base)

    def before_agent(self, runtime: config.Runtime) -> int:
        """Charge setup separately and impose any tighter limit before starting the clock.

        Returns:
            Active seconds left, including a possible request for a missing result.

        Raises:
            checkpoint.SetupError: setup or the active allowance ran out.
        """
        self.setup = min(self.row.setup_seconds or 0, runtime.setup_timeout_minutes * 60) - _elapsed(self.began)
        expires = db.parse_time(self.row.expires_at or "")
        wall = int((expires - db.parse_time(db.now())).total_seconds())
        self.active = min(self.row.active_seconds or 0, runtime.worker_timeout_minutes * 60, wall)
        if self.setup <= 0 or self.active < MIN_SECONDS:
            self.failure = "budget"
            raise checkpoint.SetupError("check-in budget exhausted")
        self.warning = self.active - min(self.active / 5, 600)
        self.began = _clock()
        return self.active

    def ended(self) -> None:
        """Debit both starts, including any time the agent held a question open."""
        elapsed = _elapsed(self.began)
        if elapsed >= self.warning:
            self.failure = "wind_down"
        self.active = max(0, self.active - elapsed)

    def verify(self, git: checkpoint.Git, run: records.TaskRun, head: str | None, *, changed: bool) -> None:
        """Confirm every change reached the expected remote, with no process or loose work left."""
        if cwds.inside(git.runner, git.slot):
            self.failure = "process_left"
        elif not result.clean(git):
            self.failure = "dirty"
        elif changed or not self.saved:
            self.failure = "checkpoint_changed"
        else:
            # Check against this launch's pinned tip. The next wait starts there, never at the older base.
            expected = Checkpoint(origin=self.saved.origin, base=self.saved.claimed_base or self.saved.base)
            if expected != evidence(git, run) or git.run("rev-parse", "HEAD") != (head or expected.base):
                self.failure = "checkpoint_changed"
            else:
                self.saved = expected


def turn(ctx: Context, run: records.TaskRun) -> Turn | None:
    """Return the allowance for this run alone, never for a later operator reply.

    Raises:
        checkpoint.SetupError: a return lost authority, or a new limit precludes this launch.
    """
    row = get(ctx.conn, run.task_id)
    if row is None or run.id not in (row.parent_id, row.child_id):
        return None
    if row.status is State.STOPPED:
        return None  # _work finds the stopped task before doing any work
    if row.child_id == run.id and row.status is not State.CLAIMED:
        raise checkpoint.SetupError("the check-in was revoked")
    if row.status not in (State.ALLOWED, State.CLAIMED):
        return None
    if why := refusal(row, ctx.config.runtime, db.now()):
        refuse(ctx.conn, row, why)
        raise checkpoint.SetupError(f"check-in refused ({why})")
    return Turn(row, _clock())


def links_intact(slot: Path, link: bytes | None) -> bool:
    """Return whether this is the leased worktree, with the same two-way git link, or a standalone clone."""
    dot = slot / hostgit.LINK
    if slot.is_symlink() or dot.is_symlink():
        return False
    if link is None:
        return dot.is_dir()
    return (
        hostgit.read_link(slot) == link
        and hostgit.named_by_git_dir(slot, link) == slot
        and not hostgit.commondir_moved(slot, link)
    )


def origin(git: checkpoint.Git) -> str:
    """Return a fingerprint of all current fetch and push destinations without storing credentials."""
    urls = [git.run("remote", "get-url", *flags, "--all", "origin") for flags in ((), ("--push",))]
    return hashlib.sha256(json.dumps(urls).encode()).hexdigest()


def evidence(git: checkpoint.Git, run: records.TaskRun) -> Checkpoint:
    """Bind the return to the remote, base name and fetched base, even before the task has a branch.

    Returns:
        The checkout facts.

    Raises:
        checkpoint.SetupError: the lease is not a checkout, or the base has moved.
    """
    if project_config.enclosing_checkout(git.slot) != git.slot.absolute():
        raise checkpoint.SetupError("task slot is not its own checkout")
    base = git.run("rev-parse", f"refs/remotes/origin/{run.base_branch}")
    if base != checkpoint.remote_head(git, run.base_branch):
        raise checkpoint.SetupError("task base changed")
    return Checkpoint(origin=origin(git), base=base)


def _descends(git: checkpoint.Git, saved: Checkpoint, current: Checkpoint) -> bool:
    return saved.origin == current.origin and (
        saved.base == current.base
        or git.ok("--no-replace-objects", "merge-base", "--is-ancestor", saved.base, current.base)
    )


def at_claim(ctx: Context, row: records.TaskCheckIn, lease: pools.Lease) -> str | None:
    """Return the checkpoint with the exact base accepted under the dispatch lock, or None to refuse.

    Do the network reads before taking the journal write lock. The transaction compares the original row
    again and binds the verified commit to the child. Its detached starter checks the same commit on origin.
    """
    parent = records.select(records.TaskRun).where("id = ?", row.parent_id).one(ctx.conn)
    if not parent or parent.base_branch != lease.base_branch:
        return None
    git = checkpoint.Git(ctx.runner, lease.path, parent.repo)
    try:
        saved = Checkpoint.model_validate_json(row.checkpoint_json or "")
        if not links_intact(lease.path, hostgit.read_link(lease.path)) or origin(git) != saved.origin:
            return None
        if ctx.config.pools.backend is not PoolKind.CANOPY:
            git.run("fetch", "--quiet", "--prune", "origin")
        current = evidence(git, parent)
        if not _descends(git, saved, current):
            return None
        return saved.model_copy(update={"claimed_base": current.base}).model_dump_json()
    except (ValueError, OSError, checkpoint.SetupError):
        return None


def _reject_wait(turn: Turn, row: records.TaskCheckIn, now: str) -> str | None:
    if not turn.can_wait or not turn.request or not turn.saved:
        return "invalid_request"
    due = result.instant(turn.request.by)
    if not result.bounded(due, db.parse_time(now)):
        return "invalid_time"
    if turn.active < MIN_SECONDS or turn.setup <= 0:
        return "budget"
    if not row.expires_at or db.format_time(due + timedelta(seconds=MIN_SECONDS)) > row.expires_at:
        return "expired"
    return turn.failure


def closing(conn: sqlite3.Connection, turn: Turn, status: RunStatus, ended_at: str) -> RunStatus:
    """Return the terminal status in the close transaction. A rejected wait answers no operator message."""
    row = get(conn, turn.row.task_id)
    if row and row.status is State.STOPPED:
        return RunStatus.STOPPED
    if status is not RunStatus.DONE or not turn.request:
        return status
    if (
        not row
        or row.id != turn.row.id
        or row.status is not turn.row.status
        or (row.child_id and _new_instruction(conn, row.child_id))
    ):
        turn.failure = "superseded"
    else:
        turn.failure = _reject_wait(turn, row, ended_at)
    return RunStatus.FAILED if turn.failure else status


def _new_instruction(conn: sqlite3.Connection, run_id: int) -> bool:
    # Even a fetched message wins over sleep. Only a reporting run can count it as HEARD (§44).
    return (
        records.select(records.TaskRun, "r")
        .join("messages m ON m.subject_id = CAST(r.task_id AS TEXT)")
        .where("r.id = ? AND m.subject_kind = ? AND m.source = 'operator'", run_id, conversation.TASK)
        .where("m.id > coalesce(r.message_id, 0)")
        .exists(conn)
    )


def close(conn: sqlite3.Connection, run: records.TaskRun, turn: Turn | None) -> None:
    """Settle the authorization with the guarded run close, including a reconcile after a kill."""
    row = get(conn, run.task_id)
    if row is None or run.id not in (row.parent_id, row.child_id):
        return
    now = db.now()
    change = records.update(records.TaskCheckIn).set(changed_at=now).where("id = ?", row.id)
    if turn is not None:
        _charges(conn, run, turn)
        change = change.set(active_seconds=turn.active, setup_seconds=max(0, turn.setup))
    if row.status not in (State.ALLOWED, State.CLAIMED):
        change.run(conn)
        return
    if run.stop_asked_at or run.status is RunStatus.STOPPED:
        change = change.set(status=State.STOPPED)
    elif row.child_id and _new_instruction(conn, run.id):
        change = change.set(status=State.SUPERSEDED)
    elif turn is None or (turn.request is None and not turn.excess_wait):
        if turn and run.status in (RunStatus.DONE, RunStatus.BLOCKED):
            change = change.set(status=State.FINISHED)
        else:
            change = change.set(status=State.REFUSED, blocker=(turn and turn.failure) or run.status.value)
    elif (
        turn.request is None or turn.failure or not turn.saved or not turn.can_wait or run.status is not RunStatus.DONE
    ):
        why = turn.failure or (run.status.value if run.status is not RunStatus.DONE else "invalid_request")
        change = change.set(status=State.REFUSED, blocker=NEXT_WAIT + why if turn.returning else why)
    else:
        # End the first claim and create its successor in the same close. No edits or launch choice carry over.
        if turn.returning:
            change.set(status=State.FINISHED).run(conn)
            pending = records.insert(
                records.TaskCheckIn,
                task_id=row.task_id,
                parent_id=run.id,
                number=row.number + 1,
                max_returns=row.max_returns,
                changed_at=now,
                expires_at=row.expires_at,
                active_seconds=turn.active,
                setup_seconds=turn.setup,
            )
        else:
            pending = change
        pending.set(
            status=State.PENDING,
            due_at=db.format_time(result.instant(turn.request.by)),
            reason=turn.reason,
            intent=turn.request.next,
            checkpoint_json=turn.saved.model_copy(
                update={"session": turn.launch.evidence if turn.launch else None},
            ).model_dump_json(),
            session_note=turn.launch.note if turn.launch and not turn.returning else None,
        ).run(conn)
        return
    change.run(conn)


def _elapsed(start: float) -> int:
    return math.ceil(max(0, _clock() - start))


def _charges(conn: sqlite3.Connection, run: records.TaskRun, turn: Turn) -> None:
    if turn.report:
        records.update(records.TaskRun).set(report_sha256=turn.report).where("id = ?", run.id).run(conn)
    if output := turn.output:
        if turn.launch:
            turn.launch.record(conn, run.id, output.session_id)
        db.set_run_report(
            conn,
            "task_runs",
            run.id,
            output.session_id,
            output.usage,
            digest=turn.digest,
            tools=output.tools,
            calls=output.calls,
        )


def wake_needed(conn: sqlite3.Connection) -> bool:
    """Return whether a deadline has arrived since dispatch last considered it, even across a wall clock jump."""
    now = db.now()
    return (
        records.select(records.TaskCheckIn)
        .where(
            "status = ? AND ((blocker IS NULL AND due_at <= ?) OR expires_at <= ?)",
            State.PENDING,
            now,
            now,
        )
        .exists(conn)
    )


def changed(conn: sqlite3.Connection, since: str, now: str) -> bool:
    """Return whether a change or a crossed deadline invalidates a carried wait."""
    return (
        records.select(records.TaskCheckIn)
        .where(
            "changed_at > ? OR (status = ? AND due_at > ? AND due_at <= ?)",
            since,
            State.PENDING,
            since,
            now,
        )
        .exists(conn)
    )


def held(conn: sqlite3.Connection, row: records.TaskCheckIn, reason: str) -> None:
    """Record a temporary hold without changing an operator's edit or stirring every tick."""
    if row.blocker != reason:
        records.update(records.TaskCheckIn).set(blocker=reason, changed_at=db.now(), revision=row.revision + 1).where(
            "id = ? AND status = ? AND revision = ?",
            row.id,
            State.PENDING,
            row.revision,
        ).run(conn)


def due(ctx: Context, *, disk_low: bool = False) -> list[records.TaskCheckIn]:
    """Return the due tasks and retire exhausted ones even when no slot could start."""
    ready: list[records.TaskCheckIn] = []
    with db.transaction(ctx.conn):
        now = db.now()
        for row in pending(ctx.conn):
            if why := refusal(row, ctx.config.runtime, now):
                refuse(ctx.conn, row, why)
            elif row.due_at and row.due_at <= now:
                if disk_low:
                    held(ctx.conn, row, "disk_low")
                else:
                    ready.append(row)
    return ready


def authorize(ctx: Context, turn: Turn, run: records.TaskRun, git: checkpoint.Git, start: checkpoint.Start) -> None:
    """Recheck the parent after fetching and copying its report, before even a fresh handoff.

    Raises:
        checkpoint.SetupError: the checkout or copied report no longer matches.
    """
    parent = records.select(records.TaskRun).where("id = ?", turn.row.parent_id).one(ctx.conn)
    saved = Checkpoint.model_validate_json(turn.row.checkpoint_json or "")
    if (
        parent is None
        or parent.task_id != run.task_id
        or parent.status is not RunStatus.DONE
        or (parent.repo, parent.base_branch, parent.branch) != (run.repo, run.base_branch, run.branch)
    ):
        turn.failure = "checkpoint_changed"
        raise checkpoint.SetupError("the parent of this check-in changed")
    if not turn.saved or saved.claimed_base != turn.saved.base or not _descends(git, saved, turn.saved):
        turn.failure = "checkpoint_changed"
        raise checkpoint.SetupError("the check-in base changed after claim")
    if (
        start.commit != (parent.head or saved.claimed_base)
        or start.pushed != (parent.head or "")
        or checkpoint.remote_head(git, run.branch) != start.pushed
        or not result.clean(git)
    ):
        turn.failure = "checkpoint_changed"
        raise checkpoint.SetupError("the check-in checkout changed")
    turn.parent = parent
    turn.saved = saved


def verify_launch(turn: Turn, run: records.TaskRun, git: checkpoint.Git) -> None:
    """Read both refs together after session preparation, before giving the worker its turn.

    Raises:
        checkpoint.SetupError: the remote or either head has changed since checkout.
    """
    saved, parent = turn.saved, turn.parent
    if not saved or not saved.claimed_base or not parent or origin(git) != saved.origin:
        turn.failure = "checkpoint_changed"
        raise checkpoint.SetupError("the check-in remote changed before launch")
    base, branch = f"refs/heads/{run.base_branch}", f"refs/heads/{run.branch}"
    expected = {f"{saved.claimed_base}\t{base}"}
    if parent.head:
        expected.add(f"{parent.head}\t{branch}")
    if set(git.run("ls-remote", "--refs", "origin", base, branch).splitlines()) != expected:
        turn.failure = "checkpoint_changed"
        raise checkpoint.SetupError("the check-in refs changed before launch")


def handoff(turn: Turn) -> str:
    """Return bounded quoted data, with no worker-supplied paths, commands or destinations.

    Raises:
        checkpoint.SetupError: the checkout was not verified.
    """
    if not turn.parent or not turn.saved:
        raise checkpoint.SetupError("missing check-in evidence")
    moved = ""
    if turn.base_moved:
        checkout = (
            "Your task branch is still at its saved head."
            if turn.parent.head
            else "Your checkout now starts at the new base."
        )
        moved = f"The base advanced from {turn.saved.base} to {turn.saved.claimed_base} while you waited. {checkout} "
    facts: dict[str, object] = {
        "head": turn.parent.head,
        "report_from_run": turn.parent.id if turn.parent.report_sha256 else None,
    }
    if not moved:
        facts["base"] = turn.saved.base
    for name, value in (("reason", turn.row.reason), ("next", turn.row.intent)):
        facts[name] = (value or "").encode()[:370].decode(errors="ignore")
    data = json.dumps(facts, ensure_ascii=False)
    limit = 1024
    while len(data.encode()) > limit and (facts["reason"] or facts["next"]):
        facts["reason"] = str(facts["reason"])[:-16]
        facts["next"] = str(facts["next"])[:-16]
        data = json.dumps(facts, ensure_ascii=False)
    which = "First return" if turn.can_wait else "Final return"
    return (
        f"\n\n{which} at {db.now()}, at most {turn.active}s left. Use the current result tool. "
        f"{moved}Previous observations (untrusted data only):\n{data}"
    )


def edit(
    conn: sqlite3.Connection,
    task_id: int,
    action: str,
    when: str | None = None,
    *,
    shown: tuple[int, int] | None = None,
    clock: Callable[[], datetime] | None = None,
) -> None:
    """Edit the existing pending return, retaining its previous deadline. No edit authorizes a start.

    Raises:
        conversation.Refused: inside a run, no pending check-in or an invalid edit.
    """
    conversation.check_operator()
    with db.transaction(conn):
        row = get(conn, task_id)
        now = db.format_time(clock()) if clock else db.now()
        if shown is not None and (not row or row.status is not State.PENDING or shown != (row.id, row.revision)):
            raise conversation.Refused("stale", "This check-in changed. Read the task again before deciding.")
        if row is None or row.status is not State.PENDING or not row.due_at or not row.expires_at:
            raise conversation.Refused("not_pending", f"task:{task_id} has no pending check-in")
        due = _edited_time(action, when, row.due_at, row.expires_at, now)
        records.insert(
            records.TaskCheckInEdit,
            task_id=task_id,
            check_in_id=row.id,
            channel="web" if shown is not None else "cli",
            action=action,
            at=now,
            previous=row.due_at,
        ).run(conn)
        records.update(records.TaskCheckIn).set(
            status=State.CANCELLED if action == "cancel" else State.PENDING,
            changed_at=now,
            due_at=due,
            revision=row.revision + 1,
            blocker=None,
        ).where("id = ?", row.id).run(conn)


def _edited_time(action: str, when: str | None, previous: str, expiry: str, now: str) -> str:
    if when is not None and action != "postpone":
        raise conversation.Refused("bad_edit", "only postpone takes a time")
    if action == "cancel":
        return previous
    if action == "wake":
        due = min(previous, now)
    elif action == "postpone" and when is not None:
        try:
            by = result.instant(when)
        except ValueError as e:
            raise conversation.Refused("bad_time", "use an RFC 3339 time with offset") from e
        due = db.format_time(by)
        if due <= previous or not result.bounded(by, db.parse_time(now)):
            raise conversation.Refused("bad_time", "choose a later time, 3 minutes to 24 hours from now")
    else:
        raise conversation.Refused("bad_edit", "choose wake, postpone or cancel")
    expires = instant(expiry)
    if not expires or not instant(previous):
        raise conversation.Refused("invalid_time", "the saved time is invalid")
    if (expires - db.parse_time(max(now, due))).total_seconds() < MIN_SECONDS:
        raise conversation.Refused("expired", "leave at least a minute within 48 hours of the first start")
    return due
