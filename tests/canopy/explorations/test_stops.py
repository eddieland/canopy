"""Spend comparisons with main. This module runs unchanged there (41ee0d1c), with the same fake agent."""

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

import pytest

from canopy.cli.main import main
from canopy.core import db, exploration_budget, explorations
from canopy.core.context import Context
from canopy.core.exploration_result import Report
from canopy.core.vocab import ExplorationStatus
from canopy.explorations import pages, sources, start
from canopy.infra import logs, procs
from tests.canopy.exploration_helpers import (
    QUESTION,
    advised,
    brief,
    candidate,
    evidence,
    opened,
    reads,
    refutation,
    report,
    revised,
    round_reports,
    sourced,
)
from tests.canopy.helpers import InlineRunner, agent_runs, context, in_tick, present
from tests.canopy.scenario_helpers import Scenario


@pytest.mark.parametrize("ideas", [0, 1, 2, 3])
@pytest.mark.parametrize(
    ("status", "length"),
    [("done", 0), ("done", 12), ("done", 800), ("stuck", 1), ("stuck", 600), ("stuck", 601), ("stuck", 1200)],
)
def test_no_more_work_than_main_after_a_stop(
    scenario: Scenario,
    tmp_path: Path,
    ideas: int,
    status: str,
    length: int,
) -> None:
    """Main stops on the first or third report. A fresh file and an overdue page must not buy more work."""
    scenario.configures(capacity={"max_explorations": 1, "max_chores": 1})
    ctx = context(scenario.env)
    files = sourced(tmp_path, {"a.md": "A cache miss.", "b.md": "No disk error."})
    page = explorations.parse_source("manual=https://example.org/manual")
    found = opened(ctx.conn, QUESTION, files, page)
    _, manual = explorations.resources(ctx.conn, found.id)
    before = datetime.now(UTC) - timedelta(days=10)
    with (
        mock.patch.object(db, "now", autospec=True, return_value=db.format_time(before)),
        mock.patch.object(
            procs.SubprocessRunner,
            "run",
            autospec=True,
            return_value=procs.Result((), 0, '{"text":"Index"}', ""),
        ),
    ):
        assert pages.refresh(ctx, found.id, manual.id) == "first copy"
        pages.schedule(ctx.conn, found.id, manual.id, daily=True)

    candidates = [candidate("cache", supports=[evidence(path="a.md")]), candidate("disk"), candidate("network")][:ideas]
    opening = brief(leading="cache" if ideas else None, candidates=candidates)
    held = refutation("cache")
    reports = (
        [
            revised(opening, reads=reads("a.md")),
            report("unchanged", refutation=held, reads=reads("b.md")),
        ]
        if ideas
        else []
    )
    final = opening.model_copy(update={"thinking": "The cache was cold."})
    reports.append(
        report(
            status,
            question="q" * length,
            refutation=held if ideas else None,
            brief=final if status == "done" else None,
            rule_met=status == "done",
            conclusion="A cold cache." if status == "done" else None,
        ),
    )
    # Reference counts and step prices measured on main. Give both versions more days than main needs.
    rounds_on_main = 3 if ideas else 1
    cost_on_main = 0.75 if ideas else 0.25
    _play(scenario, ctx, reports)
    sourced(tmp_path, {"new.md": "New measurements."})
    _check_stop(scenario, ctx, rounds_on_main, cost_on_main)
    assert present(explorations.get(ctx.conn, found.id)).status is ExplorationStatus(status)
    assert present(explorations.latest_round(ctx.conn, found.id)).said == (
        reports[-1].question if status == "stuck" else reports[-1].conclusion
    )


def _play(scenario: Scenario, ctx: Context, reports: Sequence[Report], *, edit_during: int | None = None) -> None:
    before = datetime.now(UTC)
    for day in range(6):
        now = before + timedelta(days=day)
        for due in start.due(ctx.conn, now):
            try:
                ready = start.prepare(ctx, due, tick_id=None, now=now)
            except start.NotStarted:
                continue
            if edit_during == ready.round.n:
                explorations.edit(ctx.conn, due.id, question="Why did the cache miss twice?")
            with round_reports(reports[min(day, len(reports) - 1)], step_cost="0.125"):
                assert main(["_explore", str(ready.round.id)], runner=InlineRunner()) == 0


