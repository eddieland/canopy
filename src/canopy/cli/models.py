"""`canopy models`, the models the runtime lists, and `canopy model`, a ticket's choice of one for an agent (§13)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

import click

from canopy.cli.common import CliError, open_context
from canopy.core import agent_models, chore_view, conversation, ticket_models
from canopy.infra import logs
from canopy.runtime import invocation
from canopy.runtime import models as runtime_models

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from collections.abc import Set as AbstractSet

    from canopy.runtime.agents import Model
    from canopy.runtime.report import ModelList

CLI: Final = "cli"
#: How `canopy model KEY` names where each agent's model comes from.
SOURCES: Final[dict[ticket_models.Source, str]] = {
    "ticket": "this ticket's override",
    "trial": "runtime.trials.worker",
    "rule": "runtime.worker_model_rules",
    "config": "[runtime.models]",
    "default": "nothing sets one",
}


@click.command("model")
@click.argument("key", metavar="KEY")
@click.argument("model", metavar="[MODEL]", required=False)
@click.option(
    "--agent",
    type=click.Choice(ticket_models.AGENTS),
    help="The agent to choose for: its planner or its reviewer. The ticket's workers without it.",
)
@click.option("--clear", is_flag=True, help="Clear the override: the agent's runs take [runtime.models]' again.")
@click.pass_context
def cmd_model(
    click_ctx: click.Context,
    key: str,
    model: str | None,
    agent: ticket_models.Agent | None,
    *,
    clear: bool,
) -> int:
    """Choose the model MODEL for the ticket KEY's workers, or with --agent its planner or reviewer.

    It covers every run of that agent for the ticket, from its next, until you clear it with --clear, and may be set
    before canopy has seen the ticket; `canopy forget` keeps it. MODEL is `provider/model`, one `canopy models` lists,
    or `provider/model@variant` to run it at one of its variants, such as a reasoning effort; one naming no variant
    runs at the model's default, whatever variant [runtime.models] gives the agent. A run whose model or variant is no
    longer listed by then is refused, never run on another. Without MODEL or --clear, prints each agent's next model
    and where it comes from. Only from your shell or the web UI: never inside one of canopy's runs. The overseer and
    chores take only their model in [runtime.models].
    """
    try:
        ref = conversation.parse_ref(key)
        conversation.check_verb(ref, "model")
    except conversation.Refused as r:
        raise CliError(f"model refused ({r.guard}): {r.reason}") from None
    if model is not None and clear:
        raise click.UsageError("give MODEL or --clear, not both")
    ctx = open_context(click_ctx)
    if model is None and not clear:
        found = ticket_models.next_for(ctx.conn, ctx.config, ref.id, ctx.state_dir)
        for line in show(ref.id, [n for n in found if agent is None or n.agent == agent]):
            click.echo(line)
        return 0
    chosen_for: ticket_models.Agent = agent or "worker"
    try:
        now = ticket_models.choose(
            ctx.conn,
            ctx.config,
            ref.id,
            chosen_for,
            model,
            listing=lambda variants: runtime_models.listed(
                ctx.runner,
                version=ctx.config.runtime.version,
                cwd=ctx.workspace.root,
                variants=variants,
            ),
            channel=CLI,
            state_dir=ctx.state_dir,
        )
    except conversation.Refused as r:
        raise CliError(f"model refused ({r.guard}): {r.reason}") from None
    logs.for_tick(None).info(
        "model chosen" if model is not None else "model cleared",
        extra={"ticket": ref.id, "agent": chosen_for, "model": model, "channel": CLI},
    )
    click.echo(said(ref.id, now))
    return 0


@click.command("models")
@click.option("--all", "show_all", is_flag=True, help="Show the models and variants runtime.hide_models hides too.")
@click.pass_context
def cmd_models(click_ctx: click.Context, *, show_all: bool) -> int:
    """List the models the runtime can run an agent on, read from it now in the workspace root.

    Each line names the agents [runtime.models] chooses it for, and the chores of this workspace whose own model it
    is. The list is the runtime's own, from its cache or the catalog built into it: a model on it can still fail when
    called. What runtime.hide_models matches is left out unless --all, and still checked against. Exits 1 when the list
    cannot be read, or an agent's model in [runtime.models] or a chore's own model is not on it, or its variant is not
    one the model lists, since those runs are refused until it is.
    """
    ctx = open_context(click_ctx)
    listed = runtime_models.listed(
        ctx.runner,
        version=ctx.config.runtime.version,
        cwd=ctx.workspace.root,
        variants=True,
    )
    hidden = frozenset[str]() if show_all else agent_models.hidden(listed, ctx.config.runtime.hide_models)
    # A chore's own model, as its runs take it: one that runs an agent of the operator's own takes none of canopy's.
    chores = {
        name: chore.model
        for name, chore in chore_view.defined(ctx.config, ctx.workspace).items()
        if chore.model is not None and agent_models.of_chore(ctx.config, chore).source == "chore"
    }
    lines, refused = render(listed, ctx.config.runtime.models, hidden, chores)
    for line in lines:
        click.echo(line)
    return int(refused)


def named(model: str | None) -> str:
    """A model as `canopy model` names it: its id, or for None the runtime's default.

    Returns:
        The words.
    """
    return model if model is not None else f"{invocation.NAME}'s default"


def said(key: str, now: ticket_models.Next) -> str:
    """What choosing or clearing ticket `key`'s model did, as `canopy model` confirms it.

    Returns:
        The line, without its end: the agent's model now and where it comes from, and config's variant when the
        override sets it aside.
    """
    dropped = (
        f" (config's variant `{now.dropped_variant}` no longer applies)" if now.dropped_variant is not None else ""
    )
    return f"{key}'s {now.agent} runs use {named(now.model)} from their next run: {source(now)}{dropped}."


def show(key: str, found: Sequence[ticket_models.Next]) -> list[str]:
    """Each agent's next model for ticket `key`, as `canopy model KEY` prints it.

    Returns:
        The lines, without line ends: a heading, then a line per agent.
    """
    lines = [f"{key}'s models, from each agent's next run:"]
    lines.extend(f"  {n.agent:<8}  {named(n.model)}  ({source(n)})" for n in found)
    return lines


def source(found: ticket_models.Next) -> str:
    """Where an agent's next model comes from, as `canopy model` names it: a rule or a trial by what names it.

    Returns:
        The words.
    """
    return f"{SOURCES[found.source]}: {found.rule}" if found.rule is not None else SOURCES[found.source]


def render(
    listed: ModelList,
    models: Mapping[str, str],
    hidden: AbstractSet[str] = frozenset(),
    chores: Mapping[str, str] | None = None,
) -> tuple[list[str], bool]:
    """The models as `canopy models` prints them, and whether an agent's or a chore's runs would be refused their model.

    A model in `models`, `runtime.models`, or in `chores`, each chore's own `model` by the chore's name, may name a
    variant, `provider/model@variant`, as dispatch reads it (`agent_models.parse`): it is listed when its model is, and
    its variant is one `listed` gives the model. `hidden`, as `agent_models.hidden` gives it, is left out of the lines
    but not of that check.

    Returns:
        The lines, without line ends: a line per model not hidden, with its variants not hidden and the agents and
        chores given it, then one per model `models` or `chores` names that is not listed, or whose variant is not; and
        True when the list could not be read or such a model is named.
    """
    if listed.error is not None:
        return [f"could not read the models {invocation.NAME} lists ({agent_models.LIST_FAILED}): {listed.error}"], True
    count = len(listed.models)
    lines = [f"{invocation.NAME} lists {count} {_plural(count, 'model')}{_hiding(listed, hidden)}:"]
    chosen = {role: agent_models.parse(value) for role, value in models.items()}
    owned = {name: agent_models.parse(value) for name, value in (chores or {}).items()}
    for model in sorted(listed.models - hidden):
        line = f"  {model}"
        if variants := sorted(v for v in listed.variants.get(model, ()) if f"{model}@{v}" not in hidden):
            line += f"  variants: {', '.join(variants)}"
        roles = [_given(role, m) for role, m in chosen.items() if m.id == model]
        names = [_given(name, m) for name, m in owned.items() if m.id == model]
        given = [f"{what}: {', '.join(who)}" for what, who in (("runtime.models", roles), ("chores", names)) if who]
        lines.append(f"{line}  ({'; '.join(given)})" if given else line)
    keyed = [
        *((f"runtime.models.{role}", m) for role, m in chosen.items()),
        *((f"chores.{name}.model", m) for name, m in owned.items()),
    ]
    refusals = [refused for key, m in keyed if (refused := _refusal(listed, key, m)) is not None]
    return lines + refusals, bool(refusals)


def _refusal(listed: ModelList, key: str, model: Model) -> str | None:
    """Say why the runs whose model the config key `key` names, `model`, would be refused it, if they would.

    Returns:
        The line, without its end; None when `listed` lists the model, and its variant if it names one.
    """
    if model.id not in listed.models:
        return (
            f"{key} names {model.name}, which {invocation.NAME} does not list: its runs refuse "
            f"({agent_models.MISSING})."
        )
    if model.variant is not None and model.variant not in listed.variants.get(model.id, ()):
        return (
            f"{key} names {model.name}, whose variant {model.variant} {invocation.NAME} does not list "
            f"({agent_models.variants_listed(listed, model.id)}): its runs refuse ({agent_models.MISSING})."
        )
    return None


def _given(role: str, model: Model) -> str:
    """Name `role`, an agent's or a chore's, as a model's line lists those given it: with the variant, if any.

    Returns:
        The words, such as `reviewer` or `reviewer@xhigh`.
    """
    return role if model.variant is None else f"{role}@{model.variant}"


def _hiding(listed: ModelList, hidden: AbstractSet[str]) -> str:
    """Say what `runtime.hide_models` leaves out of the list, for its heading.

    Returns:
        The words, starting with their separator, or nothing when it hides none.
    """
    models = len(hidden & listed.models)
    counts = [f"{n} {_plural(n, what)}" for n, what in ((models, "model"), (len(hidden) - models, "variant")) if n]
    return f"; runtime.hide_models hides {' and '.join(counts)} (--all shows them)" if counts else ""


def _plural(count: int, word: str) -> str:
    """Return `word` as `count` of it reads: plural unless one.

    Returns:
        The word.
    """
    return word if count == 1 else f"{word}s"
