"""Each agent's model, as the operator chooses it in `[runtime.models]` and a chore's `model` (DESIGN §13, §19).

The operator alone chooses: the keys are private (TRUST_MODEL T7), and no agent, dispatch, or ticket text sets one.
canopy writes each agent's model into its definition (`canopy.core.definitions`), so a template that passes one of its
own is a config error, and what a run records is what it runs on. An agent with none set runs on the runtime's
default, as before.

A model is spelled `provider/model`, or `provider/model@variant` to run it at one of its variants, such as a reasoning
effort, as canopy names a model a session ran at a variant. A model's own id may hold an `@` (a dated id,
`claude-x@20250101`), so the variant is what follows the last `@` only when it starts with a letter, as every variant
the runtime names does: `vendor/claude-x@20250101@high` is that model at `high`.

A chore with a `model` of its own runs a copy of the chore's agent made for it, `canopy-chore-<name>`, with that
model, since one definition holds one model; every other chore runs the chore's agent, on `runtime.models.chore`. A
chore that runs the agent `canopy chore install` copied for it takes the same two, its own `model` or else
`runtime.models.chore`, which canopy writes into that copy each time the chore runs (`installed_agent`).

Before a worker run on a chosen model starts, the model is looked up in the list the runtime would look it up in,
read in the workspace root, since a repository's own runtime config could change the list; with a variant, the
model's variants too, since a runtime may drop a variant the model lacks without a word, or fail the run on it. A
model or variant the list lacks refuses the run as `model_missing`, and a list that cannot be read as
`model_list_failed`: never the runtime's default instead, since a run on a model nobody chose would read as the one
the operator chose. A list command that runs, then exits non-zero or times out, is asked again after each of
`RETRY_SECONDS`, since such a failure often passes; a model missing from a list that was read is a config problem, and
is refused at once.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal

from canopy.core import model_limits
from canopy.runtime import agents, invocation
from canopy.runtime import models as runtime_models
from canopy.runtime.agents import Model
from canopy.runtime.definitions import AGENTS_SUBDIR, MODEL_RE, VARIANT_RE

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Iterable, Mapping, Sequence

    from canopy.core.config import Chore, Config
    from canopy.infra import procs
    from canopy.runtime.implementation import Version
    from canopy.runtime.report import ModelList

#: A key of `[runtime.models]`: the role of canopy's it chooses a model for.
type Role = Literal["worker", "planner", "reviewer", "overseer", "chore"]
#: Each key of `[runtime.models]`, the role it chooses a model for, and the agents that role is, by the names the
#: runtime runs them by: a worker is the public or the private one, and a task's run is the private one; an
#: exploration's round is a chore's run, on an agent of its own.
AGENTS: Final[Mapping[Role, tuple[str, ...]]] = {
    "worker": (agents.WORKER, agents.PRIVATE_WORKER),
    "planner": (agents.PLANNER,),
    "reviewer": (agents.REVIEWER,),
    "overseer": (agents.OVERSEER,),
    "chore": (agents.CHORE, agents.EXPLORATION),
}
#: The directory of a workspace's state directory that holds each installed chore's runtime config directory, by the
#: chore's name, with the agent `canopy chore install` copied for it (DESIGN §19).
CHORE_AGENTS_DIR: Final = "chore-agents"
#: The guard and attention reason of a run whose model, or the variant of it, the runtime does not list.
MISSING: Final = "model_missing"
#: The guard and attention reason of a run whose model could not be looked up, the list not read.
LIST_FAILED: Final = "model_list_failed"
#: Where config's choice of an agent's model comes from: `[runtime.models]` (`config`), a chore's own `model`
#: (`chore`), the definition of an agent of the operator's own that a chore runs, which canopy does not write
#: (`agent`), or nothing, the runtime's default (`default`).
type Source = Literal["config", "chore", "agent", "default"]
#: How many seconds `check` waits before each further ask of a list it could not read: a list command that exits
#: non-zero or times out has done so for a cause that passes (a slow provider, an auth refresh), and the next ask
#: often reads it, so one such failure neither refuses a run nor skips a tick. As many asks as waits, after the first.
RETRY_SECONDS: Final[Sequence[float]] = (5.0, 15.0)
#: The last part of a router's id, as most providers that have one name it, `github-copilot/auto` among them.
ROUTER_ID: Final = "auto"
#: The most variants a refusal names of those the model lists.
_MAX_NAMED: Final = 8


@dataclass(frozen=True)
class Chosen:
    """The model config chooses for one of canopy's agents, or for one chore, and where that choice comes from."""

    #: The model and its variant; None when config chooses none, for the runtime's default or the agent's own.
    model: Model | None
    source: Source
    #: The agent a chore runs when it is one of the operator's own (`agent`); None otherwise, or when its command
    #: names none.
    agent: str | None = None


