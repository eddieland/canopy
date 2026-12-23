"""One read of the lists shared by every event stream, and spaced by what it costs (paced_read.py)."""

from collections.abc import Callable, Generator, Iterable
from contextlib import closing, contextmanager
from unittest import mock

from canopy.core import pause
from canopy.core.context import Context
from canopy.serve import live, paced_read
from canopy.serve.backend import Backend
from canopy.serve.paced_read import PacedRead
from canopy.serve.schema.event import LoopUpdated, StreamEvent


class Clock:
    """Seconds a test moves by hand."""

    def __init__(self) -> None:
        """Start at 1, after the first read's turn."""
        self.now = 1.0

    def __call__(self) -> float:
        """Tell the time, which a call moves on by a little, as no two moments are the same."""
        self.now += 0.001
        return self.now

    def reads[T](self, found: T, *, seconds: float) -> Callable[[], T]:
        """A read that takes `seconds` and finds `found`."""

        def read() -> T:
            self.now += seconds
            return found

        return read


def test_a_read_answers_every_change_made_before_it_began() -> None:
    clock, lists, config = Clock(), PacedRead[str](), object()
    changed = clock()
    first = lists.after(changed, config, clock.reads("one", seconds=0.1), clock=clock)
    assert first is not None
    assert lists.after(changed, config, clock.reads("two", seconds=0.1), clock=clock) is first


def test_the_next_read_waits_for_what_the_last_cost_and_never_past_the_most() -> None:
    clock, lists, config = Clock(), PacedRead[str](), object()
    lists.after(clock(), config, clock.reads("one", seconds=0.1), clock=clock)
    changed = clock()
    assert lists.after(changed, config, clock.reads("two", seconds=60), clock=clock) is None
    clock.now += 0.1 * (paced_read.REST + 1)
    second = lists.after(changed, config, clock.reads("two", seconds=60), clock=clock)
    assert second is not None
    assert second.found == "two"
    # A read a busy machine held up a minute does not hold the next for nine.
    clock.now += paced_read.MAX_REST_SECONDS
    assert lists.after(clock(), config, clock.reads("three", seconds=0.1), clock=clock) is not None


def test_a_reading_under_another_config_answers_nobody_and_a_first_read_waits_for_no_turn() -> None:
    clock, lists, config = Clock(), PacedRead[str](), object()
    changed = clock()
    lists.after(changed, config, clock.reads("old", seconds=0.1), clock=clock)
    assert lists.after(changed, object(), clock.reads("new", seconds=0.1), clock=clock) is None
    opened = lists.after(changed, object(), clock.reads("new", seconds=0.1), clock=clock, at_once=True)
    assert opened is not None
    assert opened.found == "new"


@contextmanager
def lists_read(clock: Clock, *, seconds: float) -> Generator[list[None]]:
    """Each read of the lists the streams make in the block, one entry a read, each taking `seconds` on `clock`."""
    read: list[None] = []
    real = live.read_lists

    def reads(backend: Backend, ctx: Context) -> live.Lists:
        read.append(None)
        clock.now += seconds
        return real(backend, ctx)

    with mock.patch.object(live, "read_lists", autospec=True, side_effect=reads):
        yield read


def loops(events: Iterable[StreamEvent]) -> list[bool]:
    """Whether each of `events` that tells the loop's state says it is paused."""
    return [e.root.paused is not None for e in events if isinstance(e.root, LoopUpdated)]


def test_many_streams_under_steady_commits_share_reads_and_each_still_hears_every_change(backend: Backend) -> None:
    clock = Clock()
    backend.monotonic = clock
    with (
        closing(live._Reader(backend)) as a,  # noqa: SLF001  (one stream's reads)
        closing(live._Reader(backend)) as b,  # noqa: SLF001
        closing(live._Reader(backend)) as c,  # noqa: SLF001
        backend.open() as ctx,
        lists_read(clock, seconds=0.1) as read,
    ):
        streams = [a, b, c]
        for stream in streams:
            assert stream.read()
        read.clear()
        heard: list[list[bool]] = [[], [], []]
        # Ten seconds of a commit before each stream's poll, a quarter of a second apart: the pause set and lifted.
        for n in range(40):
            for i, stream in enumerate(streams):
                (_resume if (n * 3 + i) % 2 else _pause)(ctx)
                heard[i] += loops(stream.read())
            clock.now += 0.25
        # A tenth of the time, where a read for each stream at each poll is 120. None waits for ever.
        assert len(read) <= 12
        assert all(heard)
        # Once the commits end, each stream hears the last of them.
        _pause(ctx)
        for _ in range(3):
            clock.now += 2
            for i, stream in enumerate(streams):
                heard[i] += loops(stream.read())
        assert [h[-1] for h in heard] == [True, True, True]


def _pause(ctx: Context) -> None:
    pause.pause(ctx.conn, channel="cli")


def _resume(ctx: Context) -> None:
    pause.resume(ctx.conn)
