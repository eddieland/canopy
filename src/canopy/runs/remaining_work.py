"""Work a ticket's run said remains (DESIGN §8): the `work_remains` item, and the guard that keeps its ticket open.

An `implement` or `resume` worker names in its result's `remaining` each part of the ticket its PR does not do (the
worker's claim, model text, which authorizes nothing). The newest such run of a ticket not done, since its last forget,
holds the ticket open until the operator answers: a reply on the ticket after the run ended, closing it in the tracker,
forgetting its work, or stopping it. While it holds, the harness raises `work_remains` each tick, naming the run, the
ticket's PRs, each merged or not, and what remains, and the overseer's `done` on the ticket is refused (`loop.tools`),
as a decision and as the mark itself, so a merged PR that did a part of the work never marks the whole ticket done. A
later run that names nothing remaining ends nothing: only the operator does.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, cast

from canopy.core import contract, db, kept_items, records
from canopy.core.vocab import RunKind

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Collection

#: The attention item a run that said work remains raises, about its ticket (DESIGN §14).
REASON: Final = "work_remains"
#: The field of a worker's result that names what remains.
FIELD: Final = "remaining"
#: How many parts a worker's `remaining` names; the rest are dropped.
MAX_LINES: Final = 10
#: How long one part may be: a line, as an attention item carries it.
MAX_LINE: Final = 300
#: How long an attention item's detail may be, past which the worker's words are cut.
MAX_DETAIL: Final = 2000


@dataclass(frozen=True)
class Remains:
    """A ticket held open by what its newest run that named any said remains, and the attention item it raises."""

    ticket_key: str
    run_id: int
    #: Each part of the ticket the run said its PR does not do, as the worker worded it.
    lines: Sequence[str]
    #: The PR of each of its units that has one, by repository, with its state where the `vcs` source has read it.
    prs: Sequence[str] = ()

    @property
    def reason(self) -> str:
        """The attention item's reason, `work_remains`."""
        return REASON

    @property
    def detail(self) -> str:
        """The attention item's detail: its ticket's PRs, the run and each part it said remains, and how to answer."""
        # The PRs are the ticket's, whichever run opened them, so they are no part of what the run said. They come
        # first, and only the worker's words are cut, to a line's length at the least, so no cut here loses the PRs or
        # how to answer.
        prs = f"PRs: {', '.join(self.prs)}. " if self.prs else ""
        said = f"{prs}run:{self.run_id} said work remains: "
        answer = (
            f". canopy does not mark {self.ticket_key} done until you answer on it (`canopy reply`), close it in the "
            "tracker, or forget its work"
        )
        room = max(MAX_DETAIL - len(said) - len(answer), MAX_LINE)
        return said + contract.cut("; ".join(self.lines), room) + answer


def lines_of(value: object) -> tuple[str, ...]:
    """Read a worker's `remaining`, as its result gave it: each part one line, a bad entry dropped alone.

    Returns:
        At most `MAX_LINES` non-empty lines, each cut to `MAX_LINE`; none for a value that is not a list.
    """
    if not isinstance(value, list):
        return ()
    found: list[str] = []
    for entry in cast("list[object]", value):
        if not isinstance(entry, str) or not entry.strip():
            continue
        line = " ".join(entry.split())
        found.append(line if len(line) <= MAX_LINE else line[: MAX_LINE - 3] + "...")
        if len(found) == MAX_LINES:
            break
    return tuple(found)


def outstanding(conn: sqlite3.Connection, keys: Collection[str] | None = None) -> list[Remains]:
    """Return each ticket, of `keys` or of all, held open by work its newest run that named any said remains.

    A ticket counts while it is not done or stopped, and no operator answer on it came after that run ended. Only
    `implement` and `resume` runs since its last forget count.

    Returns:
        One per ticket, by key.
    """
    query = _said().where("t.done = 0").order_by("r.ticket_key, r.id")
    if keys is not None:
        if not keys:
            return []
        query = query.where_in("r.ticket_key", keys)
    newest: dict[str, _SaidRun] = {}
    for row in query.all(conn):
        newest[row.ticket_key] = row
    if not newest:
        return []
    gone = kept_items.ended_tickets(conn, newest)
    answers = kept_items.operator_answers(conn, newest)
    found: list[Remains] = []
    for key, run in sorted(newest.items()):
        ended = db.parse_time(str(run.ended_at))
        if key in gone or any(db.parse_time(at) > ended for at in answers.get(key, ())):
            continue
        lines = lines_of(contract.stored_object(run.result_json).get(FIELD))
        if lines:
            found.append(Remains(key, run.id, lines, _prs(conn, key)))
    return found


def named(conn: sqlite3.Connection, key: str) -> bool:
    """Whether a run of ticket `key` since its last forget named work that remains, whatever the operator answered.

    Returns:
        True when one did.
    """
    return any(
        lines_of(contract.stored_object(run.result_json).get(FIELD))
        for run in _said().where("r.ticket_key = ?", key).all(conn)
    )


def _said() -> records.Query[_SaidRun]:
    """The ended `implement` and `resume` runs, each since its ticket's last forget, whose result has a `remaining`.

    Returns:
        The query, for its caller to narrow and order.
    """
    return (
        records.view(_SaidRun, "r.id, r.ticket_key, r.ended_at, r.result_json")
        .from_("runs r")
        .join("tickets t ON t.key = r.ticket_key")
        .where("r.kind IN (?, ?)", RunKind.IMPLEMENT, RunKind.RESUME)
        .where("r.ended_at IS NOT NULL")
        .where("r.id > coalesce(t.forgotten_run_id, 0)")
        .where("json_valid(r.result_json)")
        .where("json_type(r.result_json, ?) = 'array'", f"$.{FIELD}")
        .where("json_array_length(r.result_json, ?) > 0", f"$.{FIELD}")
    )


@dataclass(frozen=True)
class _SaidRun(records.View):
    """A run whose stored result names work that remains."""

    id: int
    ticket_key: str
    ended_at: str | None
    result_json: str


def _prs(conn: sqlite3.Connection, key: str) -> list[str]:
    """The PR of each of ticket `key`'s units, as the item names it.

    Returns:
        Each such as `https://github.com/acme/api/pull/4 (merged)`, or its URL alone where no source has read its state.
    """
    found: list[str] = []
    for unit in db.units(conn, key):
        if unit.pr_url is None:
            continue
        seen = records.select(records.ObservedPr).where("url = ?", unit.pr_url).one(conn)
        found.append(unit.pr_url if seen is None or seen.state is None else f"{unit.pr_url} ({seen.state})")
    return found