class ModelError(Exception):
    """A run's model cannot be used: `guard` is `MISSING` or `LIST_FAILED`, and the message says why, naming it.

    `stderr` is the end of what the runtime printed on stderr the last time its list failed, its own words and
    untrusted, kept apart from `reason`, which is canopy's; empty when it printed none, or the list was read.
    """

    def __init__(self, guard: str, reason: str, *, stderr: str = "") -> None:
        """Name the guard and say why, with what the runtime printed on stderr."""
        super().__init__(reason)
        self.guard = guard
        self.reason = reason
        self.stderr = stderr


def parse(value: str) -> Model:
    """Return `value`, a model as config spells it, as the model and its variant.

    Returns:
        The model, with the variant after its last `@` when that starts with a letter, else with none.
    """
    head, at, tail = value.rpartition("@")
    if at and head and VARIANT_RE.fullmatch(tail):
        return Model(head, tail)
    return Model(value)


def is_router(model: str, routers: Iterable[str]) -> bool:
    """Whether `model`, as config spells one, is a router (DESIGN §13): a name a provider serves by picking a model.

    `routers` is `runtime.routers`. As the web UI tells one: by its id, at any variant.

    Returns:
        True when the last part of its id is `ROUTER_ID`, or `routers` names it, at any variant.
    """
    found = parse(model).id
    return found.rpartition("/")[2] == ROUTER_ID or any(parse(router).id == found for router in routers)


def by_agent(models: Mapping[str, str], chores: Mapping[str, str] | None = None) -> dict[str, Model]:
    """Return `runtime.models` by the name of each agent it chooses for, for the runtime to write into its definitions.

    `chores` is each chore's own `model`, by the chore's name, which its own copy of the chore's agent takes.

    Returns:
        Each agent with a model, by its name: both workers for `worker`, the chores' and an exploration's round's for
        `chore`, and each chore's copy for its chore.
    """
    found = {agent: parse(models[role]) for role, names in AGENTS.items() if role in models for agent in names}
    found.update({agents.chore_agent(chore): parse(model) for chore, model in (chores or {}).items()})
    return found


def of_template(models: Mapping[str, str], template: str) -> Model | None:
    """Return the model a run of `template` asks for: the one config chooses for the agent the template runs.

    Returns:
        The model, or None when config chooses none for it, or the template runs no agent of canopy's, whose model is
        the runtime's choice.
    """
    agent = invocation.agent_of(template)
    return by_agent(models).get(agent) if agent is not None else None


def chore_template(template: str, chore: str, model: str | None) -> str:
    """Return the template chore `chore` runs: `template`, on the chore's own copy of its agent when it has a `model`.

    Config holds a chore with a model to a template that runs the chore's agent, so the copy is that agent but for its
    model.

    Returns:
        `template`, running `canopy-chore-<chore>` when `model` is set, else as it is.
    """
    return template if model is None else invocation.with_agent(template, agents.chore_agent(chore))


def installed_agent(cmd: str | None) -> Path | None:
    """Return the definition of the agent `canopy chore install` copied for the chore `cmd` runs, or None.

    Such a command points the runtime at a config directory of the chore's own under `CHORE_AGENTS_DIR`, and runs an
    agent there that is not canopy's. canopy writes that definition, so it writes the chore's model into it, where an
    agent of the operator's own, in their runtime config, chooses its model itself. Nothing is read: the file may be
    gone.

    Returns:
        The path of the agent's definition in that directory, as the command spells the directory.
    """
    if cmd is None:
        return None
    directory = invocation.config_dir_of(cmd)
    agent = invocation.agent_of(cmd)
    if directory is None or agent is None or agent == agents.CHORE:
        return None
    path = Path(directory)
    return path / AGENTS_SUBDIR / f"{agent}.md" if path.parent.name == CHORE_AGENTS_DIR else None


