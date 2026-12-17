"""The pieces of a ticket's split on its page (ROADMAP M74), and the operator's start of those left, in one action.

Each piece is listed in the order filed, with where it stands.

Over the mock journal, whose ABC-150 filed three pieces, the first started by its label, and ABC-154, work found outside
it.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, get_args
from unittest import mock

from canopy.core import conversation, db, records
from canopy.core.vocab import ClosedAs
from canopy.serve.mock import splits
from canopy.serve.schema.ticket import Piece
from tests.canopy.helpers import present
from tests.canopy.web_helpers import SECRET, client, refused, signed_in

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


def test_the_pieces_left_start_from_the_web_in_order_as_canopy_start_starts_each(backend: Backend) -> None:
    c = client(None, backend, key=SECRET)
    headers = signed_in(c)
    url = f"/api/tickets/{splits.PARENT}/pieces/start"

    assert c.post(url, headers={"origin": headers["origin"]}).status_code == 403
    # Only the operator starts one: never from inside one of canopy's own runs, and a refusal starts none.
    with mock.patch.dict(os.environ, {conversation.RUN_ID_ENV: "7"}):
        assert refused(c.post(url, headers=headers)).startswith("inside_run: ")
    assert c.post(url, headers=headers).json() == {"started": ["ABC-152", "ABC-153"]}
    with backend.open() as ctx:
        for key in ("ABC-152", "ABC-153"):
            assert present(conversation.start_of(ctx.conn, key)).channel == "web"
        # Neither the piece already worked nor the work found outside the ticket is started.
        assert conversation.start_of(ctx.conn, "ABC-151") is None
        assert conversation.start_of(ctx.conn, splits.FOUND) is None
    shown = client(None, backend).get(f"/api/tickets/{splits.PARENT}").json()["pieces"]
    assert [p["state"] for p in shown] == ["started", "started", "started"]

    assert refused(c.post(url, headers=headers)) == (
        "none_left: every piece of ABC-150's split is started or closed: ABC-151, ABC-152, ABC-153"
    )
    assert refused(c.post("/api/tickets/ABC-102/pieces/start", headers=headers)).startswith("no_pieces: ")
    assert refused(c.post("/api/tickets/run:4/pieces/start", headers=headers)).startswith("unsupported")
