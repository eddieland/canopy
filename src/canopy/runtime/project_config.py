"""The runtime's own config in the directories an agent starts in, where it could loosen canopy's agents (D044).

The runtime merges a repository's config with canopy's definitions, and a definition there of one of canopy's agents
could loosen its rules. So a run refuses to start where that config defines one of canopy's agents (`shadowing`), and a
private run also where it names a tool of the tracker's MCP server, since a rule there could reopen a write tool
(DESIGN §22). Which files the runtime reads, and how they name an agent or a tool, is the implementation's.

The runtime also takes the git checkout enclosing where an agent starts as the agent's project, and leaves all of it
open: so a run whose agent starts in a directory canopy made, outside any worktree, refuses to start where a checkout
encloses that directory (`enclosing_checkout`).
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from canopy.runtime.implementation import one, pick, two

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    from canopy.runtime.implementation import Version


def refusal(places: Iterable[Path], *, version: Version, tracker_server: str | None = None) -> str | None:
    """Why an agent may not start where the runtime `version` runs reads config from `places`, or None when it may.

    `tracker_server` is the tracker's MCP server, for a run that may call only its read tools: a private run or a plan.
    Shadowing is checked first, in every place, then the tracker's tools.

    Returns:
        A message for the operator naming every file that refuses the run, or None.
    """
    project_config = pick(version, one.project_config, two.project_config)
    places = list(places)
    # Once each: the runtime may read a place's parents too, which the places can share.
    shadowing = list(dict.fromkeys(found for place in places for found in project_config.shadowing(place)))
    if shadowing:
        return project_config.shadowing_message(shadowing)
    if tracker_server is None:
        return None
    naming = list(
        dict.fromkeys(found for place in places for found in project_config.naming_tools(place, tracker_server)),
    )
    return project_config.naming_tools_message(tracker_server, naming) if naming else None


def reads(name: str, *, version: Version) -> bool:
    """Whether the runtime `version` runs reads a file named `name` as its config or as instructions to its agent.

    Returns:
        True for such a name, whatever its case: canopy keeps a copy of a file so named out of a directory it makes
        for an agent to read (DESIGN §47).
    """
    return name.lower() in pick(version, one.project_config, two.project_config).READ_NAMES


def enclosing_checkout(start: Path) -> Path | None:
    """Return the git checkout the runtime would take as the project of an agent started in `start`, or None.

    The runtime takes the nearest directory at or above where an agent starts that holds a `.git`, file or directory,
    as the agent's project, and its rules on directories outside the project refuse nothing inside it. An agent that
    starts in its own worktree finds the worktree's `.git` first. One that starts in a directory canopy made, a desk or
    a reviewer's, finds whatever checkout encloses it: in a workspace that is itself a checkout, the whole workspace,
    other runs' worktrees and canopy's state among it (TRUST_MODEL T4). `start` and each directory above it are looked
    in as given and with their links resolved, as the runtime may walk either; `start` need not exist yet.
    """
    absolute, resolved = start.absolute(), start.resolve()
    for directory in dict.fromkeys([absolute, *absolute.parents, resolved, *resolved.parents]):
        if os.path.lexists(directory / ".git"):
            return directory
    return None


def enclosed_message(start: Path, checkout: Path, what: str) -> str:
    """Explain why `what`, whose agent would start in `start`, does not start inside the git checkout `checkout`.

    Returns:
        A message for the operator naming the checkout and what to do about it.
    """
    return (
        f"canopy does not start {what} here: {checkout} is a git checkout enclosing {start}, where its agent would "
        "start. The runtime would take that checkout as the agent's project, and its rules refuse nothing inside the "
        "project, so the agent could reach all of it, other runs' worktrees and canopy's state among them (TRUST_MODEL "
        "T4). Joint runs, epic plans and reviews need a workspace that no git checkout encloses: move the workspace "
        f"out of {checkout}."
    )


def shadowing(root: Path, *, version: Version) -> list[Path]:
    """Return the files of the runtime's config in `root` that define, or may define, one of canopy's agents.

    The runtime is the one `version` runs.
    """
    return pick(version, one.project_config, two.project_config).shadowing(root)


def shadowing_message(found: Iterable[Path], *, version: Version) -> str:
    """Explain what `shadowing` found and what to do about it.

    Returns:
        A message for the operator naming every file in `found`, as the runtime `version` runs reads them.
    """
    return pick(version, one.project_config, two.project_config).shadowing_message(found)
