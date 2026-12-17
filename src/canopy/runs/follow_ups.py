"""Follow-up tickets (DESIGN §18): what a worker reports it filed, checked and recorded, and put to the operator.

An `implement` or `resume` worker on a ticket that is not itself a follow-up, public or private, may file tickets
outside its own and name them in its result's `created` field, each with the repository it is for or null, and in
`pieces` those that are parts of its own ticket's work, so each is recorded as a piece or as work found outside it
(`FollowUpReason`), on its word. `_run` checks each entry alone, on its text, since the harness reads no tracker
(D003), and records the ones that pass with the run; a refused entry is named in the run's note and stored with its
result, and raises `follow_up_unrecorded` (`unrecorded`) until the run's ticket is done or forgotten. A recorded
follow-up authorizes nothing: the run's close tells the sinks once (`follow_ups.filed`, DESIGN §20); a label or the
operator's start authorizes it, as any ticket. What became of it the tracker source records as it reads it, asked for
each one not seen closed (`ask`, `note_read`), and `fates` reads back with its first run. The follow-ups filed as
pieces of a split (`pieces`) are started by the operator in one action, those left in the order filed
(`start_pieces`), each as `canopy start` starts a ticket.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from typing import TYPE_CHECKING, Final, NamedTuple, cast

from pydantic import BaseModel, ConfigDict, Field, StrictStr

from canopy.core import contract, conversation, db, records, sql
from canopy.core.vocab import FollowUpReason

if TYPE_CHECKING:
    from collections.abc import Iterable
    from collections.abc import Set as AbstractSet
    from datetime import datetime

    from canopy.core.config import Config

#: Where a run's stored result keeps the entries `_run` refused: the valid keys, and how many were not valid keys.
STORED: Final = "follow_ups_unrecorded"
#: The attention item a refused entry raises, about the run's ticket (DESIGN §14).
REASON: Final = "follow_up_unrecorded"
#: How many refused keys a note or an item names; the rest are counted.
MAX_NAMED: Final = 20
#: How long an attention item's detail may be.
MAX_DETAIL: Final = 2000
#: How long after canopy last asked for a follow-up not seen closed, or last read it, it is asked for again.
READ_EVERY: Final = timedelta(hours=1)
#: The most follow-ups one read of the tracker source is asked for.
MAX_READ: Final = 100
#: How many reads in a row may miss a follow-up, one the tracker cannot read, before it is no longer asked for.
MAX_MISSES: Final = 3


class _Reported(BaseModel):
    """The result's `created` field, read apart from the rest of the result as memory's fields are (DESIGN §28).

    Untrusted, so each entry is checked in `check`: a value of any shape is read here, and one that is not an object of
    keys to repositories or nulls is refused there, never taken as the whole result being invalid.
    """

    model_config = ConfigDict(extra="ignore", frozen=True, defer_build=True)

    created: object = None
    pieces: object = None


@dataclass(frozen=True)
class Refusal:
    """An entry `_run` did not record: its key if it was a valid one, and why, in the harness's words."""

    key: str | None
    why: str


@dataclass(frozen=True)
class Checked:
    """A run's `created` field, checked: the entries to record, each with its repository, and those refused."""

    recorded: Mapping[str, str | None] = field(default_factory=dict)
    refused: Sequence[Refusal] = ()
    #: The recorded keys the run named in `pieces`: parts of its own ticket's work. The rest it found outside it.
    pieces: AbstractSet[str] = frozenset()

    def reason(self, key: str) -> FollowUpReason:
        """Why the run says it filed `key`, one of the entries to record.

        Returns:
            `PIECE` for a key it named in `pieces`, else `FOUND`.
        """
        return FollowUpReason.PIECE if key in self.pieces else FollowUpReason.FOUND

    def note(self) -> str:
        """The run's harness note about what was refused, or "" when nothing was.

        Returns:
            A sentence naming each refused key with why, at most `MAX_NAMED` of them, and counting the rest.
        """
        if not self.refused:
            return ""
        named = [r for r in self.refused if r.key is not None]
        parts = [f"{r.key}: {r.why}" for r in named[:MAX_NAMED]]
        rest = len(self.refused) - len(parts)
        if rest:
            parts.append(f"{rest} more {'entry' if rest == 1 else 'entries'}, not named")
        return f"follow-ups not recorded, so each is an ordinary ticket: {'; '.join(parts)}"

    def stored(self) -> dict[str, object]:
        """What the run's stored result keeps of the refused entries, for `follow_up_unrecorded`.

        Returns:
            Under `STORED`, the valid keys refused, at most `MAX_NAMED`, and how many others there were; {} when none
            was refused.
        """
        if not self.refused:
            return {}
        keys = [r.key for r in self.refused if r.key is not None][:MAX_NAMED]
        return {STORED: {"keys": keys, "others": len(self.refused) - len(keys)}}

    def refusing(self, why: str) -> Checked:
        """This check with every entry it would record refused instead, saying `why`.

        Returns:
            A check that records nothing.
        """
        return Checked(refused=[*self.refused, *(Refusal(key, why) for key in self.recorded)])


