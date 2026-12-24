"""How a command template starts one of OpenCode 2's agents (DESIGN §12, §13).

canopy's templates are the operator's to change, so this holds only what canopy writes into one: the defaults, which
run `opencode run` with JSON events (`canopy.runtime.opencode2.events`) and a session title, and the variable that
points OpenCode at canopy's definitions rather than the repository's (D040). Without it, OpenCode looks for canopy's
agent in the repository and, not finding it, runs its default agent, which allows everything. It also knows the
option that would choose a run's model on the command line, beating the model canopy writes into the agent's
definition (DESIGN §13), and those that would approve every permission an agent's rules leave at `ask` (D021), so
config can refuse a template that passes one, and the option that continues a session rather than start one, which
canopy adds to a run's own command to ask it once more for the result it ended without (DESIGN §13).

OpenCode 2's commands talk to a server. Unless told otherwise they share a background service, started once and kept
running, whose environment and config are those of whichever command started it, and whose tools run in its process,
outside whatever wraps the command. So every default runs with `--standalone`: a private server, started as a child of
the command, with the command's environment and inside its sandbox, and gone when the command ends.
"""

from __future__ import annotations

import re
import shlex
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Sequence

#: The runtime, as messages to the operator name it.
NAME: Final = "OpenCode"
#: The variable OpenCode reads its config directory from.
CONFIG_DIR_ENV: Final = "OPENCODE_CONFIG_DIR"
#: The flag that gives a command a private server of its own rather than the shared background service.
STANDALONE: Final = "--standalone"
#: The options of `opencode run` that choose a model, its short form, and the model's variant, taken to be 1's: a
#: template refused for one 2 does not take loses nothing, while one it does take would beat the model in the agent's
#: definition (DESIGN §13).
MODEL_OPTION: Final = "--model"
SHORT_MODEL_OPTION: Final = "-m"
VARIANT_OPTION: Final = "--variant"

#: The options of `opencode` that approve every permission an agent's rules leave at `ask`, `--auto` and its hidden
#: aliases, flags of the command itself as OpenCode 2.2.5 takes them, and 1's camel case besides.
APPROVE_OPTIONS: Final = frozenset(
    {"--auto", "--yolo", "--dangerously-skip-permissions", "--dangerouslySkipPermissions"},
)
#: The option of `opencode run` that continues a session, by its id, rather than start one.
SESSION_OPTION: Final = "--session"
#: The option of `opencode run` that chooses what it prints, and its value for one JSON event a line.
FORMAT_OPTION: Final = "--format"
EVENTS_FORMAT: Final = "json"
#: The agent a command runs, as `opencode run` takes it, by a name that is safe as one path component.
_AGENT_RE: Final = re.compile(r"(--agent[ =])([a-z][a-z0-9-]*)(?=\s|$)")
#: The words that start a run, `opencode run`, by any path to `opencode`.
_RUN_RE: Final = re.compile(r"(?<!\S)((?:\S*/)?opencode[ \t]+run)(?=\s|$)")


def default_template(agent: str, *, definitions_dir: str, title: str) -> str:
    """The default template that runs `agent`, from config's placeholders for the definitions and title.

    It places no prompt: canopy writes it on stdin, which `opencode run` reads as its message, as OpenCode 1's does, so
    no argument limit applies.

    Returns:
        A template that points OpenCode at `definitions_dir`, and runs `agent` on a private server with JSON events and
        `title` as the session's title.
    """
    return with_config_dir(
        definitions_dir,
        f"opencode run {STANDALONE} --agent {agent} --format json --thinking --title={title}",
    )


def with_config_dir(directory: str, command: str) -> str:
    """`command` with OpenCode pointed at `directory`, a word already quoted for the shell, for its config.

    Returns:
        `command`, run by `env` with the config directory set.
    """
    return f"env {CONFIG_DIR_ENV}={directory} {command}"


