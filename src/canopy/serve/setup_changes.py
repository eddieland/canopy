"""What changed when, and the workspace's figures before a day against those from it on (DESIGN §11).

Reads only. The log holds what the journal recorded of its own setup, and nothing it only implies:

- A setting, or the model a role asks for, that a tick ran under and the tick before it did not, each with both
  values. What a tick records is `effective_config.kept`: numbers, switches, choices, the trusted reviewers, and the
  models. Text, commands, and paths, which may carry a secret, are never recorded, so no change to one is here.
- A definitions snapshot no agent had loaded before, loaded by a kind of agent that had loaded another: a prompt, a
  persona, a model, or a setting that goes into it was new. Which of them it was, the snapshot's digest does not say.
- A model no agent of its kind had asked for before, or no worker or plan run of its kind had been served by.

Each is new against what came before it in the days read and the `LOOKBACK` days before them, so the first setup a
journal recorded is no change, and one that recorded nothing earlier claims none.

The comparison is the figures `canopy.serve.insights` reads, over two windows of as many days that meet where a day
starts, and tested as it tests them. The day is wholly after, though what changed on it did so partway through. It says
what differs, never why: whatever else changed in either window is listed beside it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum
from itertools import groupby
from typing import TYPE_CHECKING, Final, Literal, cast

from canopy.core import contract, db, memory_text, records, spend, sql
from canopy.core.vocab import RunKind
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
#: How many days before the days read are read as well, for what a change is a change from.
LOOKBACK: Final = 90
#: The windows a comparison may read on each side of its day, in local days.
WINDOWS: Final = insights.WINDOWS
#: The window a comparison reads when none is asked for.
DEFAULT_DAYS: Final = 14
#: What a value that looks like a credential is shown as. None is recorded, and this is the second lock on that door.
HIDDEN: Final = "(hidden)"
#: What a value is cut to.
_VALUE_LIMIT: Final = 200


#: Whose snapshot or model it is: the overseer's, or that of a kind of worker or plan run.
type Agent = RunKind | Literal["overseer"]


class ChangeKind(StrEnum):
    """What of the workspace's setup changed."""

    #: One or more settings a tick ran under.
    SETTINGS = "settings"
    #: The model a role or a chore asks for, or a model an agent ran on for the first time.
    MODELS = "models"
    #: A definitions snapshot loaded for the first time.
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
    """One change of the workspace's setup, and what first carried it."""

    kind: ChangeKind
    #: When what first carried it started, a journal time, and the local day that was.
    at: str
    day: date
    #: The tick that first carried it, or the worker or plan run; exactly one.
    tick_id: int | None = None
    run_id: int | None = None
    #: Which settings changed; none for a snapshot, or a model known from a run alone.
    settings: Sequence[SettingChange] = ()
    #: The digest of each snapshot first loaded that day, by the first run to load it.
    digests: Sequence[str] = ()
    #: The model, and whether it is one that served runs which had asked for another, or for none.
    model: str | None = None
    served: bool = False
    #: Whose snapshot or model it is, each kind of agent it was new to that day.
    agents: Sequence[Agent] = ()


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
        return Log(window, _changes(conn, window))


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
            # A failure seen only after is counted, not tested, and three of them is no news of so many a side.
            figures=insights.compared(conn, before, after, new_failures=False),
            changes=_changes(conn, insights.Span(before.first, after.last, before.since, after.until)),
        )


def _newest_settled(conn: sqlite3.Connection, now: datetime, days: int) -> date:
    first_of_last = now.astimezone().date() - timedelta(days=days - 1)
    found = _changes(conn, insights.span(*spend.window(now, LOG_DAYS)))
    return next((c.day for c in found if c.day <= first_of_last), first_of_last)