def chores(config: Config) -> dict[str, str]:
    """Return each chore's own `model`, by the chore's name, for the chores that run a copy of the chore's agent on it.

    A chore that runs the agent installed with it has its model written into that agent, and takes no copy.

    Returns:
        The models, as config spells them.
    """
    return {
        name: chore.model
        for name, chore in config.chores.items()
        if chore.model is not None and installed_agent(chore.cmd) is None
    }


def configured(config: Config) -> dict[Role, Chosen]:
    """Return the model `[runtime.models]` chooses for each role it may name, as a run takes it but a ticket's override.

    Returns:
        Each role in `AGENTS`' order, with its model and `config`, or with none and `default`.
    """
    return {role: _chosen(config.runtime.models.get(role)) for role in AGENTS}


def of_chore(config: Config, chore: Chore) -> Chosen:
    """Return the model `chore` runs on as `config` chooses it.

    Its own `model` on its own copy of the chore's agent, else `runtime.models.chore` on that agent; a chore that
    runs the agent installed with it (`installed_agent`) takes the same, written into that agent. A chore whose
    command, its `cmd` or `runtime.chore_cmd`, runs an agent of the operator's own takes neither, as config refuses a
    `model` for it: that agent's definition chooses, which canopy does not write.

    Returns:
        The model and where it comes from, naming the operator's agent for `agent`.
    """
    agent = invocation.agent_of(chore.cmd if chore.cmd is not None else config.runtime.chore_cmd)
    if agent != agents.CHORE and installed_agent(chore.cmd) is None:
        return Chosen(None, "agent", agent)
    if chore.model is not None:
        return Chosen(parse(chore.model), "chore")
    return _chosen(config.runtime.models.get("chore"))


def _chosen(value: str | None) -> Chosen:
    return Chosen(parse(value), "config") if value is not None else Chosen(None, "default")


def of_run(config: Config, template: str, model: str | None) -> dict[str, Model]:
    """Return each agent's model by its name for a run of `template` recorded as asking for `model`.

    That is `config`'s, but for the agent the template runs, which gets `model`, or none for None: a run renders the
    model it recorded, which a ticket's override may have chosen in place of config's, so what is recorded is what runs
    (DESIGN §13).

    Returns:
        Each agent with a model, by its name, for the runtime to write into the run's definitions.
    """
    found = by_agent(config.runtime.models, chores(config))
    agent = invocation.agent_of(template)
    if agent is None:
        return found
    found.pop(agent, None)
    return found | ({agent: parse(model)} if model is not None else {})


def check(
    runner: procs.Runner,
    root: Path,
    model: Model,
    *,
    version: Version,
    chosen: str = "in runtime.models",
    conn: sqlite3.Connection | None = None,
) -> None:
    """Refuse `model` unless the runtime, started in the workspace root `root`, lists it, and its variant if it has one.

    The runtime is the one `version` runs.

    `chosen` says where the model was chosen, to name it in a refusal: in `runtime.models`, or by a ticket's override.
    With `conn`, the journal, the window of each model the list gives one for is kept there (`model_limits`), so the
    run records the one its model was listed with.

    A list whose command exits non-zero or times out is asked for again after each of `RETRY_SECONDS`, until one is
    read or one fails otherwise; a model or variant missing from a list that was read is refused at once.
    Its callers hold the dispatch lock or the tick's, never a journal transaction, so a list that keeps failing holds
    up other starts, or the next tick, for as long as its asks and waits take.

    Raises:
        ModelError: (`MISSING`) the runtime does not list the model or its variant, or (`LIST_FAILED`) its list could
            not be read, the refusal naming how many times it was asked and how long each took, with the end of
            what the runtime last printed on stderr.
    """
    found, took = _listed(runner, root, model, version=version)
    if found.error is not None:
        tried = "" if len(took) == 1 else f", the last of {len(took)} attempts, which took {_seconds(took)} seconds"
        raise ModelError(
            LIST_FAILED,
            f"could not look up the model {model.name} chosen {chosen}: {found.error}{tried}. Nothing ran on another "
            "model; the work resumes once the list can be read",
            stderr=found.stderr,
        )
    if conn is not None:
        model_limits.keep(conn, found)
    if model.id not in found.models:
        raise ModelError(
            MISSING,
            f"{invocation.NAME} does not list the model {model.id} chosen {chosen}, so a run on it would fail "
            "before its first call; nothing ran on another model. Choose a model it lists, or set up its provider",
        )
    if model.variant is not None and model.variant not in found.variants.get(model.id, ()):
        raise ModelError(
            MISSING,
            f"{invocation.NAME} lists the model {model.id} chosen {chosen} but not its variant "
            f"{model.variant} ({variants_listed(found, model.id)}); nothing ran. Choose a variant it lists",
        )


