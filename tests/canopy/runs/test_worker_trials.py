"""A workers' model trial: tickets drawn at random onto candidate models, beside a control (DESIGN §13).

A ticket is drawn at its first implement once its plan is approved, never after an implement has run, and its workers
keep the arm for the ticket's life; the control runs as it would without the trial, and a ticket's override keeps it
out. The draw is balanced within each plan size. Past its last day a trial draws no more and raises `trial_ended`, and
`canopy trial report worker` compares each arm with the control.
"""

import datetime as dt
import json
from pathlib import Path
from typing import Final
from unittest import mock

import pytest
from pydantic import ValidationError

from canopy.core import records, trials
from canopy.core.config import WorkerTrial
from canopy.core.vocab import ResumeReason, RunKind
from canopy.loop import attention
from tests.canopy.helpers import KEY, listed, planner_does, ran_on
from tests.canopy.scenario_helpers import Scenario, dispatches, pushes
from tests.conftest import GitPool

STRONG: Final = "acme/strong@high"
CHEAP: Final = "acme/cheap"
DEFAULT: Final = "acme/default"
RESUME: Final = dispatches(kind=RunKind.RESUME, reasons=[ResumeReason.CONFLICT])
PLAN_TEXT: Final = "# Plan\n\n### Step 1: a\n\nA.\n"


def models_listed(opencode_state: Path) -> None:
    """Have the runtime list every model these tests name, with the strong one's variant."""
    listed(opencode_state, "acme/strong", CHEAP, DEFAULT, variants={"acme/strong": ["high"]})


def day(days: int) -> str:
    """The date `days` from today on this machine's clock, as config spells it."""
    return (dt.datetime.now().astimezone().date() + dt.timedelta(days=days)).isoformat()


def trial(*arms: str, share: float = 1.0, until: int = 7) -> dict[str, object]:
    """A workers' trial as `[runtime.trials.worker]` sets it, ending `until` days from today."""
    return {"trials": {"worker": {"arms": list(arms), "share": share, "until": day(until)}}}


def planned(scenario: Scenario, key: str, effort: str = "medium") -> None:
    """Plan ticket `key`, its planner judging it `effort`, and approve it as the operator."""
    result = {"status": "done", "summary": "planned it", "effort": effort}
    scenario.run(dispatches(key, kind=RunKind.PLAN), worker=planner_does(plan=PLAN_TEXT, result=result))
    scenario.operator("plan", key, "--approve")


def draws(scenario: Scenario) -> dict[str, tuple[str, str | None]]:
    """Each drawn ticket's size and arm."""
    return {d.ticket_key: (d.bucket, d.arm) for d in records.select(records.TrialDraw).all(scenario.conn)}


def test_a_ticket_drawn_into_an_arm_keeps_it_for_its_life(
    scenario: Scenario,
    opencode_state: Path,
    agent_log: Path,
    git_pool: GitPool,
) -> None:
    models_listed(opencode_state)
    scenario.configures(runtime={"models": {"worker": DEFAULT}, **trial(STRONG)})
    planned(scenario, KEY, effort="large")
    # Not drawn until its first implement: the draw is at random, so nothing says which arm before.
    assert scenario.operator("model", KEY).out.splitlines()[1] == f"  worker    {DEFAULT}  ([runtime.models])"
    implement = scenario.run(worker=pushes())
    assert (implement.row.model, ran_on(agent_log)) == (STRONG, STRONG)
    assert draws(scenario) == {KEY: ("large", STRONG)}
    assert scenario.operator("model", KEY).out.splitlines()[1] == (
        f"  worker    {STRONG}  (runtime.trials.worker: until={day(7)})"
    )
    # The operator ends the trial: the ticket drawn keeps its arm, so its runs read as one model's work.
    scenario.configures(runtime={"trials": None})
    assert scenario.run(RESUME, worker=pushes()).row.model == STRONG


def test_the_control_runs_as_it_would_without_the_trial(
    scenario: Scenario,
    opencode_state: Path,
    git_pool: GitPool,
) -> None:
    models_listed(opencode_state)
    rules = [{"when": {"effort": "large"}, "model": CHEAP}]
    scenario.configures(
        runtime={"models": {"worker": DEFAULT}, "worker_model_rules": rules, **trial(STRONG, share=0.5)},
    )
    planned(scenario, KEY, effort="large")
    with mock.patch.object(trials, "_pick", autospec=True, return_value=None):
        implement = scenario.run(worker=pushes())
    assert (implement.row.model, implement.row.model_rule) == (CHEAP, "effort=large")
    assert draws(scenario) == {KEY: ("large", None)}
    # Drawn once: its resume reads the draw, and draws no more.
    assert scenario.run(RESUME, worker=pushes()).row.model == CHEAP
    assert len(draws(scenario)) == 1


