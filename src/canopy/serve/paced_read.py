"""One read shared by every caller that waits for it, and spaced by what it costs, for the event streams (live.py).

Every open page has a stream, and each used to read every list again for itself at each commit: while runs work, that
is several commits a second, so a few open pages kept a processor busy, under the GIL the loop shares. Here a read one
stream makes answers every other that waits for a change it holds, and the next starts only once the last's cost is a
small share of the time since, however many streams wait and however often the journal changes.
"""

from __future__ import annotations

from dataclasses import dataclass
from threading import Lock
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Callable

#: How long after a read the next may start, in times what the read took: reads take a tenth of the time at most.
REST: Final = 9
#: The longest that wait may be, in seconds, so one read a busy machine held up leaves no page behind for long.
MAX_REST_SECONDS: Final = 5.0


@dataclass(frozen=True)
class Reading[T]:
    """What a read found, and when it began: it holds every change made before then."""

    began: float
    #: What it was read under, such as the config: it answers only a caller under the same object.
    under: object
    found: T


class PacedRead[T]:
    """Keeps the latest reading, for each caller it answers, and spaces the reads."""

    def __init__(self) -> None:
        """Keep nothing yet; the first read may start at once."""
        #: Held through a read, so callers that wait for one are answered by it rather than starting another.
        self._lock = Lock()
        self._latest: Reading[T] | None = None
        #: When the next read may start, on the callers' clock.
        self._next = 0.0

    def after(
        self,
        changed: float,
        under: object,
        read: Callable[[], T],
        *,
        clock: Callable[[], float],
        at_once: bool = False,
    ) -> Reading[T] | None:
        """A reading under `under` that began after `changed`, on `clock`: the latest, or one `read` makes now.

        With `at_once`, it reads without waiting for its turn, as a page just opened needs its first lists.

        Returns:
            The reading; None while it is too soon after the last read, for the caller to ask again later.
        """
        with self._lock:
            latest = self._latest
            if latest is not None and latest.under is under and latest.began > changed:
                return latest
            began = clock()
            if not at_once and began < self._next:
                return None
            reading = Reading(began, under, read())
            ended = clock()
            self._next = ended + min((ended - began) * REST, MAX_REST_SECONDS)
            self._latest = reading
            return reading