class Reported(NamedTuple):
    """A run's `created` and `pieces` fields, as its result gave them, each of any shape: `check` reads them."""

    created: object = None
    pieces: object = None


class Group(BaseModel):
    """The follow-up tickets a worker filed, a group of its result's fields (`core.run_result`) while it may file."""

    model_config = ConfigDict(frozen=True, defer_build=True)

    created: dict[StrictStr, StrictStr | None] = Field(
        default_factory=dict,
        description="Every follow-up ticket you created in the tracker, by its key, with the repository its body "
        "names on its `canopy-repo:` line, or null when it names none. Name them also when you report `blocked` or "
        "`failed`; leave it out when you created none.",
    )
    pieces: list[StrictStr] = Field(
        default_factory=list,
        description="The keys in `created` that are pieces of this ticket's own work, filed because its approved "
        "split or an authorized reply asked you to divide it. Leave out the work you came across outside the "
        "ticket; leave the field out when none is a piece.",
    )


class TaskGroup(BaseModel):
    """The tickets a one-off task's worker filed, a group of its result's fields while it may file."""

    model_config = ConfigDict(frozen=True, defer_build=True)

    created: list[StrictStr] = Field(
        default_factory=list,
        description="The key of every ticket you created in the tracker. Name them also when you report `blocked` "
        "or `failed`; leave it out when you created none.",
    )


#: The group's name, a worker's and a task's.
GROUP: Final = "created"


def may_file(conn: sqlite3.Connection, key: str, *, limit: int) -> bool:
    """Whether a worker of ticket `key` may file follow-ups, so its prompt says how and its result names them (§18).

    Returns:
        False when `limit`, `policy.max_follow_ups`, is 0, or `key` is itself a follow-up, which files none.
    """
    return limit > 0 and get_follow_up(conn, key) is None


def parse(text: str) -> Reported:
    """Read the `created` and `pieces` fields of `text`, the result a run reported, as it reported them (DESIGN §13).

    Returns:
        Each field's value as JSON gave it, None when there is no such field or no valid result.
    """
    found = contract.last_line(_Reported, text)
    return Reported(found.created, found.pieces) if found is not None else Reported()


def check(
    conn: sqlite3.Connection,
    created: object,
    *,
    pieces: object = None,
    parent: str,
    repos: Collection[str],
    limit: int,
) -> Checked:
    """Check each entry of a run's `created` field alone, and return those to record and those refused (DESIGN §18).

    An entry is recorded when its key is a valid ticket key, not `parent`, new to the journal, and, where both keys
    have a prefix before their last `-`, in `parent`'s; its repository is one of `repos`, the workspace's, or null; and
    it is among the first `limit` that pass. A run whose ticket is itself a follow-up records none. Each is recorded
    as a piece of `parent`'s work when `pieces`, the result's field, is a list that names it, else as work found
    outside it; a `pieces` of another shape, or a key in it that is no entry, is passed over, never a reason to refuse
    one.

    Returns:
        The entries to record and the ones refused, each in the result's order.
    """
    if created is None:
        return Checked()
    if not isinstance(created, dict):
        return Checked(refused=[Refusal(None, "`created` is not an object of ticket keys")])
    entries = cast("dict[str, object]", created)
    run_wide = _run_wide(conn, parent, limit=limit)
    recorded: dict[str, str | None] = {}
    refused: list[Refusal] = []
    for key, repo in entries.items():
        if not valid_key(key):
            refused.append(Refusal(None, "not a ticket key"))
            continue
        # Past the bound, an entry is refused unread: a steered worker's long list costs no query each.
        past = f"past policy.max_follow_ups, {limit} from one run" if len(recorded) >= limit else ""
        why = run_wide or past or _check_entry(conn, key, repo, parent=parent, repos=repos)
        if why:
            refused.append(Refusal(key, why))
        else:
            recorded[key] = cast("str | None", repo)
    named = cast("list[object]", pieces) if isinstance(pieces, list) else []
    return Checked(recorded, refused, frozenset(k for k in named if isinstance(k, str) and k in recorded))