# The window's changes, the newest first; those of one moment in the order their kinds are declared in.
def _changes(conn: sqlite3.Connection, window: Span) -> list[Change]:
    # What each is compared with is read from this long before the window, so no read is of the whole journal.
    since = db.format_time(spend.midnight(window.first - timedelta(days=LOOKBACK)))
    set_to = list(_from_settings(conn, since, window))
    found = [*set_to, *_from_agents(conn, since, window, set_to)]
    kinds = list(ChangeKind)
    return sorted(sorted(found, key=lambda c: kinds.index(c.kind)), key=lambda c: c.at, reverse=True)


@dataclass(frozen=True)
class _Under(records.View):
    """A tick that ran under other settings than the one before it, with the digests of both."""

    id: int
    started_at: str
    digest: str
    earlier: str | None


# The settings each tick changed, from the one before it that recorded any. A dry run's are left out: it dispatched
# nothing under them.
def _from_settings(conn: sqlite3.Connection, since: str, window: Span) -> Iterable[Change]:
    ran = (
        sql.select(
            "id, started_at, config_digest AS digest, lag(config_digest) OVER (ORDER BY started_at, id) AS earlier",
        )
        .from_("ticks")
        .where("started_at >= ? AND started_at < ? AND config_digest IS NOT NULL AND NOT dry_run", since, window.until)
    )
    changed = (
        records.view(_Under)
        .from_("({})", ran)
        .where("digest != earlier AND started_at >= ?", window.since)
        .order_by("started_at, id")
        .all(conn)
    )
    kept = _kept(conn, {digest for tick in changed for digest in (tick.digest, tick.earlier) if digest is not None})
    for tick in changed:
        was, now = kept.get(tick.earlier or "", {}), kept.get(tick.digest, {})
        differ = [
            SettingChange(key, _text(was, key), _text(now, key))
            for key in sorted(was.keys() | now.keys())
            if key not in was or key not in now or was[key] != now[key]
        ]
        for kind in (ChangeKind.SETTINGS, ChangeKind.MODELS):
            of_kind = [s for s in differ if (kind is ChangeKind.MODELS) == _names_model(s.key)]
            if of_kind:
                yield Change(kind, tick.started_at, _day(tick.started_at), tick_id=tick.id, settings=of_kind)


# Each digest's settings, by the path of each key.
def _kept(conn: sqlite3.Connection, digests: Iterable[str]) -> Mapping[str, Mapping[str, Value]]:
    found = records.select(records.EffectiveConfig).where_in("digest", sorted(digests)).all(conn)
    return {c.digest: dict(_leaves(cast("Tree", contract.stored_object(c.settings)))) for c in found}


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
    text = "unset" if value is None else value if isinstance(value, str) else json.dumps(value)
    return HIDDEN if memory_text.looks_secret(text) else contract.cut(text, _VALUE_LIMIT)


# Whether a setting is the model a role, a chore, or a rule of the workers' asks for.
def _names_model(key: str) -> bool:
    return key.startswith("runtime.models.") or (key.startswith("chores.") and key.endswith(".model"))


@dataclass(frozen=True)
class _Carried(records.View):
    """The first of an agent's runs in the days read to carry one pair of a snapshot and a model."""

    kind: RunKind | None
    digest: str | None
    model: str | None
    started_at: str
    id: int


@dataclass(frozen=True)
class _First:
    """The first of an agent's runs to carry one snapshot, or one model."""

    agent: Agent
    value: str
    at: str
    id: int


# Each snapshot and model new to a kind of agent, one change for all the kinds it was new to on one day. A model that
# settings listed here set is their change, not another for each kind of run that then asked for it.
def _from_agents(conn: sqlite3.Connection, since: str, window: Span, set_to: Sequence[Change]) -> Iterable[Change]:
    carried = [*_overseers(conn, since, window.until), *_workers(conn, since, window.until)]
    loaded = _once(carried, window)
    for _, group in groupby(sorted(loaded, key=_when), key=lambda f: _day(f.at)):
        firsts = list(group)
        yield _first(ChangeKind.DEFINITIONS, firsts, digests=tuple(dict.fromkeys(f.value for f in firsts)))
    asked = [_of(c, c.model) for c in carried if c.model is not None]
    chosen = [(s.after, c.at) for c in set_to if c.kind is ChangeKind.MODELS for s in c.settings]
    named = [f for f in _new(asked, window) if not any(f.value == model and at <= f.at for model, at in chosen)]
    by_name = {(f.agent, f.value) for f in asked}
    served = _new((_of(c, c.model) for c in _served(conn, since, window.until) if c.model is not None), window)
    for firsts, was_served in (
        (named, False),
        ([f for f in served if (f.agent, f.value) not in by_name], True),
    ):
        ordered = sorted(firsts, key=lambda f: (f.value, *_when(f)))
        for (model, _), group in groupby(ordered, key=lambda f: (f.value, _day(f.at))):
            yield _first(ChangeKind.MODELS, list(group), model=model, served=was_served)


