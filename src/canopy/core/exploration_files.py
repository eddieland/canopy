"""The files of one exploration round (DESIGN §47), from its journal alone.

The snapshot says what was given. Only the reads of this round, including repeats, say what its agent reported
using. Missing lists in an older snapshot are unknown: neither today's directory nor a different round fills them in.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from canopy.core import explorations, memory_text, records
from canopy.core.vocab import RoundOutcome
from canopy.infra.text import one_line

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Mapping, Sequence
    from collections.abc import Set as AbstractSet

_REASONS: Final = {
    "hidden": "hidden",
    "not_text": "not text",
    "too_large": "too large to copy",
    "limit": "past a copy limit",
    "unreadable": "unreadable",
    "excluded": "excluded by copy rules",
}


@dataclass(frozen=True)
class SourceFiles:
    """One source in a round, with a missing list distinct from a recorded empty one."""

    name: str
    summary: str
    given: Sequence[str] | None
    used: Sequence[str] | None
    waiting: Sequence[str] | None
    too_large: Sequence[str] | None


def by_number(conn: sqlite3.Connection, exploration_id: int, n: int) -> records.ExplorationRound | None:
    """Return round n of this exploration only, or None if it never started."""
    return records.select(records.ExplorationRound).where("exploration_id = ? AND n = ?", exploration_id, n).one(conn)


def files_of(conn: sqlite3.Connection, found: records.ExplorationRound) -> list[SourceFiles]:
    """Return the names and counts kept for this round, by source, safe to display as text."""
    used: dict[str, set[str]] = defaultdict(set)
    reads = records.select(records.ExplorationRead).where(
        "exploration_id = ? AND round_id = ?",
        found.exploration_id,
        found.id,
    )
    for read in reads.all(conn):
        used[read.source].add(read.path)
    reported = found.outcome not in (None, RoundOutcome.REFUSED, RoundOutcome.FAILED)
    snapshot = explorations.snapshot_of(found)
    return [
        _source(name, snapshot.get(name, {}), used[name] if reported or used[name] else None)
        for name in dict.fromkeys([*snapshot, *used])
    ]


def _source(name: str, entry: Mapping[str, object], used: AbstractSet[str] | None) -> SourceFiles:
    given = _paths(entry.get("given"))
    large = _paths(entry.get("too_large"))
    hashes = entry.get("hashes")
    waiting = None
    if isinstance(hashes, dict) and given is not None and large is not None:
        waiting = hashes.keys() - given - large
    return SourceFiles(
        name=one_line(name),
        summary=_summary(entry, given),
        given=_shown(given),
        used=_shown(used),
        waiting=_shown(waiting),
        too_large=_shown(large),
    )


def _paths(value: object) -> set[str] | None:
    if isinstance(value, list) and all(isinstance(path, str) for path in value):
        return set(value)
    return None


def _shown(paths: AbstractSet[str] | None) -> tuple[str, ...] | None:
    # Mark hidden characters, including newlines, without shortening two different paths into the same name.
    return None if paths is None else tuple(memory_text.visible(path) for path in sorted(paths))


def _summary(entry: Mapping[str, object], given: AbstractSet[str] | None) -> str:
    problem = entry.get("problem")
    if isinstance(problem, str) and problem:
        return f"Source unavailable — {one_line(problem)}"
    files = entry.get("files")
    if not isinstance(files, int) and isinstance(hashes := entry.get("hashes"), dict):
        files = len(hashes)
    skipped = entry.get("left_out")
    if not isinstance(skipped, int):
        return "Omissions not recorded"
    total = f"{files} files in snapshot" if isinstance(files, int) else "Snapshot size unknown"
    if given is not None and isinstance(files, int):
        total = f"{files - len(given) + skipped} left out"
    if not skipped:
        return total
    return f"{total}, {skipped} skipped before hashing{_reasons(entry.get('skipped'))}"


def _reasons(counts: object) -> str:
    if not isinstance(counts, dict):
        return " (reasons not recorded)"
    parts: list[str] = []
    for reason, label in _REASONS.items():
        n = counts.get(reason)
        if isinstance(n, int) and n > 0:
            parts.append(f"{n} {label}")
    return f" ({', '.join(parts)})" if parts else " (reasons not recorded)"
