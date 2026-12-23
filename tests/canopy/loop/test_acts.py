"""The operator's verbs as one tool, `act`, which `canopy mcp` serves the operator's own session (DESIGN §27)."""

from collections.abc import Mapping
from typing import Final

from canopy.core import conversation, explorations, pause, run_inbox
from canopy.core.vocab import ExplorationStatus, RunStatus
from canopy.loop import acts
from tests.canopy.exploration_helpers import FLAT, a_round, opened
from tests.canopy.helpers import Served, as_the_operator, mcp_session, present, tool_call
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
    assert "stop refused (unsupported): now is for a run; an exploration's running round finishes" in refused.text
    assert stopped.text == (
        "exploration:1 is stopped; no round of it starts again. Its brief stays to read.\n"
        "Its round 1 is still running and will finish."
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
        "verb: Input should be 'pause', 'resume', 'start', 'stop' or 'reply'",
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
