import fcntl
import os
import sys
from pathlib import Path
from typing import Final
from unittest import mock

import pytest

from canopy.infra import lock
from canopy.infra.procs import SubprocessRunner

#: Try the lock from another process, the way a second `canopy tick` would.
TRY_LOCK: Final = """
import sys
from pathlib import Path
from canopy.infra import lock
try:
    with lock.hold(Path(sys.argv[1])):
        print("acquired")
except lock.LockBusyError:
    print("busy")
"""


def try_from_other_process(tmp_path: Path, path: Path) -> str:
    script = tmp_path / "try_lock.py"
    script.write_text(TRY_LOCK)
    result = SubprocessRunner().run([sys.executable, str(script), str(path)])
    assert result.ok, result.stderr
    return result.stdout.strip()


def test_second_holder_is_refused_and_lock_is_reusable(tmp_path: Path) -> None:
    path = tmp_path / "state" / "lock"
    with lock.hold(path):
        with pytest.raises(lock.LockBusyError), lock.hold(path):
            pass
        assert path.read_text().strip().isdigit()
    with lock.hold(path):
        pass


def test_other_process_is_refused_while_held(tmp_path: Path) -> None:
    path = tmp_path / "lock"
    with lock.hold(path):
        assert try_from_other_process(tmp_path, path) == "busy"
    assert try_from_other_process(tmp_path, path) == "acquired"


@pytest.mark.parametrize("taker", ["hold", "take"])
def test_a_lock_another_process_tests_in_that_instant_is_still_taken(tmp_path: Path, taker: str) -> None:
    """`held` takes the lock for an instant to test it, so a process that tries it then is not told it is held.

    As the loop that `canopy daemon start` started takes its lock while the start tests it (`daemon._await_lock`).
    """
    path = tmp_path / "lock"
    real = fcntl.flock
    tries: list[int] = []

    def tested_at_first(fd: int, operation: int) -> None:
        tries.append(operation)
        if len(tries) == 1:
            raise BlockingIOError  # the other process's test holds it, and lets it go at once
        real(fd, operation)

    with mock.patch.object(fcntl, "flock", autospec=True, side_effect=tested_at_first):
        if taker == "hold":
            with lock.hold(path):
                pass
        else:
            os.close(lock.take(path))

    assert tries[:2] == [fcntl.LOCK_EX | fcntl.LOCK_NB] * 2
