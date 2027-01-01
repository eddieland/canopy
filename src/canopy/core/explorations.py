"""Explorations (DESIGN §47): the questions the operator opens, each one's rounds, its budget, and their advice.

An exploration is a question the operator hands canopy to work on for weeks, from sources they name: a round at a
time, at its cadence, within its budget, each round revising a brief the operator reads. This module is its journal
side. Only the operator's channels write one, and every write of theirs here refuses inside a tick or any agent's run
(`inside_run`, TRUST_MODEL T1): opening or editing one, and each word of advice (`conversation.reply`), authorizes a
round, and the question their instruction. Their own MCP session acts under the shell's guards.
What a round reads is untrusted, and no round writes here: canopy records what its result reported, in code.

An exploration that is `open` is within its budget: a budget at or below what its rounds used leaves it `spent`
(`exploration_budget`), here and where advice would open one again.

Off by default: with `capacity.max_explorations` 0 an exploration is still recorded, and no round of it starts.
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path, PurePath
from typing import TYPE_CHECKING, Final
from urllib.parse import unquote, urlsplit

from canopy.core import conversation, db, exploration_budget, memory_text, records
from canopy.core.conversation import Refused
from canopy.core.vocab import ExplorationSourceKind, ExplorationStatus, SourceState

if TYPE_CHECKING:
    from collections.abc import Sequence

    from canopy.core.exploration_result import ScopeDraft

#: What an exploration's reference starts with: `exploration:N` (D075).
PREFIX: Final = "exploration:"
#: The operator's local shell and MCP sessions record the same channel (DESIGN §47).
CHANNEL: Final = "cli"
#: The most a question holds, as an operator message does.
MAX_QUESTION: Final = conversation.MAX_OPERATOR
#: The most a stopping rule holds: a sentence or two on when the question is answered.
MAX_UNTIL: Final = 600
#: The most sources an exploration names: each is copied for every round.
MAX_SOURCES: Final = 8
#: A source's name, as the operator gives it and a round cites it: a slug, so it serves as a directory's name.
SOURCE_NAME_RE: Final = re.compile(r"[a-z][a-z0-9-]{0,39}")
#: The longest path a source names.
MAX_PATH: Final = 1000
#: The shortest and the longest cadence: a round is a run, never a poll, and one a year is no exploration.
MIN_EVERY_MINUTES: Final = 15
MAX_EVERY_MINUTES: Final = 366 * 24 * 60
#: The most rounds a budget allows, and how many it allows when the operator names none.
MAX_ROUNDS: Final = 500
DEFAULT_ROUNDS: Final = 20
#: The cadence when the operator names none: a round a day.
DEFAULT_EVERY_MINUTES: Final = 24 * 60
#: A cadence's form, as `--every` takes it: a whole number of minutes, hours, days, or weeks.
_EVERY_RE: Final = re.compile(r"([1-9][0-9]{0,5})([mhdw])")
_UNIT_MINUTES: Final = {"m": 1, "h": 60, "d": 24 * 60, "w": 7 * 24 * 60}


@dataclass(frozen=True)
class Source:
    """A source the operator named for an exploration: a file or a directory its rounds read, as data."""

    #: What a round cites it by.
    name: str
    #: Where it is on the operator's machine, an absolute path.
    path: str
    kind: ExplorationSourceKind | None = None
    reason: str | None = None


def open_(
    conn: sqlite3.Connection,
    question: str,
    *,
    sources: Sequence[Source] = (),
    scope: bool = False,
    agent: bool = False,
    fresh: Sequence[str] = (),
    every_minutes: int = DEFAULT_EVERY_MINUTES,
    max_rounds: int = DEFAULT_ROUNDS,
    max_cost_usd: float | None = None,
    until: str | None = None,
) -> records.Exploration:
    """Record the operator's exploration of `question`, open, for a tick to start its first round (DESIGN §47).

    It reads no file: whoever calls it resolves each source's path, and a round reports a source it cannot read. It
    takes no channel. The shell and operator's local MCP session both record the shell's channel.

    Args:
        conn: The journal.
        question: The operator's words: what its rounds work on.
        sources: Proposed files, directories and pages, each under the name a round cites it by.
        agent: The proposals came from the operator's MCP session and carry explicit kinds and reasons.
        scope: Ask one round to draft the question and stopping rule. Implicit with no sources.
        fresh: Optional reminders by source, each like `notes=30d`.
        every_minutes: Its cadence: a round is due this long after the one before it started.
        max_rounds: The most rounds it runs.
        max_cost_usd: The most dollars its rounds may cost; None for no limit in dollars.
        until: The operator's words on when it is done, its stopping rule; None for none.

    Returns:
        The exploration, as recorded.

    Raises:
        Refused: `inside_run` inside a tick or a run; `bad_question` for a question that is blank, over `MAX_QUESTION`
            characters, or holds a hidden character or what looks like a secret, and `bad_until` for such a stopping
            rule, over `MAX_UNTIL`; `bad_source` for more than `MAX_SOURCES`, a name that is not a slug or
            is given twice, or a path that is not absolute, plain, and at most `MAX_PATH` characters; `bad_cadence`
            and `bad_budget` for a cadence or a budget out of its bounds, or `bad_freshness` for an invalid limit.
        DatabaseError: the row was not recorded, which nothing but a broken journal does.
    """
    conversation.check_operator()
    asked = _text(question, MAX_QUESTION, "bad_question", "the question")
    rule = None if until is None else _text(until, MAX_UNTIL, "bad_until", "the stopping rule")
    _check_sources(sources)
    if not MIN_EVERY_MINUTES <= every_minutes <= MAX_EVERY_MINUTES:
        raise Refused(
            "bad_cadence",
            f"a round runs every {MIN_EVERY_MINUTES} minutes to every {MAX_EVERY_MINUTES // (24 * 60)} days, not every "
            f"{every_minutes} minutes",
        )
    _check_budget(max_rounds, max_cost_usd)
    now = db.now()
    insert = records.insert(
        records.Exploration,
        question=asked,
        until=rule,
        sources_json=json.dumps([{"name": s.name, "path": s.path} for s in sources]),
        every_minutes=every_minutes,
        max_rounds=max_rounds,
        max_cost_usd=max_cost_usd,
        status=ExplorationStatus.OPEN,
        status_at=now,
        channel=CHANNEL,
        opened_at=now,
    )
    with db.transaction(conn):
        found = get(conn, int(insert.run(conn).lastrowid or 0))
        if found is None:
            raise sqlite3.DatabaseError("the exploration's row was not recorded")
        if scope or not sources:
            records.insert(records.ExplorationScope, exploration_id=found.id, prompt=asked).run(conn)
        for source in sources:
            _record(
                conn,
                found.id,
                source,
                origin=_origin(source, "opening", agent=agent),
                proposer="operator agent" if agent else "operator",
                reason=source.reason if source.reason is not None else "Named at opening",
            )
        if fresh:
            set_fresh(conn, found.id, fresh)
    return found


def get(conn: sqlite3.Connection, exploration_id: int) -> records.Exploration | None:
    """Return exploration `exploration_id`, or None if there is none."""
    return records.select(records.Exploration).where("id = ?", exploration_id).one(conn)


def edit(
    conn: sqlite3.Connection,
    exploration_id: int,
    *,
    question: str | None = None,
    until: str | None = None,
    clear_until: bool = False,
) -> records.Exploration:
    """Change the operator's question or stopping rule, keeping the old pair and making one round due (§47).

    Returns:
        The exploration as it now stands, open unless its budget is spent.

    Raises:
        Refused: inside a tick or run, for an unknown or stopped exploration, invalid wording as at opening,
            contradictory options or no change.
    """
    conversation.check_operator()
    if clear_until and until is not None:
        raise Refused("bad_until", "either set the stopping rule or clear it")
    with db.transaction(conn):
        before = _known(conn, exploration_id)
        if before.status is ExplorationStatus.STOPPED:
            raise Refused("stopped", f"{PREFIX}{exploration_id} is stopped and cannot be edited")
        asked = before.question if question is None else _text(question, MAX_QUESTION, "bad_question", "the question")
        rule = None if clear_until else before.until
        if until is not None:
            rule = _text(until, MAX_UNTIL, "bad_until", "the stopping rule")
        if (asked, rule) == (before.question, before.until):
            raise Refused("unchanged", "change the question, the stopping rule, or both")
        last = latest_round(conn, exploration_id)
        records.insert(
            records.ExplorationChange,
            exploration_id=exploration_id,
            after_round=last.n if last else 0,
            question_was=before.question,
            until_was=before.until,
            changed_at=db.now(),
        ).run(conn)
        records.update(records.Exploration).set(question=asked, until=rule).where("id = ?", exploration_id).run(conn)
        over = exploration_budget.over_budget(before, exploration_budget.spent(conn, exploration_id))
        if over is not None and before.status is not ExplorationStatus.SPENT:
            set_status(conn, exploration_id, ExplorationStatus.SPENT, over)
        elif before.status in (ExplorationStatus.STUCK, ExplorationStatus.DONE) and over is None:
            set_status(conn, exploration_id, ExplorationStatus.OPEN, None)
        return _known(conn, exploration_id)


def changes(exploration_id: int) -> records.Query[records.ExplorationChange]:
    """Return a query of edits to this exploration, in the order the operator made them."""
    return records.select(records.ExplorationChange).where("exploration_id = ?", exploration_id).order_by("id")


def change_after(conn: sqlite3.Connection, exploration_id: int, n: int) -> records.ExplorationChange | None:
    """Return the first edit between the starts of rounds n and n+1, holding the wording round n saw."""
    return changes(exploration_id).where("after_round = ?", n).limit(1).one(conn)


def every(conn: sqlite3.Connection) -> list[records.Exploration]:
    """Return every exploration, the newest first: none is ever deleted (DESIGN §47)."""
    return records.select(records.Exploration).order_by("id DESC").all(conn)


def sources_of(exploration: records.Exploration) -> tuple[Source, ...]:
    """Return the sources the operator named for `exploration`, in the order they gave them."""
    return tuple(Source(str(s["name"]), str(s["path"])) for s in json.loads(exploration.sources_json))


def resources(conn: sqlite3.Connection, exploration_id: int) -> list[records.ExplorationSource]:
    """Return all proposals in order, including those the operator declined."""
    return (
        records.select(records.ExplorationSource).where("exploration_id = ?", exploration_id).order_by("id").all(conn)
    )


def waiting(conn: sqlite3.Connection, exploration_id: int) -> str | None:
    """Return a count safe to show on the attention list while a source needs a decision."""
    count = (
        records.select(records.ExplorationSource)
        .where(
            "exploration_id = ? AND state = ?",
            exploration_id,
            SourceState.PROPOSED,
        )
        .count(conn)
    )
    if count:
        return f"waiting for {count} source decision{'s' if count != 1 else ''}"
    draft = pending_scope(conn, exploration_id)
    return "waiting for you to accept the draft" if draft and draft.round_id else None


def pending_scope(conn: sqlite3.Connection, exploration_id: int) -> records.ExplorationScope | None:
    """Return a scope that still needs drafting or acceptance."""
    return (
        records.select(records.ExplorationScope)
        .where("exploration_id = ? AND accepted_at IS NULL", exploration_id)
        .one(conn)
    )


def accept_draft(conn: sqlite3.Connection, exploration_id: int, round_id: int, *, question: str, until: str) -> None:
    """Take the operator's wording on the web, once, without touching any source decision.

    Raises:
        Refused: inside a run, stale draft, stopped exploration or invalid wording.
    """
    conversation.check_operator()
    with db.transaction(conn):
        draft = pending_scope(conn, exploration_id)
        if draft is None or draft.round_id != round_id:
            raise Refused("no_draft", "there is no such draft awaiting acceptance")
        found = _known(conn, exploration_id)
        if found.status is ExplorationStatus.STOPPED:
            raise Refused("stopped", "a stopped exploration takes no draft")
        asked = _text(question, MAX_QUESTION, "bad_question", "the question")
        rule = _text(until, MAX_UNTIL, "bad_until", "the stopping rule")
        if (asked, rule) != (found.question, found.until):
            edit(conn, exploration_id, question=asked, until=rule)
        records.update(records.ExplorationScope).set(accepted_at=db.now()).where(
            "exploration_id = ?",
            exploration_id,
        ).run(conn)


def save_draft(conn: sqlite3.Connection, found: records.ExplorationRound, draft: ScopeDraft) -> str | None:
    """Validate the whole proposal against today's slots before writing any of it at settlement.

    Returns:
        A refusal without any model text, or None after recording the draft and all its sources.
    """
    current = pending_scope(conn, found.exploration_id)
    if not current or current.round_id or _known(conn, found.exploration_id).status is ExplorationStatus.STOPPED:
        return "this exploration no longer takes a draft"
    prior = resources(conn, found.exploration_id)
    proposed = [Source(s.name, s.path, s.kind) for s in draft.sources]
    if {s.name for s in prior}.intersection(s.name for s in proposed) or len(prior) + len(proposed) > MAX_SOURCES:
        return "the draft needs distinct source names within the remaining places"
    try:
        _check_sources(proposed)
        _text(draft.question, MAX_QUESTION, "bad_question", "the question")
        _text(draft.until, MAX_UNTIL, "bad_until", "the stopping rule")
        for suggestion in draft.sources:
            _text(suggestion.reason, 400, "bad_source", "a reason")
    except Refused:
        return "the draft contains invalid words or sources"
    for source, suggestion in zip(proposed, draft.sources, strict=True):
        origin = "unverified model memory" if source.kind is ExplorationSourceKind.PAGE else "scoping"
        _record(conn, found.exploration_id, source, origin=origin, proposer="canopy", reason=suggestion.reason)
    records.update(records.ExplorationScope).set(
        round_id=found.id,
        question=draft.question,
        until=draft.until,
        missing=draft.missing,
    ).where("exploration_id = ?", found.exploration_id).run(conn)
    return None


def _origin(source: Source, where: str, *, agent: bool) -> str:
    if not agent:
        return where
    if source.kind is None:
        raise Refused("bad_source", "an agent must say what kind of resource it proposes")
    suffix = " · unverified" if source.kind is ExplorationSourceKind.PAGE else ""
    return f"MCP {where}{suffix}"


def propose(
    conn: sqlite3.Connection,
    exploration_id: int,
    source: Source,
    *,
    reason: str,
    agent: bool = False,
) -> records.ExplorationSource:
    """Propose one additional resource from the operator's shell or local MCP session.

    Returns:
        The undecided proposal.

    Raises:
        Refused: inside a run, for a stopped or missing exploration, or for an invalid proposal.
    """
    conversation.check_operator()
    with db.transaction(conn):
        return _record(
            conn,
            exploration_id,
            source,
            origin=_origin(source, "added", agent=agent),
            proposer="operator agent" if agent else "operator",
            reason=reason,
        )


def _record(
    conn: sqlite3.Connection,
    exploration_id: int,
    source: Source,
    *,
    origin: str,
    proposer: str,
    reason: str,
) -> records.ExplorationSource:
    if _known(conn, exploration_id).status is ExplorationStatus.STOPPED:
        raise Refused("stopped", "a stopped exploration takes no sources")
    prior = resources(conn, exploration_id)
    _check_sources([source])
    if len(prior) >= MAX_SOURCES or any(s.name == source.name for s in prior):
        raise Refused("bad_source", f"give at most {MAX_SOURCES} sources, each with a distinct name")
    kind = source.kind
    if kind is None:
        kind = ExplorationSourceKind.DIRECTORY if Path(source.path).is_dir() else ExplorationSourceKind.FILE
    [made] = records.insert(
        records.ExplorationSource,
        exploration_id=exploration_id,
        name=source.name,
        kind=kind,
        path=source.path,
        origin=origin,
        proposer=proposer,
        reason=_text(reason, 400, "bad_source", "a reason"),
        proposed_at=db.now(),
        state=SourceState.PROPOSED,
    ).returned(conn)
    return made


def decide(conn: sqlite3.Connection, exploration_id: int, source_id: int, *, accept: bool) -> None:
    """Record the signed-in web operator's decision once. A running round keeps its snapshot.

    Raises:
        Refused: inside a tick or run, on a stopped exploration or for a stale or unknown proposal.
    """
    conversation.check_operator()
    with db.transaction(conn):
        found = _known(conn, exploration_id)
        if found.status is ExplorationStatus.STOPPED:
            raise Refused("stopped", "a stopped exploration takes no decisions")
        last = latest_round(conn, exploration_id)
        changed = (
            records.update(records.ExplorationSource)
            .set(
                state=SourceState.ACCEPTED if accept else SourceState.REJECTED,
                decided_at=db.now(),
                after_round=(last.n if last else 0) if accept else None,
            )
            .where("id = ? AND exploration_id = ? AND state = ?", source_id, exploration_id, SourceState.PROPOSED)
        )
        if not changed.run(conn).rowcount:
            raise Refused("not_proposed", "this source is no longer waiting for a decision")
        if accept and found.status in (ExplorationStatus.STUCK, ExplorationStatus.DONE):
            over = exploration_budget.over_budget(found, exploration_budget.spent(conn, exploration_id))
            set_status(conn, exploration_id, ExplorationStatus.SPENT if over else ExplorationStatus.OPEN, over)


def awaiting_copy(conn: sqlite3.Connection, exploration_id: int) -> bool:
    """Return whether the first fetch of an accepted page has yet to finish."""
    return (
        records.select(records.ExplorationSource)
        .where(
            "exploration_id = ? AND state = ? AND kind = ? AND fetch_note IS NULL",
            exploration_id,
            SourceState.ACCEPTED,
            ExplorationSourceKind.PAGE,
        )
        .exists(conn)
    )


def new_input(conn: sqlite3.Connection, exploration_id: int, n: int) -> bool:
    """Return whether the operator supplied new input after round n started."""
    if (
        records.select(records.ExplorationScope)
        .where(
            "exploration_id = ? AND accepted_at IS NOT NULL AND round_id IN "
            "(SELECT id FROM exploration_rounds WHERE exploration_id = ? AND n = ?)",
            exploration_id,
            exploration_id,
            n,
        )
        .exists(conn)
    ):
        return True
    return change_after(conn, exploration_id, n) is not None or records.select(records.ExplorationSource).where(
        "exploration_id = ? AND after_round = ?",
        exploration_id,
        n,
    ).exists(conn)


def set_fresh(
    conn: sqlite3.Connection,
    exploration_id: int,
    settings: Sequence[str],
    *,
    snooze: bool = False,
) -> None:
    """Set, remove or put off reminders for named sources, without advising or reopening the exploration.

    Raises:
        Refused: inside a tick or run, for an unknown exploration or source, a duplicate or bad setting, or an
            attempt to snooze a source with no reminder or no snapshot.
    """
    conversation.check_operator()
    with db.transaction(conn):
        found = _known(conn, exploration_id)
        names = {s.name for s in resources(conn, found.id)}
        seen: set[str] = set()
        now = db.now()
        for setting in settings:
            name, _, value = setting.partition("=")
            if name not in names or name in seen:
                raise Refused("bad_source", f"unknown or repeated source {name[:80]!r} for {PREFIX}{exploration_id}")
            seen.add(name)
            if value == "off" and not snooze:
                records.delete(records.ExplorationFreshness).where(
                    "exploration_id = ? AND source = ?",
                    exploration_id,
                    name,
                ).run(conn)
                continue
            if not re.fullmatch(r"[1-9][0-9]{0,5}d", value):
                raise Refused("bad_freshness", "give a source and a whole number of days, such as notes=30d")
            days = int(value[:-1])
            if snooze:
                digest = snapshot_of(latest_round(conn, exploration_id)).get(name, {}).get("digest")
                if not isinstance(digest, str):
                    raise Refused("bad_freshness", f"{name} has no copy yet")
                until = db.format_time(db.parse_time(now) + timedelta(days=days))
                update = records.update(records.ExplorationFreshness).set(snoozed_until=until, snoozed_digest=digest)
                if not update.where("exploration_id = ? AND source = ?", exploration_id, name).run(conn).rowcount:
                    raise Refused("bad_freshness", f"{name} has no reminder")
            else:
                records.insert(
                    records.ExplorationFreshness,
                    exploration_id=exploration_id,
                    source=name,
                    days=days,
                    set_at=now,
                ).on_conflict(
                    "(exploration_id, source) DO UPDATE SET days = excluded.days, set_at = excluded.set_at, "
                    "snoozed_until = NULL, snoozed_digest = NULL",
                ).run(conn)


def freshness(conn: sqlite3.Connection, exploration_id: int) -> dict[str, records.ExplorationFreshness]:
    """Return only the operator's reminders for this exploration, keyed by the name they gave the source."""
    query = records.select(records.ExplorationFreshness).where("exploration_id = ?", exploration_id)
    return {row.source: row for row in query.order_by("id").all(conn)}


