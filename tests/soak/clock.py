"""The soak's clock: every `datetime.now` canopy reads is the real time plus what the world has let pass.

canopy has no clock of its own to fake: some forty modules read `datetime.now(UTC)`. Each is given a `datetime` whose
`now` adds the world's offset, so a cooldown, a schedule, or a retention sees simulated time, while `time.monotonic`,
which times real processes, stays real. A file's mtime is real, so the world moves the files written in a step to the
simulated time as the step ends (`Clock.stamp`), for the code that reads a file's age. SQLite reads the time itself for
a column's `strftime(..., 'now')` default, so each connection gets a `strftime` that reads this clock.
"""

from __future__ import annotations

import contextlib
import importlib
import os
import pkgutil
import sqlite3
import sys
import time
from collections.abc import Generator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, tzinfo
from pathlib import Path
from typing import Final, override
from unittest import mock

import canopy
from canopy.core import db

#: The real ones, kept for the clock's own reads.
REAL_DATETIME: Final = datetime
REAL_TIME: Final = time.time


@dataclass
class Clock:
    """How far the world's time is ahead of the real one."""

    offset: timedelta = field(default_factory=timedelta)
    #: The real time the files of the last step were stamped up to.
    stamped: float = field(default_factory=REAL_TIME)
    #: The world's times it lived twice, each from when a clock set back read to when it was: an order read from two
    #: times in one is a guess.
    twice: list[tuple[datetime, datetime]] = field(default_factory=list)

    def now(self) -> datetime:
        """The world's time."""
        return REAL_DATETIME.now(UTC) + self.offset

    def passes(self, delta: timedelta) -> None:
        """Move the world's time by `delta`, back if it is negative, as a clock set back would."""
        if delta < timedelta():
            now = self.now()
            self.twice.append((now + delta, now))
        self.offset += delta

    def stamp(self, *roots: Path) -> None:
        """Move each file under `roots` written since the last stamp to the world's time, as written then."""
        since, self.stamped = self.stamped, REAL_TIME()
        ahead = self.offset.total_seconds()
        if not ahead:
            return
        for root in roots:
            for directory, _, names in os.walk(root):
                for name in names:
                    path = Path(directory) / name
                    try:
                        found = path.lstat()
                    except OSError:
                        continue
                    # One already stamped reads as later than now; one written this step, as between the two stamps.
                    if since - 1 <= found.st_mtime <= self.stamped + 1:
                        with contextlib.suppress(OSError):
                            os.utime(path, (found.st_atime + ahead, found.st_mtime + ahead), follow_symlinks=False)

    def _strftime(self, *args: float | str | None) -> str | None:
        """SQLite's own `strftime`, given the world's time where it is asked for `'now'`."""
        now = self.now().strftime("%Y-%m-%d %H:%M:%S.%f")
        given = [now if arg == "now" else arg for arg in args]
        with contextlib.closing(sqlite3.connect(":memory:")) as plain:
            [[said]] = plain.execute(f"SELECT strftime({', '.join('?' * len(given))})", given)
        return str(said) if said is not None else None

    @contextlib.contextmanager
    def installed(self) -> Generator[None]:
        """Until the block ends, every module of canopy reads this clock as `datetime.now` and `time.time`."""
        clock = self

        class _Meta(type(REAL_DATETIME)):
            @override
            def __instancecheck__(cls, instance: object) -> bool:
                return isinstance(instance, REAL_DATETIME)

            @override
            def __subclasscheck__(cls, subclass: type) -> bool:
                return issubclass(subclass, REAL_DATETIME)

        class SoakDatetime(REAL_DATETIME, metaclass=_Meta):
            """`datetime`, whose `now` is the world's."""

            @classmethod
            def now(cls, tz: tzinfo | None = None) -> datetime:  # type: ignore[override]
                return REAL_DATETIME.now(tz) + clock.offset

        def ahead() -> float:
            return REAL_TIME() + clock.offset.total_seconds()

        connect = db.connect

        def connected(path: Path) -> sqlite3.Connection:
            conn = connect(path)
            conn.create_function("strftime", -1, self._strftime)
            return conn

        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(db, "connect", autospec=True, side_effect=connected))
            for module in _modules():
                if getattr(module, "datetime", None) is REAL_DATETIME:
                    stack.enter_context(mock.patch.object(module, "datetime", SoakDatetime))
            stack.enter_context(mock.patch.object(time, "time", autospec=True, side_effect=ahead))
            yield


def _modules() -> list[object]:
    """Every module of canopy, imported, so one a command would import later reads the clock too."""
    for found in pkgutil.walk_packages(canopy.__path__, "canopy."):
        if "__main__" not in found.name and "serve.mock" not in found.name:
            with contextlib.suppress(ImportError):
                importlib.import_module(found.name)
    return [module for name, module in sys.modules.items() if name == "canopy" or name.startswith("canopy.")]