# Each snapshot no agent had loaded before the window, by its first load and any other kind's that day: two kinds of
# agent may share one, which is new once.
def _once(carried: Iterable[_Carried], window: Span) -> list[_First]:
    loads = [_of(c, c.digest) for c in carried if c.digest is not None]
    old = {f.value for f in loads if f.at < window.since}
    new = sorted((f for f in _new(loads, window) if f.value not in old), key=_when)
    days: dict[str, date] = {}
    return [f for f in new if days.setdefault(f.value, _day(f.at)) == _day(f.at)]


def _of(carried: _Carried, value: str) -> _First:
    return _First(carried.kind or "overseer", value, carried.started_at, carried.id)


def _when(first: _First) -> tuple[str, int]:
    return first.at, first.id


# The first of each agent's runs to carry each value, for those in the window that came after another value.
def _new(carried: Iterable[_First], window: Span) -> list[_First]:
    firsts: dict[Agent, dict[str, _First]] = {}
    for first in sorted(carried, key=_when):
        firsts.setdefault(first.agent, {}).setdefault(first.value, first)
    return [f for of_agent in firsts.values() for f in list(of_agent.values())[1:] if f.at >= window.since]


# A day's change from the firsts that made it, the earliest first.
def _first(
    kind: ChangeKind,
    firsts: Sequence[_First],
    *,
    digests: Sequence[str] = (),
    model: str | None = None,
    served: bool = False,
) -> Change:
    first = firsts[0]
    overseer = first.agent == "overseer"
    return Change(
        kind,
        first.at,
        _day(first.at),
        tick_id=first.id if overseer else None,
        run_id=None if overseer else first.id,
        digests=digests,
        model=model,
        served=served,
        agents=tuple(dict.fromkeys(f.agent for f in firsts)),
    )


# In each of these, SQLite reads the bare `id` from the row that `min(started_at)` found.
def _overseers(conn: sqlite3.Connection, since: str, until: str) -> list[_Carried]:
    return (
        records.view(
            _Carried,
            "NULL AS kind, definitions_digest AS digest, model, min(started_at) AS started_at, id",
        )
        .from_("ticks")
        .where("started_at >= ? AND started_at < ? AND NOT dry_run", since, until)
        .where("(definitions_digest IS NOT NULL OR model IS NOT NULL)")
        .group_by("definitions_digest, model")
        .all(conn)
    )


def _workers(conn: sqlite3.Connection, since: str, until: str) -> list[_Carried]:
    return (
        records.view(
            _Carried,
            "kind, definitions_digest AS digest, model, min(started_at) AS started_at, id",
        )
        .from_("runs")
        .where("started_at >= ? AND started_at < ?", since, until)
        .group_by("kind, definitions_digest, model")
        .all(conn)
    )


def _served(conn: sqlite3.Connection, since: str, until: str) -> list[_Carried]:
    return (
        records.view(_Carried, "r.kind, NULL AS digest, m.model, min(r.started_at) AS started_at, r.id")
        .from_("runs r CROSS JOIN run_models m ON m.run_table = 'runs' AND m.run_id = r.id")
        .where("r.started_at >= ? AND r.started_at < ?", since, until)
        .group_by("r.kind, m.model")
        .all(conn)
    )


def _day(at: str) -> date:
    return db.parse_time(at).astimezone().date()