def snapshot_of(found: records.ExplorationRound | None) -> dict[str, dict[str, object]]:
    """Return a round's snapshot by source name, empty when none was recorded."""
    if found is None:
        return {}
    try:
        entries = json.loads(found.sources_json)
    except ValueError:
        return {}
    if not isinstance(entries, list):
        return {}
    return {str(e["name"]): e for e in entries if isinstance(e, dict) and "name" in e}


def parse_source(text: str) -> Source:
    """Read a source as the operator names one, `NAME=PATH`: the name a round cites it by, and where it is.

    Returns:
        The source, its path as given: `open_` holds it to an absolute one.

    Raises:
        Refused: (`bad_source`) it is not a name, `=`, and a path, or the name is not a slug.
    """
    name, found, path = text.partition("=")
    if not found or not path:
        raise Refused("bad_source", f"{text[:MAX_PATH]!r} is not a source: name one as NAME=PATH")
    _check_name(name)
    return Source(name, path, ExplorationSourceKind.PAGE if path.startswith("https://") else None)


def parse_every(text: str) -> int:
    """Read a cadence: a whole number of minutes, hours, days, or weeks, such as `90m`, `12h`, `1d`, or `1w`.

    Returns:
        The cadence in minutes.

    Raises:
        Refused: (`bad_cadence`) it is not in that form.
    """
    m = _EVERY_RE.fullmatch(text.strip())
    if m is None:
        raise Refused("bad_cadence", f"{text!r} is not a cadence such as 90m, 12h, 1d, or 1w")
    return int(m.group(1)) * _UNIT_MINUTES[m.group(2)]


