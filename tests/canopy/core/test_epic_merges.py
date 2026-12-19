"""An epic's plan held to what merged (DESIGN §43, M76 stage 4): told once, and one action asks for a revision."""

import sqlite3
from typing import Final

import pytest

from canopy.core import db, epic_merges, epics, records
from canopy.core.vocab import PrState
from canopy.loop import attention
from tests.canopy.helpers import EPIC_PLAN, epic_approved, epic_proposed, inline_context, operator
from tests.conftest import CanopyEnv

PR: Final = "https://example.test/pr/7"


def merged(conn: sqlite3.Connection, key: str, *, at: str | None = None, state: PrState = PrState.MERGED) -> None:
    """Record ticket `key`'s PR as the harness records one it saw end."""
    now = db.now()
    records.insert(records.Ticket, key=key, repo="repo", first_seen_at=now, last_seen_at=now).run(conn)
    records.insert(records.TicketUnit, ticket_key=key, repo="repo", pr_url=PR).run(conn)
    records.insert(
        records.UnitChange,
        ticket_key=key,
        repo="repo",
        pr_url=PR,
        state=state,
        base_ref="main",
        merge_base_sha="a" * 40,
        head_sha="b" * 40,
        missing="not counted",
        recorded_at=at or db.now(),
    ).run(conn)


def behind(env: CanopyEnv) -> list[attention.Item]:
    return [i for i in attention.listed(inline_context(env)) if i.reason == epic_merges.REASON]


def test_a_member_s_merge_after_the_approval_is_told_once_and_revise_asks_for_a_revision(
    canopy_env: CanopyEnv,
    capsys: pytest.CaptureFixture[str],
    conn: sqlite3.Connection,
) -> None:
    """The epic raises `epic_behind` until the operator's word; `epic revise` writes that word for them."""
    epic_approved(canopy_env)
    assert operator("epic", "add", "epic:1", "PROJ-2", "PROJ-3") == 0
    merged(conn, "PROJ-3", state=PrState.CLOSED)
    assert behind(canopy_env) == []
    merged(conn, "PROJ-2")
    [item] = behind(canopy_env)
    assert item.ticket_key == "epic:1"
    assert item.detail.startswith("PROJ-2 merged since you approved epic:1's plan")
    capsys.readouterr()
    assert operator("epic", "revise", "epic:1") == 0
    out = capsys.readouterr().out
    assert "asking for a revision:" in out
    assert f"- PROJ-2's PR {PR}, its branch from aaaaaaaaaaaa to bbbbbbbbbbbb in `repo`" in out
    assert "The next tick starts its next plan run, which reads your reply." in out
    [message] = epics.messages_of(conn, 1)
    assert "propose a revision where the plan is behind it" in message.body
    assert behind(canopy_env) == []


def test_a_merge_before_the_approval_or_of_a_ticket_no_member_is_not_behind(
    canopy_env: CanopyEnv,
    capsys: pytest.CaptureFixture[str],
    conn: sqlite3.Connection,
) -> None:
    """Only a member's merge newer than the plan's latest approval counts; revise refuses when nothing is new."""
    epic_approved(canopy_env)
    assert operator("epic", "add", "epic:1", "PROJ-2") == 0
    merged(conn, "PROJ-2", at="2020-01-01T00:00:00Z")
    merged(conn, "PROJ-9")
    assert behind(canopy_env) == []
    assert epic_merges.revision_ask(conn, 1) is None
    assert operator("epic", "revise", "epic:1") == 1
    assert "epic revise refused (nothing_new)" in capsys.readouterr().err
    assert operator("epic", "revise", "epic:9") == 1
    assert "epic revise refused (unknown_epic)" in capsys.readouterr().err


def test_a_stopped_epic_is_never_behind(canopy_env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """Stopping the epic ends its planning, so nothing asks for its revision."""
    epic_approved(canopy_env)
    assert operator("epic", "add", "epic:1", "PROJ-2") == 0
    merged(conn, "PROJ-2")
    assert operator("stop", "epic:1") == 0
    assert behind(canopy_env) == []


def test_approving_a_revision_after_the_merge_clears_the_item(canopy_env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """A merge before the plan's latest approval is no longer behind it."""
    epic_approved(canopy_env)
    assert operator("epic", "add", "epic:1", "PROJ-2") == 0
    merged(conn, "PROJ-2")
    assert len(behind(canopy_env)) == 1
    assert operator("reply", "epic:1", "Revise it.") == 0
    epic_proposed(canopy_env, EPIC_PLAN.replace("of the API.", "of the API and a deploy."))
    assert operator("plan", "epic:1", "--approve") == 0
    assert epic_merges.merged_since(conn, 1) == []
    assert behind(canopy_env) == []
