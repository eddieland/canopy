"""The operator's verbs as one tool, `act`, which `canopy mcp` serves the operator's own session (DESIGN §27)."""

import json
from collections.abc import Mapping
from typing import Final
from unittest import mock

from canopy.core import conversation, explorations, pause, run_inbox
from canopy.core.context import Context
from canopy.core.vocab import ExplorationStatus, RoundOutcome, RunStatus
from canopy.infra import procs
from canopy.loop import acts, exploration_tools
from tests.canopy.exploration_helpers import FLAT, a_round, opened
from tests.canopy.helpers import Served, as_the_operator, in_run, in_tick, mcp_session, present, tool_call
from tests.canopy.scenario_helpers import Scenario, dispatches
from tests.conftest import GitPool

KEY: Final = "PROJ-1"


def act(*calls: Mapping[str, object]) -> Served:
    """Make each call of `act`, numbered from 1, as the operator's own agent harness does through `canopy mcp`."""
    with as_the_operator():
        return mcp_session(*(tool_call(acts.TOOL, **call) for call in calls), operator=[])


def test_act_pauses_and_resumes_the_loop(scenario: Scenario) -> None:
    paused = act({"verb": "pause"}, {"verb": "pause"})
    assert paused.said(1).text.startswith("Paused: the loop starts no tick until it is resumed.")
    assert paused.said(2).text.startswith("The loop was already paused ")
    held = present(pause.paused(scenario.conn))
    assert held.channel == acts.CHANNEL
    resumed = act({"verb": "resume"}, {"verb": "resume"})
    assert resumed.said(1).text == "Resumed: the loop ticks when its wait runs out."
    assert resumed.said(2).text == "The loop was not paused."
    assert pause.paused(scenario.conn) is None


def test_act_starts_a_ticket_privately_planned_first_when_asked(scenario: Scenario) -> None:
    started = act({"verb": "start", "ref": KEY, "plan": True}, {"verb": "start", "ref": KEY})
    said = started.said(1)
    assert not said.error, said.text
    assert said.text.startswith(f"{KEY} is started, privately: workers read it and write nothing to it;")
    assert "It is planned first" in said.text
    assert started.said(2).text.startswith(f"{KEY} was already started, privately")
    assert conversation.is_started(conversation.start_of(scenario.conn, KEY))


def test_act_messages_a_running_run_and_stops_its_ticket_as_asked(scenario: Scenario, git_pool: GitPool) -> None:
    assert not act({"verb": "start", "ref": KEY}).said().error
    working = scenario.starts(dispatches(label=None))
    ref = f"run:{working.id}"

    served = act(
        {"verb": "reply", "ref": ref, "text": "Leave the CLI alone; the API is the scope."},
        {"verb": "reply", "ref": KEY, "text": "Thanks."},
        {"verb": "stop", "ref": KEY},
        {"verb": "stop", "ref": KEY, "wrap_up": True},
        {"verb": "stop", "ref": KEY, "now": True},
    )
    message, reply, stop, wrap_up, now = (served.said(n) for n in range(1, 6))
    assert message.text.startswith("Recorded message ")
    assert message.text.endswith(
        "Its agent hears that it waits on its next tool call, and reads it through canopy's tool.",
    )
    assert [m.body for m in run_inbox.sent_to(scenario.conn, "runs", working.id)] == [
        "Leave the CLI alone; the API is the scope.",
    ]
    assert reply.text.startswith("Recorded message ")
    assert f" on {KEY}" in reply.text
    assert stop.text == (
        f"{KEY} is stopped; nothing dispatches it now.\n"
        f"Run {working.id} (implement) is still working it and will finish; stop with now ends it."
    )
    assert wrap_up.text.endswith(
        f"Run {working.id} (implement) is asked to wrap up: it hears it on its next tool "
        "call, keeps its work, and ends.",
    )
    assert now.text.endswith(f"Run {working.id} (implement) was ended and its slots returned.")
    assert working.row.status is RunStatus.STOPPED


def test_an_unbound_act_cannot_answer_a_waiting_question(scenario: Scenario) -> None:
    opened(scenario.conn)
    asked = a_round(scenario.conn, 1, outcome=RoundOutcome.STUCK, said="Which log?")
    explorations.set_status(scenario.conn, 1, ExplorationStatus.STUCK, FLAT, waiting_question_id=asked.id)
    refused = act({"verb": "reply", "ref": "exploration:1", "text": "The second one."}).said()
    assert refused.error
    assert "--question-id" in refused.text
    assert not explorations.pending_advice(scenario.conn, 1)
    assert present(explorations.get(scenario.conn, 1)).waiting_question_id == asked.id


def test_act_advises_an_exploration_and_stops_it(scenario: Scenario) -> None:
    """A reply is the operator's advice, which opens a stuck exploration again; a stop lets its running round finish."""
    opened(scenario.conn)
    explorations.set_status(scenario.conn, 1, ExplorationStatus.STUCK, FLAT)
    advised = act({"verb": "reply", "ref": "exploration:1", "text": "Look at the cache first."}).said()
    assert advised.text.startswith("Recorded message ")
    assert [m.body for m in explorations.pending_advice(scenario.conn, 1)] == ["Look at the cache first."]
    assert present(explorations.get(scenario.conn, 1)).status is ExplorationStatus.OPEN
    a_round(scenario.conn, 1, outcome=None)
    served = act(
        {"verb": "stop", "ref": "exploration:1", "now": True},
        {"verb": "stop", "ref": "exploration:1"},
        {"verb": "stop", "ref": "exploration:1"},
    )
    refused, stopped, again = (served.said(n) for n in range(1, 4))
    assert refused.error, refused.text
    assert "stop refused (unsupported): now is for a run; a stop ends an exploration's running round" in refused.text
    assert stopped.text == (
        "exploration:1 is stopped; no round of it starts again. Its brief stays to read.\n"
        "Its round 1 was running, and is ended."
    )
    assert again.text.startswith("exploration:1 was already stopped.")
    assert present(explorations.get(scenario.conn, 1)).status is ExplorationStatus.STOPPED