def cadence(minutes: int) -> str:
    """Return a cadence of `minutes` as `parse_every` reads one, in the largest unit that holds it whole: `1d`."""
    unit, size = next((u, n) for u, n in reversed(_UNIT_MINUTES.items()) if minutes % n == 0)
    return f"{minutes // size}{unit}"


def rounds_of(conn: sqlite3.Connection, exploration_id: int) -> list[records.ExplorationRound]:
    """Return exploration `exploration_id`'s rounds, the oldest first."""
    query = records.select(records.ExplorationRound).where("exploration_id = ?", exploration_id).order_by("n")
    return query.all(conn)


def latest_round(conn: sqlite3.Connection, exploration_id: int) -> records.ExplorationRound | None:
    """Return exploration `exploration_id`'s newest round, or None if none has started."""
    query = records.select(records.ExplorationRound).where("exploration_id = ?", exploration_id)
    return query.order_by("n DESC").limit(1).one(conn)


def running_round(conn: sqlite3.Connection, exploration_id: int) -> records.ExplorationRound | None:
    """Return the round of exploration `exploration_id` that runs now, one with no outcome yet, or None."""
    query = records.select(records.ExplorationRound).where("exploration_id = ? AND outcome IS NULL", exploration_id)
    return query.order_by("n DESC").limit(1).one(conn)