def record(conn: sqlite3.Connection, checked: Checked, *, parent: str, run_id: int) -> list[str]:
    """Record the entries `check` passed, inside the transaction that closes run `run_id` (DESIGN §8 step 7).

    A key the journal came to know after the check, because another run reported it first, is not recorded: it is named
    in the run's note and stored result as any refused entry is.

    Returns:
        The keys recorded.
    """
    late: list[str] = []
    done: list[str] = []
    for key, repo in checked.recorded.items():
        (done if record_follow_up(conn, key, parent, run_id, repo, reason=checked.reason(key)) else late).append(key)
    if late:
        _note_late(conn, run_id, late)
    return done


@dataclass(frozen=True)
class Fate(records.FollowUp):
    """A follow-up with what became of it (DESIGN §18): a `records.FollowUp`, and read as one, with its first run."""

    #: Its ticket's first run, and when it started; None for a follow-up never worked.
    first_run_id: int | None = None
    first_run_at: str | None = None
    #: When the tracker source last read it; None for one never read.
    read_at: str | None = None
    #: When its start record was written: the operator's `canopy start`, or a first dispatch under `tracker.private`
    #: (§22). None for one never started so.
    started_at: str | None = None

    @property
    def started(self) -> bool:
        """Whether it was started: labeled, started privately, or worked by a run, whatever became of it since."""
        return self.labeled_at is not None or self.started_at is not None or self.first_run_id is not None

    @property
    def left(self) -> bool:
        """Whether it is left to start: never started, and not seen closed."""
        return not self.started and self.closed_at is None


def fates(conn: sqlite3.Connection, parent: str) -> list[Fate]:
    """Return what became of each follow-up `parent`'s runs filed, as the tracker source last read it (DESIGN §18).

    Returns:
        Each follow-up, in the order filed.
    """
    query = (
        sql.select(
            "f.*, r.id AS first_run_id, r.started_at AS first_run_at, o.observed_at AS read_at, "
            "s.started_at AS started_at",
        )
        .from_("follow_ups f")
        .left_join("runs r ON r.id = (SELECT min(id) FROM runs WHERE ticket_key = f.key)")
        .left_join("observed_tickets o ON o.key = f.key")
        .left_join("starts s ON s.subject_kind = ? AND s.subject_id = f.key", conversation.TICKET)
        .where("f.parent_key = ?", parent)
        .order_by("f.at, f.key")
    )
    return records.fetch_all(conn, Fate, query)


def pieces(conn: sqlite3.Connection, parent: str) -> list[Fate]:
    """Return the pieces of `parent`'s split (ROADMAP M74): the follow-ups its runs filed as parts of its own work.

    Returns:
        Each piece, with what became of it, in the order filed, which is the order they are worked in.
    """
    return [f for f in fates(conn, parent) if f.reason is FollowUpReason.PIECE]


def start_pieces(conn: sqlite3.Connection, config: Config, parent: str, *, repo: str, channel: str) -> list[str]:
    """Start every piece of `parent`'s split left to start, in the order filed, as `canopy start` starts a ticket (M74).

    Each is started privately through `conversation.start`, in one transaction, so a refusal starts none. A piece
    started, labeled, worked, or seen closed is left as it is, and work its worker found outside the ticket, filed as no
    piece, is never started here: that is the operator's choice, one ticket at a time.

    Returns:
        The keys of the pieces started, in the order filed.

    Raises:
        Refused: `inside_run` inside one of canopy's own ticks or runs, `no_pieces` for a ticket whose runs filed no
            piece, `none_left` when every piece is started or closed, and what `conversation.start` refuses.
    """
    conversation.check_operator()
    with db.transaction(conn):
        found = pieces(conn, parent)
        if not found:
            raise conversation.Refused(
                "no_pieces",
                f"no run of {parent} filed a piece of its split; work it found outside the ticket is started one "
                "ticket at a time",
            )
        left = [f.key for f in found if f.left]
        if not left:
            raise conversation.Refused(
                "none_left",
                f"every piece of {parent}'s split is started or closed: {', '.join(f.key for f in found)}",
            )
        for key in left:
            conversation.start(conn, config, conversation.Ref(conversation.TICKET, key), repo=repo, channel=channel)
    return left


