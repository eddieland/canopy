"""What changed when, and the workspace's figures before a day against those from it on (DESIGN §11).

Reads only. The log holds what the journal's ticks recorded of the setup they ran under, each against the tick before it
that recorded any, so a change set back is a change too:

- A setting, or the model a role or a chore asks for, each with both values. Only the keys `effective_config.kept`
  takes are read back: numbers, switches, choices, the trusted reviewers, and the models. A key for text, a command, or
  a path, which may carry a secret, is not shown even where a hand put it in the journal.
- The model the overseer asked for, where its setting does not say so already.
- The definitions snapshot the overseer loaded: its prompt, its model, or a setting that goes into it differs. The
  digest does not say which.

A worker's own snapshot and model are left out. Its digest covers its kind's prompt and its ticket's model, so it
differs from run to run under one setup, and a change of either alone is not to be told from that.

The first setup a journal recorded is no change. The comparison is the figures `canopy.serve.insights` reads, over two
windows that meet where a day starts, and tested as it tests them. The day is wholly after, though what changed on it
did so partway through. It says what differs, never why: what else changed in either window is listed beside it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum
from typing import TYPE_CHECKING, Final, Literal, cast

from canopy.core import agent_models, contract, db, memory_text, records, settings, spend, sql
from canopy.serve import insights

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Iterable, Mapping, Sequence
    from datetime import date, datetime

    from canopy.core.effective_config import Tree
    from canopy.core.settings import Value
    from canopy.serve.insights import Figure, Span

#: How many local days back the log reads, today's so far included.
LOG_DAYS: Final = 365
#: The most changes the log lists, the newest: past it the page says how many there are.
MAX_CHANGES: Final = 200
#: How many days before the log's are read as well, for what its first change is a change from.
LOOKBACK: Final = 90
#: The windows a comparison may read on each side of its day, in local days.
WINDOWS: Final = insights.WINDOWS
#: The window a comparison reads when none is asked for.
DEFAULT_DAYS: Final = 14
#: What a value that looks like a credential is shown as.
HIDDEN: Final = "(hidden)"
#: The setting that names the overseer's model.
_OVERSEER_MODEL: Final = "runtime.models.overseer"
#: What a value is cut to.
_VALUE_LIMIT: Final = 200


class ChangeKind(StrEnum):
    """What of the workspace's setup changed."""

    #: One or more settings a tick ran under.
    SETTINGS = "settings"
    #: The model a role or a chore asks for.
    MODELS = "models"
    #: The definitions snapshot the overseer loads.
    DEFINITIONS = "definitions"


@dataclass(frozen=True)
class SettingChange:
    """One setting a tick ran under with another value than the tick before it."""

    #: Its key, as the config files spell it: `policy.max_resume_attempts`.
    key: str
    #: Its values, each as `canopy config show` would print it; None where that tick recorded no such setting.
    before: str | None
    after: str | None


@dataclass(frozen=True)
class Change:
    """One change of the workspace's setup, and the tick that first ran under it."""

    kind: ChangeKind
    #: When that tick started, a journal time, and the local day that was.
    at: str
    day: date
    tick_id: int
    #: Which settings changed; none for the overseer's own model or snapshot.
    settings: Sequence[SettingChange] = ()
    #: The overseer's model, or its snapshot's digest, and that of the tick before that had one.
    before: str | None = None
    after: str | None = None


@dataclass(frozen=True)
class Log:
    """The changes of a window, the newest first."""

    window: Span
    changes: Sequence[Change]


@dataclass(frozen=True)
class Comparison:
    """Every figure in the days before a day, and in as many from it on."""

    #: The day the later window starts.
    at: date
    #: How many days each side is of, and how many of the later side's have come, today's so far included.
    days: int
    days_after: int
    before: Span
    after: Span
    #: Those that moved, the surest first, then those that did not, then those too thin to say.
    figures: Sequence[Figure]
    #: Every change in either window, the newest first.
    changes: Sequence[Change]