def test_no_ticket_is_drawn_after_an_implement_or_with_an_override(
    scenario: Scenario,
    opencode_state: Path,
    git_pool: GitPool,
) -> None:
    models_listed(opencode_state)
    scenario.configures(runtime={"models": {"worker": DEFAULT}})
    planned(scenario, KEY)
    scenario.run(worker=pushes())
    scenario.configures(runtime=trial(STRONG))
    # Its implement ran before the trial: its resume stays on that model rather than mixing two.
    assert scenario.run(RESUME, worker=pushes()).row.model == DEFAULT
    planned(scenario, "PROJ-2")
    scenario.operator("model", "PROJ-2", CHEAP)
    assert scenario.run(dispatches("PROJ-2"), worker=pushes()).row.model == CHEAP
    # A ticket with no approved plan has no size to be drawn within.
    assert scenario.run(dispatches("PROJ-3"), worker=pushes()).row.model == DEFAULT
    assert draws(scenario) == {}


def test_the_draw_is_balanced_within_each_plan_size(
    scenario: Scenario,
    opencode_state: Path,
    git_pool: GitPool,
) -> None:
    models_listed(opencode_state)
    scenario.configures(runtime={"models": {"worker": DEFAULT}, **trial(STRONG, share=0.5)})
    keys = ("PROJ-1", "PROJ-2", "PROJ-3", "PROJ-4")
    for key in keys:
        planned(scenario, key, effort="large")
        scenario.run(dispatches(key), worker=pushes())
    planned(scenario, "PROJ-5", effort="small")
    scenario.run(dispatches("PROJ-5"), worker=pushes())
    drawn = draws(scenario)
    # Whichever way the first ticket of a size goes, the second goes the other, so a size's arms stay level.
    assert sorted(str(drawn[key][1]) for key in keys) == ["None", "None", STRONG, STRONG]
    assert drawn["PROJ-5"][0] == "small"

    report = scenario.operator("trial", "report", "worker").out.splitlines()
    assert report[0] == f"The workers' trial until {day(7)}: 5 tickets drawn."
    assert report[2].split() == ["size", "arm", "tickets", "runs/ticket", "resumes/ticket", "failed/run", "$/ticket"]
    # Sizes run small to large, the control first within each.
    assert report[3].split()[0] == "small"
    assert report[4].split()[:3] == ["large", "control", "2"]
    assert report[5].split()[:3] == ["large", STRONG, "2"]
    assert report[4].endswith("too few")
    as_json = json.loads(scenario.operator("trial", "report", "worker", "--json").out)
    assert [(line["size"], line["arm"], line["tickets"], line["runs"]) for line in as_json["lines"][1:]] == [
        ("large", "control", 2, 2),
        ("large", STRONG, 2, 2),
    ]


def test_a_trial_past_its_last_day_draws_no_more_and_names_its_report(
    scenario: Scenario,
    opencode_state: Path,
    git_pool: GitPool,
) -> None:
    models_listed(opencode_state)
    scenario.configures(runtime={"models": {"worker": DEFAULT}, **trial(STRONG, until=-1)})
    planned(scenario, KEY)
    assert scenario.run(worker=pushes()).row.model == DEFAULT
    assert draws(scenario) == {}
    scenario.tick()
    [ended] = [i.detail for i in attention.current(scenario.conn) if i.reason == attention.TRIAL_ENDED]
    assert "`canopy trial report worker`" in ended
    assert scenario.operator("trial", "report", "worker").out == "No ticket was drawn into a workers' trial.\n"
    # Removing the trial clears the item.
    scenario.configures(runtime={"trials": None})
    scenario.tick()
    assert attention.TRIAL_ENDED not in {i.reason for i in attention.current(scenario.conn)}


def test_an_arm_the_runtime_does_not_list_refuses_the_run(
    scenario: Scenario,
    opencode_state: Path,
    git_pool: GitPool,
) -> None:
    listed(opencode_state, DEFAULT)
    scenario.configures(runtime={"models": {"worker": DEFAULT}, **trial(STRONG)})
    planned(scenario, KEY)
    refused = scenario.refuses(dispatches())
    assert refused[0][0] == "refused:model_missing"
    assert f"by runtime.trials.worker (until {day(7)}), which drew PROJ-1 into this arm" in refused[0][1]
    assert not records.select(records.Run).where("kind = ?", RunKind.IMPLEMENT).exists(scenario.conn)


@pytest.mark.parametrize(
    ("table", "said"),
    [
        ({"arms": [], "share": 0.5, "until": "2026-12-31"}, "at least 1 item"),
        ({"arms": [CHEAP, CHEAP], "share": 0.5, "until": "2026-12-31"}, "names an arm twice"),
        ({"arms": [CHEAP], "share": 0.0, "until": "2026-12-31"}, "greater than 0"),
        ({"arms": [CHEAP], "share": 0.5, "until": "12/31/2026"}, "write YYYY-MM-DD"),
    ],
)
def test_a_trial_config_must_name_its_arms_once_a_share_and_a_day(table: dict[str, object], said: str) -> None:
    with pytest.raises(ValidationError, match=said):
        WorkerTrial.model_validate(table)


def test_a_bare_toml_date_is_a_day() -> None:
    found = WorkerTrial.model_validate({"arms": [CHEAP], "share": 0.5, "until": dt.date(2026, 12, 31)})
    assert found.until == "2026-12-31"
