"""Hiding a ticket from the attention list in the web UI, as `canopy hide` does (DESIGN §14)."""

import dataclasses

from canopy.serve.backend import Backend
from tests.canopy.web_helpers import SECRET, client, signed_in


def test_a_ticket_hidden_from_the_web_leaves_the_attention_list_until_it_is_taken_back(backend: Backend) -> None:
    written: list[str] = []
    backend = dataclasses.replace(backend, write_attention=lambda ctx: written.append(ctx.repo))
    c = client(None, backend, key=SECRET)
    headers = signed_in(c)

    def listed() -> set[str]:
        return {i["ticket_key"] for i in c.get("/api/attention").json()}

    def hidden() -> list[str]:
        return [h["ticket_key"] for h in c.get("/api/attention/hidden").json()]

    # The mock's operator hid ABC-103, whose PR waits on its reviewer, for three days.
    assert hidden() == ["ABC-103"]
    assert "ABC-100" in listed()
    assert "ABC-103" not in listed()
    assert c.post("/api/tickets/ABC-100/hide", json={}, headers={"origin": headers["origin"]}).status_code == 403
    refusals: list[tuple[str, dict[str, object], str]] = [
        ("chore:deps", {}, "unsupported"),
        ("ABC-100", {"undo": True, "minutes": 60}, "bad_duration"),
    ]
    for key, body, guard in refusals:
        refused = c.post(f"/api/tickets/{key}/hide", json=body, headers=headers)
        assert (refused.status_code, refused.json()["detail"]["guard"]) == (409, guard)

    hid = c.post("/api/tickets/ABC-100/hide", json={"minutes": 60}, headers=headers).json()
    assert [(h["ticket_key"], h["until"] is None) for h in hid["hidden"]] == [("ABC-100", False), ("ABC-103", False)]
    assert "ABC-100" not in listed()
    # The loop's `attention.md` is rewritten at once, as `canopy hide` rewrites it.
    assert len(written) == 1
    with backend.open() as ctx:
        row = ctx.conn.execute("SELECT channel FROM attention_hides WHERE ticket_key = 'ABC-100'").fetchone()
        assert row["channel"] == "web"

    # With no duration the hide holds until it is taken back.
    [first, _] = c.post("/api/tickets/ABC-100/hide", json={}, headers=headers).json()["hidden"]
    assert (first["ticket_key"], first["ticket_title"], first["until"]) == (
        "ABC-100",
        "Fix the flaky checkout test",
        None,
    )
    undone = c.post("/api/tickets/ABC-103/hide", json={"undo": True}, headers=headers).json()
    assert [h["ticket_key"] for h in undone["hidden"]] == ["ABC-100"]
    assert "ABC-103" in listed()