def ask(conn: sqlite3.Connection, now: datetime, *, room: int, skip: AbstractSet[str]) -> list[str]:
    """Choose the follow-ups the tracker source is asked for now, and record that canopy asked (DESIGN §18, §30).

    Each one not seen closed, not missed by `MAX_MISSES` reads in a row, not in `skip`, and neither asked for nor read
    within `READ_EVERY`; at most `room`, what the request has left, and `MAX_READ`. One never asked for comes first,
    then the one asked for longest ago, so none waits behind newer ones. One the query finds is read with it, so only
    the others are asked for, each about once an hour until a read sees it closed.

    Returns:
        Their keys, in that order.
    """
    limit = min(room, MAX_READ)
    if limit <= 0:
        return []
    since = db.format_time(now - READ_EVERY)
    due = (
        sql.select("f.key")
        .from_("follow_ups f")
        .left_join("observed_tickets o ON o.key = f.key")
        .where("f.closed_at IS NULL")
        .where("f.misses < ?", MAX_MISSES)
        .where_not_in("f.key", skip)
        .where("(f.asked_at IS NULL OR f.asked_at < ?)", since)
        .where("(o.observed_at IS NULL OR o.observed_at < ?)", since)
        .order_by("f.asked_at IS NOT NULL, f.asked_at, f.at, f.key")
        .limit(limit)
    )
    with db.transaction(conn):
        keys = records.fetch_values(conn, str, due)
        if keys:
            records.update(records.FollowUp).set(asked_at=db.format_time(now)).where_in("key", keys).run(conn)
    return keys


def note_read(conn: sqlite3.Connection, asked: Collection[str], whole: AbstractSet[str]) -> None:
    """Count a miss for each follow-up among `asked`, the keys a read that ended was asked for, it did not read whole.

    One it read whole has its count cleared. A read that ended without its `end` line is no read, and is not noted.
    """
    known = records.fetch_values(conn, str, sql.select("key").from_("follow_ups").where_in("key", asked))
    read = [k for k in known if k in whole]
    missed = [k for k in known if k not in whole]
    with db.transaction(conn):
        if read:
            records.update(records.FollowUp).set(misses=0).where_in("key", read).run(conn)
        if missed:
            records.update(records.FollowUp).set_to("misses = misses + 1").where_in("key", missed).run(conn)


@dataclass(frozen=True)
class Item:
    """The attention item the harness raises about follow-ups a run reported and the journal did not record."""

    ticket_key: str
    reason: str
    detail: str


def unrecorded(conn: sqlite3.Connection) -> list[Item]:
    """Return a `follow_up_unrecorded` item for each ticket not done whose `created` field a run refused (§14, §18).

    Only runs since the ticket's last forget count. Its cause is gone when the ticket is marked done or forgotten.
    The detail names each such run and each refused key, and counts the entries that were not valid keys.

    Returns:
        One item per ticket, by key.
    """
    refused = (
        records.view(_ReportedRun, "r.id, r.ticket_key, r.result_json")
        .from_("runs r")
        .join("tickets t ON t.key = r.ticket_key")
        .where("t.done = 0")
        .where("r.id > coalesce(t.forgotten_run_id, 0)")
        .where("json_valid(r.result_json)")
        .where("json_type(r.result_json, ?) = 'object'", f"$.{STORED}")
        .order_by("r.ticket_key, r.id")
    )
    by_ticket: dict[str, list[str]] = {}
    for row in refused.all(conn):
        stored = contract.stored_object(row.result_json).get(STORED)
        said = _said(cast("Mapping[str, object]", stored)) if isinstance(stored, dict) else ""
        if said:
            by_ticket.setdefault(row.ticket_key, []).append(f"run:{row.id} reported {said}")
    return [
        Item(
            key,
            REASON,
            (
                f"{'; '.join(runs)}, which canopy did not record as follow-ups: each is an ordinary ticket, worked "
                "only with a queue label, which starts one; the runs' notes say why"
            )[:MAX_DETAIL],
        )
        for key, runs in sorted(by_ticket.items())
    ]


@dataclass(frozen=True)
class _ReportedRun(records.View):
    """A run whose stored result holds follow-ups canopy did not record."""

    id: int
    ticket_key: str
    result_json: str


