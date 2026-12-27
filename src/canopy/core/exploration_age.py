"""How old an exploration's files are and which page checks need attention (DESIGN §47)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING

from canopy.core import db, exploration_rounds, explorations, records
from canopy.core.vocab import ExplorationSourceKind, SourceState

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Iterable, Iterator, Mapping
    from datetime import datetime

    from canopy.core.exploration_brief import Brief


@dataclass(frozen=True)
class Dates:
    """One file's dates. Only canopy's first sight of these bytes is known, a lower bound on their age."""

    #: The first round that saw these bytes and its start time, taken from the journal.
    first: int
    seen: str
    modified: str | None = None
    #: The file's own claim, distinct from a future page fetch timed by canopy itself.
    fetched: str | None = None

    def stored(self) -> dict[str, int | str | None]:
        """Return the snapshot fields. The first round already holds the authoritative time."""
        return {"first": self.first, "modified": self.modified, "fetched": self.fetched}

    @property
    def since(self) -> date:
        """The earlier of first sight and claimed fetch. A copy or checkout can set mtime to anything."""
        seen = self.seen[:10]
        return date.fromisoformat(min(seen, self.fetched or seen))

    def days(self, today: date) -> int:
        """Return whole calendar days, never negative even if the clock went back."""
        return max(0, (today - self.since).days)


type Files = Mapping[tuple[str, str], Dates]


@dataclass(frozen=True)
class _Start(records.View):
    n: int
    started_at: str


def files_of(conn: sqlite3.Connection, found: records.ExplorationRound | None) -> dict[tuple[str, str], Dates]:
    """Read a snapshot's file dates, deriving first sight from earlier hashes for rounds before the upgrade.

    Returns:
        The dates by source and path. No file is opened to supply a missing date.
    """
    if found is None:
        return {}
    return {key: dates for _, key, dates in _dates(conn, found.exploration_id, [found])}


def _dates(
    conn: sqlite3.Connection,
    exploration_id: int,
    rounds: Iterable[records.ExplorationRound],
) -> Iterator[tuple[int, tuple[str, str], Dates]]:
    """Yield the dates in these rounds, looking back through pre-upgrade snapshots at most once per brief."""
    query = (
        records.view(_Start, "n, started_at").from_("exploration_rounds").where("exploration_id = ?", exploration_id)
    )
    starts = {row.n: row.started_at for row in query.all(conn)}
    turns = None
    for found in rounds:
        for name, source in explorations.snapshot_of(found).items():
            dates = source.get("dates")
            if isinstance(dates, dict):
                for path, fields in dates.items():
                    yield found.id, (name, path), Dates(seen=starts[fields["first"]], **fields)
            elif isinstance(hashes := source.get("hashes"), dict) and hashes:
                turns = turns or exploration_rounds.turns_of(conn, exploration_id)
                for path, sha in hashes.items():
                    yield found.id, (name, path), Dates(*turns.first_seen[name, path, sha])


def days_by_file(files: Files, today: date) -> dict[tuple[str, str], int]:
    """Return the days to put beside each file's name in a round or a brief."""
    return {key: dates.days(today) for key, dates in files.items()}


def oldest(files: Files, source: str) -> Dates | None:
    """Return the oldest file's dates. Replacing one file in a directory renews only that file."""
    return min((d for (name, _), d in files.items() if name == source), key=lambda d: d.since, default=None)


@dataclass(frozen=True)
class _Page(records.View):
    name: str
    after_round: int | None
    changed_at: str | None
    refresh_at: str | None


@dataclass(frozen=True)
class PageUpdate:
    """What a new round needs to see and when the next daily check fell due, if overdue."""

    changed: str | None
    overdue: str | None

    def notes(self) -> list[str]:
        """Return the reasons to show beside this page."""
        parts: list[str] = []
        if self.changed:
            parts.append("page changed since last given")
        if self.overdue:
            parts.append("daily check overdue")
        return parts


