"""One computation per key at a time, and only a few at once, for the reads too heavy to start twice.

A sync handler runs on to its end after the browser gives up on it, and the server's threads share one GIL with the
loop's. So a read asked again while the same one runs, as a reload asks, waits for that one's result rather than
starting another, and the computations wait for one of a few slots, since more at once under one GIL finish none
sooner. Nothing is kept once a computation ends: the next ask computes again.
"""

from __future__ import annotations

from concurrent.futures import Future
from threading import BoundedSemaphore, Lock
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from collections.abc import Callable, Hashable


class SingleFlight:
    """Computes each key once for every caller that asks for it while it runs, and at most `limit` keys at once."""

    def __init__(self, limit: int) -> None:
        """Let at most `limit` computations run at once."""
        #: Held while `_flights` is read or changed.
        self._lock = Lock()
        #: Each key computing, or waiting for a slot to, as the future its other callers wait on.
        self._flights: dict[Hashable, Future[object]] = {}
        #: Taken by each computation while it runs.
        self._slots = BoundedSemaphore(limit)

    def run[T](self, key: Hashable, compute: Callable[[], T]) -> T:
        """`compute`'s result, from the computation of `key` running now if there is one, or one started for it.

        A caller that finds none computes, once one of the slots is free; callers that come while it waits or runs
        wait for its end, and get its result or its exception.

        Returns:
            What `compute`, this caller's or the one that came first, returned.
        """
        with self._lock:
            flight = self._flights.get(key)
            first = flight is None
            if flight is None:
                flight = self._flights[key] = Future()
        if not first:
            # The first caller's compute ran for the same key, so it returned this caller's T.
            return cast("T", flight.result())
        try:
            with self._slots:
                found = compute()
        except BaseException as e:
            self._land(key)
            flight.set_exception(e)
            raise
        self._land(key)
        flight.set_result(found)
        return found

    def _land(self, key: Hashable) -> None:
        # Before the waiters are answered, so a caller that comes after the result is set computes afresh.
        with self._lock:
            del self._flights[key]
