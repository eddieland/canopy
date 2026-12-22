"""The event stream (DESIGN §22): the lists a page shows, sent again whole whenever the journal changes.

SQLite has no change notifications, so each stream holds its own journal connection and reads `PRAGMA data_version` four
times a second: it changes whenever another connection commits. Only then, or when the loop has read its config again
(`Backend.use`), does the stream read the attention list, the runs, the tickets, the chores, the tasks, the epics, the
review runs, the review requests waiting on one, the last day's and 30 days' spend, the latest tick, and the loop's
pause again, and it sends each that differs from what it sent last, plus `ticket.changed` for each ticket whose summary
changed, and `task.changed` and `epic.changed` for each task and epic whose summary or conversation did. A reload
commits nothing, but the chores and the attention list are read through the config: a chore added to it shows without
a journal write. The stream never writes, so its own reads never move `data_version`. Each such read is one snapshot of
the journal, in a read transaction, so a commit landing partway through cannot pair one list's old rows with another's
new ones. The streams share each read, and it is spaced by what it costs (`paced_read`), so runs committing several
times a second under many open pages take a tenth of a processor's time for it, not all of it: a change then shows once
the next read is due.

The connection is opened, read, and closed on a thread of the stream's own, never on the server's event loop: on a
journal with months of history one read of the lists takes tens of milliseconds, every open stream reads them on each
commit, and a tick commits each decision it records, so reading them on the event loop held up every other request
while the overseer worked. One thread per stream keeps its connection on one thread, as sqlite3 requires. The route
closes it from a dependency's teardown (`Stream`), never from the events' generator, which a client leaving can leave
unfinished.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final

from canopy.core import epics, records, run_inbox, sql
from canopy.infra import logs
from canopy.runs import tasks
from canopy.serve import chore_views, epic_views, reviews, spend_views, task_views, tick_views, views
from canopy.serve.schema.event import (
    AttentionUpdated,
    ChoresUpdated,
    EpicChanged,
    EpicsUpdated,
    LoopUpdated,
    ReviewRequestsUpdated,
    ReviewsUpdated,
    RunsUpdated,
    SpendUpdated,
    StreamEnding,
    StreamEvent,
    TaskChanged,
    TasksUpdated,
    TicketChanged,
    TicketsUpdated,
    TickUpdated,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from canopy.core.context import Context
    from canopy.serve.backend import Backend
    from canopy.serve.schema import LastTick, LoopState, TicketSummary
    from canopy.serve.schema.epic import EpicSummary
    from canopy.serve.schema.spend import Spend
    from canopy.serve.schema.task import TaskSummary

#: Reading one pragma costs next to nothing, and a server has a handful of streams open, so a change shows within a
#: quarter of a second rather than within one, unless the lists were just read (`paced_read`). A stream whose page left
#: unheard polls only until its lifetime ends (`ServeOptions.stream_seconds`).
POLL_SECONDS: Final = 0.25


@dataclass(frozen=True)
class Lists:
    """Every list a stream sends, read from one snapshot of the journal, and shared by the streams: never changed."""

    attention: AttentionUpdated
    runs: RunsUpdated
    tickets: TicketsUpdated
    #: The newest messages to each ticket's running runs (`run_inbox.running_marks`).
    ticket_marks: Mapping[str, tuple[int, int]]
    chores: ChoresUpdated
    tasks: TasksUpdated
    #: Each task's newest message, and each epic's.
    task_messages: Mapping[int, int]
    epics: EpicsUpdated
    epic_messages: Mapping[int, int]
    reviews: ReviewsUpdated
    requested: ReviewRequestsUpdated
    spend: Spend
    tick: LastTick
    loop: LoopState


def read_lists(backend: Backend, ctx: Context) -> Lists:
    """Read every list a stream sends, from one snapshot.

    Returns:
        The lists.
    """
    with _snapshot(ctx):
        return Lists(
            attention=AttentionUpdated(items=views.attention(backend, ctx)),
            runs=RunsUpdated(runs=views.runs(ctx)),
            tickets=TicketsUpdated(tickets=views.tickets(ctx)),
            ticket_marks=run_inbox.running_marks(ctx.conn),
            chores=ChoresUpdated(chores=chore_views.chores(backend, ctx)),
            tasks=TasksUpdated(tasks=task_views.tasks_list(ctx)),
            task_messages=tasks.newest_messages(ctx.conn),
            epics=EpicsUpdated(epics=epic_views.epics_list(ctx)),
            epic_messages=epics.newest_messages(ctx.conn),
            reviews=ReviewsUpdated(reviews=reviews.reviews(ctx)),
            requested=ReviewRequestsUpdated(requests=reviews.requested(ctx)),
            spend=spend_views.spend(backend, ctx),
            tick=tick_views.last_tick(ctx),
            loop=views.loop_state(ctx),
        )


class Stream:
    """One stream's thread, and its reader, which is used only on that thread.

    The route closes it from a dependency with `yield` (`api/events.py`), never from `events`: FastAPI cancels the task
    reading a stream's events when its client leaves, and when that lands while the task waits to send an event, the
    generators are left suspended at a `yield`, and no `finally` in them runs. The garbage collector then closed them on
    the event loop's thread, where sqlite3 refuses to close the connection, so it stayed open until the server exited.
    """

    def __init__(self, backend: Backend) -> None:
        """Make the stream's thread, which its first read starts, and which opens the connection."""
        self._thread = ThreadPoolExecutor(max_workers=1, thread_name_prefix="canopy-stream")
        self._reader = _Reader(backend)
        # Both set and read only on the event loop, so `close` never races a read for them.
        self._read = False
        self._closed = False

    async def events(
        self,
        *,
        poll_seconds: float = POLL_SECONDS,
        lifetime: float | None = None,
    ) -> AsyncIterator[StreamEvent]:
        """Yield every list, the spend, the latest tick, and the pause at once, then whatever changes.

        It goes on until the client leaves, or, with a `lifetime`, until that many seconds have passed: then it says
        so last, so the page opens another stream at once rather than showing this one down.

        Yields:
            Each event as the stream's thread reads it.
        """
        loop = asyncio.get_running_loop()
        end = None if lifetime is None else loop.time() + lifetime
        while end is None or loop.time() < end:
            self._read = True
            for event in await loop.run_in_executor(self._thread, self._reader.read):
                yield event
            await asyncio.sleep(poll_seconds)
        yield StreamEvent(StreamEnding())

    def close(self) -> None:
        """Close the connection on the stream's own thread, and let the thread end. Closing it again does nothing."""
        if self._closed:
            return
        self._closed = True
        if self._read:
            # Queued behind a read still running when the client left, so the connection closes on its own thread,
            # and without waiting for that read here, on the event loop.
            closing = self._thread.submit(self._reader.close)
            closing.add_done_callback(_log_failure)
        self._thread.shutdown(wait=False)


