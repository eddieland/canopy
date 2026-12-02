"""One computation per key at a time, and only a few at once, for the server's heavy reads (single_flight.py)."""

import threading
from collections.abc import Callable, Generator, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from typing import Final, override
from unittest import mock

import pytest

from canopy.core.context import Context
from canopy.serve import report_views, single_flight
from canopy.serve.backend import Backend
from canopy.serve.schema.ci import CiReport
from canopy.serve.single_flight import SingleFlight
from tests.canopy.web_helpers import client

#: Seconds a test waits for a condition before it fails.
DEADLINE: Final = 10.0


class Seen:
    """What the computations and their callers did, counted under one condition a test waits on."""

    def __init__(self) -> None:
        """Count nothing yet."""
        #: Notified on every change to the counts below.
        self.changed = threading.Condition()
        #: Computations started.
        self.computed = 0
        #: Computations running now.
        self.running = 0
        #: The most running at once.
        self.most = 0
        #: Callers that found their key computing and waited for its result.
        self.joined = 0
        #: Callers that asked for a slot to compute in.
        self.asked = 0
        #: Set by the test to let every computation end.
        self.release = threading.Event()

    def until(self, condition: Callable[[], bool]) -> None:
        """Wait for `condition` to hold, failing the test past DEADLINE."""
        with self.changed:
            assert self.changed.wait_for(condition, timeout=DEADLINE)

    def count(self, name: str) -> None:
        """Add one to the count `name`, and wake the test."""
        with self.changed:
            setattr(self, name, getattr(self, name) + 1)
            self.changed.notify_all()

    def computes[T](self, result: T) -> Callable[[], T]:
        """A computation that runs until the test releases it, then returns `result`."""

        def compute() -> T:
            with self.changed:
                self.computed += 1
                self.running += 1
                self.most = max(self.most, self.running)
                self.changed.notify_all()
            assert self.release.wait(DEADLINE)
            with self.changed:
                self.running -= 1
                self.changed.notify_all()
            return result

        return compute


@pytest.fixture
def seen() -> Iterator[Seen]:
    """What the flights did, with the callers that join a flight and the ones that ask for a slot counted."""
    found = Seen()

    class Watched(Future[object]):
        @override
        def result(self, timeout: float | None = None) -> object:
            found.count("joined")
            return super().result(timeout)

    class Slots(threading.BoundedSemaphore):
        @override
        def acquire(self, blocking: bool = True, timeout: float | None = None) -> bool:
            found.count("asked")
            return super().acquire(blocking, timeout)

        # The base class's `__enter__` is its own `acquire`, not this one.
        __enter__ = acquire

    with (
        mock.patch.object(single_flight, "Future", Watched),
        mock.patch.object(single_flight, "BoundedSemaphore", Slots),
    ):
        yield found


def test_callers_of_one_key_share_one_computation(seen: Seen) -> None:
    """A caller that comes while its key computes gets that computation's result, and starts none."""
    flights = SingleFlight(2)
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(flights.run, "monthly", seen.computes(["first"]))
        seen.until(lambda: seen.computed == 1)
        second = pool.submit(flights.run, "monthly", seen.computes(["second"]))
        seen.until(lambda: seen.joined == 1)
        seen.release.set()
        assert first.result() == ["first"]
        assert second.result() is first.result()
    assert seen.computed == 1
    # Nothing is kept once it ends: the next caller computes again.
    assert flights.run("monthly", lambda: ["again"]) == ["again"]


def test_each_key_computes_on_its_own(seen: Seen) -> None:
    """Callers of different keys each compute, side by side."""
    flights = SingleFlight(2)
    with ThreadPoolExecutor(2) as pool:
        ci = pool.submit(flights.run, ("ci", 30), seen.computes("ci 30"))
        week = pool.submit(flights.run, ("ci", 7), seen.computes("ci 7"))
        seen.until(lambda: seen.running == 2)
        seen.release.set()
        assert (ci.result(), week.result()) == ("ci 30", "ci 7")
    assert (seen.computed, seen.joined) == (2, 0)


def test_an_exception_reaches_every_caller_of_its_key(seen: Seen) -> None:
    """A computation that raises raises in its caller and in each caller that waited on it."""
    flights = SingleFlight(2)
    broke = RuntimeError("journal gone")

    def breaks() -> str:
        seen.computes("never")()
        raise broke

    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(flights.run, "ci", breaks)
        seen.until(lambda: seen.computed == 1)
        second = pool.submit(flights.run, "ci", seen.computes("second"))
        seen.until(lambda: seen.joined == 1)
        seen.release.set()
        for caller in (first, second):
            with pytest.raises(RuntimeError) as raised:
                caller.result()
            assert raised.value is broke
    assert seen.computed == 1
    # The failure is not kept either.
    assert flights.run("ci", lambda: "recovered") == "recovered"


def test_only_a_few_keys_compute_at_once(seen: Seen) -> None:
    """Past the limit, a key waits for a computation to end before it computes."""
    flights = SingleFlight(2)
    with ThreadPoolExecutor(3) as pool:
        calls = [pool.submit(flights.run, key, seen.computes(key)) for key in ("monthly", "ci", "connectors")]
        seen.until(lambda: seen.asked == 3 and seen.running == 2)
        assert seen.computed == 2
        seen.release.set()
        assert [c.result() for c in calls] == ["monthly", "ci", "connectors"]
    assert (seen.computed, seen.most) == (3, 2)


def test_a_reload_joins_the_report_still_computing(backend: Backend, seen: Seen) -> None:
    """A second read of the CI report, while the first still computes it, gets the first's answer: one computation."""
    c = client(None, backend)
    with held(report_views.ci_report, seen), ThreadPoolExecutor(3) as pool:
        first = pool.submit(c.get, "/api/reports/ci", params={"days": 30})
        seen.until(lambda: seen.computed == 1)
        again = pool.submit(c.get, "/api/reports/ci", params={"days": 30})
        seen.until(lambda: seen.joined == 1)
        # Another window is another computation.
        week = pool.submit(c.get, "/api/reports/ci", params={"days": 7})
        seen.until(lambda: seen.computed == 2)
        seen.release.set()
        assert first.result().status_code == again.result().status_code == week.result().status_code == 200
        assert again.result().json() == first.result().json()
        assert week.result().json()["days"] == 7
    assert seen.computed == 2


@contextmanager
def held(report: Callable[[Backend, Context, int], CiReport], seen: Seen) -> Generator[None]:
    """`report_views`' `report`, counted in `seen` and held until the test releases it."""

    def computes(backend: Backend, ctx: Context, days: int) -> CiReport:
        seen.computes(None)()
        return report(backend, ctx, days)

    with mock.patch.object(report_views, report.__name__, autospec=True, side_effect=computes):
        yield