def newest_version(conn: sqlite3.Connection, exploration_id: int) -> int:
    """Return the newest version of exploration `exploration_id`'s brief; 0 while no round has made one."""
    query = records.select(records.ExplorationBrief).where("exploration_id = ?", exploration_id)
    newest = query.order_by("version DESC").limit(1).one(conn)
    return newest.version if newest is not None else 0


@dataclass(frozen=True)
class Stopped:
    """What `stop` did: the exploration as it stands, whether it was already stopped, and its running round."""

    exploration: records.Exploration
    already: bool
    #: The round running when it was stopped, which whoever stopped it ends; None when none ran.
    running: records.ExplorationRound | None


def stop(conn: sqlite3.Connection, exploration_id: int) -> Stopped:
    """Mark exploration `exploration_id` stopped, in one transaction with reading its running round (DESIGN §47).

    A stopped exploration starts no round again, and takes no advice. Its rounds, its brief's versions, and the
    exploration stay to read. A round's start checks the status and inserts its row in one transaction too, so
    whichever commits first wins.

    Returns:
        The exploration, whether it was already stopped, and its round still running, if one is.

    Raises:
        Refused: `inside_run` inside a tick or a run, and `unknown` for an exploration canopy has no record of.
    """
    conversation.check_operator()
    with db.transaction(conn):
        before = _known(conn, exploration_id)
        already = before.status is ExplorationStatus.STOPPED
        if not already:
            # A stop needs no reason: the status says it all.
            set_status(conn, exploration_id, ExplorationStatus.STOPPED, None)
        return Stopped(
            exploration=_known(conn, exploration_id),
            already=already,
            running=running_round(conn, exploration_id),
        )


