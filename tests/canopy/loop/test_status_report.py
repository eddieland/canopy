"""What runs in canopy now, and what ran lately: `canopy status --json`, which `canopy mcp` serves as `status`."""

import json
import os
from typing import Any, Final
from unittest import mock

from canopy.core import cards, conversation
from canopy.core.vocab import RunKind
from tests.canopy.scenario_helpers import Scenario, dispatches, pushes
from tests.conftest import GitPool

#: What a worker's progress says, as its `status` call does.
CARD: Final = cards.Card.model_validate(
    {"summary": "Fixing the parser.", "now": "writing the PR body", "done": [], "next": ["open the PR"]},
)


def status_json(scenario: Scenario) -> dict[str, Any]:
    """What `canopy status --json` prints, read back."""
    report = json.loads(scenario.operator("status", "--json").out)
    assert isinstance(report, dict)
    return report


def test_status_json_says_what_runs_now_and_what_ran_lately(scenario: Scenario, git_pool: GitPool) -> None:
    assert status_json(scenario) == {
        "loop": {"running": None, "daemon_log": None, "paused": None, "last_tick": None},
        "capacity": {"workers": 0, "max_workers": 2, "chores": 0, "max_chores": 1},
        "running": [],
        "recent": [],
    }
    working = scenario.starts(dispatches(kind=RunKind.IMPLEMENT), worker=pushes())
    cards.record_call(scenario.conn, "runs", working.id, CARD)

    report = status_json(scenario)
    tick = report["loop"]["last_tick"]
    assert (tick["id"], tick["status"], tick["dry_run"], tick["last_call"]) == (1, "ok", False, None)
    assert report["capacity"]["workers"] == 1
    [running] = report["running"]
    assert {k: running[k] for k in ("ref", "what", "ticket", "branch", "last_call", "asks")} == {
        "ref": f"run:{working.id}",
        "what": "implement",
        "ticket": "PROJ-1",
        "branch": working.row.branch,
        "last_call": None,
        "asks": None,
    }
    assert [slot["repo"] for slot in running["slots"]] == ["repo"]
    assert running["doing"].startswith("now: writing the PR body  updated ")

    working.finishes()
    report = status_json(scenario)
    assert report["running"] == []
    [ended] = report["recent"]
    assert {k: ended[k] for k in ("ref", "what", "ticket", "status")} == {
        "ref": f"run:{working.id}",
        "what": "implement",
        "ticket": "PROJ-1",
        "status": "done",
    }


def test_status_json_says_the_loop_is_paused(scenario: Scenario) -> None:
    scenario.operator("pause")
    paused = status_json(scenario)["loop"]["paused"]
    assert (paused["channel"], paused["age"]) == ("cli", "0s")


def test_a_running_runs_progress_is_left_out_inside_one_of_canopys_runs(
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    """A run's progress is the operator's alone (DESIGN §41), as `canopy status` shows it."""
    working = scenario.starts()
    cards.record_call(scenario.conn, "runs", working.id, CARD)
    with mock.patch.dict(os.environ, {conversation.RUN_ID_ENV: "7"}):
        [running] = status_json(scenario)["running"]
    assert "doing" not in running
    assert "asks" not in running
    assert "doing" in status_json(scenario)["running"][0]


def test_status_json_takes_no_all(scenario: Scenario) -> None:
    said = scenario.operator("status", "--json", "--all", code=2)
    assert "--all lists started tickets, which --json leaves out" in said.err
