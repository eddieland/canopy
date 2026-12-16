"""A ticket's worker model chosen by the size of its approved plan, from `runtime.worker_model_rules` (DESIGN §13).

The first rule the approved plan matches chooses at the ticket's first implement after the plan is approved, and the
ticket's resumes keep it; the ticket's override comes first. Steps are counted by the harness; the planner's `effort`
counts only on a plan the operator approved. The run records the rule, and a model the runtime does not list refuses
the run, never falling back to config's.
"""

from pathlib import Path
from typing import Final

import pytest
from pydantic import ValidationError

from canopy.core import worker_rules
from canopy.core.config import WorkerModelRule, WorkerModelWhen
from canopy.core.vocab import PlanEffort, ResumeReason, RunKind
from tests.canopy.helpers import KEY, listed, planner_does, ran_on
from tests.canopy.scenario_helpers import Scenario, dispatches, pushes
from tests.conftest import GitPool

STRONG: Final = "acme/strong@high"
CHEAP: Final = "acme/cheap"
DEFAULT: Final = "acme/default"
PLAN: Final = dispatches(kind=RunKind.PLAN)
RESUME: Final = dispatches(kind=RunKind.RESUME, reasons=[ResumeReason.CONFLICT])
#: A plan of three steps, which the harness counts as large.
LARGE: Final = "# Plan\n\n### Step 1: a\n\nA.\n\n### Step 2: b\n\nB.\n\n### Step 3: c\n\nC.\n"
#: A plan of one step.
SMALL: Final = "# Plan\n\n### Step 1: a\n\nA.\n"
RULES: Final = [
    {"when": {"steps_at_least": 3}, "model": STRONG},
    {"when": {"effort": "small"}, "model": CHEAP},
]
NO_REVIEW: Final = {
    "status": "done",
    "summary": "planned it",
    "review": "not_needed",
    "review_reason": "A one-line fix.",
    "split": "none",
    "effort": "small",
}


def models_listed(opencode_state: Path) -> None:
    """Have the runtime list every model these tests name, with the strong one's variant."""
    listed(opencode_state, "acme/strong", CHEAP, DEFAULT, variants={"acme/strong": ["high"]})


def planned(scenario: Scenario, key: str, text: str, effort: str = "medium") -> None:
    """Plan ticket `key` with `text`, its planner judging it `effort`, and approve it as the operator."""
    result = {"status": "done", "summary": "planned it", "effort": effort}
    scenario.run(dispatches(key, kind=RunKind.PLAN), worker=planner_does(plan=text, result=result))
    scenario.operator("plan", key, "--approve")


def test_a_rule_chooses_at_the_first_implement_and_the_tickets_resumes_keep_it(
    scenario: Scenario,
    opencode_state: Path,
    agent_log: Path,
    git_pool: GitPool,
) -> None:
    models_listed(opencode_state)
    scenario.configures(runtime={"models": {"worker": DEFAULT}, "worker_model_rules": RULES})
    planned(scenario, KEY, LARGE)
    assert scenario.operator("model", KEY).out.splitlines()[1] == (
        f"  worker    {STRONG}  (runtime.worker_model_rules: steps_at_least=3)"
    )
    implement = scenario.run(worker=pushes())
    assert (implement.row.model, implement.row.model_rule) == (STRONG, "steps_at_least=3")
    assert ran_on(agent_log) == STRONG
    # The operator edits the rule's model: the ticket's resumes keep what its implement ran on.
    scenario.configures(runtime={"worker_model_rules": [{"when": {"steps_at_least": 3}, "model": CHEAP}]})
    resume = scenario.run(RESUME, worker=pushes())
    assert (resume.row.model, resume.row.model_rule) == (STRONG, "steps_at_least=3")

    # A small plan matches the effort rule; a ticket with no plan takes runtime.models.
    scenario.configures(runtime={"worker_model_rules": RULES})
    planned(scenario, "PROJ-2", SMALL, effort="small")
    small = scenario.run(dispatches("PROJ-2"), worker=pushes())
    assert (small.row.model, small.row.model_rule) == (CHEAP, "effort=small")
    unplanned = scenario.run(dispatches("PROJ-3"), worker=pushes())
    assert (unplanned.row.model, unplanned.row.model_rule) == (DEFAULT, None)


