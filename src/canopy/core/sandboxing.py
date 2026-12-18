"""Which runs canopy puts in the sandbox itself: every run, or those in some repositories (DESIGN §24).

`runtime.sandbox` puts every run there, and `runtime.sandbox_repos` those in the repositories it names. Such a run
starts in `canopy-sandbox`, the wrapper canopy installs beside itself, with the role that picks its policy template, as
the prefix in DESIGN §24 would start it. `sandbox_repos` reaches the runs that have a repository: a worker run's,
setup's, and a review's; `sandbox` reaches the overseer's and the chores' too. A joint run whose repositories disagree
is refused at dispatch (`mixed`); one that disagrees by the time it runs, after the config changed, is sandboxed.
"""

from __future__ import annotations

import sys
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Final, Literal

from canopy.core import config

#: The wrapper, by its absolute path beside the interpreter canopy runs on, where the install puts it: never looked up
#: on PATH, where a relative entry would find what a branch committed, and never `python -m`, which would put the
#: run's directory first on the import path.
WRAPPER: Final = Path(sys.executable).parent / config.SANDBOX_WRAPPER

#: The wrapper's roles canopy starts a run in: a worker run's, `setup_cmd`'s, a review's, a chore's, and the overseer's.
type Role = Literal["worker", "setup", "review", "chore", "overseer"]

#: The role `runtime.sandbox_repos` starts each command in, by what it starts, as `canopy config commands` names it: a
#: worker run's commands, setup, and the reviewer. `canopy config commands` and `canopy health` both read it.
COMMAND_ROLES: Final[Mapping[str, Role]] = {
    "worker": "worker",
    "private worker": "worker",
    "planner": "worker",
    "reviewer": "review",
    "setup": "setup",
}
#: The role `runtime.sandbox` starts each command in: those, the overseer, and every chore, by `runtime.chore_cmd` or,
#: as `chore <name>`, its own.
EVERY_RUN_ROLES: Final[Mapping[str, Role]] = {**COMMAND_ROLES, "overseer": "overseer", "chore": "chore"}


def role_of(runtime: config.Runtime, what: str) -> Role | None:
    """Return the role canopy starts the command `what` in, as `canopy config commands` names it, by the config alone.

    Returns:
        Its role, or None when canopy adds no wrapper to it: no switch is on, or `sandbox_repos` reaches no such run.
    """
    if runtime.sandbox:
        return EVERY_RUN_ROLES.get("chore" if what.startswith("chore ") else what)
    if runtime.sandbox_repos:
        return COMMAND_ROLES.get(what)
    return None


def wrap(
    runtime: config.Runtime,
    repos: Iterable[str | None],
    role: Role,
    argv: Sequence[str],
    definitions_dir: Path | None = None,
) -> list[str]:
    """Return `argv` behind the wrapper, as `role`, when the run is sandboxed (`sandboxed`); else `argv` as it is.

    `definitions_dir` is canopy's agent definitions, which the wrapper lets the run read (D040); setup runs no agent and
    takes none. A run with no repository, the overseer's or a chore's, passes none, and is sandboxed only by
    `runtime.sandbox`.

    Returns:
        The words to run.
    """
    if not sandboxed(runtime, repos):
        return list(argv)
    read = ["--read", str(definitions_dir)] if definitions_dir is not None else []
    return [str(WRAPPER), role, *read, "--", *argv]


def sandboxed(runtime: config.Runtime, repos: Iterable[str | None]) -> bool:
    """Return whether a run in `repos` is sandboxed.

    Every run is, by `runtime.sandbox`; else one in a repository `runtime.sandbox_repos` names. A repository that is
    None, a review's in a workspace of one, is named by none.
    """
    return runtime.sandbox or any(repo in runtime.sandbox_repos for repo in repos)


def mixed(runtime: config.Runtime, repos: Sequence[str]) -> str | None:
    """Return why a joint run over `repos` cannot start, when some are sandboxed and some not; else None.

    One run is one command, so it runs in one sandbox or none.

    Returns:
        The refusal's reason, or None when every repository agrees, as every one does under `runtime.sandbox`.
    """
    if runtime.sandbox:
        return None
    inside = [repo for repo in repos if repo in runtime.sandbox_repos]
    outside = [repo for repo in repos if repo not in runtime.sandbox_repos]
    if not inside or not outside:
        return None
    return (
        f"{', '.join(inside)} {'runs' if len(inside) == 1 else 'run'} sandboxed and {', '.join(outside)} "
        f"{'does' if len(outside) == 1 else 'do'} not (runtime.sandbox_repos), and one run is one sandbox or none: "
        "dispatch them as separate runs, or the operator sandboxes all of them or none"
    )
