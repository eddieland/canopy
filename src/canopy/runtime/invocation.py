"""How a command template starts one of the runtime's agents (DESIGN §12, §13).

canopy's templates are the operator's to change, so this holds only what canopy writes into one: the default for each
agent, and how a template points the runtime at canopy's definitions rather than the repository's (D040). Without
that, the runtime looks for canopy's agent in the repository and, not finding it, runs an agent that allows everything.
It also says whether a template chooses a model of its own, or has the runtime approve what an agent's rules would ask
about, both of which config refuses, and runs a template on another of canopy's agents, as a chore with a model of its
own is run (DESIGN §13), and continues a run's session, to ask it once more for the result it ended without.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from canopy.runtime.implementation import one, pick, two

if TYPE_CHECKING:
    from collections.abc import Sequence

    from canopy.runtime.implementation import Version

# Both versions take a template alike but for its default, so what else is said of one is the first's.
_shared = one.invocation

#: The runtime, as messages to the operator name it.
NAME: Final = _shared.NAME


def default_template(agent: str, *, version: Version, definitions_dir: str, title: str) -> str:
    """The default template that runs `agent` on the runtime `version` runs, from config's placeholders.

    The placeholders are those for the definitions and the title.

    Returns:
        A template that points the runtime at `definitions_dir`, and runs `agent` with the events canopy reads and
        `title` as the session's title. It places no prompt, so canopy writes the prompt on its stdin (D023).
    """
    return pick(version, one.invocation, two.invocation).default_template(
        agent,
        definitions_dir=definitions_dir,
        title=title,
    )


def continuing(session_id: str, *, version: Version) -> list[str]:
    """The words that, after a command that runs an agent on the runtime `version` runs, continue its session.

    So the command sends its message to session `session_id`, with what that session has done so far, rather than start
    a new one.

    Returns:
        The words, for the end of the command, as a suffix's are.
    """
    return pick(version, one.invocation, two.invocation).continuing(session_id)


def with_config_dir(directory: str, command: str) -> str:
    """`command` with the runtime pointed at `directory`, a word already quoted for the shell, for its config.

    Returns:
        `command`, run with the runtime's config directory set.
    """
    return _shared.with_config_dir(directory, command)


def config_dir_of(command: str) -> str | None:
    """Return the directory `command` points the runtime at for its config, as `with_config_dir` writes it, or None.

    Returns:
        The directory as the command spells it, a placeholder of canopy's included; None when it sets none.
    """
    return _shared.config_dir_of(command)


def on_private_server(command: str, *, version: Version) -> str:
    """Return `command`, run by the runtime `version` runs, with its agent's run in the command's own process.

    Where the runtime shares one service between commands, a run handed to it has that service's config and
    environment, not the command's: neither the config directory the command points at nor a sandbox wrapping it
    reaches the run. The default templates already run apart from it.

    Returns:
        `command` with whatever the runtime needs to run it apart, or as it is when it needs nothing.
    """
    return pick(version, one.invocation, two.invocation).on_private_server(command)


def agent_of(command: str) -> str | None:
    """Return the agent `command` runs, or None when it names none a path component could hold."""
    return _shared.agent_of(command)


def with_agent(command: str, agent: str) -> str:
    """Return `command` running `agent` in place of the one it names, as a chore with a model of its own runs its copy.

    Returns:
        `command` with the agent replaced, or as it is when it names none.
    """
    return _shared.with_agent(command, agent)


def agents_named(command: str) -> int:
    """Return how many times `command` names an agent to run, where `with_agent` replaces the first alone."""
    return _shared.agents_named(command)


def model_option(words: Sequence[str], *, run_args: bool = False) -> str | None:
    """Return the first of `words`, a command's, that passes the runtime a model or a variant, or None when none does.

    canopy writes each agent's model, and its variant, into its definition, and either passed on the command line would
    beat it unseen (DESIGN §13). With `run_args`, every word is read as an argument of the agent's run, as a suffix's
    are.
    """
    return _shared.model_option(words, run_args=run_args)


def approve_option(words: Sequence[str]) -> str | None:
    """Return the first of `words`, a command's, that has the runtime approve what an agent's rules would ask about.

    canopy's rules deny and never ask, and count on a run refusing whatever the runtime's own defaults or the
    operator's config leave at `ask` (D021), so config refuses a command that passes one.

    Returns:
        The word, or None when none passes one.
    """
    return _shared.approve_option(words)


def prints_events(words: Sequence[str]) -> bool:
    """Whether `words`, a command's, ask the runtime for the events canopy reads an agent's run from (DESIGN §13).

    An agent reports its result by a tool call, which canopy sees only in those events, so config refuses a template
    of such an agent that asks for none.

    Returns:
        True when they do.
    """
    return _shared.prints_events(words)
