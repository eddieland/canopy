"""One counted round drafts a scope. No other input can accept that draft."""

from pathlib import Path

import pytest

from canopy.chores import history
from canopy.cli.main import main
from canopy.core import conversation, exploration_items, exploration_rounds, explorations
from canopy.core.context import Context
from canopy.core.vocab import ExplorationStatus, RoundOutcome, SourceState
from canopy.explorations import start
from tests.canopy.exploration_helpers import advised, report, round_reports, sourced
from tests.canopy.helpers import InlineRunner, agent_runs, context, in_run, inline_servers, present
from tests.canopy.scenario_helpers import Scenario
from tests.canopy.web_helpers import refused, signed_in_client


def _draft(*paths: str) -> dict[str, object]:
    return {
        "question": "Which step is slow?",
        "until": "Find one measurement per step.",
        "missing": "Timings and the expected baseline.",
        "sources": [
            {
                "kind": "page" if path.startswith("https:") else "file",
                "name": f"source-{i}",
                "path": path,
                "reason": "Check the baseline.",
            }
            for i, path in enumerate(paths)
        ],
    }


def test_scoping_from_nothing_and_accepting_the_edited_draft(ctx: Context, tmp_path: Path) -> None:
    e = explorations.open_(ctx.conn, "Checkout feels odd")
    ready = start.prepare(ctx, e, tick_id=None)
    assert ready.standing.scoping
    assert not ready.standing.sources
    assert "Scoping round" in ready.prompt
    assert "Checkout feels odd" in ready.prompt
    file = tmp_path / "measurements"
    file.write_text("Step one took three seconds.")
    draft = _draft(str(file), "https://example.org/expected")
    closed = exploration_rounds.settle(ctx.conn, ready.round.id, report("unchanged", draft=draft))
    assert closed.outcome is RoundOutcome.UNCHANGED
    one, two = explorations.resources(ctx.conn, e.id)
    assert one.state is two.state is SourceState.PROPOSED
    assert two.origin == "unverified model memory"
    assert one.reason == "Check the baseline."
    assert not start.due(ctx.conn)
    explorations.decide(ctx.conn, e.id, one.id, accept=True)
    explorations.decide(ctx.conn, e.id, two.id, accept=False)
    advised(ctx.conn, e.id, "Go ahead")
    explorations.edit(ctx.conn, e.id, question="A later edit")
    assert not start.due(ctx.conn)
    [item] = exploration_items.items(ctx.conn)
    assert "accept the draft" in item.detail
    assert "baseline" not in item.detail
    with pytest.raises(start.NotStarted):
        start.prepare(ctx, e, tick_id=None)
    c, headers = signed_in_client(ctx)
    url = f"/api/explorations/{e.id}/draft"
    body = {"round_id": ready.round.id, "question": "Which step takes longest?", "until": draft["until"]}
    assert c.post(url, json=body).status_code == 403
    with in_run(8):
        assert refused(c.post(url, json=body, headers=headers)).startswith("inside_run")
    assert c.post(url, json=body, headers=headers).status_code == 200
    assert refused(c.post(url, json=body, headers=headers)).startswith("no_draft")
    [due] = start.due(ctx.conn)
    assert due.question == body["question"]
    assert due.until == draft["until"]
    next_one = start.prepare(ctx, due, tick_id=None)
    assert next_one.round.n == 2
    assert not next_one.standing.scoping
    assert set(next_one.standing.sources) == {one.name}
    assert "Scoping round" not in next_one.prompt
    assert (
        exploration_rounds.settle(ctx.conn, next_one.round.id, report("unchanged", draft=draft)).outcome
        is RoundOutcome.REFUSED
    )


def test_accepting_an_unedited_draft_leaves_each_proposal_pending(ctx: Context, tmp_path: Path) -> None:
    e = explorations.open_(ctx.conn, "Look into checkout", scope=True, sources=[sourced(tmp_path, {"a": "notes"})])
    [s] = explorations.resources(ctx.conn, e.id)
    assert not start.due(ctx.conn)
    explorations.decide(ctx.conn, e.id, s.id, accept=True)
    ready = start.prepare(ctx, e, tick_id=None)
    assert set(ready.standing.sources) == {s.name}
    exploration_rounds.settle(ctx.conn, ready.round.id, report("unchanged", draft=_draft("/data")))
    draft = present(explorations.pending_scope(ctx.conn, e.id))
    explorations.accept_draft(
        ctx.conn,
        e.id,
        ready.round.id,
        question=present(draft.question),
        until=present(draft.until),
    )
    assert not start.due(ctx.conn)
    _, new = explorations.resources(ctx.conn, e.id)
    explorations.decide(ctx.conn, e.id, new.id, accept=False)
    assert start.due(ctx.conn)


def test_invalid_draft_is_atomic_and_never_falls_through_to_research(ctx: Context) -> None:
    e = explorations.open_(ctx.conn, "Slow checkout")
    ready = start.prepare(ctx, e, tick_id=None)
    closed = exploration_rounds.settle(ctx.conn, ready.round.id, report("unchanged", draft=_draft("/one", "relative")))
    assert closed.outcome is RoundOutcome.REFUSED
    assert present(explorations.get(ctx.conn, e.id)).status is ExplorationStatus.STUCK
    assert not explorations.resources(ctx.conn, e.id)
    with pytest.raises(conversation.Refused):
        explorations.accept_draft(ctx.conn, e.id, ready.round.id, question="go", until="end")
    advised(ctx.conn, e.id, "Try again")
    assert start.prepare(ctx, e, tick_id=None).standing.scoping


def test_a_prompt_alone_uses_the_existing_round_and_result_tool(scenario: Scenario) -> None:
    ctx = context(scenario.env)
    e = explorations.open_(ctx.conn, "Look into checkout", max_rounds=1)
    ready = start.prepare(ctx, e, tick_id=None)
    with round_reports(report("unchanged", draft=_draft("https://example.org/timings"))):
        assert main(["_explore", str(ready.round.id)], runner=InlineRunner()) == 0
    [ran] = agent_runs(scenario.agent_log)
    assert list(inline_servers(ran)) == [history.SERVER]
    assert "Scoping round" in ran["stdin"]
    [s] = explorations.resources(ctx.conn, e.id)
    assert s.state is SourceState.PROPOSED
    assert present(explorations.pending_scope(ctx.conn, e.id)).round_id == ready.round.id
    assert present(explorations.get(ctx.conn, e.id)).status is ExplorationStatus.SPENT
    explorations.accept_draft(ctx.conn, e.id, ready.round.id, question="Why slow?", until="Measure it.")
    explorations.decide(ctx.conn, e.id, s.id, accept=False)
    assert not start.due(ctx.conn)
