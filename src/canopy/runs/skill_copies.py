"""Each worker's and planner's own copy of the skills it is offered from outside where it starts (DESIGN §13).

Neither reaches a directory outside where it starts (TRUST_MODEL T4), so a skill in the operator's home that tells
the agent to read or run a file beside its `SKILL.md` gave it that `SKILL.md` alone, which the runtime reads for it.
Allowing the run the skill's directory would let a worker, which writes and runs commands, change the operator's skill
for every later run, theirs included. So each run gets its own copy instead, made afresh where it starts before its
agent does: of every skill the runtime offers its agent from a directory outside it, as the runtime's own answer
names them (`canopy.core.run_offers`). canopy's plugin, told where the copies are (`ENV`), has the result of each
call that loads a copied skill name the copy as the skill's directory, and its files there, so what the agent reads
and runs is the copy, and what it changes there is removed with the next run's copies.

A copy is the run's to change and the next run's to remove, so it is its owner's to write whatever the skill's mode,
which canopy's own skills, in its read-only snapshot, would otherwise give it (#2770). A copy is of the skill's
directory as it is otherwise: a link inside it stays a link, so what it names outside the run is still
refused, and a directory past `MAX_FILES` or `MAX_BYTES` is not copied, so the run has that skill's `SKILL.md` alone,
as before.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import stat
from pathlib import Path
from typing import TYPE_CHECKING, Final

from canopy.infra import trees
from canopy.runs import attachments
from canopy.runtime.definitions import MAX_SKILL_NAME, SKILL_NAME_RE

if TYPE_CHECKING:
    from collections.abc import Iterable

    from canopy.infra import logs
    from canopy.runtime.agents import AgentOffer

#: The directory, where a run starts, its copies are in, one directory each named for its skill.
RUN_DIR: Final = ".canopy-skills"
#: The variable that names that directory to canopy's plugin.
ENV: Final = "CANOPY_SKILL_COPIES"
#: How long a run waits, before its agent starts, for the runtime to say what it is offered.
WAIT_SECONDS: Final = 30
#: The most files and bytes a skill's directory may hold to be copied, links counted as files and never followed.
MAX_FILES: Final = 1000
MAX_BYTES: Final = 16 * 1024 * 1024


def clear(directory: Path) -> None:
    """Remove a run's copies at `directory`, never following a link, so a run never meets an earlier run's.

    Raises:
        OSError: something at `directory` could not be removed.
    """
    attachments.clear(directory)


def place(directory: Path, offer: AgentOffer, *, within: Iterable[Path], log: logs.TickAdapter) -> list[str]:
    """Copy each skill `offer` gives the run from outside `within`, the directories it reaches, into `directory`.

    `directory` is made afresh, readable only by the operator, when there is a skill to copy. A skill whose copy fails
    is logged and left out, as is one past the limits: the run then has its `SKILL.md` alone.

    Returns:
        The names of the skills copied, sorted.
    """
    inside = [Path(p).resolve() for p in within]
    wanted = sorted((name, Path(src)) for name, src in offer.skill_dirs.items() if _copied(name, Path(src), inside))
    copied: list[str] = []
    for name, source in wanted:
        over = _over_limits(source)
        if over is not None:
            log.warning("skill not copied for the run", extra={"skill": name, "reason": over})
            continue
        try:
            directory.mkdir(mode=0o700, exist_ok=True)
            shutil.copytree(source, directory / name, symlinks=True)
            _make_writable(directory / name)
        except OSError as e:
            log.warning("skill not copied for the run", extra={"skill": name, "reason": str(e)})
            with contextlib.suppress(OSError):
                trees.remove(directory / name)
            continue
        copied.append(name)
    return copied


# Whether skill `name`, read from `source`, is one to copy: named so its copy is one path component, and outside.
def _copied(name: str, source: Path, inside: Iterable[Path]) -> bool:
    if len(name) > MAX_SKILL_NAME or SKILL_NAME_RE.fullmatch(name) is None:
        return False
    try:
        real = source.resolve(strict=True)
    except OSError:
        return False
    return real.is_dir() and not any(real.is_relative_to(p) for p in inside)


# Why the directory at `source` is too big to copy, or None when it is not: its files are counted against `MAX_FILES`
# and `MAX_BYTES` without following a link inside it.
def _over_limits(source: Path) -> str | None:
    files = size = 0
    for root, dirs, names in os.walk(source, followlinks=False):
        for entry in [*names, *(d for d in dirs if (Path(root) / d).is_symlink())]:
            files += 1
            try:
                size += (Path(root) / entry).lstat().st_size
            except OSError:
                continue
            if files > MAX_FILES:
                return f"more than {MAX_FILES} files"
            if size > MAX_BYTES:
                return f"more than {MAX_BYTES // (1024 * 1024)} MiB"
    return None


# Give the copy at `root` its owner's write permission throughout, a directory's search permission too, never following
# a link: a copy keeps its source's mode, and canopy's own skills come from its read-only snapshot.
def _make_writable(root: Path) -> None:
    for parent, dirs, names in os.walk(root, followlinks=False):
        for entry in [Path(parent), *(Path(parent) / n for n in [*dirs, *names])]:
            info = entry.lstat()
            if stat.S_ISLNK(info.st_mode):
                continue
            extra = stat.S_IRWXU if stat.S_ISDIR(info.st_mode) else stat.S_IRUSR | stat.S_IWUSR
            entry.chmod(stat.S_IMODE(info.st_mode) | extra)
