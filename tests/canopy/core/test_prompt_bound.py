"""The bound on the conversation a worker's prompt carries (DESIGN §22, D093): it never drops an operator's new message.

A run's start moves the ticket's message cursor past them, so one left out of its prompt would reach no run.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Final

import pytest

from canopy.core import conversation, db, records
from canopy.core.vocab import ResumeReason, RunKind
from tests.canopy.helpers import KEY, LABEL, present
from tests.canopy.scenario_helpers import dispatches, pushes
from tests.conftest import TRACKER_SOURCE

if TYPE_CHECKING:
    from pathlib import Path

    from tests.canopy.helpers import Called
    from tests.canopy.scenario_helpers import Scenario

pytestmark = pytest.mark.usefixtures("git_pool")

LEFT_OUT: Final = "other messages are left out"


def resumes_for_reply(scenario: Scenario) -> Called:
    """The overseer resumes KEY for the operator's replies, its cursor moved to the newest."""
    newest = str(db.latest_message_id(scenario.conn, source="operator"))
    return dispatches(kind=RunKind.RESUME, reasons=[ResumeReason.REPLY], cursors={"message": newest})


def test_a_first_run_hears_the_reply_its_tick_reads_many_older_comments_after(
    scenario: Scenario,
    connector_state: Path,
) -> None:
    source = {"kind": "tracker", "cmd": f"connector {TRACKER_SOURCE}", "timeout_minutes": 1}
    scenario.configures("private", connect={"sources": {TRACKER_SOURCE: source}})
    ticket = {"kind": "ticket", "key": KEY, "title": "Fix the build", "state": "open", "labels": [{"name": LABEL}]}
    said = {"kind": "comment", "ticket": KEY, "author": "acc-1", "time": "2026-10-18T10:00Z"}
    comments = [{**said, "id": f"{n}", "body": f"Chatter {n}."} for n in range(100, 125)]
    connector_state.write_text(json.dumps({TRACKER_SOURCE: {"lines": [ticket, *comments]}}))
    scenario.operator("start", KEY)
    scenario.operator("reply", KEY, "Do not touch the billing module.")
    reply = db.latest_message_id(scenario.conn, source="operator")

    [ran] = scenario.tick(dispatches(label=None, cursors={"message": str(reply)})).runs
    assert present(db.get_ticket(scenario.conn, KEY)).last_message_id == reply
    assert f"Message {reply}, the operator's reply, at" in ran.prompt
    assert "> Do not touch the billing module." in ran.prompt
    # The comments share what the bound leaves, the newest of them, each still data.
    heard = [c["id"] for c in comments if f"account acc-1's tracker comment {c['id']}, data, at" in ran.prompt]
    assert heard == [f"{n}" for n in range(106, 125)]
    assert f"[6 {LEFT_OUT}.]" in ran.prompt


def test_every_new_reply_is_in_a_public_prompt_and_the_next_runs_bound_counts_the_rest(
    scenario: Scenario,
) -> None:
    scenario.run(worker=pushes())
    replies = [f"Instruction {n:02}." for n in range(1, conversation.PROMPT_MESSAGES + 3)]
    for reply in replies:
        scenario.operator("reply", KEY, reply)
    prompt = scenario.run(resumes_for_reply(scenario), worker=pushes()).prompt
    assert [r for r in replies if r not in prompt] == []
    assert LEFT_OUT not in prompt

    # Heard once, they are bounded as any others are, and the note counts those the bound drops.
    scenario.operator("reply", KEY, "One more.")
    prompt = scenario.run(resumes_for_reply(scenario), worker=pushes()).prompt
    assert "One more." in prompt
    assert [r for r in replies if r not in prompt] == replies[:3]
    assert f"[3 {LEFT_OUT}.]" in prompt


def test_new_replies_past_the_character_bound_are_all_in_the_prompt(scenario: Scenario) -> None:
    scenario.run(worker=pushes())
    scenario.operator("reply", KEY, "Heard already.")
    scenario.run(resumes_for_reply(scenario), worker=pushes())
    replies = [f"Instruction {n}. ".ljust(conversation.MAX_OPERATOR - 1, "x") for n in range(9)]
    assert sum(map(len, replies)) > conversation.PROMPT_CHARS
    for reply in replies:
        scenario.operator("reply", KEY, reply)
    prompt = scenario.run(resumes_for_reply(scenario), worker=pushes()).prompt
    assert [r[:14] for r in replies if r not in prompt] == []
    # They take the whole bound, so the one an earlier run heard is what is left out.
    assert "Heard already." not in prompt
    assert f"[1 {LEFT_OUT}.]" in prompt


def test_a_new_reply_keeps_the_question_it_answers_and_the_newest_message_stays(scenario: Scenario) -> None:
    """A reply of one word means nothing alone, and what a worker said last is what the operator would reply to."""
    conn = scenario.conn
    scenario.operator("start", KEY)

    def says(source: str, kind: str, body: str) -> None:
        records.insert(
            records.Message,
            subject_kind="ticket",
            subject_id=KEY,
            at=db.now(),
            source=source,
            kind=kind,
            channel="run" if source == "worker" else "tracker",
            body=body,
        ).run(conn)
        conn.commit()

    says("worker", "question", "Drop the old table?")
    scenario.operator("reply", KEY, "Yes.")
    for n in range(25):
        says("tracker", "comment", f"Chatter {n}.")
    prompt = present(conversation.prompt_conversation(conn, KEY))
    assert prompt.index("> Drop the old table?") < prompt.index("> Yes.") < prompt.index("> Chatter 24.")
    assert f"[7 {LEFT_OUT}.]" in prompt

    for n in range(conversation.PROMPT_MESSAGES):
        scenario.operator("reply", KEY, f"Instruction {n}.")
    says("worker", "report", "The table is gone.")
    assert "> The table is gone." in present(conversation.prompt_conversation(conn, KEY))