def log(conn: sqlite3.Connection, now: datetime, days: int = LOG_DAYS) -> Log:
    """Read what changed of the workspace's setup in the last `days` local days, today's so far included.

    Returns:
        Every change, the newest first.
    """
    window = insights.span(*spend.window(now, days))
    with db.read_snapshot(conn):
        return Log(window, _changes(conn, window, now))


def comparison(conn: sqlite3.Connection, now: datetime, at: date | None = None, days: int = DEFAULT_DAYS) -> Comparison:
    """Compare the `days` local days from `at` on with as many before it.

    With no `at`, the day of the newest change in the log with that many whole days since, or, where none has, the
    first of the last `days` days.

    Returns:
        Every figure, each with its verdict, and every change in either window. A window that reaches past today ends
        with today, and holds fewer days than the one before.
    """
    today = now.astimezone().date()
    with db.read_snapshot(conn):
        if at is None:
            at = _newest_settled(conn, now, days)
        middle, tomorrow = spend.midnight(at), today + timedelta(days=1)
        end = min(at + timedelta(days=days), tomorrow)
        before = insights.span(spend.midnight(at - timedelta(days=days)), middle)
        after = insights.span(middle, spend.midnight(end))
        return Comparison(
            at=at,
            days=days,
            days_after=(end - at).days,
            before=before,
            after=after,
            # Both sides are as long, so a failure on one side alone is tested whichever side that is.
            figures=insights.compared(conn, before, after, count_new=False),
            changes=_changes(conn, insights.Span(before.first, after.last, before.since, after.until), now),
        )


def _newest_settled(conn: sqlite3.Connection, now: datetime, days: int) -> date:
    first_of_last = now.astimezone().date() - timedelta(days=days - 1)
    found = _changes(conn, insights.span(*spend.window(now, LOG_DAYS)), now)
    return next((c.day for c in found if c.day <= first_of_last), first_of_last)


# The window's changes, the newest first; those of one tick in the order their kinds are declared in.
def _changes(conn: sqlite3.Connection, window: Span, now: datetime) -> list[Change]:
    # What came before is looked for as far back as the log looks, so both lists say the same of a day, and for a window
    # from before the log's, as long before it.
    logged, _ = spend.window(now, LOG_DAYS + LOOKBACK)
    floor = min(db.format_time(logged), db.format_time(spend.midnight(window.first - timedelta(days=LOOKBACK))))
    set_to = list(_from_settings(conn, floor, window))
    named = {c.tick_id for c in set_to for s in c.settings if s.key == _OVERSEER_MODEL}
    asked = _unnamed(conn, _changed(conn, "model", floor, window))
    found = [
        *set_to,
        *(_own(ChangeKind.MODELS, tick) for tick in asked if tick.id not in named),
        *(_own(ChangeKind.DEFINITIONS, tick) for tick in _changed(conn, "definitions_digest", floor, window)),
    ]
    kinds = list(ChangeKind)
    return sorted(sorted(found, key=lambda c: kinds.index(c.kind)), key=lambda c: (c.at, c.tick_id), reverse=True)


@dataclass(frozen=True)
class _Under(records.View):
    """A tick that ran under another value than the last one before it that recorded any, with both."""

    id: int
    started_at: str
    now: str
    earlier: str
    #: The digests of the settings the two ran under, where they recorded any.
    config: str | None
    earlier_config: str | None


# The ticks of the window where `column` is not what the tick before had, those that recorded none aside. A dry run is
# left out: it dispatched nothing under it.
def _changed(
    conn: sqlite3.Connection,
    column: Literal["config_digest", "definitions_digest", "model"],
    floor: str,
    window: Span,
) -> list[_Under]:
    recorded = sql.frag("{} IS NOT NULL AND NOT dry_run", sql.name(column))
    last = (
        sql.select("max(started_at)")
        .from_("ticks")
        .where("started_at >= ? AND started_at < ?", floor, window.since)
        .where("{}", recorded)
    )
    since = records.fetch_value(conn, str, last) or window.since
    ran = (
        sql.select(
            "id, started_at, {} AS now, lag({}) OVER (ORDER BY started_at, id) AS earlier, "
            "config_digest AS config, lag(config_digest) OVER (ORDER BY started_at, id) AS earlier_config",
            sql.name(column),
            sql.name(column),
        )
        .from_("ticks")
        .where("started_at >= ? AND started_at < ?", since, window.until)
        .where("{}", recorded)
    )
    return (
        records.view(_Under)
        .from_("({})", ran)
        .where("now != earlier AND started_at >= ?", window.since)
        .order_by("started_at, id")
        .all(conn)
    )


