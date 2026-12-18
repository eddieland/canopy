"""The pieces of a ticket's split on its page (ROADMAP M74), in the order filed, each with where it stands.

Over the mock journal, whose ABC-150 filed three pieces, the first started by its label, and ABC-154, work found outside
it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, get_args

from canopy.core import db, records
from canopy.core.vocab import ClosedAs
from canopy.serve.mock import splits
from canopy.serve.schema.ticket import Piece
from tests.canopy.web_helpers import client

if TYPE_CHECKING:
    from canopy.serve.backend import Backend


def test_the_api_names_every_way_a_ticket_closes() -> None:
    [named, _] = get_args(Piece.model_fields["closed_as"].annotation)
    assert set(get_args(named)) == {c.value for c in ClosedAs}


def test_a_tickets_page_lists_its_pieces_in_order_and_where_each_stands(backend: Backend) -> None:
    found = client(None, backend).get(f"/api/tickets/{splits.PARENT}").json()["pieces"]
    # The work found outside the ticket is no piece of it.
    assert [(p["key"], p["repo"], p["state"], p["closed_as"]) for p in found] == [
        ("ABC-151", "api", "started", None),
        ("ABC-152", "api", "not_started", None),
        ("ABC-153", "api", "not_started", None),
    ]
    assert client(None, backend).get("/api/tickets/ABC-102").json()["pieces"] == []


def test_a_piece_seen_closed_is_closed_whether_or_not_it_started(backend: Backend) -> None:
    with backend.open() as ctx, db.transaction(ctx.conn):
        for key in ("ABC-151", "ABC-153"):
            closed = records.update(records.FollowUp).set(closed_at=db.now(), closed_as=ClosedAs.DECLINED)
            closed.where("key = ?", key).run(ctx.conn)
    found = client(None, backend).get(f"/api/tickets/{splits.PARENT}").json()["pieces"]
    assert [(p["key"], p["state"], p["closed_as"]) for p in found] == [
        ("ABC-151", "closed", "declined"),
        ("ABC-152", "not_started", None),
        ("ABC-153", "closed", "declined"),
    ]
