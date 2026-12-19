"""An epic's close-out review asked (DESIGN §43): the operator's word alone, once every member's PRs have merged."""

import os
import sqlite3
from typing import Final
from unittest import mock

import pytest

from canopy.core import conversation, db, epic_reviews, records
from canopy.core.vocab import PrState
from tests.canopy.helpers import epic_approved, operator
from tests.conftest import CanopyEnv

URL: Final = "https://example.test/pr/"


def ticket(conn: sqlite3.Connection, key: str, *, pr: int | None = None, ended: PrState | None = None) -> None:
    """Record ticket `key`, a member of epic:1, with its unit's PR `pr`, ended `ended` as the harness saw it."""
    now = db.now()
    records.insert(records.Ticket, key=key, repo="repo", first_seen_at=now, last_seen_at=now).run(conn)
    assert operator("epic", "add", "epic:1", key) == 0
    if pr is None:
        return
    records.insert(records.TicketUnit, ticket_key=key, repo="repo", pr_url=f"{URL}{pr}").run(conn)
    if ended is not None:
        records.insert(
            records.UnitChange,
            ticket_key=key,
            repo="repo",
            pr_url=f"{URL}{pr}",
            state=ended,
            base_ref="main",
            merge_base_sha="a" * 40,
            head_sha="b" * 40,
            missing="not counted",
            recorded_at=now,
        ).run(conn)


def review(*args: str, code: int = 0) -> None:
    assert operator("epic", "review", "epic:1", *args) == code


def test_a_review_is_asked_shown_and_withdrawn(
    canopy_env: CanopyEnv,
    capsys: pytest.CaptureFixture[str],
    conn: sqlite3.Connection,
) -> None:
    """Once every member's PRs have merged, the operator's ask is recorded with its notes, shown, and withdrawn."""
    epic_approved(canopy_env)
    ticket(conn, "PROJ-1", pr=1, ended=PrState.MERGED)
    ticket(conn, "PROJ-2", pr=2, ended=PrState.MERGED)
    review("--notes", "  the session contract  ")
    assert (
        "Asked for a close-out review of epic:1: recorded, and no tick starts it yet (not built)."
        in capsys.readouterr().out
    )
    asked = epic_reviews.open_request(conn, 1)
    assert asked is not None
    assert (asked.notes, asked.asked_channel, asked.run_id) == ("the session contract", "cli", None)
    merged = epic_reviews.merged_prs(conn, 1)
    assert [c.pr_url for c in merged.prs] == [f"{URL}1", f"{URL}2"]
    assert operator("show", "epic:1") == 0
    shown = capsys.readouterr().out
    assert "Close-out review: asked 0s ago via cli" in shown
    assert "--withdraw` withdraws it" in shown
    assert "    the session contract" in shown

    review(code=1)
    assert "epic review refused (review_asked)" in capsys.readouterr().err
    review("--withdraw")
    assert epic_reviews.open_request(conn, 1) is None
    assert operator("show", "epic:1") == 0
    assert "  withdrawn 0s ago" in capsys.readouterr().out
    review("--withdraw", code=1)
    assert "epic review refused (no_request)" in capsys.readouterr().err
    review()
    assert [r.withdrawn_at is None for r in epic_reviews.requests_of(conn, 1)] == [True, False]


@pytest.mark.parametrize(
    ("pr", "ended", "said"),
    [
        (None, None, "PROJ-2 has no PR"),
        (2, None, f"PROJ-2 has {URL}2 open"),
        (2, PrState.CLOSED, f"PROJ-2 had {URL}2 closed unmerged"),
    ],
)
def test_a_member_whose_work_has_not_merged_refuses_the_review(
    canopy_env: CanopyEnv,
    capsys: pytest.CaptureFixture[str],
    conn: sqlite3.Connection,
    pr: int | None,
    ended: PrState | None,
    said: str,
) -> None:
    """A member with no PR, one still open, or one closed unmerged refuses it, naming the member and why."""
    epic_approved(canopy_env)
    ticket(conn, "PROJ-1", pr=1, ended=PrState.MERGED)
    ticket(conn, "PROJ-2", pr=pr, ended=ended)
    review(code=1)
    assert f"epic review refused (not_merged): every member's PRs must have merged first: {said}" in (
        capsys.readouterr().err
    )
    assert epic_reviews.requests_of(conn, 1) == []


@pytest.mark.usefixtures("canopy_env")
def test_an_epic_with_no_approved_plan_or_no_members_refuses_the_review(capsys: pytest.CaptureFixture[str]) -> None:
    """The review reads the work against the approved plan, so an epic without one, or without members, refuses it."""
    review(code=1)
    assert "epic review refused (unknown_epic): canopy has no epic:1" in capsys.readouterr().err
    assert operator("epic", "submit", "Move sessions to the new store.") == 0
    review(code=1)
    assert "epic review refused (no_plan)" in capsys.readouterr().err


def test_an_epic_with_no_members_or_stopped_refuses_the_review(
    canopy_env: CanopyEnv,
    capsys: pytest.CaptureFixture[str],
    conn: sqlite3.Connection,
) -> None:
    """An epic with no members has nothing to review, and a stopped one is done with."""
    epic_approved(canopy_env)
    review(code=1)
    assert "epic review refused (no_members): epic:1 has no members" in capsys.readouterr().err
    ticket(conn, "PROJ-1", pr=1, ended=PrState.MERGED)
    assert operator("stop", "epic:1") == 0
    review(code=1)
    assert "epic review refused (epic_stopped): epic:1 is stopped" in capsys.readouterr().err


def test_an_ask_or_a_withdrawal_inside_a_run_is_refused(canopy_env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """Only the operator asks: a request authorizes a review run, so an agent could otherwise aim their spend."""
    epic_approved(canopy_env)
    ticket(conn, "PROJ-1", pr=1, ended=PrState.MERGED)
    with mock.patch.dict(os.environ, {"CANOPY_RUN_ID": "7"}), pytest.raises(conversation.Refused) as refused:
        epic_reviews.ask(conn, 1, notes=None, channel="cli")
    assert refused.value.guard == "inside_run"
    epic_reviews.ask(conn, 1, notes=None, channel="cli")
    with mock.patch.dict(os.environ, {"CANOPY_RUN_ID": "7"}), pytest.raises(conversation.Refused) as refused:
        epic_reviews.withdraw(conn, 1)
    assert refused.value.guard == "inside_run"


def test_notes_past_the_most_are_refused(canopy_env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """The notes are the operator's words to the reviewer, held to an operator message's bound."""
    epic_approved(canopy_env)
    ticket(conn, "PROJ-1", pr=1, ended=PrState.MERGED)
    with pytest.raises(conversation.Refused) as refused:
        epic_reviews.ask(conn, 1, notes="x" * (epic_reviews.MAX_NOTES + 1), channel="cli")
    assert refused.value.guard == "bad_body"