def _check_stop(scenario: Scenario, ctx: Context, rounds_on_main: int, cost_on_main: float) -> None:
    with (
        in_tick(ctx.conn) as tick_id,
        mock.patch.object(pages, "_fetch", autospec=True) as fetch,
        mock.patch.object(sources, "snapshot", autospec=True) as copied,
        mock.patch.object(procs.SubprocessRunner, "spawn", autospec=True) as spawn,
    ):
        assert start.start_due(ctx, tick_id, logs.for_tick(tick_id)) == []
        fetch.assert_not_called()
        copied.assert_not_called()
        spawn.assert_not_called()
    assert not start.due(ctx.conn, datetime.now(UTC) + timedelta(days=60))
    spent = exploration_budget.spent(ctx.conn, 1)
    assert spent.rounds == spent.priced == len(agent_runs(scenario.agent_log)) <= rounds_on_main
    assert spent.cost_usd <= cost_on_main


@pytest.mark.parametrize("extra", [True, False])
@pytest.mark.parametrize("revision", [True, False])
@pytest.mark.parametrize("edit", [True, False])
def test_a_rotated_test_cannot_extend_work(
    scenario: Scenario,
    tmp_path: Path,
    *,
    extra: bool,
    revision: bool,
    edit: bool,
) -> None:
    """Main refuses the third report. The fourth ends with done or the three-round guard."""
    scenario.configures(capacity={"max_explorations": 1, "max_chores": 1})
    ctx = context(scenario.env)
    opened(ctx.conn, QUESTION, sourced(tmp_path, {"a.md": "Warm.", "b.md": "Cold.", "c.md": "Warm again."}))
    ideas = [candidate("cache", supports=[evidence(path="a.md")])]
    if extra:
        ideas.append(candidate("disk"))
    opening = brief(leading="cache", candidates=ideas)
    alternate = refutation("disk") if extra else None
    reports = [
        revised(opening, reads=reads("a.md")),
        report("unchanged", refutation=refutation("cache"), reads=reads("a.md")),
    ]
    if revision:
        changed = brief(leading="cache", candidates=[*ideas, candidate("network")])
        reports.extend(
            [
                revised(changed, refutation=alternate),
                report(
                    "done",
                    rule_met=True,
                    conclusion="Cache.",
                    brief=brief("Cache.", leading="cache", candidates=ideas),
                    refutation=refutation("cache"),
                ),
            ],
        )
    else:
        reports.extend(
            [
                report("unchanged", refutation=alternate, reads=reads("b.md")),
                report("unchanged", reads=reads("c.md")),
            ],
        )
    _play(scenario, ctx, reports, edit_during=3 if edit else None)
    _check_stop(scenario, ctx, 4, 1.00)


@pytest.mark.parametrize("count", [19, 20, 21, 40])
def test_a_large_queue_cannot_buy_another_round(scenario: Scenario, tmp_path: Path, count: int) -> None:
    """Use the command shown by each version. Main concludes on round two after the oldest batch."""
    scenario.configures(capacity={"max_explorations": 1, "max_chores": 1})
    ctx = context(scenario.env)
    found = opened(ctx.conn, QUESTION, sourced(tmp_path, {"a.md": "Cold."}))
    ready = start.prepare(ctx, found, tick_id=None)
    for n in range(count):
        advised(ctx.conn, found.id, f"Check log {n}.")
    with round_reports(report("stuck", question="Which log?"), step_cost="0.125"):
        assert main(["_explore", str(ready.round.id)], runner=InlineRunner()) == 0
    ref = "exploration:1"
    shown = scenario.operator("show", ref).out
    option = ["--question-id", str(ready.round.id)] if "--question-id" in shown else []
    scenario.operator("reply", ref, *option, "The latest.")
    batch = explorations.pending_advice(ctx.conn, found.id)[:20]
    answers = [{"advice": m.id, "answer": "Checked."} for m in batch]
    done = report("done", rule_met=True, conclusion="Cold.", brief=brief("Cold."), answers=answers)
    _play(scenario, ctx, [done])
    _check_stop(scenario, ctx, 2, 0.50)