def _listed(runner: procs.Runner, root: Path, model: Model, *, version: Version) -> tuple[ModelList, list[float]]:
    """Ask the runtime for its list, again after each of `RETRY_SECONDS` while it fails in a way that may pass.

    Returns:
        The last list asked for, read or not, and how many seconds each ask took, in order.
    """
    waits = iter(RETRY_SECONDS)
    took: list[float] = []
    while True:
        started = time.monotonic()
        found = runtime_models.listed(
            runner,
            version=version,
            cwd=root,
            variants=model.variant is not None,
            wanted=model.id,
        )
        took.append(time.monotonic() - started)
        wait = next(waits, None) if found.error is not None and found.transient else None
        if wait is None:
            return found, took
        time.sleep(wait)


def _seconds(took: Sequence[float]) -> str:
    """Say how long each of two or more asks took, in whole seconds: `51, 38 and 40`.

    Returns:
        The seconds, joined as a list in words.
    """
    *first, last = (f"{round(t)}" for t in took)
    return f"{', '.join(first)} and {last}"


def variants_listed(found: ModelList, model: str) -> str:
    """Say which variants `found` lists for `model`, for a refusal of one it does not, naming a few at most.

    Returns:
        The words, such as `it lists high, max`, or `it lists none for it`.
    """
    listed = sorted(found.variants.get(model, ()))
    some = ", ".join(listed[:_MAX_NAMED]) + (", ..." if len(listed) > _MAX_NAMED else "")
    return f"it lists {some}" if listed else "it lists none for it"


def hidden(found: ModelList, patterns: Iterable[str]) -> frozenset[str]:
    """Which of the models and variants `found` lists `runtime.hide_models`' `patterns` hide from what canopy shows.

    Each pattern is a shell glob, matched case-sensitively against each model's `provider/model` and each of its
    variants' `provider/model@variant`: `github-copilot/*` hides a provider's models, `*@xhigh` one variant of each.
    A model hidden takes its variants with it. Hiding only narrows what is shown: a run's model is still checked
    against the whole list, so config or a ticket may name a hidden one.

    Returns:
        The ids hidden: a model's as `provider/model`, and a variant of a model that is shown as
        `provider/model@variant`.
    """
    globs = tuple(patterns)
    if not globs:
        return frozenset()
    out: set[str] = set()
    for model in found.models:
        if any(fnmatchcase(model, g) for g in globs):
            out.add(model)
            continue
        out.update(
            f"{model}@{v}" for v in found.variants.get(model, ()) if any(fnmatchcase(f"{model}@{v}", g) for g in globs)
        )
    return frozenset(out)


def check_role(role: str) -> str:
    """Return `role` if `runtime.models` may name it.

    Raises:
        ValueError: it names no agent of canopy's.
    """
    if role in AGENTS:
        return role
    raise ValueError(f"{role!r} is not an agent runtime.models chooses for; name {', '.join(AGENTS)}")


def check_model(value: str) -> str:
    """Return `value` if canopy renders it into a definition: `provider/model`, then `@variant` if it has one.

    Raises:
        ValueError: it is not a model as the runtime names one.
    """
    if not MODEL_RE.fullmatch(parse(value).id):
        raise ValueError(
            f"{value!r} must be a model as {invocation.NAME} names it, provider/model, or provider/model@variant",
        )
    return value