def _log_failure(closing: Future[None]) -> None:
    """Log why the connection did not close: nothing waits on `closing`, so its error would go unseen."""
    error = closing.exception()
    if error is not None:
        logs.for_tick(None).error(
            "event stream's journal connection did not close",
            extra={"error": f"{type(error).__name__}: {error}"},
            exc_info=error,
        )


class _Reader:
    """One stream's journal connection and what it has sent: used only on the stream's own thread."""

    def __init__(self, backend: Backend) -> None:
        self._backend = backend
        self._opened = ExitStack()
        self._ctx: Context | None = None
        self._sent = _Sent()
        self._version: int | None = None
        #: When this stream first saw a change it has not sent, and when it last saw one, on `Backend.monotonic`'s
        #: clock; None when it has sent every change it saw.
        self._unsent: float | None = None
        self._changed = 0.0

    def read(self) -> list[StreamEvent]:
        """The events for whatever changed since the last read: none if neither the journal nor the config has.

        A notice to workers lapses with no commit, so the notice this stream last sent lapsing is a change too.

        A change waits, for a later read, until the lists' next shared read is due (`paced_read`). The first read of
        a stream waits for nothing.

        Returns:
            One event per list that differs from what this stream last sent; empty when neither the journal nor the
            config the loop serves has changed, and no notice it sent has lapsed, or while a change waits.
        """
        first = self._ctx is None
        if self._ctx is None:
            self._ctx = self._opened.enter_context(self._backend.open())
        current = _data_version(self._ctx)
        served = self._backend.current(self._ctx)
        if current != self._version or served is not self._ctx or self._sent.notice_lapsed(datetime.now(UTC)):
            self._version, self._ctx = current, served
            self._changed = self._backend.monotonic()
            if self._unsent is None:
                self._unsent = self._changed
        if self._unsent is None:
            return []
        # Asked for from the first change unsent, not the last: under steady commits, one another stream's read holds
        # would otherwise always be older than the last, and this stream could wait for ever.
        reading = self._backend.lists.after(
            self._unsent,
            served.config,
            lambda: read_lists(self._backend, served),
            clock=self._backend.monotonic,
            at_once=first,
        )
        if reading is None:
            return []
        self._unsent = None if reading.began > self._changed else self._changed
        return self._sent.changes(reading.found)

    def close(self) -> None:
        """Close the connection, if a read opened one."""
        self._opened.close()


