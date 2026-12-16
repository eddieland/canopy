"""A ticket's worker model chosen by the size of its approved plan, from `runtime.worker_model_rules` (DESIGN §13).

The operator writes the rules, in private config (TRUST_MODEL T7); the first that matches chooses, in place of
`runtime.models.worker`. A rule matches facts of the ticket's approved plan: its `### Step` headings, counted by the
harness from the approved file, edits included, and its planner's `effort`, which counts only on a plan the operator
approved. A plan approved on its planner's word alone matches no rule that names an effort, so no agent's judgment
chooses a model (TRUST_MODEL T1). Ticket text, labels, and what a worker wrote match nothing.

The choice is made once, at the ticket's first `implement` after its plan is approved, and recorded on that run. Every
later worker run following the same approved plan, a resume or another implement, takes the model that run recorded,
so one ticket's runs read as one model's work and keep its cache. A new approved plan chooses again. A run whose plan's
first implement no rule chose takes `runtime.models.worker`, as before.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from canopy.core import plan_metrics, plans, records
from canopy.core.vocab import RunKind

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Iterable
    from pathlib import Path

    from canopy.core.config import Config, WorkerModelRule, WorkerModelWhen
    from canopy.core.vocab import PlanEffort


@dataclass(frozen=True)
class Chosen:
    """The model a rule chose for a ticket's worker runs, and the rule, named by what it matches."""

    model: str
    rule: str


@dataclass(frozen=True)
class Facts:
    """What a rule may match of an approved plan."""

    #: Its `### Step` headings, as the harness counts them in the approved file.
    steps: int
    #: Its planner's judgment of the work; None when it gave none, or the planner approved the plan itself.
    effort: PlanEffort | None


def for_run(conn: sqlite3.Connection, config: Config, state_dir: Path, key: str, kind: str) -> Chosen | None:
    """Return the model a rule chooses for a worker run of `kind` on ticket `key`, or None for none.

    A run following an approved plan whose first implement a rule chose takes that run's model and rule; a first
    implement takes the first rule its plan matches. A ticket's override comes before this, which the caller checks.

    Returns:
        The model and its rule; None with no approved plan, no rule, none that matches, or a plan whose first implement
        no rule chose.
    """
    if kind not in (RunKind.IMPLEMENT, RunKind.RESUME):
        return None
    approved = plans.approved_of(conn, key)
    if approved is None:
        return None
    first = (
        records.select(records.Run)
        .where("ticket_key = ? AND kind = ? AND plan_id = ?", key, RunKind.IMPLEMENT, approved.id)
        .order_by("id")
        .limit(1)
        .one(conn)
    )
    if first is not None:
        # Chosen already: what the plan's first implement recorded, or no rule's when none chose it.
        if first.model is None or first.model_rule is None:
            return None
        return Chosen(first.model, first.model_rule)
    if kind != RunKind.IMPLEMENT or not config.runtime.worker_model_rules:
        return None
    return _matched(config, state_dir, approved)


def _matched(config: Config, state_dir: Path, approved: records.Plan) -> Chosen | None:
    """Match `approved`, a ticket's approved plan, against the rules.

    Returns:
        The first rule it matches, with its model; None for none, or a plan whose approved file is gone.
    """
    text = plans.approved_text(state_dir, approved)
    if text is None:
        return None
    by_operator = approved.approved_channel != plans.PLANNER
    facts = Facts(plan_metrics.measure(text).steps, approved.effort if by_operator else None)
    rule = first_match(config.runtime.worker_model_rules, facts)
    return Chosen(rule.model, rule.when.label()) if rule is not None else None


def first_match(rules: Iterable[WorkerModelRule], facts: Facts) -> WorkerModelRule | None:
    """Return the first of `rules` whose every fact `facts` holds, or None.

    Returns:
        The rule.
    """
    return next((rule for rule in rules if matches(rule.when, facts)), None)


def matches(when: WorkerModelWhen, facts: Facts) -> bool:
    """Whether a plan of `facts` holds every fact `when` names.

    An effort named matches only a plan whose effort counts: one its planner gave, on a plan the operator approved.

    Returns:
        True when it holds them all.
    """
    if when.steps_at_least is not None and facts.steps < when.steps_at_least:
        return False
    if when.steps_at_most is not None and facts.steps > when.steps_at_most:
        return False
    return when.effort is None or when.effort == facts.effort
