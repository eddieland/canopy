"""A round's copy of its exploration's sources (DESIGN §47): what its message is made from, and the hash of every file.

Before a round canopy copies each source the operator named into the round's desk, `desk/sources/<name>/`, and gives
the agent the text of the copies in its message (`texts`), never the operator's files. What a source holds is whatever
anyone wrote there, so the copy is made in code and bounded (TRUST_MODEL T3): regular files of UTF-8 text only, never
through a link, never a hidden file or one the runtime would read as its config or instructions, each file, each
source, and the round bounded in files and bytes. What is left out is counted, never named to the agent. The copies
are removed before the agent starts, and again when the round is settled (`clear`): what the journal remembers of a
file is its hash and dates.
"""

from __future__ import annotations

import contextlib
import hashlib
import itertools
import json
import os
import re
import shutil
import stat
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Final

from canopy.core import exploration_brief, memory_text
from canopy.core.exploration_age import Dates, Files
from canopy.core.vocab import ExplorationSourceKind, SourceState
from canopy.runtime import project_config

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping, Sequence

    from canopy.core import records
    from canopy.core.exploration_rounds import Turns
    from canopy.runtime.implementation import Version

#: The most bytes of one file canopy copies: a larger file is left out, never cut.
MAX_FILE_BYTES: Final = 512 * 1024
#: The most bytes of the sources' text one round's message holds, as the message writes it (`texts`): some 65,000
#: tokens of English, which leaves room for the rest of a round in the smallest context canopy's agents are likely to
#: run in. A file past it alone is hashed and named, never copied: no round could be given it.
MAX_TEXT_BYTES: Final = 256 * 1024
#: The most files of one source canopy copies.
MAX_SOURCE_FILES: Final = 400
#: The most bytes canopy copies for a round, over all its sources: more than a round's message holds
#: (`MAX_TEXT_BYTES`), so that what does not fit one round is known by name, and comes round in another. The files it
#: only hashes, past `MAX_TEXT_BYTES` alone, have as much again.
MAX_ROUND_BYTES: Final = 16 * 1024 * 1024
#: The part of `MAX_ROUND_BYTES` kept for each source not yet copied, so that a large one leaves room for the next.
_KEPT_FOR_EACH: Final = 16
#: The most entries of a round's sources canopy looks at: past it the walk ends, and the rest is left out.
MAX_ENTRIES: Final = 20_000
#: How many directories deep canopy walks a source: what lies deeper is left out, and counted once.
MAX_DEPTH: Final = 32
#: Directories never walked: version control's, and installed packages.
SKIPPED_DIRS: Final = frozenset({".git", ".hg", "node_modules", ".venv", "__pycache__"})
#: The directory of a desk that holds the copies, each source's under its name.
SOURCES_DIR: Final = "sources"
#: Where each exploration's directory is, in the state directory: the operator's only.
EXPLORATIONS_DIR: Final = "explorations"
#: The directory of an exploration's that holds its rounds' logs, and what is beside each.
RUNS_DIR: Final = "runs"


@dataclass(frozen=True)
class Copied:
    """One named source as a round has it."""

    #: The name the operator gave the source.
    name: str
    #: Each file canopy read, by its path inside the source, with the sha256 of its bytes: copied, but for `too_large`.
    files: Mapping[str, str]
    #: The bytes of those files.
    bytes: int
    #: How many files and directories were left out: links, hidden names, what is not UTF-8 text, and what is past a
    #: bound.
    left_out: int
    #: Why the source could not be read, in canopy's words; None when it could.
    problem: str | None
    #: The paths of `files` past `MAX_TEXT_BYTES` alone, which were hashed and not copied.
    too_large: Collection[str] = frozenset()
    #: Modification and claimed fetch dates from the same open file whose bytes were hashed.
    origins: Mapping[str, tuple[str | None, str | None]] = field(default_factory=dict)
    #: Why entries were left out at copy time. Keep counts alone, never skipped names.
    skipped: Mapping[str, int] = field(default_factory=dict)

    @property
    def digest(self) -> str:
        """Hash the source as copied: equal for two rounds exactly when every file's path and bytes are.

        Returns:
            The sha256 over the sorted `(path, sha256)` pairs.
        """
        whole = hashlib.sha256()
        for path, sha in sorted(self.files.items()):
            whole.update(f"{path}\0{sha}\n".encode())
        return whole.hexdigest()


