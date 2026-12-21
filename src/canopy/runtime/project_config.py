"""The runtime's own config in the directories an agent starts in, where it could loosen canopy's agents (D044).

The runtime merges a repository's config with canopy's definitions, and a definition there of one of canopy's agents
could loosen its rules. So a run refuses to start where that config defines one of canopy's agents (`shadowing`), and a
private run also where it names a tool of the tracker's MCP server, since a rule there could reopen a write tool
(DESIGN §22). Which files the runtime reads, and how they name an agent or a tool, is the implementation's.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from canopy.runtime.implementation import one, pick, two

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    from canopy.infra import procs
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


def own_project(runner: procs.Runner, directory: Path) -> str | None:
    """Make `directory`, one canopy made for an agent to start in outside a worktree, a project of its own.

    The runtime takes the nearest git checkout at or above where an agent starts as the agent's project, and its rules
    on directories outside the project leave all of the project open. A desk or a reviewer's directory in a workspace
    that is itself a checkout would make the whole workspace that project, other runs' worktrees and canopy's state
    among it. An empty repository in the directory keeps the project to the directory and its links (TRUST_MODEL T4).
    No template is copied in, so the repository holds no hook of the operator's.

    Returns:
        Why the directory could not be made one, or None when it was.
    """
    done = runner.run(["git", "init", "--quiet", "--template=", str(directory)])
    return None if done.ok else f"could not make {directory} a project of its own: {done.stderr.strip()}"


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