@pytest.mark.parametrize(
    ("result", "rotated", "on_main"),
    [
        ("unchanged", False, 3),
        ("unchanged", True, 5),
        ("failed", False, 3),
        ("failed", True, 5),
        ("new leader", True, 5),
        ("question", True, 5),
        ("edit", True, 6),
    ],
)
def test_input_after_an_early_pause_cannot_buy_another_three_attempts(
    scenario: Scenario,
    tmp_path: Path,
    result: str,
    on_main: int,
    *,
    rotated: bool,
) -> None:
    """Main gets the same advice while still open, one attempt away from its flat limit."""
    scenario.configures(capacity={"max_explorations": 1, "max_chores": 1})
    ctx = context(scenario.env)
    files = sourced(tmp_path, {"a.md": "Warm.", "b.md": "Cold.", "c.md": "Warm again.", "d.md": "Queue."})
    found = opened(ctx.conn, QUESTION, files)
    ideas = [candidate("cache", supports=[evidence(path="a.md")]), candidate("disk")]
    opening = brief(leading="cache", candidates=ideas)
    held = refutation("cache")
    reports = (
        [
            revised(opening, reads=reads("a.md")),
            report("unchanged", refutation=held, reads=reads("b.md")),
            report("unchanged", refutation=refutation("network")),
            report("unchanged", refutation=refutation("disk"), reads=reads("c.md")),
        ]
        if rotated
        else [report("unchanged"), report("unchanged")]
    )
    if result == "new leader":
        changed = brief(leading="disk", candidates=[ideas[0], candidate("disk", supports=[evidence(path="c.md")])])
        reports[-1] = revised(changed, refutation=refutation("disk"), reads=reads("c.md"))
    elif result == "question":
        reports[-1] = report("stuck", question="Which time?", refutation=refutation("disk"))
    advise_on = len(reports)
    before = datetime.now(UTC)
    for day in range(advise_on + 4):
        now = before + timedelta(days=day)
        with mock.patch.object(db, "now", autospec=True, return_value=db.format_time(now)):
            if day == advise_on:
                ref = "exploration:1"
                shown = scenario.operator("show", ref).out
                last = present(explorations.latest_round(ctx.conn, found.id))
                option = ["--question-id", str(last.id)] if "--question-id" in shown else []
                scenario.operator("reply", ref, *option, "Compare both checks.")
                [message] = explorations.pending_advice(ctx.conn, found.id)
                answers = [{"advice": message.id, "answer": "Compared."}]
                if result == "new leader":
                    # The same report is new evidence here and a refusal on main, where the old leader still leads.
                    follow = report("unchanged", refutation=refutation("disk"), reads=reads("d.md"), answers=answers)
                else:
                    status = "failed" if result == "failed" else "unchanged"
                    follow = report(status, summary="No result.", refutation=held if rotated else None, answers=answers)
                reports.append(follow)
            elif day > advise_on:
                sourced(tmp_path, {"b.md": f"Measurement {day}"})
            for due in start.due(ctx.conn, now):
                try:
                    ready = start.prepare(ctx, due, tick_id=None, now=now)
                except start.NotStarted:
                    continue
                if day == advise_on and result == "edit":
                    explorations.edit(ctx.conn, found.id, question="Which measurement needs a second look?")
                sent = reports[day] if day <= advise_on else report("unchanged", refutation=held if rotated else None)
                with round_reports(sent, step_cost="0.125"):
                    assert main(["_explore", str(ready.round.id)], runner=InlineRunner()) == 0
    _check_stop(scenario, ctx, on_main, on_main * 0.25)