@dataclass(frozen=True)
class Snapshot:
    """A round's sources as canopy copied them."""

    sources: Sequence[Copied]

    @property
    def readable(self) -> bool:
        """Whether any source has a file the round can read."""
        return any(source.files for source in self.sources)

    def files(self) -> dict[str, dict[str, str]]:
        """Return each source's files with their hashes, by the source's name: what a round's reads are held to."""
        return {source.name: dict(source.files) for source in self.sources}

    def problems(self) -> str:
        """Return why each source could not be read, or holds nothing canopy copies, in canopy's words."""
        return "; ".join(f"{s.name}: {s.problem or 'it holds no file canopy copies'}" for s in self.sources)

    def dates(self, turns: Turns, started_at: str) -> dict[tuple[str, str], Dates]:
        """Return each file's dates, including files the round has no room to read."""
        files: dict[tuple[str, str], Dates] = {}
        for source in self.sources:
            for path, sha in source.files.items():
                first, seen = turns.first_seen.get((source.name, path, sha), (turns.last + 1, started_at))
                modified, fetched = source.origins[path]
                files[source.name, path] = Dates(
                    first,
                    seen,
                    modified,
                    fetched if fetched and fetched <= seen[:10] else None,
                )
        return files

    def to_json(
        self,
        *,
        dates: Files,
        given: Collection[tuple[str, str]],
        too_large: Collection[tuple[str, str]],
        changed: Collection[str] = (),
    ) -> str:
        """Write it as the journal keeps a round's snapshot (`exploration_rounds.sources_json`).

        `given` is each file whose text the round's message holds, and `too_large` each no message could, as a source's
        name and a path inside it.

        Returns:
            A JSON array with, for each source, its `name`, `digest`, the count of its `files`, its `bytes`, its
            `left_out`, its `problem`, `hashes`, each file's sha256 by its path, and the paths `given` and `too_large`,
            the files' dates and counts by reason for entries skipped at copy time.
        """
        return json.dumps(
            [
                {
                    "name": s.name,
                    **({"changed": True} if s.name in changed else {}),
                    "digest": s.digest,
                    "files": len(s.files),
                    "bytes": s.bytes,
                    "left_out": s.left_out,
                    "skipped": dict(s.skipped),
                    "problem": s.problem,
                    "hashes": dict(sorted(s.files.items())),
                    "dates": {path: dates[s.name, path].stored() for path in s.files},
                    "given": sorted(path for path in s.files if (s.name, path) in given),
                    "too_large": sorted(path for path in s.files if (s.name, path) in too_large),
                }
                for s in self.sources
            ],
        )


def desk_of(state_dir: Path, exploration_id: int) -> Path:
    """Return the desk of exploration `exploration_id`'s rounds, `<state_dir>/explorations/<id>/desk`."""
    return state_dir / EXPLORATIONS_DIR / str(exploration_id) / "desk"


def copied(state_dir: Path) -> list[tuple[int, Path]]:
    """Return each exploration whose desk holds copies of its sources, with the desk, by id."""
    desks = (
        (path.parent, path.parent.parent.name) for path in (state_dir / EXPLORATIONS_DIR).glob(f"*/desk/{SOURCES_DIR}")
    )
    return sorted((int(name), desk) for desk, name in desks if name.isdecimal())