def _data_version(ctx: Context) -> int:
    [version] = records.fetch_values(ctx.conn, int, sql.frag("PRAGMA data_version"))
    return version


class _Sent:
    """What one stream has sent: each list and the spend as they were last sent, and each ticket's summary."""

    def __init__(self) -> None:
        self.attention: AttentionUpdated | None = None
        self.runs: RunsUpdated | None = None
        self.chores: ChoresUpdated | None = None
        self.tasks: TasksUpdated | None = None
        self.task_states: dict[int, tuple[TaskSummary, int | None]] | None = None
        self.epics: EpicsUpdated | None = None
        self.epic_states: dict[int, tuple[EpicSummary, int | None]] | None = None
        self.reviews: ReviewsUpdated | None = None
        self.requested: ReviewRequestsUpdated | None = None
        self.tickets: dict[str, TicketSummary] | None = None
        self.ticket_states: dict[str, tuple[TicketSummary, tuple[int, int] | None]] | None = None
        self.spend: Spend | None = None
        self.tick: LastTick | None = None
        self.loop: LoopState | None = None

    def notice_lapsed(self, now: datetime) -> bool:
        """Whether the notice to workers this stream last sent has lapsed by `now`.

        Returns:
            True if one was sent and its lapse is not after `now`.
        """
        sent = self.loop.notice if self.loop is not None else None
        return sent is not None and sent.lapses_at <= now

    def changes(self, lists: Lists) -> list[StreamEvent]:
        """Return an event for each of `lists` that differs from what was sent, and take them as sent.

        Returns:
            The events in a fixed order, with a `TicketChanged` for each ticket whose summary changed; empty when
            nothing did.
        """
        found: list[StreamEvent] = []
        if lists.attention != self.attention:
            self.attention = lists.attention
            found.append(StreamEvent(lists.attention))
        if lists.runs != self.runs:
            self.runs = lists.runs
            found.append(StreamEvent(lists.runs))
        found.extend(self._tickets(lists))
        if lists.chores != self.chores:
            self.chores = lists.chores
            found.append(StreamEvent(lists.chores))
        found.extend(self._tasks(lists))
        found.extend(self._epics(lists))
        if lists.reviews != self.reviews:
            self.reviews = lists.reviews
            found.append(StreamEvent(lists.reviews))
        if lists.requested != self.requested:
            self.requested = lists.requested
            found.append(StreamEvent(lists.requested))
        # Sent when a cost changes, not a window: the windows move with the clock on every read.
        if self.spend is None or _costs(lists.spend) != _costs(self.spend):
            self.spend = lists.spend
            found.append(StreamEvent(SpendUpdated(spend=lists.spend)))
        last = lists.tick
        if last != self.tick:
            self.tick = last
            found.append(StreamEvent(TickUpdated(tick=last.tick, acknowledged=last.acknowledged)))
        loop = lists.loop
        if loop != self.loop:
            self.loop = loop
            found.append(
                StreamEvent(
                    LoopUpdated(capacity=loop.capacity, paused=loop.paused, notice=loop.notice, memory=loop.memory),
                ),
            )
        return found

    def _tickets(self, lists: Lists) -> list[StreamEvent]:
        """Say what changed of the tickets since they were last sent.

        A ticket's page holds its conversation too, where a message to its running run says when the run's agent fetched
        it (DESIGN §44), which moves without its summary, so a ticket changes when either does.

        Returns:
            The tickets list when it changed, then a `TicketChanged` for each ticket whose summary or messages to its
            running runs changed; empty when none did.
        """
        found: list[StreamEvent] = []
        by_key = {t.key: t for t in lists.tickets.tickets}
        if by_key != self.tickets:
            self.tickets = by_key
            found.append(StreamEvent(lists.tickets))
        states = {k: (t, lists.ticket_marks.get(k)) for k, t in by_key.items()}
        if self.ticket_states is not None:
            before = self.ticket_states
            found.extend(StreamEvent(TicketChanged(key=k)) for k, state in states.items() if before.get(k) != state)
        self.ticket_states = states
        return found

    def _tasks(self, lists: Lists) -> list[StreamEvent]:
        """Say what changed of the tasks since they were last sent.

        A task's page holds its conversation too, which a reply to a task still running moves without its summary, so a
        task changes when either does.

        Returns:
            The tasks list when it changed, then a `TaskChanged` for each task whose summary or newest message changed;
            empty when none did.
        """
        found: list[StreamEvent] = []
        if lists.tasks != self.tasks:
            self.tasks = lists.tasks
            found.append(StreamEvent(lists.tasks))
        states = {t.id: (t, lists.task_messages.get(t.id)) for t in lists.tasks.tasks}
        if self.task_states is not None:
            before = self.task_states
            found.extend(StreamEvent(TaskChanged(id=i)) for i, state in states.items() if before.get(i) != state)
        self.task_states = states
        return found

    def _epics(self, lists: Lists) -> list[StreamEvent]:
        """Say what changed of the epics since they were last sent.

        An epic's page holds its replies too, which move without its summary while its plan run works, so an epic
        changes when either does.

        Returns:
            The epics list when it changed, then an `EpicChanged` for each epic whose summary or newest message changed;
            empty when none did.
        """
        found: list[StreamEvent] = []
        if lists.epics != self.epics:
            self.epics = lists.epics
            found.append(StreamEvent(lists.epics))
        states = {e.id: (e, lists.epic_messages.get(e.id)) for e in lists.epics.epics}
        if self.epic_states is not None:
            before = self.epic_states
            found.extend(StreamEvent(EpicChanged(id=i)) for i, state in states.items() if before.get(i) != state)
        self.epic_states = states
        return found


@contextmanager
def _snapshot(ctx: Context) -> Iterator[None]:
    """Every read in the block sees the journal as its first read did: a deferred transaction, which writes nothing.

    The connection is in autocommit, so without it each query reads its own snapshot: `views.tickets` reads the tickets'
    order in one and each ticket's summary in more, and a reply committed between them showed a ticket changed in a
    list still in the order from before it. Held only for the reads, never across an `await`, so it never holds back a
    checkpoint for longer than one read of the lists.
    """
    sql.execute(ctx.conn, sql.frag("BEGIN"))
    try:
        yield
    except BaseException:
        sql.execute(ctx.conn, sql.frag("ROLLBACK"))
        raise
    sql.execute(ctx.conn, sql.frag("COMMIT"))


# The month's budget and alerts count too, so a budget set or changed reaches the header before the next cost does.
def _costs(spend: Spend) -> tuple[object, ...]:
    budget = spend.budget
    month = None if budget is None else (budget.month, budget.budget_usd, budget.spent_usd, tuple(budget.alerts))
    return spend.day.cost_usd, spend.month.cost_usd, spend.total_usd, month
