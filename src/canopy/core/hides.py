"""Tickets the operator hid from the attention list (DESIGN §14): for a while, or until they take it back.

A hide is a journal fact, like the pause: the ticket, when and through which channel it was hidden, and when the hide
lapses, if it does. While one holds, none of the ticket's items is listed or notified (`loop.attention.listed`); the
loop works the ticket as before, and the overseer's state block still lists its items. A lapsed hide reads as none, so
nothing has to delete it. `canopy hide`, and the web UI through the same functions, set and take back a hide; both
refuse inside canopy's own ticks and runs (`conversation.check_operator`), since an agent that could hide a ticket
could keep from the operator what it was steered to.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Final

from canopy.core import conversation, db, records
from canopy.core.conversation import Refused

if TYPE_CHECKING:
    import sqlite3

#: The longest a hide lasts with a time: past it, hide the ticket until you take it back.
MAX_MINUTES: Final = 366 * 24 * 60


@dataclass(frozen=True)
class Hide:
    """A ticket hidden from the attention list."""

    ticket_key: str
    hidden_at: str
    #: When it lapses; None for one that holds until the operator takes it back.
    until: str | None
    channel: str


def hidden(conn: sqlite3.Connection, now: datetime | None = None) -> list[Hide]:
    """The hides that hold at `now`, by ticket key.

    Returns:
        One per hidden ticket; none for a hide that lapsed.
    """
    moment = db.format_time(now or datetime.now(UTC))
    rows = (
        records.select(records.AttentionHide)
        .where("hidden_until IS NULL OR hidden_until > ?", moment)
        .order_by("ticket_key")
        .all(conn)
    )
    return [Hide(r.ticket_key, r.hidden_at, r.hidden_until, r.channel) for r in rows]


def hide(conn: sqlite3.Connection, ref: conversation.Ref, *, minutes: int | None, channel: str) -> Hide:
    """Hide ticket `ref` from the attention list for `minutes`, or until taken back when None, replacing its hide.

    Returns:
        The hide now holding.

    Raises:
        Refused: (`unsupported`) `ref` is not a ticket; (`bad_duration`) `minutes` is under 1 or over `MAX_MINUTES`;
            (`inside_run`) inside a tick or a run.
    """
    conversation.check_operator()
    conversation.check_verb(ref, "hide")
    if minutes is not None and not 1 <= minutes <= MAX_MINUTES:
        raise Refused(
            "bad_duration",
            f"a hide lasts 1 minute to {MAX_MINUTES // (24 * 60)} days, not {minutes} minutes; without a duration it "
            "holds until you take it back",
        )
    moment = datetime.now(UTC)
    until = db.format_time(moment + timedelta(minutes=minutes)) if minutes is not None else None
    found = Hide(ref.id, db.format_time(moment), until, channel)
    records.insert(
        records.AttentionHide,
        ticket_key=found.ticket_key,
        hidden_at=found.hidden_at,
        hidden_until=found.until,
        channel=found.channel,
    ).on_conflict(
        "(ticket_key) DO UPDATE SET hidden_at = excluded.hidden_at, hidden_until = excluded.hidden_until, "
        "channel = excluded.channel",
    ).run(conn)
    return found


def unhide(conn: sqlite3.Connection, ref: conversation.Ref) -> bool:
    """Take back the hide of ticket `ref`: its items are listed again, and notified as new.

    Returns:
        Whether a hide held; a lapsed one is removed all the same.

    Raises:
        Refused: (`unsupported`) `ref` is not a ticket; (`inside_run`) inside a tick or a run.
    """
    conversation.check_operator()
    conversation.check_verb(ref, "hide")
    with db.transaction(conn):
        held = any(h.ticket_key == ref.id for h in hidden(conn))
        records.delete(records.AttentionHide).where("ticket_key = ?", ref.id).run(conn)
    return held