def runs_dir(state_dir: Path, exploration_id: int) -> Path:
    """Return where exploration `exploration_id`'s rounds log, made mode 0700 with its parents if it was missing."""
    path = state_dir / EXPLORATIONS_DIR / str(exploration_id) / RUNS_DIR
    for made in (path.parent.parent, path.parent, path):
        made.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def snapshot(proposals: Sequence[records.ExplorationSource], desk: Path, *, version: Version) -> Snapshot:
    """Replace `desk`'s copies with a fresh copy of each accepted source, bounded, and hash every file.

    The desk is emptied first, whatever it held, no link followed, then made mode 0700: it holds nothing but
    `sources/`, each source's files under its name, mode 0600. A source that is a file is copied under its own name.
    Entries are taken in sorted order, so what a bound leaves out is the same from round to round, but in a directory
    with more entries than the round may still look at, where it is whichever the listing gives first.

    Args:
        proposals: The resources of the exploration, in proposal order.
        desk: Where its round's agent starts, once the copies are gone.
        version: The runtime's version, which names the files it would read as config or instructions.

    Returns:
        Each source as copied, in the order the operator named them.

    Raises:
        OSError: the desk could not be emptied or written.
    """
    _empty(desk)
    # Each level the operator's only, as the runs' directory beside it is.
    for made in (desk.parent.parent, desk.parent, desk):
        made.mkdir(mode=0o700, parents=True, exist_ok=True)
    desk.chmod(0o700)
    root = desk / SOURCES_DIR
    root.mkdir(mode=0o700)
    budget = _Budget(version, bytes_left=MAX_ROUND_BYTES, hashed_left=MAX_ROUND_BYTES, entries_left=MAX_ENTRIES)
    copied: list[Copied] = []
    named = [s for s in proposals if s.state is SourceState.ACCEPTED]
    for later, source in zip(reversed(range(len(named))), named, strict=True):
        budget.kept = later * (MAX_ROUND_BYTES // _KEPT_FOR_EACH)
        into = root / source.name
        into.mkdir(mode=0o700)
        copied.append(_copy_source(source, into, budget))
    return Snapshot(tuple(copied))


def preview(source: records.ExplorationSource, *, version: Version) -> tuple[int, str]:
    """Read a proposed file only for an explicit operator preview.

    Returns:
        Its size and up to five lines, never stored or passed to a round.

    Raises:
        OSError: the path cannot be opened without following a link.
        ValueError: it is not a proposed regular text file.
    """
    path = Path(source.path)
    if source.kind is not ExplorationSourceKind.FILE or source.state is not SourceState.PROPOSED:
        raise ValueError("not a proposed file")
    if (
        not path.is_absolute()
        or any(p.startswith(".") for p in path.parts)
        or project_config.reads(path.name, version=version)
        or not _citable(path.name)
    ):
        raise ValueError("not a previewable path")
    with contextlib.closing(_Fd(_directory(path.parent))) as parent:
        # Do not even open a device, socket or pipe just to check its kind.
        before = os.stat(path.name, dir_fd=parent.fd, follow_symlinks=False)
        if not stat.S_ISREG(before.st_mode):
            raise ValueError("not a regular file")
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY, dir_fd=parent.fd)
        with contextlib.closing(_Fd(fd)):
            found = os.fstat(fd)
            if not stat.S_ISREG(found.st_mode) or not os.path.samestat(before, found):
                raise ValueError("not the same file")
            data = os.read(fd, 2048)
    if b"\0" in data:
        raise ValueError("not text")
    lines = data.decode("utf-8", errors="replace").splitlines()[:5]
    return found.st_size, "\n".join(memory_text.visible(line) for line in lines)


def _directory(path: Path) -> int:
    # Pin every ancestor as we go. A realpath check alone races a rename to a symlink.
    flags = os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW
    fd = os.open("/", flags)
    for part in path.parts[1:]:
        with contextlib.closing(_Fd(fd)):
            fd = os.open(part, flags, dir_fd=fd)
    return fd


def clear(desk: Path) -> None:
    """Remove the copies in `desk`, as a settled round leaves it: a desk that is missing has none.

    A `sources` that is a link is unlinked, never followed. What cannot be removed is left: the next round's
    `snapshot` empties the desk before it copies, and fails when it cannot.
    """
    with contextlib.suppress(OSError):
        _remove(desk / SOURCES_DIR)


def _empty(desk: Path) -> None:
    """Leave `desk` missing or an empty directory: nothing a round or anyone else left there meets the next round.

    A desk that is a link or a file is unlinked, and so is each link or file in one that is a directory.
    """
    try:
        found = desk.lstat()
    except FileNotFoundError:
        return
    if not stat.S_ISDIR(found.st_mode):
        desk.unlink()
        return
    with os.scandir(desk) as entries:
        held = [Path(entry.path) for entry in entries]
    for path in held:
        _remove(path)


def _remove(path: Path) -> None:
    """Remove `path`, whatever it is: a directory with all it holds, and a link or a file unlinked, never followed."""
    try:
        found = path.lstat()
    except FileNotFoundError:
        return
    if stat.S_ISDIR(found.st_mode):
        shutil.rmtree(path)
    else:
        path.unlink()


@dataclass
class _Budget:
    """What one round's copy may still take, counted across its sources."""

    version: Version
    bytes_left: int
    #: The bytes it may still read of files it only hashes.
    hashed_left: int
    entries_left: int
    #: The part of `bytes_left` that is kept for the sources after this one.
    kept: int = 0


@dataclass
class _Taken:
    """What was copied of one source so far."""

    files: dict[str, str] = field(default_factory=dict)
    origins: dict[str, tuple[str | None, str | None]] = field(default_factory=dict)
    too_large: set[str] = field(default_factory=set)
    bytes: int = 0
    skipped: Counter[str] = field(default_factory=Counter)