def page_updates(
    conn: sqlite3.Connection,
    exploration_id: int,
    latest: records.ExplorationRound | None,
    now: datetime,
) -> dict[str, PageUpdate]:
    """Return changed and overdue pages without reading their text.

    Only a different copy advances after_round. A later check of the same copy or a failed
    attempt leaves the change waiting until a round has room for this page.
    """
    query = (
        records.view(
            _Page,
            "name, after_round, refresh_at, (SELECT ended_at FROM exploration_fetches "
            "WHERE source_id = exploration_sources.id AND before_sha != after_sha "
            "ORDER BY id DESC LIMIT 1) AS changed_at",
        )
        .from_("exploration_sources")
        .where(
            "exploration_id = ? AND kind = ? AND state = ?",
            exploration_id,
            ExplorationSourceKind.PAGE,
            SourceState.ACCEPTED,
        )
    )
    updates: dict[str, PageUpdate] = {}
    copied = explorations.snapshot_of(latest)
    for page in query.all(conn):
        prior = copied.get(page.name, {})
        pending = page.after_round == (latest.n if latest else 0) or (prior.get("changed") and not prior.get("given"))
        changed = page.changed_at if pending else None
        overdue = page.refresh_at if page.refresh_at and db.parse_time(page.refresh_at) <= now else None
        if changed or overdue:
            updates[page.name] = PageUpdate(changed, overdue)
    return updates


def summaries(
    conn: sqlite3.Connection,
    exploration_id: int,
    latest: records.ExplorationRound | None,
    now: datetime,
) -> dict[str, str]:
    """Return what the CLI and web UI say beside each source about its oldest file and any reminder."""
    files = files_of(conn, latest)
    limits = explorations.freshness(conn, exploration_id)
    copied = explorations.snapshot_of(latest)
    updates = page_updates(conn, exploration_id, latest, now)
    shown: dict[str, str] = {}
    for name in copied.keys() | limits.keys() | updates.keys():
        parts: list[str] = []
        if update := updates.get(name):
            parts.extend(update.notes())
        if dates := oldest(files, name):
            parts.extend((f"oldest {dates.days(now.date())}d", f"first seen {dates.seen[:10]}"))
            if dates.modified:
                parts.append(f"modified {dates.modified}")
            if dates.fetched:
                parts.append(f"file says fetched {dates.fetched}")
        if limit := limits.get(name):
            parts.append(f"remind after {limit.days}d")
            if limit.snoozed_until and snoozed(limit, copied.get(name, {}), now):
                parts.append(f"snoozed until {limit.snoozed_until[:10]} {limit.snoozed_until[11:16]} UTC")
        if parts:
            shown[name] = ", ".join(parts)
    return shown


def snoozed(limit: records.ExplorationFreshness, source: Mapping[str, object], now: datetime) -> bool:
    """Return whether the operator put off a reminder for this copy and the time has yet to pass."""
    return (
        limit.snoozed_until is not None
        and db.parse_time(limit.snoozed_until) > now
        and limit.snoozed_digest == source.get("digest")
    )


@dataclass(frozen=True)
class _Read(records.View):
    source: str
    path: str
    round_id: int


def citations(
    conn: sqlite3.Connection,
    exploration_id: int,
    version: int,
    brief: Brief,
    today: date,
) -> dict[tuple[str, str], int]:
    """Return ages today at the last read up to this version. Later edits cannot renew its evidence."""
    cited = {(e.source, e.path) for candidate in brief.candidates for e in (*candidate.supports, *candidate.against)}
    if not cited:
        return {}
    reads = (
        records.view(_Read, "r.source, r.path, max(r.round_id) AS round_id")
        .from_("exploration_reads r")
        .join("exploration_briefs b ON b.exploration_id = r.exploration_id AND r.round_id <= b.round_id")
        .where("b.exploration_id = ? AND b.version = ?", exploration_id, version)
        .group_by("r.source, r.path")
    )
    latest = {(r.source, r.path): r.round_id for r in reads.all(conn) if (r.source, r.path) in cited}
    if not latest:
        return {}
    query = records.select(records.ExplorationRound).where_in("id", set(latest.values()))
    rounds = records.fetch_each(conn, records.ExplorationRound, query)
    return {
        key: dates.days(today)
        for round_id, key, dates in _dates(conn, exploration_id, rounds)
        if latest.get(key) == round_id
    }
