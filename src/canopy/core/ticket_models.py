"""The model each of a ticket's agents runs on (DESIGN §13, Each agent's model), and the operator's override of it.

An agent's next run for a ticket runs on the ticket's override for that agent, else, for its workers, the arm of a
`runtime.trials.worker` trial that drew the ticket (`trials`), else the model a `runtime.worker_model_rules` rule
chose by the ticket's approved plan (`worker_rules`), else the agent's model in `[runtime.models]`, else the runtime's
default. The override is the operator's alone (TRUST_MODEL T1): `choose`, which
`canopy model` and the ticket's page both call, refuses inside one of canopy's ticks or runs, and refuses a model the
runtime does not list, or a variant the model does not. It is a `ticket_overrides` row of kind `model`, spelled as
config spells a model, `provider/model` or `provider/model@variant`, which may be set before canopy has seen the
ticket and outlasts `canopy forget`, and covers every run of its agent for the ticket until it is cleared, so the
ticket stays on the model it names. It takes the place of config's whole model, its variant too: one naming none
runs at the model's default. The overseer and chores work on no one ticket, so only their default reaches them.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Literal, LiteralString

from canopy.core import agent_models, conversation, db, records, sql, trials, worker_rules
from canopy.core.vocab import OverrideKind, RunKind
from canopy.runtime import invocation

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Callable
    from pathlib import Path

    from canopy.core.config import Config
    from canopy.runtime.report import ModelList

#: One of a ticket's agents, each a key of `[runtime.models]`: `worker` covers the public and the private worker.
type Agent = Literal["worker", "planner", "reviewer"]
#: Every agent of a ticket's, in the order `canopy model KEY` lists them.
AGENTS: Final[tuple[Agent, ...]] = ("worker", "planner", "reviewer")
#: The guard of an override naming a model the runtime does not list, or a variant the model does not: it is refused
#: when set, as at a run's start.
UNKNOWN: Final = "unknown_model"
#: Where an agent's next model comes from: the ticket's override, the trial that drew it, a
#: `runtime.worker_model_rules` rule, `[runtime.models]`, or none of them, the runtime's default.
type Source = Literal["ticket", "trial", "rule", "config", "default"]


@dataclass(frozen=True)
class Next:
    """The model one of a ticket's agents runs on at its next run, and where that choice comes from (DESIGN §13)."""

    agent: Agent
    #: As `provider/model`, or `provider/model@variant`; None for the runtime's default, when neither the ticket nor
    #: config chooses one.
    model: str | None
    source: Source
    #: Config's variant for the agent, which the ticket's override sets aside by naming none of its own, so the agent
    #: runs at the model's default; None otherwise.
    dropped_variant: str | None = None
    #: What chose it: for `rule`, the `runtime.worker_model_rules` rule, named by what it matches; for `trial`, the
    #: trial, named by its `until`, such as `until=2026-12-31`; None otherwise.
    rule: str | None = None
    #: For the workers, the ticket's draw into a `runtime.trials.worker` trial, its arm or the control, which it keeps
    #: for its life whatever chooses its model now; None for a ticket never drawn, and for the other agents.
    trial: trials.Drawn | None = None


def agent_of(kind: str) -> Agent:
    """Return the agent a worker run of `kind` is, for its model: `planner` for a plan or feedback plan, else `worker`.

    Returns:
        The agent.
    """
    return "planner" if kind in (RunKind.PLAN, RunKind.FEEDBACK_PLAN) else "worker"


def override(conn: sqlite3.Connection, ticket: str, agent: Agent) -> str | None:
    """Return the model the operator chose for `ticket`'s `agent`, or None when they chose none."""
    found = (
        records.select(records.TicketOverride)
        .where("ticket_key = ? AND agent = ? AND kind = ?", ticket, agent, OverrideKind.MODEL)
        .one(conn)
    )
    return found.value if found is not None else None


def models_for(conn: sqlite3.Connection, config: Config, ticket: str, agent: Agent) -> dict[str, str]:
    """Return `[runtime.models]` with `ticket`'s override for `agent`, if it has one, in the place of config's whole.

    Returns:
        Each agent's model by its key of `[runtime.models]`, as a run of `agent` for `ticket` takes them.
    """
    models = dict(config.runtime.models)
    chosen = override(conn, ticket, agent)
    if chosen is not None:
        models[agent] = chosen
    return models


