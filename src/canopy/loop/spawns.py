"""The tick starts every run (DESIGN §40, ROADMAP M40): the overseer's recorded runs and the harness's, after its run.

A run the overseer asks for, a dispatch, a review, a revision, or a chore's, is recorded at the ask, never spawned from
the overseer's process tree (`core.recorded_runs`). While the overseer runs, a thread of the tick's own process watches
the journal for the runs the tick records and starts each as it is recorded (`as_asked`), unless a start ahead of it in
§7's order waits for the overseer's run to end: one of the harness's own dispatches (§37), or an ask whose pool had no
slot to lease. Once the overseer's run has ended, whatever it ended as, the tick spawns what is left with the harness's
own dispatches, in §7's order: the runs and reviews by the rank of the row each answers, the harness's first within a
rank, since it planned them before the overseer ran, then the chores, the overseer's before the harness's. Each is
checked against every guard again, as the harness's are, and its decision is recorded as it starts, or its refusal then
like any other. A dry run recorded none, starts none as asked, and checks the harness's only.

So no run is the overseer's descendant: nothing it asked for dies when its run ends, or inherits a sandbox around it.
"""

from __future__ import annotations

import contextvars
import dataclasses
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Final, assert_never

from canopy.chores import start as chore_start
from canopy.core import chore_runs, context, db, recorded_runs, review_runs
from canopy.core.vocab import RecordedKind, RecordedStatus, ResumeReason, RunKind
from canopy.infra import logs, procs
from canopy.loop import chore_tools, harness_dispatches, harness_reviews, review_tools, tools
from canopy.loop.harness_dispatches import Rank
from canopy.reviews import start as review_start

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

    from canopy.core import records
    from canopy.core.context import Context

#: The guard a recorded run is refused under when starting it raised; what it was for is decided again next tick.
SPAWN_FAILED: Final = "spawn_failed"
#: Where the chores go in the order: after every run, as the harness's own always have.
CHORES: Final = len(Rank)
#: How often, in seconds, the tick reads the journal for the runs its overseer asked for while it runs.
POLL_SECONDS: Final = 0.25


def make(ctx: Context, tick_id: int, log: logs.TickAdapter) -> None:
    """Start the runs tick `tick_id` recorded and the harness's dispatches, after the overseer, in §7's order.

    What one raises is logged, and for a recorded run recorded as its refusal, so it holds up none after it.
    """
    tick = db.get_tick(ctx.conn, tick_id)
    dry_run = tick is not None and tick.dry_run
    steps = [
        *_harness(ctx, tick_id, log, dry_run=dry_run),
        *(_recorded(ctx, a, log) for a in recorded_runs.of_tick(ctx.conn, tick_id)),
    ]
    for step in sorted(steps, key=lambda s: s.order):
        try:
            step.do()
        except Exception as e:
            log.exception("starting a run after the overseer raised", extra={"error": str(e)})


@contextmanager
def as_asked(ctx: Context, tick_id: int, log: logs.TickAdapter, *, dry_run: bool) -> Generator[None]:
    """While the block runs tick `tick_id`'s overseer, start each run it records as it is recorded (DESIGN §40).

    A thread of the tick's process reads the journal on a connection of its own every `POLL_SECONDS`, and starts each
    run the tick recorded and has not tried, under every guard again, unless a start ahead of it in §7's order waits
    for `make`: the harness's, or an ask an earlier read left recorded. One whose pool has no slot to lease is left
    recorded too, for `make`, which records the refusal should none be free then. The block ends by stopping the thread
    once a start it is making has ended, so `make` after it starts what is left alone. A dry run starts none.
    """
    if dry_run:
        yield
        return
    watch = _Watch(ctx, tick_id, log)
    # In the tick's context, so the spans of what it starts are the tick's.
    thread = threading.Thread(
        target=contextvars.copy_context().run,
        args=(watch.run,),
        name=f"tick-{tick_id}-asks",
        daemon=True,
    )
    thread.start()
    try:
        yield
    finally:
        watch.stopping.set()
        thread.join()


def settle(ctx: Context) -> None:
    """Record what became of each recorded run whose tick died starting it, before the next tick closes the rest.

    One whose process was spawned started, whatever it has done since: its decision is recorded in its own tick and its
    cursors moved, as that tick would have, so this one starts no second run for the same item (DESIGN §40). One that
    was not is left for `recorded_runs.close_unstarted`, and so is one this fails to record, which is logged.
    """
    for recorded in recorded_runs.unsettled(ctx.conn):
        log = logs.for_tick(recorded.tick_id)
        try:
            if _settled(ctx, recorded):
                log.warning("recorded a run a dead tick had started", extra={"recorded_run_id": recorded.id})
        except Exception as e:
            log.exception(
                "recording a run a dead tick had started raised",
                extra={"recorded_run_id": recorded.id, "error": str(e)},
            )