def config_dir_of(command: str) -> str | None:
    """Return the directory `command` points OpenCode at for its config, as `with_config_dir` writes it, or None.

    Returns:
        The directory as the command spells it, a placeholder of canopy's included, the last when it sets several, as
        `env` takes them; None when it sets none, or cannot be split into words.
    """
    try:
        words = shlex.split(command)
    except ValueError:
        return None
    prefix = f"{CONFIG_DIR_ENV}="
    return next((word.removeprefix(prefix) for word in reversed(words) if word.startswith(prefix)), None)


def on_private_server(command: str) -> str:
    """Return `command` running `opencode run` with `--standalone`, as the defaults do, unless it already does.

    On the shared background service, the config directory and the rest of the command's environment never reach the
    run, so an agent defined only there is not found.

    Returns:
        `command` with the flag after its first `opencode run`, or as it is when it passes the flag or runs none.
    """
    if STANDALONE in shlex.split(command):
        return command
    return _RUN_RE.sub(lambda found: f"{found[1]} {STANDALONE}", command, count=1)


def continuing(session_id: str) -> list[str]:
    """The words that, after a command that runs `opencode run`, continue session `session_id` rather than start one.

    Taken to be 1's, with or without `--standalone`, since 2 keeps every session in one database; not yet run on 2.

    Returns:
        One word, the option with its value after `=`, so an id that starts with `-` is never read as an option.
    """
    return [f"{SESSION_OPTION}={session_id}"]


def agent_of(command: str) -> str | None:
    """Return the agent `command` names with `--agent`, or None when it names none a path component could hold."""
    found = _AGENT_RE.search(command)
    return found[2] if found else None


def with_agent(command: str, agent: str) -> str:
    """Return `command` running `agent` in place of the one it names with `--agent`, or as it is when it names none."""
    return _AGENT_RE.sub(lambda found: f"{found[1]}{agent}", command, count=1)


def agents_named(command: str) -> int:
    """Return how many times `command` passes `--agent`, in a word a shell of its own would split among them.

    `with_agent` replaces the first alone, so a caller that counts on the agent it put there refuses a second.
    """
    return len(re.findall(r"--agent(?![\w-])", command))


def model_option(words: Sequence[str], *, run_args: bool = False) -> str | None:
    """Return the first of `words`, a command's, that passes `opencode run` a model or variant, or None when none does.

    `--model` and `--variant` count wherever they are, since a wrapper may hand them on; `-m`, which a wrapper may take
    for itself, only among `opencode run`'s own arguments: after `opencode run` in `words`, or anywhere with
    `run_args`, for words that follow a run's command, such as a suffix's.
    """
    after_run = run_args
    for i, word in enumerate(words):
        # `-m` takes its value as the next word, after `=`, or attached (`-macme/x`), as yargs parses it.
        if word.split("=", 1)[0] in (MODEL_OPTION, VARIANT_OPTION) or (
            after_run and word.startswith(SHORT_MODEL_OPTION)
        ):
            return word
        if word == "run" and i > 0 and PurePosixPath(words[i - 1]).name == "opencode":
            after_run = True
    return None


def approve_option(words: Sequence[str]) -> str | None:
    """Return the first of `words`, a command's, that has OpenCode approve what an agent's rules would ask about.

    canopy's rules deny and never ask, and count on a run refusing whatever OpenCode's own defaults or the operator's
    config leave at `ask`, such as reading a `.env` file (D021); each of `APPROVE_OPTIONS` approves it instead. They
    count wherever they are, with a value or without, as a wrapper may hand them on.

    Returns:
        The word, or None when none passes one.
    """
    return next((word for word in words if word.split("=", 1)[0] in APPROVE_OPTIONS), None)


def prints_events(words: Sequence[str]) -> bool:
    """Whether `words`, a command's, ask `opencode run` for its JSON events, which canopy reads an agent's run from.

    `--format json` counts wherever it is, as a wrapper may hand it on.

    Returns:
        True when they do.
    """
    joined = f"{FORMAT_OPTION}={EVENTS_FORMAT}"
    pairs = zip(words, [*words[1:], ""], strict=False)
    return any(word == joined or (word, after) == (FORMAT_OPTION, EVENTS_FORMAT) for word, after in pairs)