def next_for(conn: sqlite3.Connection, config: Config, ticket: str, state_dir: Path) -> list[Next]:
    """Return the model each of `ticket`'s agents runs on at its next run, in `AGENTS`' order.

    The workers' next run is taken to be an implement, which a rule chooses for if no implement of the ticket's approved
    plan has yet; once one has, its resumes keep what it recorded (`worker_rules`). A trial's arm is shown once the
    ticket is drawn, at that implement, never before: the draw is at random (`trials`).

    Returns:
        A `Next` per agent: its model, and whether the ticket's override, a trial, a rule, `[runtime.models]`, or none
        of them chose it.
    """
    found: list[Next] = []
    for agent in AGENTS:
        mine = override(conn, ticket, agent)
        configured = config.runtime.models.get(agent)
        drawn = trials.drawn(conn, ticket) if agent == "worker" else None
        ruled = worker_rules.for_run(conn, config, state_dir, ticket, RunKind.IMPLEMENT) if agent == "worker" else None
        if mine is not None:
            dropped = _variant(configured) if _variant(mine) is None else None
            found.append(Next(agent, mine, "ticket", dropped, trial=drawn))
        elif drawn is not None and drawn.arm is not None:
            found.append(Next(agent, drawn.arm, "trial", rule=f"until={drawn.until}", trial=drawn))
        elif ruled is not None:
            found.append(Next(agent, ruled.model, "rule", rule=ruled.rule, trial=drawn))
        elif configured is not None:
            found.append(Next(agent, configured, "config", trial=drawn))
        else:
            found.append(Next(agent, None, "default", trial=drawn))
    return found


def _variant(model: str | None) -> str | None:
    return agent_models.parse(model).variant if model is not None else None


def last_served(conn: sqlite3.Connection, ticket: str) -> dict[Agent, str]:
    """Return the model that served each of `ticket`'s agents at its latest run whose session canopy has read.

    A run's most costly model names it, as its page lists that first (`run_models.of_run`). A run not read yet, or whose
    read found no model call, is passed over for the one before it.

    Returns:
        Each agent's model, as `provider/model`, by the agent; one none of whose runs has been read is not among them.
    """
    served: LiteralString = "run_models m ON m.run_table = ? AND m.run_id = r.id"
    latest_first: LiteralString = "r.started_at DESC, r.id DESC, m.cost_usd DESC, m.model"
    workers = (
        records.view(_Served, "r.kind, m.model")
        .from_("runs r")
        .join(served, "runs")
        .where("r.ticket_key = ?", ticket)
        .order_by(latest_first)
    )
    found: dict[Agent, str] = {}
    for served_run in workers.all(conn):
        found.setdefault(agent_of(served_run.kind), served_run.model)
    reviews = (
        sql.select("m.model")
        .from_("review_runs r")
        .join(served, "review_runs")
        .where("r.ticket_key = ?", ticket)
        .order_by(latest_first)
        .limit(1)
    )
    reviewer = records.fetch_value(conn, str, reviews)
    if reviewer is not None:
        found["reviewer"] = reviewer
    return found


@dataclass(frozen=True)
class _Served(records.View):
    """A model that served one of a ticket's worker runs, with the run's kind."""

    kind: str
    model: str


def choose(
    conn: sqlite3.Connection,
    config: Config,
    ticket: str,
    agent: Agent,
    model: str | None,
    *,
    listing: Callable[[bool], ModelList],
    channel: str,
    state_dir: Path,
) -> Next:
    """Set `ticket`'s override for `agent` to `model`, or clear it with None (DESIGN §13). Operator only.

    It may be set before canopy has seen the ticket, and covers every run of that agent for the ticket until cleared.
    `listing` reads the models the runtime lists, with their variants when it is passed True, only once the operator
    check has passed: the model must be one of them, and its variant, if it names one, one of the model's, as they
    must again when each run starts.

    Returns:
        The model the agent's next run for the ticket runs on now, and where it comes from.

    Raises:
        Refused: `inside_run` inside one of canopy's own ticks or runs, `model_list_failed` when the runtime's list
            cannot be read, or `unknown_model` for a model it does not list, or a variant the model does not.
    """
    conversation.check_operator()
    if model is not None:
        check(model, listing(agent_models.parse(model).variant is not None))
    where = "ticket_key = ? AND agent = ? AND kind = ?"
    with db.transaction(conn):
        records.delete(records.TicketOverride).where(where, ticket, agent, OverrideKind.MODEL).run(conn)
        if model is not None:
            records.insert(
                records.TicketOverride,
                ticket_key=ticket,
                agent=agent,
                kind=OverrideKind.MODEL,
                value=model,
                channel=channel,
                set_at=db.now(),
            ).run(conn)
    return next(n for n in next_for(conn, config, ticket, state_dir) if n.agent == agent)


def check(model: str, listed: ModelList) -> None:
    """Refuse a model the operator is choosing that the runtime does not list, or a variant of it the model lacks.

    `listed` holds the variants when `model` names one. Refused when set, as again when a run starts.

    Raises:
        Refused: `unknown_model` for a model the runtime does not list, or a variant the model does not, or
            `model_list_failed` when the list could not be read.
    """
    named = agent_models.parse(model)
    if listed.error is not None:
        raise conversation.Refused(
            agent_models.LIST_FAILED,
            f"could not read the models {invocation.NAME} lists, to look {model} up: {listed.error}",
        )
    if named.id not in listed.models:
        raise conversation.Refused(
            UNKNOWN,
            f"{invocation.NAME} does not list the model {named.id}: name one `canopy models` lists, or set up its "
            "provider",
        )
    if named.variant is not None and named.variant not in listed.variants.get(named.id, ()):
        raise conversation.Refused(
            UNKNOWN,
            f"{invocation.NAME} lists the model {named.id} but not its variant {named.variant} "
            f"({agent_models.variants_listed(listed, named.id)}): name one it lists, or the model alone",
        )