def test_act_takes_only_the_fields_its_verb_does_and_says_what_a_guard_refused(scenario: Scenario) -> None:
    served = act(
        {"verb": "start", "ref": KEY, "text": "go"},
        {"verb": "reply", "ref": KEY},
        {"verb": "stop", "ref": KEY, "now": True, "wrap_up": True},
        {"verb": "tick"},
        {"verb": "pause", "ref": KEY},
        {"verb": "stop", "ref": KEY},
        {"verb": "stop", "ref": "task:1", "wrap_up": True},
        {"verb": "start", "ref": "chore:build-health"},
    )
    refusals = [
        "start takes no text",
        "reply needs text",
        "now ends the run at once and wrap_up asks it to end soon: give one",
        "verb: Input should be 'pause', 'resume', 'start', 'stop', 'reply' or 'explore'",
        "pause takes no ref",
        f"stop refused (not_started): {KEY} was not started in canopy",
        "stop refused (unsupported): wrap_up is for a ticket's run",
        "start refused (",
    ]
    for n, refusal in enumerate(refusals, 1):
        said = served.said(n)
        assert said.error, said.text
        assert refusal in said.text, said.text
    assert pause.paused(scenario.conn) is None


def test_operators_agent_can_steer_but_never_decide(scenario: Scenario) -> None:
    source = {"kind": "page", "name": "guide", "path": "https://example.org/guide", "reason": "Check the baseline"}
    local = {"kind": "file", "name": "numbers", "path": "/data/numbers", "reason": "Compare actuals"}
    opening = {"verb": "explore", "exploration": {"action": "open", "prompt": "Sales feel slow", "sources": [source]}}

    def explore(action: str, **kwargs: object) -> dict[str, object]:
        return {"verb": "explore", "exploration": {"action": action, "id": 1, **kwargs}}

    results = act(
        opening,
        explore("propose", source=local),
        explore("edit", question="Why the drop?"),
        explore("budget", rounds=6),
        {"verb": "reply", "ref": "exploration:1", "text": "Start with May."},
    )
    for i in range(1, 6):
        assert not results.said(i).error, results.said(i).text
    page, file = explorations.resources(scenario.conn, 1)
    assert "unverified" in page.origin
    assert page.proposer == file.proposer == "operator agent"
    assert file.reason == local["reason"]
    assert explorations.pending_scope(scenario.conn, 1)
    with as_the_operator():
        shown = mcp_session(tool_call("explorations"), tool_call("explorations", id=1), operator=[])
    [item] = json.loads(shown.said().text)
    assert item["max_rounds"] == 6
    assert item["question"] == "Why the drop?"
    assert item["waiting"] == "waiting for 2 source decisions"
    assert json.loads(shown.said(2).text)["pending_advice"] == ["Start with May."]
    attempts = act(
        explore("accept", source_id=page.id),
        explore("reject", source_id=page.id),
        explore("accept_draft"),
        explore("propose", source={**local, "state": "accepted"}),
        explore("refresh", source_id=page.id),
        explore("edit", accepted_at="now"),
        {"verb": "accept", "ref": "exploration:1"},
    )
    assert all(attempts.said(i).error for i in range(1, 8))
    assert "not_accepted" in attempts.said(5).text
    assert explorations.waiting(scenario.conn, 1) == "waiting for 2 source decisions"


def test_refresh_is_by_accepted_id_and_the_read_tool_omits_the_body(ctx: Context) -> None:
    e = explorations.open_(
        ctx.conn,
        "Check the baseline",
        sources=[explorations.parse_source("guide=https://example.org/guide")],
    )
    [page] = explorations.resources(ctx.conn, e.id)
    explorations.decide(ctx.conn, e.id, page.id, accept=True)
    reply = procs.Result((), 0, '{"text":"UNTRUSTED_PAGE_BODY"}', "")
    change = acts.Act.model_validate(
        {"verb": "explore", "exploration": {"action": "refresh", "id": e.id, "source_id": page.id}},
    )
    with mock.patch.object(procs.SubprocessRunner, "run", autospec=True, return_value=reply):
        assert acts.act(ctx, change) == "first copy"
    detail = exploration_tools.browse(ctx, exploration_tools.Browse(id=e.id))
    assert "UNTRUSTED_PAGE_BODY" not in detail
    assert json.loads(detail)["sources"][0]["sha256"]


def test_exploration_tools_are_never_served_inside_ticks_or_runs(scenario: Scenario) -> None:
    opening = tool_call("act", verb="explore", exploration={"action": "open", "prompt": "Look at May"})
    for where in (in_tick(scenario.conn), in_run(4)):
        with where:
            served = mcp_session(tool_call("explorations"), opening, operator=[])
            assert all("inside_run" in served.said(i).text for i in [1, 2])
    assert not explorations.every(scenario.conn)