# The ticks whose overseer asked for another model where the settings the two ran under do not say so. Where they do,
# the change is the setting's, listed on the first tick that ran under it, which may have run no overseer.
def _unnamed(conn: sqlite3.Connection, ticks: Sequence[_Under]) -> Iterable[_Under]:
    kept = _kept(conn, {digest for t in ticks for digest in (t.config, t.earlier_config) if digest is not None})
    for tick in ticks:
        was, now = (kept.get(digest or "", {}).get(_OVERSEER_MODEL) for digest in (tick.earlier_config, tick.config))
        if (was, now) != (tick.earlier, tick.now):
            yield tick


# The overseer's own model or snapshot, changed.
def _own(kind: ChangeKind, tick: _Under) -> Change:
    before, after = _shown(tick.earlier), _shown(tick.now)
    return Change(kind, tick.started_at, _day(tick.started_at), tick.id, before=before, after=after)


# The settings each tick changed, those the settings page lists apart from the models.
def _from_settings(conn: sqlite3.Connection, floor: str, window: Span) -> Iterable[Change]:
    changed = _changed(conn, "config_digest", floor, window)
    kept = _kept(conn, {digest for tick in changed for digest in (tick.now, tick.earlier)})
    for tick in changed:
        was, now = kept.get(tick.earlier, {}), kept.get(tick.now, {})
        differ = [
            SettingChange(key, _text(was, key), _text(now, key))
            for key in sorted(was.keys() | now.keys())
            if key not in was or key not in now or was[key] != now[key]
        ]
        for kind in (ChangeKind.SETTINGS, ChangeKind.MODELS):
            of_kind = [s for s in differ if (kind is ChangeKind.MODELS) == _names_model(s.key)]
            if of_kind:
                yield Change(kind, tick.started_at, _day(tick.started_at), tick.id, settings=of_kind)


# Each digest's settings, by the path of each key: those `effective_config.kept` takes, and no other a row may hold.
def _kept(conn: sqlite3.Connection, digests: Iterable[str]) -> Mapping[str, Mapping[str, Value]]:
    found = records.select(records.EffectiveConfig).where_in("digest", sorted(digests)).all(conn)
    trees = {c.digest: cast("Tree", contract.stored_object(c.settings)) for c in found}
    return {
        digest: {
            key: value
            for key, value in _leaves(tree)
            if (settings.lists(key) or _names_model(key)) and not memory_text.looks_secret(key)
        }
        for digest, tree in trees.items()
    }


def _leaves(tree: Tree, path: str = "") -> Iterable[tuple[str, Value]]:
    for name, value in tree.items():
        key = f"{path}{name}"
        if isinstance(value, dict):
            yield from _leaves(value, f"{key}.")
        else:
            yield key, value


def _text(of: Mapping[str, Value], key: str) -> str | None:
    if key not in of:
        return None
    value = of[key]
    return _shown("unset" if value is None else value if isinstance(value, str) else json.dumps(value))


def _shown(text: str) -> str:
    return HIDDEN if memory_text.looks_secret(text) else contract.cut(text, _VALUE_LIMIT)


# Whether a setting is the model a role or a chore asks for.
def _names_model(key: str) -> bool:
    section, _, rest = key.partition(".")
    if section == "chores":
        return rest.endswith(".model")
    return key.startswith("runtime.models.") and key.removeprefix("runtime.models.") in agent_models.AGENTS


def _day(at: str) -> date:
    return db.parse_time(at).astimezone().date()
