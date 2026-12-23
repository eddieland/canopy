"""A detached run part-way through its work, which the world holds there, lets go on, or kills for real.

`InlineRunner.execute` runs a `canopy _run` in this process from start to end, so nothing can happen while it works,
and an exception raised in it still runs its `finally`s, which a SIGKILL does not. `start` runs it in a fork of this
process instead, which stops at a stage of the run and waits: `goes_on` lets it end, and killing it is a SIGKILL, so
what the run left behind there is what a killed `_run` leaves. The fork is a copy of the world as it was, so it plays
its agent as this process would have, and what it changes is on disk alone.
"""

from __future__ import annotations

import contextlib
import os
import signal
import traceback
import warnings
from collections.abc import Callable, Generator, Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING, Final, Literal, assert_never
from unittest import mock

from canopy.core import conversation
from canopy.infra import procs
from canopy.runs import checkpoint, tidy
from tests.soak.deaths import around

if TYPE_CHECKING:
    from tests.soak.clock import Clock
    from tests.soak.inline import InlineRunner, Proc

#: A stage of a `canopy _run`: it has claimed its run and no more; its agent has just started; its agent has ended and
#: nothing it did is recorded; its slots are back and its row is open; its row is closed and its lifelock's file is
#: there.
type Stage = Literal["claimed", "working", "pushed", "released", "closed"]
STAGES: Final[Sequence[Stage]] = ("claimed", "working", "pushed", "released", "closed")

#: How many pids a fork may give the processes it starts, which this process then never gives.
PIDS_A_RUN: Final = 1000
_STOPPED: Final = b"."


@dataclass
class Stopped:
    """The process of a detached run that has stopped at a stage, and the pipes that lead to it."""

    pid: int
    #: Read for what the run says: `_STOPPED`, then the traceback of what the machine raised in it, then its end.
    said: int
    #: Written once to let it go on, with the world's clock as it then is.
    go: int

    def kill(self) -> None:
        """Kill it where it is, with a SIGKILL: nothing it had left to do happens."""
        os.kill(self.pid, signal.SIGKILL)
        os.waitpid(self.pid, 0)
        self.close()

    def close(self) -> None:
        """Close the pipes, once the process is gone."""
        os.close(self.said)
        os.close(self.go)


def start(runner: InlineRunner, proc: Proc, stage: Stage, clock: Clock) -> bool:
    """Run the detached child `proc` in a process of its own until it gets to `stage`, and hold it there.

    No connection to the journal may be open here: SQLite's do not survive a fork.

    Returns:
        Whether it is held there. False when it ended before it got there: it is then over, its lifelock gone.
    """
    said, says = os.pipe()
    go, goes = os.pipe()
    with warnings.catch_warnings():
        # A test's worker has threads of pytest-xdist's, which the fork neither has nor needs.
        warnings.simplefilter("ignore", DeprecationWarning)
        pid = os.fork()
    if pid == 0:
        os.close(said)
        os.close(goes)
        # A real child is exec'd, and so holds no lifelock but its own.
        for other in runner.children.values():
            if other is not proc:
                other.release()
        _run(runner, proc, stage, clock, says=says, go=go)
    os.close(says)
    os.close(go)
    runner.skip_pids(PIDS_A_RUN)
    runner.pending.remove(proc)
    proc.stopped = Stopped(pid, said, goes)
    if os.read(said, 1) == _STOPPED:
        return True
    _ended(proc)
    return False


def goes_on(proc: Proc, clock: Clock) -> int:
    """Let `proc`, held at a stage, run to its end, at the world's time as it now is.

    Returns:
        Its exit code.
    """
    assert proc.stopped is not None
    os.write(proc.stopped.go, repr(clock.offset.total_seconds()).encode())
    return _ended(proc)


def _ended(proc: Proc) -> int:
    stopped = proc.stopped
    assert stopped is not None
    raised = b"".join(iter(lambda: os.read(stopped.said, 65536), b""))
    _, status = os.waitpid(stopped.pid, 0)
    stopped.close()
    proc.stopped = None
    proc.release()
    assert not raised, raised.decode()
    return os.waitstatus_to_exitcode(status)


def _run(runner: InlineRunner, proc: Proc, stage: Stage, clock: Clock, *, says: int, go: int) -> None:
    """The fork's whole life: run `proc`, stop once at `stage`, and exit without returning to the world's code."""
    waited = False

    def stop() -> None:
        nonlocal waited
        if waited:
            return
        waited = True
        os.write(says, _STOPPED)
        clock.offset = timedelta(seconds=float(os.read(go, 64)))

    code = 1
    try:
        with _stopping(runner, stage, stop):
            code = runner.execute(proc) or 0
    except BaseException:  # noqa: BLE001  (whatever it is, the world is told, and the fork ends)
        os.write(says, traceback.format_exc().encode())
    finally:
        os._exit(code)


@contextlib.contextmanager
def _stopping(runner: InlineRunner, stage: Stage, stop: Callable[[], None]) -> Generator[None]:
    """Until the block ends, `stop` is called as a `_run` gets to `stage`."""

    def stops(*_: object, **__: object) -> None:
        stop()

    match stage:
        case "claimed":
            patched = around(tidy, "make_objects", before=stops)
        case "working":
            patched = _as_its_agent_starts(runner, stop)
        case "pushed":
            patched = around(checkpoint, "ensure_pushed", before=stops)
        case "released":
            patched = around(conversation, "close_run", before=stops)
        case "closed":
            patched = around(procs, "drop_lifelock", before=stops)
        case _:
            assert_never(stage)
    with patched:
        yield


@contextlib.contextmanager
def _as_its_agent_starts(runner: InlineRunner, stop: Callable[[], None]) -> Generator[None]:
    plays = runner.on_agent
    assert plays is not None

    def started(argv: Sequence[str], stdin: str | None) -> Mapping[str, str] | procs.Result:
        stop()
        return plays(argv, stdin)

    with mock.patch.object(runner, "on_agent", started):
        yield