def known_ticket(conn: sqlite3.Connection, key: str) -> bool:
    """Whether the journal knows `key` as a ticket: a `tickets` row, a run, a follow-up record, or an old split's child.

    Returns:
        True if any of them names `key`.
    """
    names = sql.union(
        sql.select("1").from_("tickets").where("key = ?", key),
        sql.select("1").from_("runs").where("ticket_key = ?", key),
        sql.select("1").from_("follow_ups").where("key = ?", key),
        sql.select("1").from_("split_children").where("child_key = ?", key),
        every=True,
    )
    return records.exists(conn, names)


def record_follow_up(
    conn: sqlite3.Connection,
    key: str,
    parent: str,
    run_id: int,
    repo: str | None,
    *,
    reason: FollowUpReason,
) -> bool:
    """Record `key` as a follow-up of `parent` that run `run_id` reported, for `reason`, in the caller's transaction.

    Returns:
        True if it was recorded; False when the journal already knows `key`, which nothing then changes.
    """
    if known_ticket(conn, key):
        return False
    records.insert(
        records.FollowUp,
        key=key,
        parent_key=parent,
        run_id=run_id,
        repo=repo,
        at=db.now(),
        reason=reason,
    ).run(conn)
    return True


def get_follow_up(conn: sqlite3.Connection, key: str) -> records.FollowUp | None:
    """Return `key`'s follow-up record, or None if no run reported it."""
    return records.select(records.FollowUp).where("key = ?", key).one(conn)


def valid_key(key: object) -> bool:
    """Whether `key`, as a result gave it, is a ticket key canopy can record: its text alone (D003).

    Returns:
        True for a string of at most `conversation.MAX_KEY` characters that `conversation.KEY_RE` matches.
    """
    return isinstance(key, str) and len(key) <= conversation.MAX_KEY and conversation.KEY_RE.fullmatch(key) is not None


def project_of(key: str) -> str:
    """Return `key`'s project, as far as its shape shows it: what comes before its last `-`, or "" when it has none."""
    return key.rpartition("-")[0]


def _run_wide(conn: sqlite3.Connection, parent: str, *, limit: int) -> str:
    # Why a run records no follow-up at all, or "" when it may record some.
    if get_follow_up(conn, parent) is not None:
        return f"{parent} is itself a follow-up, and a follow-up's runs file none"
    if limit == 0:
        return "policy.max_follow_ups is 0"
    return ""


def _check_entry(conn: sqlite3.Connection, key: str, repo: object, *, parent: str, repos: Collection[str]) -> str:
    # Why one entry cannot be recorded, or "" when it can, as far as the entry alone shows it.
    if key == parent:
        return "the run's own ticket"
    if project_of(key) and project_of(parent) and project_of(key) != project_of(parent):
        return f"not in {parent}'s project"
    if repo is not None and (not isinstance(repo, str) or repo not in repos):
        return "its repository is not one in this workspace"
    if known_ticket(conn, key):
        return "not a new ticket: the journal already knows it"
    return ""


def _note_late(conn: sqlite3.Connection, run_id: int, late: Iterable[str]) -> None:
    # Name the keys another run recorded first in run `run_id`'s note and stored refusals, as `check` names its own.
    stored = records.fetch_value(conn, str, sql.select("result_json").from_("runs").where("id = ?", run_id))
    result = contract.stored_object(stored)
    keys = list(late)
    added = "; ".join(f"{key}: another run recorded it first" for key in keys)
    note = str(result.get("harness") or "")
    result["harness"] = f"{note}; follow-ups not recorded: {added}" if note else f"follow-ups not recorded: {added}"
    stored = result.get(STORED)
    held: Mapping[str, object] = cast("dict[str, object]", stored) if isinstance(stored, dict) else {}
    found = held.get("keys")
    named: list[str] = [k for k in cast("list[object]", found) if isinstance(k, str)] if isinstance(found, list) else []
    room = max(MAX_NAMED - len(named), 0)
    others = held.get("others")
    result[STORED] = {
        "keys": [*named, *keys[:room]],
        "others": (others if isinstance(others, int) else 0) + len(keys[room:]),
    }
    records.update(records.Run).set(result_json=json.dumps(result)).where("id = ?", run_id).run(conn)


def _said(stored: Mapping[str, object]) -> str:
    # What one run's stored refusals name: its valid keys, then a count of the rest. Untrusted, so read with care.
    keys = stored.get("keys")
    others = stored.get("others")
    named = [str(k) for k in cast("list[object]", keys) if valid_key(k)] if isinstance(keys, list) else []
    count = others if isinstance(others, int) and others > 0 else 0
    parts = [*named]
    if count:
        parts.append(f"{count} other {'entry' if count == 1 else 'entries'}")
    return ", ".join(parts)