def _copy_source(source: records.ExplorationSource, into: Path, budget: _Budget) -> Copied:
    taken = _Taken()
    if source.kind is ExplorationSourceKind.PAGE:
        problem = source.fetch_note or "not fetched yet"
        if source.page_text is not None and source.fetched_at:
            raw = source.page_text.encode()
            problem = _skip(raw, budget)
            if not problem:
                taken.origins["page.txt"] = (None, source.fetched_at[:10])
                _write(raw, "page.txt", into, taken, budget)
    else:
        problem = _copy_root(Path(source.path), into, taken, budget, kind=source.kind)
    return Copied(
        source.name,
        taken.files,
        taken.bytes,
        taken.skipped.total(),
        problem,
        frozenset(taken.too_large),
        taken.origins,
        taken.skipped,
    )


def _copy_root(  # noqa: PLR0911  (a reason each)
    path: Path,
    into: Path,
    taken: _Taken,
    budget: _Budget,
    *,
    kind: ExplorationSourceKind,
) -> str | None:
    """Copy the source at `path`, a file or a directory, into `into`.

    Returns:
        Why it could not be read, or None.
    """
    try:
        found = path.lstat()
    except FileNotFoundError:
        return "it is missing"
    except OSError as e:
        return f"it is not readable: {e.strerror}"
    if stat.S_ISLNK(found.st_mode):
        # Resolved when the exploration was opened: a link here was put in its place since.
        return "it is a link, which canopy does not follow"
    if os.path.realpath(path) != str(path):
        # Likewise a directory on the way to it: a pull can turn one in a clone into a link to anywhere.
        return "a directory on the way to it is a link, which canopy does not follow"
    if stat.S_ISDIR(found.st_mode) != (kind is ExplorationSourceKind.DIRECTORY):
        return "the source changed kind"
    if stat.S_ISREG(found.st_mode):
        try:
            parent = _directory(path.parent)
        except OSError as e:
            return f"it is not readable: {e.strerror}"
        with contextlib.closing(_Fd(parent)):
            _copy_file(parent, path.name, path.name, into=into, taken=taken, budget=budget)
        return None
    if not stat.S_ISDIR(found.st_mode):
        return "it is not a file or a directory"
    try:
        fd = _directory(path)
    except OSError as e:
        return f"it is not readable: {e.strerror}"
    with contextlib.closing(_Fd(fd)):
        _walk(fd, "", into, taken, budget, depth=1)
    return None


@dataclass(frozen=True)
class _Fd:
    """An open directory, closed with `contextlib.closing`."""

    fd: int

    def close(self) -> None:
        os.close(self.fd)


def _walk(fd: int, prefix: str, into: Path, taken: _Taken, budget: _Budget, *, depth: int) -> None:
    """Copy the files of the directory open at `fd`, whose path inside its source is `prefix`, and those beneath it.

    Every entry is opened by its name in the directory already open, never by a path, so a directory swapped for a
    link while canopy walks is not followed. No more of a listing is read than the round may still look at, so a
    directory of millions of entries costs no more than the bound; what is past it is counted as left out once. Nor
    is a directory more than `MAX_DEPTH` deep walked, so directories nested without end cost a bounded walk.
    """
    room = budget.entries_left
    listed = _listing(fd, room) if room > 0 and depth <= MAX_DEPTH else None
    if listed is None:
        taken.skipped["limit" if room <= 0 or depth > MAX_DEPTH else "unreadable"] += 1
        return
    if len(listed) > room:
        taken.skipped["limit"] += 1
    for entry in sorted(listed[:room], key=lambda entry: entry.name):
        if budget.entries_left <= 0:
            # A directory beneath this one used the rest up: what is left of this one is counted once.
            taken.skipped["limit"] += 1
            return
        budget.entries_left -= 1
        name = entry.name
        walked = _walked(entry)
        if walked is None:
            taken.skipped["hidden" if name.startswith(".") else "excluded"] += 1
        elif not walked:
            _copy_file(fd, name, f"{prefix}{name}", into=into, taken=taken, budget=budget)
        else:
            try:
                child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            except OSError:
                taken.skipped["unreadable"] += 1
                continue
            with contextlib.closing(_Fd(child)):
                _walk(child, f"{prefix}{name}/", into, taken, budget, depth=depth + 1)