@dataclass(frozen=True)
class Budgeted:
    """What `set_budget` did: the exploration with its new budget, and whether that opened it again."""

    exploration: records.Exploration
    #: Its budget was spent, and the new one is not: a round is due again.
    reopened: bool
    #: Why the new budget is spent, in canopy's words, when its rounds have used it up; None while they have not.
    spent: str | None


def set_budget(
    conn: sqlite3.Connection,
    exploration_id: int,
    *,
    max_rounds: int | None = None,
    max_cost_usd: float | None = None,
) -> Budgeted:
    """Set exploration `exploration_id`'s budget of rounds, of dollars, or both; None leaves one as it is (§47).

    One whose budget was spent is open again when what its rounds used is within the new one, and an open one whose
    rounds have used the new one up is spent, so `open` always means within budget. One that is stuck or done stays
    so. A budget is the operator's alone to set: it bounds what the exploration may spend with no one watching.

    Returns:
        The exploration as it stands, whether the new budget opened it again, and why that budget is spent, if it is.

    Raises:
        Refused: `inside_run` inside a tick or a run; `bad_budget` for no budget given, or one out of its bounds;
            `unknown` for an exploration canopy has no record of; `stopped` for one the operator stopped.
    """
    conversation.check_operator()
    if max_rounds is None and max_cost_usd is None:
        raise Refused("bad_budget", "give a budget of rounds, of dollars, or both")
    with db.transaction(conn):
        before = _known(conn, exploration_id)
        if before.status is ExplorationStatus.STOPPED:
            raise Refused("stopped", f"{PREFIX}{exploration_id} is stopped, and no budget starts it again")
        rounds = before.max_rounds if max_rounds is None else max_rounds
        dollars = before.max_cost_usd if max_cost_usd is None else max_cost_usd
        _check_budget(rounds, dollars)
        update = records.update(records.Exploration).set(max_rounds=rounds, max_cost_usd=dollars)
        update.where("id = ?", exploration_id).run(conn)
        after = _known(conn, exploration_id)
        used_up = exploration_budget.over_budget(after, exploration_budget.spent(conn, exploration_id))
        reopened = after.status is ExplorationStatus.SPENT and used_up is None
        if reopened:
            set_status(conn, exploration_id, ExplorationStatus.OPEN, None)
        elif used_up is not None and after.status is ExplorationStatus.SPENT:
            # The reason is written anew for one already spent, so it names the bound that holds it now. It stands
            # where it stood, since when it did: a new time would tell the operator again that it ended.
            reason = records.update(records.Exploration).set(status_reason=used_up)
            reason.where("id = ?", exploration_id).run(conn)
        elif used_up is not None and after.status is ExplorationStatus.OPEN:
            set_status(conn, exploration_id, ExplorationStatus.SPENT, used_up)
        return Budgeted(exploration=_known(conn, exploration_id), reopened=reopened, spent=used_up)


