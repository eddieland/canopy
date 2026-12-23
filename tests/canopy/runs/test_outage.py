"""The outage guard: every dispatch held while the newest runs say the agent's runtime is failing (DESIGN §15).

Runs that end with an error from the runtime before their agent made a tool call or spent anything, on more than one
ticket, say the runtime is failing, a rate limit, say, rather than the tickets: spending each ticket's attempts on it
would leave every one stuck.
"""

import json
from datetime import UTC, datetime
from typing import Final

import pytest

from canopy.core import health
from canopy.core.vocab import Decider, RunStatus
from canopy.runs import policy
from tests.canopy.helpers import Script, waits, worker_does
from tests.canopy.scenario_helpers import Scenario, Ticked, dispatches

#: An `error` event's `error` that either runtime names as `RATE_LIMITED`: OpenCode 1 by its `name` and `data`'s
#: message, 2 by its `type` and message.
ERROR: Final = {
    "name": "RateLimitError",
    "type": "RateLimitError",
    "message": "Too many requests.",
    "data": {"message": "Too many requests."},
}
RATE_LIMITED: Final = "RateLimitError: Too many requests."
#: The worker's note when the runtime fails it before it starts work.
NOTE: Final = f"the worker reported no result; the runtime reported {RATE_LIMITED}"

pytestmark = pytest.mark.usefixtures("git_pool")


def limited() -> Script:
    """The worker's runtime fails it before its first tool call, spending nothing, and reports a rate limit."""
    return worker_does(result="", exit_code=1, step_cost="0", errors=json.dumps([ERROR]))


def outage(scenario: Scenario, *keys: str) -> None:
    """Hold dispatches after three such runs, and run one on each of `keys`, each failing so."""
    scenario.configures(policy={"outage_runs": 3})
    for key in keys:
        ran = scenario.run(dispatches(key), worker=limited())
        assert (ran.status, json.loads(ran.row.result_json or "{}")) == (RunStatus.UNKNOWN, {"harness": NOTE})


def test_runs_failing_before_their_agent_works_on_several_tickets_hold_every_dispatch(scenario: Scenario) -> None:
    outage(scenario, "PROJ-1", "PROJ-2", "PROJ-3")
    [(action, rationale)] = scenario.refuses(dispatches("PROJ-4"))
    assert action == f"refused:{policy.RUNTIME_FAILING}"
    assert rationale.startswith(
        "the last 3 runs ended with an error from the runtime before their agent made a tool call or spent anything, "
        "on PROJ-1, PROJ-2, PROJ-3, so the agent's runtime may be failing; no run is dispatched until ",
    )
    assert rationale.endswith(", and the run after that is let through to try it (run 3 is the newest to fail)")
    # Not even a ticket whose own runs were not among them, nor one that was.
    assert scenario.refuses(dispatches("PROJ-1"))[0][0] == action
    # What the runtime reported is each run's note, so `canopy health` counts them as one cause.
    assert [(c.note, c.runs) for c in health.report(scenario.conn, datetime.now(UTC), 1).causes] == [(NOTE, 3)]


def test_the_workspace_is_told_while_it_holds_and_the_run_after_it_tries_again(scenario: Scenario) -> None:
    outage(scenario, "PROJ-1", "PROJ-2", "PROJ-3")
    scenario.tick(*waits("PROJ-1", "PROJ-2", "PROJ-3"), dry_run=True)
    assert (None, policy.RUNTIME_FAILING) in scenario.attention()

    scenario.time_passes(minutes=31)
    scenario.tick(*waits("PROJ-1", "PROJ-2", "PROJ-3"), dry_run=True)
    assert (None, policy.RUNTIME_FAILING) not in scenario.attention()
    # The hold lapsed, so the next run goes, to try the runtime, and no other while it runs.
    probe = scenario.starts(dispatches("PROJ-4"), worker=limited())
    [(action, rationale)] = scenario.refuses(dispatches("PROJ-5"))
    assert action == f"refused:{policy.RUNTIME_FAILING}"
    assert f"no other run is dispatched while run {probe.row.id} tries it" in rationale
    # Its agent got as far as a tool call, so the runtime answers again, and the hold ends with it.
    probe.finishes()
    assert scenario.run(dispatches("PROJ-5")).status == RunStatus.DONE


def test_a_probe_that_fails_the_same_way_holds_again(scenario: Scenario) -> None:
    outage(scenario, "PROJ-1", "PROJ-2", "PROJ-3")
    scenario.time_passes(minutes=31)
    scenario.run(dispatches("PROJ-4"), worker=limited())
    assert scenario.refuses(dispatches("PROJ-5"))[0][0] == f"refused:{policy.RUNTIME_FAILING}"


def test_a_wait_from_the_hold_is_not_repeated_once_it_ends(scenario: Scenario) -> None:
    """The overseer may have waited for the hold, so the harness lists the ticket again when a dispatch may go."""
    scenario.seen("PROJ-8", "PROJ-9")
    outage(scenario, "PROJ-1", "PROJ-2", "PROJ-3")
    every = waits("PROJ-1", "PROJ-2", "PROJ-3", "PROJ-8", "PROJ-9")
    scenario.tick(*every)
    assert "PROJ-9" in repeated(scenario.tick(*every, woken_by="poll"))

    scenario.time_passes(minutes=31)
    assert repeated(scenario.tick(*every, woken_by="poll")) == set()
    # Nor is one from beside the run let through to try the runtime, once that has.
    probe = scenario.starts(dispatches("PROJ-8"))
    scenario.tick(*every)
    probe.finishes()
    assert "PROJ-9" not in repeated(scenario.tick(*every, woken_by="run"))


@pytest.mark.parametrize(
    "worked",
    [
        pytest.param(worker_does(["true"], result="", exit_code=1, step_cost="0"), id="a-tool-call"),
        pytest.param(worker_does(result="", exit_code=1), id="spent"),
        pytest.param(worker_does(), id="done"),
        # No word from the runtime: the ticket's own trouble, or canopy's, as a crash after a restart may be.
        pytest.param(worker_does(result="", exit_code=1, step_cost="0"), id="nothing-reported"),
    ],
)
def test_a_run_its_agent_got_to_work_in_holds_nothing(scenario: Scenario, worked: Script) -> None:
    outage(scenario, "PROJ-1", "PROJ-2")
    scenario.run(dispatches("PROJ-3"), worker=worked)
    assert scenario.run(dispatches("PROJ-4")).status == RunStatus.DONE


def test_one_tickets_failures_hold_nothing(scenario: Scenario) -> None:
    """Three failed runs of one ticket say that ticket is the trouble; its attempt limit stops it."""
    scenario.configures(policy={"max_implement_attempts": 3})
    outage(scenario, "PROJ-1", "PROJ-1", "PROJ-1")
    assert scenario.run(dispatches("PROJ-2")).status == RunStatus.DONE


def test_the_guard_is_off_by_default(scenario: Scenario) -> None:
    for key in ("PROJ-1", "PROJ-2", "PROJ-3"):
        scenario.run(dispatches(key), worker=limited())
    assert scenario.run(dispatches("PROJ-4")).status == RunStatus.DONE


def repeated(ticked: Ticked) -> set[str | None]:
    """The tickets the harness repeated the overseer's wait on in the tick."""
    return {d.ticket_key for d in ticked.decisions if d.decider is Decider.HARNESS and d.action == "wait"}