def test_a_plan_no_rule_matches_keeps_runtime_models_for_its_whole_life(
    scenario: Scenario,
    opencode_state: Path,
    git_pool: GitPool,
) -> None:
    models_listed(opencode_state)
    scenario.configures(runtime={"models": {"worker": DEFAULT}, "worker_model_rules": RULES})
    planned(scenario, KEY, SMALL, effort="medium")
    assert scenario.run(worker=pushes()).row.model == DEFAULT
    # A rule added after the implement does not reach its resumes: one model per ticket.
    scenario.configures(runtime={"worker_model_rules": [{"when": {"effort": "medium"}, "model": CHEAP}, *RULES]})
    resume = scenario.run(RESUME, worker=pushes())
    assert (resume.row.model, resume.row.model_rule) == (DEFAULT, None)


def test_a_planners_own_approval_lets_its_effort_choose_no_model(
    scenario: Scenario,
    opencode_state: Path,
    git_pool: GitPool,
) -> None:
    models_listed(opencode_state)
    scenario.configures("workspace", policy={"plan": "approve"})
    scenario.configures("private", policy={"planner_may_approve": True})
    scenario.configures(runtime={"models": {"worker": DEFAULT}, "worker_model_rules": RULES})
    scenario.run(PLAN, worker=planner_does(plan=SMALL, result=NO_REVIEW))
    # The planner said `small` and approved its own plan: the effort rule does not match, so config's model runs.
    implement = scenario.run(worker=pushes())
    assert (implement.row.model, implement.row.model_rule) == (DEFAULT, None)


def test_a_tickets_override_comes_before_a_rule(
    scenario: Scenario,
    opencode_state: Path,
    git_pool: GitPool,
) -> None:
    models_listed(opencode_state)
    scenario.configures(runtime={"worker_model_rules": RULES})
    planned(scenario, KEY, LARGE)
    scenario.operator("model", KEY, DEFAULT)
    implement = scenario.run(worker=pushes())
    assert (implement.row.model, implement.row.model_rule) == (DEFAULT, None)


def test_a_rules_model_the_runtime_does_not_list_refuses_the_run(
    scenario: Scenario,
    opencode_state: Path,
    git_pool: GitPool,
) -> None:
    listed(opencode_state, DEFAULT)
    scenario.configures(runtime={"models": {"worker": DEFAULT}, "worker_model_rules": RULES})
    planned(scenario, KEY, LARGE)
    refused = scenario.refuses(dispatches())
    assert refused[0][0] == "refused:model_missing"
    assert (
        "acme/strong chosen by runtime.worker_model_rules (steps_at_least=3) for PROJ-1's approved plan"
        in refused[0][1]
    )
    assert scenario.conn.execute("SELECT count(*) FROM runs WHERE kind = 'implement'").fetchone()[0] == 0


def rule(model: str = CHEAP, **when: object) -> WorkerModelRule:
    """A rule as config reads it."""
    return WorkerModelRule.model_validate({"when": when, "model": model})


def test_the_first_rule_whose_every_fact_holds_chooses() -> None:
    rules = [rule(STRONG, steps_at_least=3, effort="large"), rule(steps_at_most=1), rule(DEFAULT, effort="large")]
    assert worker_rules.first_match(rules, worker_rules.Facts(4, PlanEffort.LARGE)) == rules[0]
    assert worker_rules.first_match(rules, worker_rules.Facts(2, PlanEffort.LARGE)) == rules[2]
    assert worker_rules.first_match(rules, worker_rules.Facts(1, None)) == rules[1]
    # An effort that does not count, None, matches no rule naming one.
    assert worker_rules.first_match(rules, worker_rules.Facts(2, None)) is None
    assert rules[0].when.label() == "steps_at_least=3, effort=large"


@pytest.mark.parametrize(
    ("when", "said"),
    [({}, "names no fact"), ({"steps_at_least": 3, "steps_at_most": 2}, "matches no plan")],
)
def test_a_rule_that_names_no_fact_or_matches_no_plan_is_a_config_error(when: dict[str, int], said: str) -> None:
    with pytest.raises(ValidationError, match=said):
        WorkerModelWhen.model_validate(when)