def advice_of(conn: sqlite3.Connection, exploration_id: int) -> list[records.Message]:
    """Return the operator's advice to exploration `exploration_id`, oldest first: each reply they sent it."""
    return _advice(exploration_id).all(conn)


def pending_advice(conn: sqlite3.Connection, exploration_id: int) -> list[records.Message]:
    """Return the advice to exploration `exploration_id` that no round has answered yet, oldest first (DESIGN §47).

    A round's result answers each by its id, and canopy records the answer (`exploration_answers`): until then the
    advice waits, whatever rounds have run since it was sent.

    Returns:
        The messages, by id.
    """
    waiting = _advice(exploration_id).where(
        "NOT EXISTS (SELECT 1 FROM exploration_answers a WHERE a.message_id = messages.id)",
    )
    return waiting.all(conn)


def answers_of(conn: sqlite3.Connection, exploration_id: int) -> dict[int, records.ExplorationAnswer]:
    """Return each answer a round of exploration `exploration_id` gave to the operator's advice, by the advice's id."""
    query = records.select(records.ExplorationAnswer).where("exploration_id = ?", exploration_id).order_by("id")
    return {a.message_id: a for a in query.all(conn)}


def set_status(
    conn: sqlite3.Connection,
    exploration_id: int,
    status: ExplorationStatus,
    reason: str | None,
) -> bool:
    """Record where exploration `exploration_id` stands, as the harness finds it, and why, in canopy's words.

    Nothing takes the operator's stop back: a round that ends after its exploration was stopped changes nothing here.

    Returns:
        Whether it was recorded: False for an exploration the operator stopped, or one canopy has no record of.
    """
    update = records.update(records.Exploration).set(status=status, status_reason=reason, status_at=db.now())
    # A previous read cannot cover a new ending, even if the clock went back. Keep the version for the digest.
    if status in (ExplorationStatus.DONE, ExplorationStatus.SPENT):
        update = update.set(seen_at=None)
    written = update.where("id = ? AND status != ?", exploration_id, ExplorationStatus.STOPPED).run(conn)
    return written.rowcount > 0


