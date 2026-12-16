"""The API's types for each agent's model (DESIGN §13): the model each of a ticket's agents runs on, and its override.

Also the models the runtime lists, which the operator chooses from, the model config chooses for each agent and each
chore, which the settings page shows, and the choice of an agent's model it makes there. Built on `schema.Model`, as
every API type is (schema/__init__.py).
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field

from canopy.serve.schema import ConfigReload, Model

type ModelAgent = Annotated[
    Literal["worker", "planner", "reviewer"],
    Field(description="One of a ticket's agents (DESIGN §13): `worker` for its implement and resume runs."),
]


class TrialDraw(Model):
    """A ticket's draw into a workers' model trial (DESIGN §13): one of its arms, or the control the arms face."""

    arm: str | None = None
    """The arm's model, as `provider/model`, then `@variant` when it names one; None for the control, whose workers run
    on what they would without the trial."""
    until: str
    """The trial's last day, which names it, as `canopy trial report worker --until` takes it."""


class AgentModel(Model):
    """The model one of a ticket's agents runs on at its next run, and where that choice comes from (DESIGN §13)."""

    agent: ModelAgent
    """The agent: `worker` for its implement and resume runs, `planner`, or `reviewer`."""
    model: str | None = None
    """The model, as `provider/model`, then `@variant` when it names one; None for the runtime's default, when neither
    the ticket nor config sets one."""
    source: Literal["ticket", "trial", "rule", "config", "default"]
    """Where it comes from: the ticket's override, the `runtime.trials.worker` trial that drew the ticket into an arm,
    a `runtime.worker_model_rules` rule by the ticket's approved plan, `[runtime.models]` in config, or none of them,
    the runtime's default."""
    variant: str | None = None
    """The variant `model` runs at, after its last `@`, as `high` in `provider/model@high`; None for its default.

    The runtime's list names the model without it, and the variant among the model's `variants` there.
    """
    dropped_variant: str | None = None
    """Config's variant for the agent, which the ticket's override sets aside by naming none of its own, so the agent
    runs at the model's default; None otherwise."""
    rule: str | None = None
    """What chose it: for the source `rule`, the `runtime.worker_model_rules` rule, named by the facts of the approved
    plan it matches, such as `steps_at_least=3`; for `trial`, the trial, by its last day, such as `until=2026-12-31`;
    None otherwise."""
    last_served: str | None = None
    """The model that served the agent's latest run for the ticket whose session canopy has read, as `provider/model`,
    the most costly when it called several; None when none of its runs has been read.

    What served may differ from `model`: a run before the choice changed, or the runtime's default, which `model` cannot
    name.
    """
    trial: TrialDraw | None = None
    """For the workers, the ticket's draw into a `runtime.trials.worker` trial, which it keeps for its life whatever
    chooses its model now: an override set after the draw takes its runs off their arm, though the trial's report still
    counts the ticket. None for a ticket never drawn, and for the other agents."""


class ModelRequest(Model):
    """A choice of model for one of a ticket's agents, as `canopy model KEY MODEL [--agent AGENT]` makes it."""

    agent: ModelAgent = "worker"
    """The agent to choose for."""
    model: Annotated[str | None, Field(max_length=200)] = None
    """The model, as `provider/model`, one `GET /models` lists, or `provider/model@variant` at one of its variants;
    None clears the override, as `--clear` does."""


class ModelList(Model):
    """The models the runtime lists to run an agent on, as `canopy models` prints them: what the operator may choose."""

    models: list[str] = []
    """Each model, as `provider/model`, in order; none when the list could not be read."""
    variants: dict[str, list[str]] = {}
    """The variants each model lists, such as reasoning efforts, by model, each list in order; a model with none is
    left out."""
    hidden: list[str] = []
    """What `runtime.hide_models` leaves out of the menus, in order: a model as `provider/model`, which hides its
    variants too, or one variant of a model as `provider/model@variant`. Still listed, so a model chosen that is hidden
    is no less listed, and its runs no less run."""
    error: str | None = None
    """Why the list could not be read, in canopy's words; None when it was."""


type ConfigRole = Annotated[
    # Spelled out rather than `agent_models.Role`, which the schema would name as a type of its own.
    Literal["worker", "planner", "reviewer", "overseer", "chore"],
    Field(
        description="A key of `[runtime.models]` (DESIGN §13): `worker` for both workers and a task's runs, and "
        "`chore` for every chore without a `model` of its own.",
    ),
]


class ConfiguredModel(Model):
    """The model `[runtime.models]` chooses for one of canopy's agents, as its runs take it but a ticket's override."""

    agent: ConfigRole
    """The key of `[runtime.models]`, the agent it chooses for."""
    model: str | None = None
    """The model, as `provider/model`, without its variant; None when nothing sets one: the runtime's default."""
    variant: str | None = None
    """The variant it runs at, such as a reasoning effort; None for the model's default."""
    source: Literal["config", "default"]
    """Where it comes from: `[runtime.models]`, or nothing, the runtime's default."""


class ChoreModel(Model):
    """The model one chore runs on as config chooses it (DESIGN §13, §19), and where that choice comes from."""

    chore: str
    """The chore's name, its `[chores.<name>]` table."""
    model: str | None = None
    """The model, as `provider/model`, without its variant; None when config chooses none."""
    variant: str | None = None
    """The variant it runs at; None for the model's default."""
    source: Literal["chore", "config", "agent", "default"]
    """Where it comes from: the chore's own `model`, `runtime.models.chore`, the definition of an agent of the
    operator's own that its command runs, which canopy does not write and config gives no model, or nothing, the
    runtime's default."""
    agent: str | None = None
    """The agent of the operator's own its command runs, for `agent`; None otherwise, or when the command names none."""


class ConfigModels(Model):
    """The model config chooses for each of canopy's agents and each chore, and the files that set them (DESIGN §13).

    As the loop runs on it now: an edit to a file shows here once the loop reads its config again.
    """

    agents: list[ConfiguredModel]
    """Each key of `[runtime.models]`: `worker`, `planner`, `reviewer`, `overseer`, then `chore`."""
    chores: list[ChoreModel]
    """Each chore the config defines for this workspace, by name."""
    models_file: str | None
    """The file `[runtime.models]` comes from, as the files say now; None when none sets it, or one cannot be read."""
    chores_file: str | None
    """The file the `[chores.*]` tables come from, all from one, as the files say now; None when no file sets one, or
    one cannot be read."""
    user_file: str
    """The user config file, which serves every workspace."""
    private_file: str
    """The workspace's private file (M49), which serves this workspace alone."""


class ConfigModelRequest(Model):
    """A choice of model for one of canopy's agents in `[runtime.models]`, as the settings page makes it."""

    model: Annotated[str | None, Field(max_length=200)] = None
    """The model, as `provider/model`, one `GET /models` lists, or `provider/model@variant` at one of its variants;
    None drops the role's key, leaving the runtime's default."""


class ConfigModelSaved(Model):
    """What choosing an agent's model wrote, apart from what the reload it asked for did (DESIGN §13)."""

    agent: ConfiguredModel
    """The agent's model as the files say now, which the loop runs on once it has read them again."""
    changed: bool
    """Whether the private file was written; False when the files already chose that model."""
    reload: ConfigReload | None
    """What asking the loop to read its config again found; None when nothing changed or the reload was refused. A
    run already running keeps the model it started with either way."""
    reload_refused: str | None
    """Why the reload was refused, when it was: the choice stands, and takes effect at the next reload."""
