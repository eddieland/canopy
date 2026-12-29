"""Replay the same reports, advice and prices here and on main (41ee0d1c) with the fake agent.

This module runs unchanged in either checkout. Main must reproduce the recorded costs exactly, while
the version with question ids may stop sooner. Each agent reports two steps at $0.125 apiece.
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

import pytest

from canopy.cli.main import main
from canopy.core import db, exploration_budget, explorations, prompts
from canopy.core.context import Context
from canopy.core.exploration_result import Report
from canopy.core.vocab import ExplorationStatus, RoundOutcome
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


@pytest.fixture
def research(scenario: Scenario, tmp_path: Path) -> Context:
    """One exploration with files and a scheduled page already overdue."""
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
    return ctx


def _run(ready: start.Prepared, sent: Report) -> None:
    with round_reports(sent, step_cost="0.125"):
        assert main(["_explore", str(ready.round.id)], runner=InlineRunner()) == 0


def _next(ctx: Context, day: int) -> start.Prepared:
    now = datetime.now(UTC) + timedelta(days=day)
    [due] = start.due(ctx.conn, now)
    return start.prepare(ctx, due, tick_id=None, now=now)


def _change_page(ctx: Context) -> None:
    with mock.patch.object(
        procs.SubprocessRunner,
        "run",
        autospec=True,
        return_value=procs.Result((), 0, '{"text":"Updated"}', ""),
    ) as fetch:
        pages.check_due(ctx)
        fetch.assert_called_once()


def _ask_and_answer(scenario: Scenario, ctx: Context, *, queued: int = 0) -> None:
    ready = _next(ctx, 0)
    for n in range(queued):
        advised(ctx.conn, 1, f"Check log {n}.")
    _run(ready, report("stuck", question="Which cluster?"))
    ref = "exploration:1"
    shown = scenario.operator("show", ref).out
    option = ["--question-id", str(ready.round.id)] if "--question-id" in shown else []
    if option:
        assert " ".join(option) in shown
    scenario.operator("reply", ref, *option, "The second one.")
    assert start.due(ctx.conn)


def _check_stop(scenario: Scenario, ctx: Context, *, on_main: int, here: int | None = None) -> None:
    # Even the next live tick and a far later due check must leave the sources and agent alone.
    later = datetime.now(UTC) + timedelta(days=60)
    with (
        in_tick(ctx.conn) as tick_id,
        mock.patch.object(db, "now", autospec=True, return_value=db.format_time(later)),
        mock.patch.object(pages, "_fetch", autospec=True) as fetch,
        mock.patch.object(sources, "snapshot", autospec=True) as copied,
        mock.patch.object(procs.SubprocessRunner, "spawn", autospec=True) as spawn,
    ):
        assert start.start_due(ctx, tick_id, logs.for_tick(tick_id)) == []
        fetch.assert_not_called()
        copied.assert_not_called()
        spawn.assert_not_called()
    assert not start.due(ctx.conn, later)
    spent = exploration_budget.spent(ctx.conn, 1)
    bound = "--question-id" in scenario.operator("reply", "--help").out
    expected = here if bound and here is not None else on_main
    assert spent.rounds == spent.priced == len(agent_runs(scenario.agent_log)) == expected <= on_main
    assert spent.cost_usd == expected * 0.25 <= on_main * 0.25


@pytest.mark.parametrize("ask", [False, True])
def test_the_same_files_until_the_round_asks_or_the_three_quiet_rounds_end(
    scenario: Scenario,
    research: Context,
    *,
    ask: bool,
) -> None:
    """With fixed files main spends $1.00 on four rounds or $0.50 if the second round asks."""
    leader = candidate("cache", supports=[evidence(path="a.md")])
    _run(_next(research, 0), revised(brief(leading="cache", candidates=[leader]), reads=reads("a.md")))
    for day in range(1, 4):
        ready = _next(research, day)
        assert ready.standing.refute == "cache"
        if ask:
            _run(ready, report("stuck", question="When did the cache expire?"))
            break
        _run(ready, report("unchanged", refutation=refutation("cache"), reads=reads("a.md")))
    _check_stop(scenario, research, on_main=2 if ask else 4)
    shown = scenario.operator("show", "exploration:1").out
    assert shown.count("When did the cache expire?") == int(ask)
    if not ask:
        assert "--question-id" not in shown


@pytest.mark.parametrize("ideas", [0, 2])
@pytest.mark.parametrize(
    ("status", "length"),
    [("done", 0), ("done", 12), ("done", 800), ("stuck", 1), ("stuck", 600), ("stuck", 601), ("stuck", 1200)],
)
def test_no_more_work_than_main_after_a_stop(
    scenario: Scenario,
    research: Context,
    tmp_path: Path,
    ideas: int,
    status: str,
    length: int,
) -> None:
    """Main stops on the first or third report. A fresh file and an overdue page must not buy more work."""
    candidates = [candidate("cache", supports=[evidence(path="a.md")]), candidate("disk")][:ideas]
    opening = brief(leading="cache" if ideas else None, candidates=candidates)
    held = refutation("cache")
    if ideas:
        _run(_next(research, 0), revised(opening, reads=reads("a.md")))
        _run(_next(research, 1), report("unchanged", refutation=held, reads=reads("b.md")))
    sent = report(
        status,
        question="q" * length,
        refutation=held if ideas else None,
        brief=opening.model_copy(update={"thinking": "The cache was cold."}) if status == "done" else None,
        rule_met=status == "done",
        conclusion="A cold cache." if status == "done" else None,
    )
    _run(_next(research, 2), sent)
    sourced(tmp_path, {"new.md": "New measurements."})
    _check_stop(scenario, research, on_main=3 if ideas else 1)
    assert present(explorations.get(research.conn, 1)).status is ExplorationStatus(status)
    assert present(explorations.latest_round(research.conn, 1)).said == (
        sent.question if status == "stuck" else sent.conclusion
    )


@pytest.mark.parametrize("change", ["edit", "page"])
def test_the_leader_is_tested_again_and_the_question_survives_new_input(
    scenario: Scenario,
    research: Context,
    change: str,
) -> None:
    """Change a claim under the same key, then change the inputs between assignment and settlement."""
    for day, claim in enumerate(("The cache is too small.", "The cache is too large.")):
        leader = candidate("cache", claim=claim, supports=[evidence(path="a.md")])
        opening = brief(leading="cache", candidates=[leader, candidate("disk")])
        sent = revised(opening, reads=reads("a.md"), refutation=refutation("cache") if day else None)
        _run(_next(research, day), sent)
    asking = _next(research, 2)
    assert asking.standing.refute == "cache"
    assert asking.standing.brief.candidates[0].claim == "The cache is too large."
    if change == "edit":
        explorations.edit(research.conn, 1, until="Identify the first missed read.")
    else:
        _change_page(research)
    _run(asking, report("stuck", refutation=refutation("cache"), question="Which cluster?"))
    asked = present(explorations.latest_round(research.conn, 1))
    assert (asked.outcome, asked.said) == (RoundOutcome.STUCK, "Which cluster?")
    if start.due(research.conn, datetime.now(UTC) + timedelta(days=3)):
        # Main automatically considers the changed inputs. The new version waits for the person.
        _run(_next(research, 3), report("stuck", question="Which time?"))
    _check_stop(scenario, research, on_main=4, here=3)


@pytest.mark.parametrize("count", [0, 19, 20, 21, 40])
def test_a_large_queue_cannot_buy_another_round(scenario: Scenario, research: Context, count: int) -> None:
    """Main concludes on round two after the oldest batch."""
    _ask_and_answer(scenario, research, queued=count)
    batch = explorations.pending_advice(research.conn, 1)[:20]
    answers = [{"advice": m.id, "answer": "Checked."} for m in batch]
    done = report("done", rule_met=True, conclusion="Cold.", brief=brief("Cold."), answers=answers)
    _run(_next(research, 1), done)
    _check_stop(scenario, research, on_main=2)


@pytest.mark.parametrize("change_page", [False, True])
@pytest.mark.parametrize("result", ["unchanged", "failed", "revised", "stuck"])
def test_an_answer_starts_only_one_round(
    scenario: Scenario,
    research: Context,
    result: str,
    *,
    change_page: bool,
) -> None:
    """A scheduled refresh during the follow-up cannot buy another attempt, even after a failure."""
    _ask_and_answer(scenario, research)
    follow = _next(research, 1)
    if change_page:
        _change_page(research)
    [message] = follow.standing.advice
    answers = [{"advice": message, "answer": "Checked."}]
    reports = {
        "unchanged": report("unchanged", answers=answers),
        "failed": report("failed", summary="Unavailable."),
        "revised": revised(brief("Cold."), answers=answers, reads=reads("a.md")),
        "stuck": report("stuck", question="Which time?", answers=answers),
    }
    _run(follow, reports[result])
    last = present(explorations.latest_round(research.conn, 1))
    assert last.outcome is RoundOutcome(result)
    if result == "stuck":
        assert last.said == "Which time?"
    for day in range(2, 7):
        if start.due(research.conn, datetime.now(UTC) + timedelta(days=day)):
            _run(_next(research, day), reports["failed"])
    on_main = 5 if result == "revised" else 4
    if result == "stuck" and not change_page:
        on_main = 2
    _check_stop(scenario, research, on_main=on_main, here=2)


@pytest.mark.parametrize("retry", [2, 3])
@pytest.mark.parametrize("status", ["unchanged", "failed"])
def test_new_advice_after_a_reply_cannot_reset_the_flat_limit(
    scenario: Scenario,
    research: Context,
    status: str,
    retry: int,
) -> None:
    """Restore an older valid template, then send advice while main is still counting quiet rounds."""
    _ask_and_answer(scenario, research)
    template = scenario.env.user_file.parent / "prompts" / "exploration.md"
    template.parent.mkdir()
    required = " ".join("{{" + name + "}}" for name in prompts.REQUIRED_EXPLORATION)
    for day in range(1, 7):
        now = datetime.now(UTC) + timedelta(days=day)
        with mock.patch.object(db, "now", autospec=True, return_value=db.format_time(now)):
            if day == 2:
                template.write_text(required)
            if day == 3:
                template.write_text(required + " {{ROUNDS}}")
            if day == retry:
                scenario.operator("reply", "exploration:1", "Check the other cluster too.")
                assert start.due(research.conn, now)
            if start.due(research.conn, now):
                active = _next(research, day)
                answers = [{"advice": m, "answer": "Checked."} for m in active.standing.advice]
                _run(active, report(status, summary="No news.", answers=answers if status == "unchanged" else []))
    _check_stop(scenario, research, on_main=4, here=3)


@pytest.mark.parametrize("action", ["edit", "source", "budget"])
def test_replacing_an_answer_with_another_action_cannot_buy_more_rounds(
    scenario: Scenario,
    research: Context,
    tmp_path: Path,
    action: str,
) -> None:
    """An edit during a round lets main proceed. Another edit or source must not renew its flat limit."""
    for day in range(6):
        now = datetime.now(UTC) + timedelta(days=day)
        with mock.patch.object(db, "now", autospec=True, return_value=db.format_time(now)):
            if day == 2:
                if action == "budget":
                    explorations.set_budget(research.conn, 1, max_rounds=5)
                elif action == "edit":
                    explorations.edit(research.conn, 1, question="Which log records failed checks?")
                else:
                    extra = sourced(tmp_path, {"extra.md": "No failures."}, "extra")
                    added = explorations.propose(research.conn, 1, extra, reason="Second log.")
                    explorations.decide(research.conn, 1, added.id, accept=True)
            if not start.due(research.conn, now):
                continue
            ready = _next(research, day)
            if day == 1:
                if action == "budget":
                    explorations.set_budget(research.conn, 1, max_rounds=2)
                else:
                    explorations.edit(research.conn, 1, until="Identify the source of the failures.")
                _run(ready, report("stuck", question="Which cluster?"))
                shown = scenario.operator("show", "exploration:1").out
                assert "Which cluster?" in shown
                if "--question-id" in scenario.operator("reply", "--help").out:
                    assert f"--question-id {ready.round.id}" in shown
            else:
                _run(ready, report("unchanged"))
    _check_stop(scenario, research, on_main=5 if action == "budget" else 3, here=2 if action == "budget" else 3)


@pytest.mark.parametrize(("cap", "on_main"), [("before", 5), ("during", 5), ("at_end", 3)])
def test_raising_a_cap_can_fund_a_pending_answer_only_once(
    scenario: Scenario,
    research: Context,
    cap: str,
    on_main: int,
) -> None:
    """Main can reach its flat limit as the round uses the last of its budget. Raising it buys no retry."""
    conn = research.conn
    if cap == "at_end":
        explorations.set_budget(conn, 1, max_rounds=3)
    for day in range(7):
        now = datetime.now(UTC) + timedelta(days=day)
        with mock.patch.object(db, "now", autospec=True, return_value=db.format_time(now)):
            if day == 2:
                if cap == "before":
                    explorations.set_budget(conn, 1, max_rounds=2)
                asked = present(explorations.latest_round(conn, 1))
                shown = scenario.operator("show", "exploration:1").out
                option = ["--question-id", str(asked.id)] if "--question-id" in shown else []
                scenario.operator("reply", "exploration:1", *option, "The other cluster.")
            if day == 3:
                explorations.set_budget(conn, 1, max_rounds=5)
            if not start.due(conn, now):
                continue
            active = _next(research, day)
            if day == 1:
                explorations.edit(conn, 1, until="Identify the first missed read.")
                _run(active, report("stuck", question="Which cluster?"))
            else:
                if day == 2 and cap == "during":
                    explorations.set_budget(conn, 1, max_rounds=3)
                answers = [{"advice": m, "answer": "Checked."} for m in active.standing.advice]
                _run(active, report("unchanged", answers=answers))
    _check_stop(scenario, research, on_main=on_main, here=3)