def _listing(fd: int, room: int) -> list[os.DirEntry[str]] | None:
    """Read at most `room` entries and one more of the directory open at `fd`, in the order the listing gives them.

    Returns:
        The entries, one more than `room` when the directory holds more; None when it cannot be listed.
    """
    try:
        with os.scandir(fd) as found:
            return list(itertools.islice(found, room + 1))
    except OSError:
        return None


def _walked(entry: os.DirEntry[str]) -> bool | None:
    """Say what the walk does with `entry`, by its own type, never a link's target.

    Returns:
        True for a directory to walk, False for a regular file to copy, and None for what is left out: a hidden name,
        a link, a directory never walked, and a FIFO, a socket, or a device, which is never opened.
    """
    name = entry.name
    if name.startswith(".") or entry.is_symlink():
        return None
    if entry.is_dir(follow_symlinks=False):
        return None if name in SKIPPED_DIRS else True
    return False if entry.is_file(follow_symlinks=False) else None


def _copy_file(fd: int, name: str, rel: str, *, into: Path, taken: _Taken, budget: _Budget) -> None:
    """Copy the file `name` of the directory open at `fd` to `into/rel`, or count it as left out.

    One no round's message could hold is hashed and not copied, and takes nothing of what the others may.
    """
    text = _read(fd, name, rel, taken, budget)
    if isinstance(text, str):
        taken.skipped[text] += 1
        return
    _write(text, rel, into, taken, budget)


def _write(text: bytes, rel: str, into: Path, taken: _Taken, budget: _Budget) -> None:
    taken.files[rel] = hashlib.sha256(text).hexdigest()
    taken.bytes += len(text)
    if len(text) > MAX_TEXT_BYTES:
        taken.too_large.add(rel)
        budget.hashed_left -= len(text)
        return
    budget.bytes_left -= len(text)
    target = into / rel
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    out = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(out, "wb") as f:
        f.write(text)


def _read(fd: int, name: str, rel: str, taken: _Taken, budget: _Budget) -> bytes | str:  # noqa: PLR0911  (a rule each)
    """Read the file `name` of the directory open at `fd`, if a round may be given it.

    Returns:
        Its bytes or the reason the copy skipped it, for the count alone.
    """
    if name.startswith("."):
        return "hidden"
    if project_config.reads(name, version=budget.version) or not _citable(rel):
        return "excluded"
    if len(taken.files) >= MAX_SOURCE_FILES:
        return "limit"
    try:
        # Never through a link; non-blocking, so a FIFO cannot hold the read open: it is refused below.
        opened = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    except OSError:
        return "unreadable"
    with os.fdopen(opened, "rb") as f:
        found = os.fstat(opened)
        if not stat.S_ISREG(found.st_mode):
            return "excluded"
        if found.st_size > MAX_FILE_BYTES:
            return "too_large"
        try:
            # One byte past the bound tells a file that grew since from one within it; never the whole of a large file.
            raw = f.read(MAX_FILE_BYTES + 1)
        except OSError:
            return "unreadable"
    reason = _skip(raw, budget)
    if reason:
        return reason
    modified = None
    with contextlib.suppress(OverflowError, OSError, ValueError):
        modified = datetime.fromtimestamp(found.st_mtime, UTC).date().isoformat()
    taken.origins[rel] = modified, _fetched(raw)
    return raw


def _skip(raw: bytes, budget: _Budget) -> str | None:
    """Return why these bytes cannot be kept, or None for text within the bounds."""
    left = budget.hashed_left if len(raw) > MAX_TEXT_BYTES else budget.bytes_left - budget.kept
    if len(raw) > MAX_FILE_BYTES:
        return "too_large"
    if len(raw) > left:
        return "limit"
    if b"\0" in raw:
        return "not_text"
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError:
        return "not_text"
    return None


def _fetched(raw: bytes) -> str | None:
    """Return only a valid date from an exact first line, never any of an untrusted line's other text."""
    match = re.match(rb"Fetched: ([0-9]{4}-[0-9]{2}-[0-9]{2})(?:\r?\n|\Z)", raw)
    if match:
        with contextlib.suppress(ValueError):
            return date.fromisoformat(match[1].decode("ascii")).isoformat()
    return None


def _citable(rel: str) -> bool:
    """Return whether a brief's evidence could cite the path `rel`: within its bound, hiding no text."""
    return len(rel) <= exploration_brief.MAX_PATH and memory_text.first_hidden(rel) is None