def mark_read(conn: sqlite3.Connection, exploration_id: int) -> int:
    """Record that the operator has read the newest version of exploration `exploration_id`'s brief (DESIGN §47).

    What canopy tells the operator of an exploration is what changed since the version they last read, so only they
    mark one read: an agent that could would hide a change of view from them.

    Returns:
        The version now read; 0 while no round has made one.

    Raises:
        Refused: `inside_run` inside a tick or a run, and `unknown` for an exploration canopy has no record of.
    """
    conversation.check_operator()
    with db.transaction(conn):
        found = _known(conn, exploration_id)
        version = newest_version(conn, exploration_id)
        # Written with no version to read too: one that ended without a brief is told of until the operator has looked.
        # Older journals compare the read time with the ending. A read here necessarily follows it.
        seen = (
            max(found.status_at, db.now())
            if found.status in (ExplorationStatus.DONE, ExplorationStatus.SPENT)
            else db.now()
        )
        update = records.update(records.Exploration).set(seen_version=version, seen_at=seen)
        update.where("id = ?", exploration_id).run(conn)
    return version


def _text(value: str, limit: int, guard: str, what: str) -> str:
    """Return the operator's text `value`, trimmed, held to what canopy keeps and shows a model each round.

    Raises:
        Refused: (`guard`) it is blank, over `limit` characters, or holds a hidden character or what looks like a
            secret.
    """
    try:
        return memory_text.check_text(value, limit)
    except memory_text.TextRefused as e:
        raise Refused(guard, f"{what} is not one canopy keeps: {e}") from None