def start(ctx: Context, recorded: records.RecordedRun, *, slot_later: bool = False) -> None:
    """Start `recorded` through its kind's verb, under its guards again, which records its decision or its refusal.

    With `slot_later`, a pool with no slot to lease leaves it recorded instead, for the start after the overseer.
    """
    match recorded.kind:
        case RecordedKind.DISPATCH:
            tools.spawn_dispatch(ctx, recorded, slot_later=slot_later)
        case RecordedKind.REVIEW:
            review_tools.spawn_review(ctx, recorded, slot_later=slot_later)
        case RecordedKind.REVISION:
            review_tools.spawn_revision(ctx, recorded, slot_later=slot_later)
        case RecordedKind.CHORE:
            chore_tools.spawn_chore(ctx, recorded)
        case _:
            assert_never(recorded.kind)


def _settled(ctx: Context, recorded: records.RecordedRun) -> bool:
    """Record the decision of the run `recorded` was starting as, if that run's process was spawned.

    Returns:
        True if it was, and its decision is now recorded.
    """
    if recorded.run_id is None:
        return False
    match recorded.kind:
        case RecordedKind.DISPATCH:
            run = db.get_run(ctx.conn, recorded.run_id)
            if run is None:
                return False
            # A `stop --now` since the tick died has closed the run and removed its lifelock's file, but not its log,
            # which `procs.spawn` makes too.
            stopped = run.stop_asked_at is not None and Path(run.log_path).exists()
            if not (_spawned(run) or stopped):
                return False
            tools.settle_dispatch(ctx, recorded, run)
        case RecordedKind.REVIEW | RecordedKind.REVISION:
            review = review_runs.get_review_run(ctx.conn, recorded.run_id)
            if review is None or not _spawned(review):
                return False
            started = review_start.Started(review.id, review.pid or 0, Path(review.slot_path or ""))
            if recorded.kind is RecordedKind.REVIEW:
                review_tools.review_started(ctx, recorded, started)
            else:
                review_tools.revision_started(ctx, recorded, started)
        case RecordedKind.CHORE:
            chore = chore_runs.get_chore_run(ctx.conn, recorded.run_id)
            if chore is None or not _spawned(chore):
                return False
            chore_tools.chore_started(ctx, recorded, chore_start.Started(chore.id, chore.pid or 0))
        case _:
            assert_never(recorded.kind)
    return True


def _spawned(run: records.Run | records.ReviewRun | records.ChoreRun) -> bool:
    """Whether `run`'s own process was spawned: one claimed the run, or its lifelock's file is there, held or not.

    `procs.spawn` makes that file just before the process and removes it if none starts, and this is asked before
    reconcile closes the run, so one nothing holds is of a process that died before it claimed the run. A tick killed
    between the two leaves the file with no process: that run reads as started and crashed, and waits on the operator as
    any crashed run does.

    Returns:
        True if it was, though it may have ended since.
    """
    return run.pid is not None or procs.lifelock(Path(run.log_path)).exists()


class _Watch:
    """The thread `as_asked` runs: what it has tried of the tick's recorded runs, and what tells it to stop."""

    def __init__(self, ctx: Context, tick_id: int, log: logs.TickAdapter) -> None:
        self.ctx = ctx
        self.tick_id = tick_id
        self.log = log
        #: Set once the overseer's runs have ended; the thread stops after the start it is making, if any.
        self.stopping = threading.Event()
        #: The recorded runs it has tried or left to `make`, by id.
        self.tried: set[int] = set()
        #: Where in §7's order each run it left recorded for `make` goes: nothing after it starts before `make`.
        self.left: list[tuple[int, int, int]] = []

    def run(self) -> None:
        """Start the runs the tick records as they are recorded, on a journal connection of its own, until stopped."""
        conn = db.connect(context.db_path(self.ctx.ws))
        try:
            own = dataclasses.replace(self.ctx, conn=conn)
            while not self.stopping.wait(POLL_SECONDS):
                try:
                    self._start_asked(own)
                except Exception as e:
                    self.log.exception("starting a run as it was asked for raised", extra={"error": str(e)})
        finally:
            conn.close()

    def _start_asked(self, ctx: Context) -> None:
        """Start each run the tick recorded that this has not tried, as asked, unless a start ahead of it waits."""
        asked = [r for r in recorded_runs.of_tick(ctx.conn, self.tick_id) if r.id not in self.tried]
        if not asked:
            return
        ahead = [s.order for s in _harness(ctx, self.tick_id, self.log, dry_run=False)]
        ordered = sorted(asked, key=lambda recorded: _order(ctx, recorded))
        for recorded in ordered:
            if self.stopping.is_set():
                return
            self.tried.add(recorded.id)
            order = _order(ctx, recorded)
            if any(o < order for o in [*ahead, *self.left]):
                self.left.append(order)
                self.log.info("a recorded run waits for the overseer's end", extra={"recorded_run_id": recorded.id})
                continue
            _recorded(ctx, recorded, self.log, slot_later=True).do()
            still = recorded_runs.get(ctx.conn, recorded.id)
            if still is not None and still.status is RecordedStatus.RECORDED:
                self.left.append(order)


