"""Which release of the runtime is installed on this machine (DESIGN §13), and whether canopy runs it.

`canopy doctor` asks it before a first tick: a runtime too old to honor canopy's definitions fails late and far from its
cause, in a run. Which command prints the release, how it is read, and the oldest canopy runs, are the implementation's.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from canopy.infra import procs
from canopy.runtime.implementation import one, pick, two

if TYPE_CHECKING:
    from canopy.runtime.implementation import Version

#: How long the runtime may take to print its release.
TIMEOUT_SECONDS: Final = 30


@dataclass(frozen=True)
class Release:
    """The runtime's release as it printed it, the oldest canopy runs, and why it could not be read, if it could not."""

    #: The release it printed, `major.minor.patch`; None when it printed none.
    found: str | None
    #: The oldest release canopy runs, `major.minor.patch`; None when any will do.
    least: str | None
    #: What installs a release canopy runs.
    upgrade: str
    #: Why its release could not be read: it is not on PATH, did not answer in time, or printed none. None when read.
    problem: str | None = None

    @property
    def too_old(self) -> bool:
        """Whether the release it printed is older than the oldest canopy runs."""
        if self.found is None or self.least is None:
            return False
        return _numbers(self.found) < _numbers(self.least)


def installed(runner: procs.Runner, *, version: Version) -> Release:
    """Ask the runtime `version` runs, as canopy's own questions start it, which release it is.

    Returns:
        What it printed, read; `problem` set when it could not be started, failed, timed out, or printed no release.
    """
    oldest = pick(version, one.release, two.release).LEAST
    least = ".".join(map(str, oldest)) if oldest is not None else None
    upgrade = pick(version, one.release, two.release).UPGRADE
    argv = pick(version, one.release, two.release).ARGV
    try:
        result = runner.run(argv, timeout=TIMEOUT_SECONDS)
    except procs.CommandNotFoundError:
        return Release(None, least, upgrade, f"`{argv[0]}` is not on PATH")
    except procs.ProcError as e:
        return Release(None, least, upgrade, f"`{' '.join(argv)}` could not start: {e}")
    if result.timed_out:
        return Release(None, least, upgrade, f"`{' '.join(argv)}` did not answer in {TIMEOUT_SECONDS} seconds")
    found = pick(version, one.release, two.release).parse(result.stdout) if result.ok else None
    if found is None:
        said = f"exited {result.returncode}" if not result.ok else "printed no release"
        return Release(None, least, upgrade, f"`{' '.join(argv)}` {said}")
    return Release(".".join(map(str, found)), least, upgrade)


def _numbers(release: str) -> tuple[int, ...]:
    return tuple(int(n) for n in release.split("."))