def _check_sources(sources: Sequence[Source]) -> None:
    """Hold the sources the operator named to what a round can be given, reading no file.

    Raises:
        Refused: (`bad_source`) more than `MAX_SOURCES`, a name that is not a slug or is given twice, or a path
            that is not absolute, plain, and at most `MAX_PATH` characters.
    """
    if len(sources) > MAX_SOURCES:
        raise Refused("bad_source", f"an exploration reads at most {MAX_SOURCES} sources, not {len(sources)}")
    names: set[str] = set()
    for source in sources:
        _check_name(source.name)
        if source.name in names:
            raise Refused("bad_source", f"the source name {source.name!r} is given twice")
        names.add(source.name)
        if len(source.path) > MAX_PATH or not source.path.isprintable():
            raise Refused(
                "bad_source",
                f"the path of source {source.name!r} is not plain text of at most {MAX_PATH} characters",
            )
        if source.kind is ExplorationSourceKind.PAGE:
            page_host(source.path)
        elif not PurePath(source.path).is_absolute() or ".." in PurePath(source.path).parts:
            raise Refused("bad_source", f"the path of source {source.name!r} is not absolute: {source.path!r}")


def page_host(address: str) -> str:
    """Return a plain host for an exact HTTPS address, without resolving it.

    Raises:
        Refused: ambiguous addresses, credentials, nonstandard ports or fragments.
    """
    if not address.startswith("https://") or not re.fullmatch(r"[a-zA-Z0-9._~:/?&=+%$(),'!*;-]+", address):
        raise Refused("bad_source", "give an ASCII HTTPS address without a fragment or credentials")
    parts = urlsplit(address)
    host = parts.hostname or ""
    query = unquote(parts.query)
    if (
        host != parts.netloc.lower()
        or "." not in host
        or not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in host.split("."))
    ):
        raise Refused("bad_source", "give a public HTTPS host with no port or credentials")
    if (
        address.endswith("?")
        or re.search(r"%(?![a-fA-F0-9]{2})", address)
        or not unquote(address).isprintable()
        or re.search(
            r"(?i)(?:^|[&;])(?:password|passwd|api[_-]?key|key|secret|token|access[_-]?token|"
            r"auth(?:orization)?|signature|sig|x-amz-(?:signature|credential))=",
            query,
        )
        or memory_text.looks_secret(unquote(address))
    ):
        raise Refused("bad_source", "give a public HTTPS address with no port or credentials")
    return host


def redirect(conn: sqlite3.Connection, source: records.ExplorationSource, address: str) -> str:
    """Return what became of a redirect. No target is followed, even on the original host."""
    prior = resources(conn, source.exploration_id)
    if any(s.path == address for s in prior):
        return "redirect to an existing source, not followed"
    names = {s.name for s in prior}
    name = next(f"redirect-{n}" for n in range(1, len(names) + 2) if f"redirect-{n}" not in names)
    try:
        _record(
            conn,
            source.exploration_id,
            Source(name, address, ExplorationSourceKind.PAGE),
            origin="redirect",
            proposer="canopy",
            reason=f"Redirect proposed by {source.name}",
        )
    except Refused:
        return "redirect refused or source limit reached"
    return f"redirect proposed as {name}"


def _check_name(name: str) -> None:
    """Refuse a source's name that is not a slug.

    Raises:
        Refused: (`bad_source`) it does not match `SOURCE_NAME_RE`.
    """
    if not SOURCE_NAME_RE.fullmatch(name):
        raise Refused("bad_source", f"a source's name matches {SOURCE_NAME_RE.pattern}, which {name[:80]!r} does not")


def _check_budget(max_rounds: int, max_cost_usd: float | None) -> None:
    """Hold a budget to its bounds.

    Raises:
        Refused: (`bad_budget`) rounds under 1 or over `MAX_ROUNDS`, or dollars that are not a number above 0.
    """
    if not 1 <= max_rounds <= MAX_ROUNDS:
        raise Refused("bad_budget", f"a budget is 1 to {MAX_ROUNDS} rounds, not {max_rounds}")
    if max_cost_usd is not None and not (math.isfinite(max_cost_usd) and max_cost_usd > 0):
        raise Refused("bad_budget", f"a budget in dollars is a number above 0, not {max_cost_usd}")


def _known(conn: sqlite3.Connection, exploration_id: int) -> records.Exploration:
    """Return exploration `exploration_id`.

    Raises:
        Refused: (`unknown`) canopy has no record of it.
    """
    found = get(conn, exploration_id)
    if found is None:
        raise Refused("unknown", f"canopy has no {PREFIX}{exploration_id}")
    return found


def _advice(exploration_id: int) -> records.Query[records.Message]:
    """Start a query of the operator's messages to exploration `exploration_id`.

    Returns:
        The query, oldest first, to add conditions to.
    """
    return (
        records.select(records.Message)
        .where(
            "subject_kind = ? AND subject_id = ? AND source = 'operator'",
            conversation.EXPLORATION,
            str(exploration_id),
        )
        .order_by("id")
    )
