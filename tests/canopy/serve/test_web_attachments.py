"""Attachments through the web UI (DESIGN §22, TRUST_MODEL T8), held to the CLI's functions and guards.

An upload and a removal write through the functions `canopy attach` and `canopy detach` call, with channel `web`, and
their guards refuse them as they refuse the CLI's.
"""

from typing import Final

from canopy.core import conversation, db
from canopy.core.context import Context
from canopy.runs import attachments
from tests.canopy.helpers import in_run
from tests.canopy.web_helpers import refused, signed_in_client

DOC: Final = "# Importer\n\nShard the queue by tenant.\n"
TASK: Final = conversation.Ref(conversation.TASK, "1")
EPIC: Final = conversation.Ref(conversation.EPIC, "1")


def test_a_file_uploaded_to_a_task_is_kept_and_shown_on_its_page(ctx: Context) -> None:
    c, headers = signed_in_client(ctx)
    assert c.post("/api/tasks", json={"text": "Review the design."}, headers=headers).status_code == 200
    put = c.put("/api/tasks/1/attachments/design.md", content=DOC.encode(), headers=headers)
    assert put.status_code == 200, put.text
    assert {k: v for k, v in put.json()["attachment"].items() if k != "added_at"} == {
        "name": "design.md",
        "size": 39,
        "channel": "web",
    }
    [kept] = attachments.of(ctx.conn, TASK)
    assert attachments.path(ctx.state_dir, kept).read_text() == DOC
    shown = c.get("/api/tasks/1").json()["attachments"]
    assert [a["name"] for a in shown["items"]] == ["design.md"]
    assert (shown["max_files"], shown["max_file_bytes"], shown["max_total_bytes"]) == (5, 512 * 1024, 1024 * 1024)


def test_a_ticket_s_page_lists_its_attachments_and_a_removal_deletes_one(ctx: Context) -> None:
    c, headers = signed_in_client(ctx)
    assert c.post("/api/tickets/PROJ-1/start", json={}, headers=headers).status_code == 200
    assert c.put("/api/tickets/PROJ-1/attachments/design.md", content=b"text", headers=headers).status_code == 200
    db.touch_ticket(ctx.conn, "PROJ-1", ctx.repo)
    assert [a["name"] for a in c.get("/api/tickets/PROJ-1").json()["attachments"]["items"]] == ["design.md"]
    assert c.delete("/api/tickets/PROJ-1/attachments/design.md", headers=headers).json() == {"name": "design.md"}
    assert c.get("/api/tickets/PROJ-1").json()["attachments"]["items"] == []
    gone = refused(c.delete("/api/tickets/PROJ-1/attachments/design.md", headers=headers))
    assert gone == "unknown: PROJ-1 has no attachment named 'design.md'"


def test_a_file_uploaded_to_an_epic_is_shown_on_its_page_and_removed(ctx: Context) -> None:
    c, headers = signed_in_client(ctx)
    assert refused(c.put("/api/epics/1/attachments/spec.md", content=b"x", headers=headers)) == (
        "unknown: canopy has no epic:1 to attach to"
    )
    # The id the web form draws for each submission, so a retry records the epic once.
    body = {
        "text": "Move sessions to the new store.",
        "repos": ["repo"],
        "submission": "7d2c9e41-5b3a-4f8e-9c6d-1a2b3c4d5e6f",
    }
    assert c.post("/api/epics", json=body, headers=headers).status_code == 200
    put = c.put("/api/epics/1/attachments/spec.md", content=DOC.encode(), headers=headers)
    assert put.status_code == 200, put.text
    [kept] = attachments.of(ctx.conn, EPIC)
    assert (kept.channel, attachments.path(ctx.state_dir, kept).read_text()) == ("web", DOC)
    assert [a["name"] for a in c.get("/api/epics/1").json()["attachments"]["items"]] == ["spec.md"]
    assert c.delete("/api/epics/1/attachments/spec.md", headers=headers).json() == {"name": "spec.md"}
    assert c.get("/api/epics/1").json()["attachments"]["items"] == []


def test_the_server_s_meta_says_the_limits_a_form_checks_its_files_against_before_it_submits(ctx: Context) -> None:
    c, _ = signed_in_client(ctx)
    assert c.get("/api/meta").json()["attachment_limits"] == {
        "max_files": 5,
        "max_file_bytes": 512 * 1024,
        "max_total_bytes": 1024 * 1024,
    }


def test_an_upload_canopy_cannot_use_is_refused_as_the_cli_refuses_it(ctx: Context) -> None:
    c, headers = signed_in_client(ctx)
    assert refused(c.put("/api/tasks/9/attachments/a.md", content=b"x", headers=headers)) == (
        "unknown: canopy has no task:9 to attach to"
    )
    assert c.post("/api/tasks", json={"text": "look"}, headers=headers).status_code == 200
    binary = c.put("/api/tasks/1/attachments/a.pdf", content=b"%PDF-1.7\n\xff\xfe\x00", headers=headers)
    assert refused(binary).startswith("not_text")
    assert refused(c.put("/api/tasks/1/attachments/.hidden", content=b"x", headers=headers)).startswith("bad_name")
    big = b"x" * (512 * 1024 + 1)
    assert refused(c.put("/api/tasks/1/attachments/big.md", content=big, headers=headers)).startswith("too_large")
    assert attachments.of(ctx.conn, TASK) == []


def test_every_attachment_write_is_refused_inside_a_run(ctx: Context) -> None:
    c, headers = signed_in_client(ctx)
    assert c.post("/api/tasks", json={"text": "look"}, headers=headers).status_code == 200
    assert c.put("/api/tasks/1/attachments/design.md", content=DOC.encode(), headers=headers).status_code == 200
    with in_run(7):
        put = c.put("/api/tasks/1/attachments/other.md", content=b"x", headers=headers)
        assert refused(put).startswith("inside_run")
        removed = c.delete("/api/tasks/1/attachments/design.md", headers=headers)
        assert refused(removed).startswith("inside_run")
    assert [a.name for a in attachments.of(ctx.conn, TASK)] == ["design.md"]
