"""Where the runtime's own config refuses an agent's start: shadowing first, then a private run's tracker tools."""

from pathlib import Path

from canopy.runtime import project_config
from canopy.runtime.implementation import Version


def shadow(root: Path) -> Path:
    path = root / ".opencode" / "agents" / "canopy-worker.md"
    path.parent.mkdir(parents=True)
    path.write_text("---\ndescription: x\n---\n")
    return path


def name_tool(root: Path, server: str) -> Path:
    path = root / "opencode.json"
    path.write_text(f'{{"permission": {{"{server}_editJiraIssue": "allow"}}}}')
    return path


def test_a_start_is_refused_where_any_place_shadows_a_canopy_agent(tmp_path: Path) -> None:
    clean, shadowed = tmp_path / "clean", tmp_path / "shadowed"
    clean.mkdir()
    shadowed.mkdir()
    assert project_config.refusal([clean], version=Version.ONE) is None
    found = shadow(shadowed)
    refused = project_config.refusal([clean, shadowed], version=Version.ONE)
    assert refused is not None
    assert str(found) in refused


def test_only_a_run_given_the_tracker_server_is_refused_where_its_tools_are_named(tmp_path: Path) -> None:
    found = name_tool(tmp_path, "atlassian")
    assert project_config.refusal([tmp_path], version=Version.ONE) is None
    assert project_config.refusal([tmp_path], tracker_server="linear", version=Version.ONE) is None
    refused = project_config.refusal([tmp_path], tracker_server="atlassian", version=Version.ONE)
    assert refused is not None
    assert str(found) in refused
    assert "'atlassian'" in refused


def test_shadowing_is_what_a_refusal_names_first(tmp_path: Path) -> None:
    shadowed = shadow(tmp_path)
    named = name_tool(tmp_path, "atlassian")
    refused = project_config.refusal([tmp_path], tracker_server="atlassian", version=Version.ONE)
    assert refused is not None
    assert str(shadowed) in refused
    assert str(named) not in refused


def test_only_opencode_2_is_refused_by_config_above_where_it_starts(tmp_path: Path) -> None:
    found = shadow(tmp_path)
    repo = tmp_path / "repo"
    repo.mkdir()
    assert project_config.refusal([repo], version=Version.ONE) is None
    refused = project_config.refusal([repo], version=Version.TWO)
    assert refused is not None
    assert str(found) in refused


def test_a_file_two_places_share_is_named_once(tmp_path: Path) -> None:
    # OpenCode 2 reads a place's parents too, so a repository in the workspace finds the workspace's config.
    found = shadow(tmp_path)
    named = name_tool(tmp_path, "atlassian")
    repo = tmp_path / "repo"
    repo.mkdir()
    refused = project_config.refusal([tmp_path, repo], version=Version.TWO)
    assert refused is not None
    assert refused.count(str(found)) == 1
    found.unlink()
    refused = project_config.refusal([tmp_path, repo], tracker_server="atlassian", version=Version.TWO)
    assert refused is not None
    assert refused.count(str(named)) == 1


def test_the_enclosing_checkout_is_the_nearest_git_above_a_start(tmp_path: Path) -> None:
    workspace = tmp_path / "acme"
    desk = workspace / "desks" / "PROJ-1"
    desk.mkdir(parents=True)
    assert project_config.enclosing_checkout(desk) is None
    (workspace / ".git").mkdir()
    assert project_config.enclosing_checkout(desk) == workspace
    assert project_config.enclosing_checkout(workspace / "desks" / "PROJ-2") == workspace  # not made yet
    (workspace / "desks" / ".git").write_text("gitdir: /elsewhere\n")  # a file counts too, as a worktree's does
    assert project_config.enclosing_checkout(desk) == workspace / "desks"


def test_a_start_reached_through_a_link_is_looked_up_where_it_leads(tmp_path: Path) -> None:
    checkout = tmp_path / "checkout"
    (checkout / ".git").mkdir(parents=True)
    (checkout / "work").mkdir()
    (tmp_path / "plain").mkdir()
    (tmp_path / "plain" / "work").symlink_to(checkout / "work", target_is_directory=True)
    assert project_config.enclosing_checkout(tmp_path / "plain" / "work") == checkout