@dataclass(frozen=True)
class _Step:
    """One run the tick starts after the overseer: where it goes in the order, and what starts it."""

    #: Its rank in §7's order, then whose it is within the rank, then the order it was planned or asked in.
    order: tuple[int, int, int]
    do: Callable[[], None] = field(compare=False)


def _harness(ctx: Context, tick_id: int, log: logs.TickAdapter, *, dry_run: bool) -> list[_Step]:
    """The steps that make the harness's dispatches in tick `tick_id`, each in its place in §7's order (DESIGN §37).

    Returns:
        Its runs, its reviews, and its chores, as its journal stands now.
    """
    planned = harness_dispatches.plan(ctx, tick_id, datetime.now(UTC))
    return [
        *(
            _Step((r.rank, 0, i), lambda r=r: harness_dispatches.make_resume(ctx, tick_id, r, dry_run=dry_run, log=log))
            for i, r in enumerate(planned.runs)
        ),
        *(
            _Step(
                (Rank.REQUESTED, 0, i),
                lambda r=r: harness_reviews.make_review(ctx, tick_id, r, dry_run=dry_run, log=log),
            )
            for i, r in enumerate(harness_reviews.starts(ctx.conn, tick_id))
        ),
        *(
            _Step((CHORES, 1, i), lambda n=n: harness_dispatches.make_chore(ctx, tick_id, n, dry_run=dry_run, log=log))
            for i, n in enumerate(planned.chores)
        ),
    ]


def _recorded(
    ctx: Context,
    recorded: records.RecordedRun,
    log: logs.TickAdapter,
    *,
    slot_later: bool = False,
) -> _Step:
    """The step that spawns `recorded` by its kind's verb, recording its refusal should spawning it raise.

    With `slot_later`, a pool with no slot to lease leaves it recorded, for `make`.

    Returns:
        The step, in its place in the order.
    """

    def do() -> None:
        try:
            start(ctx, recorded, slot_later=slot_later)
        except Exception as e:
            log.exception("starting a recorded run raised", extra={"recorded_run_id": recorded.id, "error": str(e)})
            now = recorded_runs.get(ctx.conn, recorded.id)
            # What raised may have come after its process was spawned: then it started, and was not refused.
            if now is not None and now.status is RecordedStatus.RECORDED and _settled(ctx, now):
                return
            if recorded_runs.close(ctx.conn, recorded.id, RecordedStatus.REFUSED):
                db.record_decision(
                    ctx.conn,
                    recorded.tick_id,
                    recorded.ticket_key,
                    f"refused:{SPAWN_FAILED}",
                    f"the tick could not start recorded run {recorded.id}: {type(e).__name__}: {e}",
                    pr=recorded.pr_url,
                    chore=recorded.chore,
                )

    return _Step(_order(ctx, recorded), do)


def _order(ctx: Context, recorded: records.RecordedRun) -> tuple[int, int, int]:
    """Where `recorded` goes among the tick's starts, after the harness's of its rank and in the order it was asked.

    A dispatch goes by its kind and reasons, a review first when the operator requested it, a revision first, as the
    operator's note asks for it, and a chore after every run, before the harness's chores.

    Returns:
        Its rank in §7's order, its place within the rank, and its id.
    """
    match recorded.kind:
        case RecordedKind.DISPATCH:
            asked = recorded_runs.request_of(recorded)
            reasons = asked.get("reasons")
            named = [ResumeReason(str(r)) for r in reasons] if isinstance(reasons, list) else []
            return harness_dispatches.rank_of(RunKind(str(asked["kind"])), named), 1, recorded.id
        case RecordedKind.REVIEW:
            if recorded.pr_url is None:
                return Rank.REVIEW, 1, recorded.id
            return harness_dispatches.review_rank(ctx.conn, recorded.pr_url, recorded.ticket_key), 1, recorded.id
        case RecordedKind.REVISION:
            return Rank.REQUESTED, 1, recorded.id
        case RecordedKind.CHORE:
            return CHORES, 0, recorded.id
        case _:
            assert_never(recorded.kind)
