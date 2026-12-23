"""Tests of the work a ticket's run said remains: the `work_remains` item, and the guard on `done` (DESIGN §8)."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Final

import pydantic
import pytest

from canopy.core import db, records
from canopy.core.vocab import Phase, TicketState
from canopy.loop import attention
from canopy.runs import remaining_work, worker
from tests.canopy.helpers import KEY, READ_PR, decides, present, ticket_sets, waits, worker_does
from tests.canopy.scenario_helpers import Scenario, pushes

if TYPE_CHECKING:
    from pathlib import Path

    from tests.conftest import GitPool

#: What the worker said its PR does not do.
LEFT: Final = ["migrate the other four tables", "drop the old columns"]


def items_of(scenario: Scenario) -> list[attention.Item]:
    """The `work_remains` items on the attention list."""
    return [i for i in attention.current(scenario.conn) if i.reason == remaining_work.REASON]


def is_done(scenario: Scenario, key: str = KEY) -> bool:
    """Whether the journal has ticket `key` marked done."""
    return present(db.get_ticket(scenario.conn, key)).done


def test_a_run_that_said_work_remains_holds_its_ticket_open_until_the_operator_answers(
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    run = scenario.run(worker=pushes(remaining=LEFT))
    assert "name each part left in `remaining`" in run.prompt
    scenario.tick(*waits(KEY))
    [item] = items_of(scenario)
    assert item.ticket_key == KEY
    assert item.detail.startswith(
        f"PRs: https://example.test/pr/1. run:{run.id} said work remains: migrate the other four tables; drop the old "
        "columns. canopy does not mark",
    )

    # The overseer cannot mark it done, merged PR or not, while the operator has not answered.
    refused = scenario.overseer(decides(KEY, "done", "its PR merged"), error=True)
    assert f"decide refused (work_remains): {KEY} is not done: run:{run.id} said work remains" in refused.text
    assert not is_done(scenario)

    # Their reply on the ticket answers it: the item goes, and the overseer may decide.
    scenario.operator("reply", KEY, "File the rest as follow-ups; this one is done.")
    assert remaining_work.outstanding(scenario.conn) == []
    scenario.overseer(decides(KEY, "done", "the operator says it is done"))
    scenario.tick()
    assert items_of(scenario) == []


def test_a_ticket_whose_pr_merged_with_work_remaining_is_not_marked_done(
    scenario: Scenario,
    git_pool: GitPool,
    github_state: Path,
) -> None:
    # The worker did a part of the ticket and said so, and its PR merged (#2626).
    run = scenario.run(worker=pushes(prs={"repo": READ_PR}, remaining=LEFT))
    github_state.write_text(json.dumps({"prs": {READ_PR: {"pr": {"state": "merged"}}}}))

    # The overseer does what the `merged` row says, whose `ticket-set` is the call that marks the ticket done (§7).
    ticked = scenario.tick(
        ticket_sets(KEY, phase=Phase.MERGED, repo="repo"),
        ticket_sets(KEY, done=True),
        decides(KEY, "done", f"merged: {READ_PR}"),
        *waits(KEY),
    )
    assert not is_done(scenario)
    assert ticked.actions.count("refused:work_remains") == 2
    [item] = items_of(scenario)
    # The item names the PR that merged, and what it left.
    assert item.detail.startswith(f"PRs: {READ_PR} (merged). run:{run.id} said work remains: {'; '.join(LEFT)}. ")

    # It holds from tick to tick, with no new run, until the operator answers.
    scenario.tick(ticket_sets(KEY, done=True), *waits(KEY))
    assert not is_done(scenario)
    assert [r.id for r in records.select(records.Run).all(scenario.conn)] == [run.id]
    scenario.operator("reply", KEY, "File the rest as follow-ups; this one is done.")
    scenario.tick(ticket_sets(KEY, done=True), decides(KEY, "done", "the operator says it is done"))
    assert is_done(scenario)


def test_a_refused_done_mark_leaves_the_rest_of_its_call_unrecorded(scenario: Scenario, git_pool: GitPool) -> None:
    scenario.run(worker=pushes(remaining=LEFT))
    scenario.seen("PROJ-2")
    refused = scenario.overseer(ticket_sets(KEY, "PROJ-2", done=True), error=True)
    assert f"{KEY}: ticket-set refused (work_remains): {KEY} is not done" in refused.text
    assert not is_done(scenario)
    assert not is_done(scenario, "PROJ-2")


def test_a_refused_done_mark_says_the_phase_set_with_it_was_not_recorded(scenario: Scenario, git_pool: GitPool) -> None:
    scenario.run(worker=pushes(remaining=LEFT))
    [before] = db.units(scenario.conn, KEY)
    refused = scenario.overseer(ticket_sets(KEY, phase=Phase.MERGED, repo="repo", done=True), error=True)
    assert "the refusal was recorded, and nothing else in this setting" in refused.text
    assert db.units(scenario.conn, KEY) == [before]
    assert not is_done(scenario)


def test_a_ticket_an_earlier_run_left_work_on_waits_for_the_operator_though_a_later_run_finished_it(
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    # The first run stopped short, naming what remains; the second did it and named nothing, which ends nothing (§8).
    first = scenario.run(worker=worker_does(result=json.dumps({"status": "failed", "remaining": LEFT})))
    scenario.run(worker=pushes())
    # The item does not say the first run had the PR, which the second opened.
    [held] = remaining_work.outstanding(scenario.conn)
    assert held.detail.startswith(f"PRs: https://example.test/pr/1. run:{first.id} said work remains: {LEFT[0]}; ")
    refused = scenario.overseer(ticket_sets(KEY, done=True), error=True)
    assert f"run:{first.id} said work remains" in refused.text
    assert not is_done(scenario)
    scenario.operator("reply", KEY, "The second run finished it.")
    scenario.overseer(ticket_sets(KEY, done=True))
    assert is_done(scenario)


def test_a_ticket_the_tracker_says_is_closed_may_be_marked_done(scenario: Scenario, git_pool: GitPool) -> None:
    scenario.run(worker=pushes(remaining=LEFT))
    with scenario.ticking():
        records.update(records.ObservedTicket).set(state=TicketState.CLOSED).where("key = ?", KEY).run(scenario.conn)
        scenario.overseer(ticket_sets(KEY, done=True))
        scenario.overseer(decides(KEY, "done", "closed in the tracker"))
    assert is_done(scenario)


def test_a_pr_read_without_a_state_is_named_by_its_url_alone(
    scenario: Scenario,
    git_pool: GitPool,
    github_state: Path,
) -> None:
    scenario.run(worker=pushes(prs={"repo": READ_PR}, remaining=LEFT))
    github_state.write_text(json.dumps({"prs": {READ_PR: {}}}))
    scenario.tick(*waits(KEY))
    # As a connector that prints no state leaves it.
    [read] = records.update(records.ObservedPr).set(state=None).where("url = ?", READ_PR).returned(scenario.conn)
    assert read.state is None
    [held] = remaining_work.outstanding(scenario.conn)
    assert held.detail.startswith(f"PRs: {READ_PR}. run:")


def test_a_long_list_is_cut_in_the_workers_words_never_in_the_prs_or_how_to_answer() -> None:
    lines = ["x" * remaining_work.MAX_LINE] * remaining_work.MAX_LINES
    detail = remaining_work.Remains(KEY, 1, lines, [f"{READ_PR} (merged)"]).detail
    assert len(detail) == remaining_work.MAX_DETAIL
    assert detail.startswith(f"PRs: {READ_PR} (merged). run:1 said work remains: xxx")
    assert "xxx.... canopy does not mark" in detail
    assert detail.endswith("(`canopy reply`), close it in the tracker, or forget its work")


def test_a_run_whose_pr_does_the_whole_ticket_holds_nothing(scenario: Scenario, git_pool: GitPool) -> None:
    scenario.run(worker=pushes())
    assert remaining_work.outstanding(scenario.conn) == []
    scenario.overseer(decides(KEY, "done", "its PR merged"))


def test_a_bad_entry_is_dropped_alone_and_the_list_is_bounded() -> None:
    said: list[object] = ["  one\n line ", 7, "", "x" * 400, *(f"part {n}" for n in range(20))]
    lines = remaining_work.lines_of(said)
    assert lines[:2] == ("one line", "x" * (remaining_work.MAX_LINE - 3) + "...")
    assert len(lines) == remaining_work.MAX_LINES
    assert remaining_work.lines_of("all of it") == ()
    parsed = worker.parse_result('{"status": "done", "remaining": ["the rest", 3]}')
    assert parsed is not None
    assert parsed.remaining == ("the rest",)


def test_the_tool_refuses_more_parts_than_its_bound() -> None:
    asked = worker.WORKER.input([])
    asked.model_validate({"status": "done", "remaining": LEFT})
    with pytest.raises(pydantic.ValidationError, match="remaining"):
        asked.model_validate({"status": "done", "remaining": [f"part {n}" for n in range(11)]})


def test_forgetting_the_tickets_work_ends_it_and_a_later_run_that_names_none_does_not(
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    first = scenario.run(worker=pushes(remaining=LEFT))
    scenario.run(worker=pushes())
    [held] = remaining_work.outstanding(scenario.conn)
    assert held.run_id == first.id
    scenario.operator("forget", KEY)
    assert remaining_work.outstanding(scenario.conn) == []
