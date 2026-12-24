"""The snapshot agent runs load canopy's agents and skills from, and the guard against shadowing them (D040, D044)."""

import fnmatch
import os
import shutil
import stat
import time
from collections.abc import Collection, Iterable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from pathlib import Path
from typing import Final
from unittest import mock

import pytest
from syrupy.assertion import SnapshotAssertion

from canopy.chores import history
from canopy.core import (
    cards,
    commit_hooks,
    config,
    definitions,
    git_tools,
    plans,
    prompts,
    reports,
    run_inbox,
    run_result,
)
from canopy.infra import resources
from canopy.loop import mcp
from canopy.runtime import agents, servers
from canopy.runtime import definitions as runtime_definitions
from canopy.runtime.implementation import Version
from canopy.runtime.opencode import definitions as opencode_definitions
from tests.canopy.helpers import APPROVE, OPERATOR_HOME, TRACKER_POSTS, permission_rules
from tests.conftest import CanopyEnv

PROMPT_MARKER: Final = "<!-- canopy: overseer prompt -->\n"
#: The agents whose definition names each tool it denies: an exploration's round denies them all by one rule, which
#: `test_a_rounds_agent_reaches_no_tool_but_its_result` holds to more than these.
NAMING_AGENTS: Final = [name for name in runtime_definitions.agent_names() if name != agents.EXPLORATION]
SKILL_MARKER: Final = "    # canopy: skill rule\n"


def test_the_snapshot_holds_the_bundled_agents_skills_and_plugins(tmp_path: Path) -> None:
    snapshot = definitions.ensure(tmp_path)
    assert snapshot == tmp_path / "runtime" / definitions.digest()
    for name in runtime_definitions.agent_names():
        bundled = resources.agents_dir() / f"{name}.md"
        assert (snapshot / "agents" / f"{name}.md").read_text() == bundled.read_text()
    for skill in resources.skills_dir().iterdir():
        assert (snapshot / "skills" / skill.name / "SKILL.md").read_text() == (skill / "SKILL.md").read_text()
    # The clock, which every run that loads the snapshot loads (DESIGN §33).
    clock = resources.plugins_dir() / "canopy.js"
    assert (snapshot / "plugins" / "canopy.js").read_text() == clock.read_text()
    assert "canopy-worker" in runtime_definitions.agent_names()
    assert "canopy-overseer" in runtime_definitions.agent_names()
    # The git hooks that put canopy's trailers on a worker's commits (TRUST_MODEL T5), which only the operator may run.
    hooks = snapshot / commit_hooks.HOOKS_DIR
    assert sorted(p.name for p in hooks.iterdir()) == sorted(commit_hooks.NAMES)
    assert {stat.S_IMODE(p.lstat().st_mode) for p in hooks.iterdir()} == {0o500}


def test_the_snapshot_is_unwritable_by_anyone_its_owner_included(tmp_path: Path) -> None:
    # So the runtime installs nothing into it, and no run waits on the registry for that (DESIGN §33).
    snapshot = definitions.ensure(tmp_path)
    found = [snapshot, *snapshot.rglob("*")]
    assert {p.relative_to(snapshot).as_posix() for p in found} >= {".", "plugins", "plugins/canopy.js"}
    # Its links lead to the operator's own config, which stays theirs to change; a link's own mode means nothing.
    links = [p for p in found if p.is_symlink()]
    assert {p.name: p.readlink() for p in links} == runtime_definitions.links(version=Version.TWO)
    owned = [p for p in found if not p.is_symlink()]
    assert [p for p in owned if p.lstat().st_mode & 0o222] == []
    assert all(p.lstat().st_mode & stat.S_IRUSR for p in owned)
    # Still the operator's alone, as canopy checks before loading one.
    assert definitions.ensure(tmp_path) == snapshot


@pytest.mark.opencode1  # 1's snapshot beside 2's
def test_an_opencode_2_snapshot_links_the_operators_config_and_turns_its_service_off(canopy_env: CanopyEnv) -> None:
    # OpenCode 2 reads the snapshot in place of the operator's own config directory, and 1 beside it (DESIGN §13).
    one = definitions.ensure(canopy_env.root / "one", config.load(canopy_env.root, canopy_env.user_file))
    assert [p for p in one.rglob("*") if p.is_symlink()] == []
    assert not (one / "service.json").exists()
    canopy_env.configure(canopy_env.user_file, {"runtime": {"version": 2}})
    two = definitions.ensure(canopy_env.root / "two", config.load(canopy_env.root, canopy_env.user_file))
    assert {p.name: p.readlink() for p in two.iterdir() if p.is_symlink()} == runtime_definitions.links(
        version=Version.TWO,
    )
    assert (two / "service.json").read_text() == '{"disabled": true}\n'
    assert one.name != two.name


def test_the_snapshots_digest_changes_with_its_plugins(tmp_path: Path) -> None:
    before = definitions.digest()
    plugins = tmp_path / "plugins"
    shutil.copytree(resources.plugins_dir(), plugins)
    with (plugins / "canopy.js").open("a") as f:
        f.write("// changed\n")
    with mock.patch.object(resources, "plugins_dir", autospec=True, return_value=plugins):
        changed = definitions.ensure(tmp_path / "state")
    assert changed.name != before
    assert (changed / "plugins" / "canopy.js").read_text().endswith("// changed\n")


@pytest.mark.parametrize("name", NAMING_AGENTS)
def test_no_agent_has_web_tools(name: str) -> None:
    # Fetched and searched pages are text anyone can shape (TRUST_MODEL T1, D077), and code mode's code can fetch them.
    # Scalars, so a repository's config cannot loosen them (D044).
    frontmatter = (resources.agents_dir() / f"{name}.md").read_text().split("---")[1]
    for tool in ("webfetch", "websearch", "codesearch", "execute"):
        assert f"\n  {tool}: deny\n" in frontmatter


@pytest.mark.parametrize("name", NAMING_AGENTS)
def test_no_agent_is_sent_the_runtimes_question_tool(canopy_env: CanopyEnv, name: str) -> None:
    # It waits on a person at the session, and a run has none: an agent asks the operator through canopy.
    frontmatter = (resources.agents_dir() / f"{name}.md").read_text().split("---")[1]
    assert "\n  question: deny\n" in frontmatter
    assert _opencode_disabled(_ruleset(canopy_env, name), "question")


@pytest.mark.parametrize("name", runtime_definitions.agent_names())
def test_no_bundled_agent_sets_a_temperature(name: str) -> None:
    # An agent runs on whatever model its command names, and some, such as OpenAI's reasoning models, refuse a request
    # that sets one. The overseer's and the reviewer's come from `runtime`, rendered into the snapshot rather than set
    # in their bundled files.
    frontmatter = (resources.agents_dir() / f"{name}.md").read_text().split("---")[1]
    assert "\ntemperature:" not in frontmatter


def test_the_operator_skill_is_not_in_the_snapshot(tmp_path: Path) -> None:
    # It is for the operator's own sessions; an operator's copy of it in $HOME would clash with a second one here.
    snapshot = definitions.ensure(tmp_path)
    names = [p.name for p in (snapshot / "skills").iterdir()]
    assert "canopy" not in names
    assert names


@pytest.mark.parametrize("agent", NAMING_AGENTS)
def test_no_agent_is_offered_the_operator_skill(canopy_env: CanopyEnv, agent: str) -> None:
    # The operator may install it where OpenCode finds skills for every agent, canopy's too (DESIGN §13).
    frontmatter = resources.operator_skill().read_text().split("---")[1]
    name = next(line.removeprefix("name:").strip() for line in frontmatter.splitlines() if line.startswith("name:"))
    ruleset = _ruleset(canopy_env, agent)
    assert _opencode_action(ruleset, "skill", name) == "deny"
    assert _opencode_action(ruleset, "skill", "tracker-jira") == ("deny" if agent == agents.OVERSEER else "allow")
    # The overseer's body holds the tracker's skill, so its skill tool is denied whole and not sent.
    assert _opencode_disabled(ruleset, "skill") == (agent == agents.OVERSEER)


def test_an_existing_snapshot_is_reused_as_is(tmp_path: Path) -> None:
    snapshot = definitions.ensure(tmp_path)
    # OpenCode writes into a directory it loads that it can write, as into a snapshot made before canopy took the write
    # permission away; that must not make canopy copy again.
    snapshot.chmod(0o700)
    (snapshot / "node_modules").mkdir()
    assert definitions.ensure(tmp_path) == snapshot
    assert (snapshot / "node_modules").is_dir()
    assert [p.name for p in (tmp_path / "runtime").iterdir()] == [snapshot.name]


def test_losing_the_race_to_create_a_snapshot_uses_the_winners(tmp_path: Path) -> None:
    final = tmp_path / "runtime" / definitions.digest()
    real_rename = os.rename

    def another_process_wins(src: Path, dst: Path) -> None:
        shutil.copytree(src, final, symlinks=True)
        final.chmod(0o700)
        (final / "winner").touch()
        final.chmod(0o500)
        real_rename(src, dst)  # refused: dst is a directory that is not empty

    with mock.patch.object(os, "rename", autospec=True, side_effect=another_process_wins):
        assert definitions.ensure(tmp_path) == final
    assert (final / "winner").exists()
    assert [p.name for p in (tmp_path / "runtime").iterdir()] == [final.name]


def test_prune_keeps_the_current_snapshot_and_fresh_temporary_directories(tmp_path: Path) -> None:
    current = definitions.ensure(tmp_path)
    runtime = tmp_path / "runtime"
    old = runtime / "0123456789abcdef"
    old.mkdir()
    fresh_tmp = runtime / ".tmp-fresh"
    fresh_tmp.mkdir()
    (old / "agents").mkdir()
    (old / "agents" / "canopy-worker.md").touch()
    stale_tmp = runtime / ".tmp-stale"
    stale_tmp.mkdir()
    # Unwritable, as canopy leaves a snapshot and the copy a process died with after taking its write permission away.
    for unwritable in (old / "agents" / "canopy-worker.md", old / "agents", old, stale_tmp):
        unwritable.chmod(0o500)
    hours_ago = time.time() - 2 * 3600
    os.utime(stale_tmp, (hours_ago, hours_ago))

    assert definitions.prune(tmp_path, current) == [stale_tmp, old]
    assert sorted(p.name for p in runtime.iterdir()) == sorted([current.name, fresh_tmp.name])


def test_prune_without_a_runtime_directory(tmp_path: Path) -> None:
    assert definitions.prune(tmp_path, tmp_path / "runtime" / "x") == []


def _rules(agent: str, section: str = "") -> list[tuple[str, str]]:
    """The agent's quoted permission rules, in order.

    They are its top-level ones, OpenCode's patterns for MCP tool names, or those under `section`, such as `bash`, whose
    patterns are command lines.
    """
    return _rules_in((resources.agents_dir() / f"{agent}.md").read_text(), section)


def _rules_in(definition: str, section: str = "") -> list[tuple[str, str]]:
    frontmatter = definition.split("---")[1]
    indent = "    " if section else "  "
    inside = not section
    rules: list[tuple[str, str]] = []
    for line in frontmatter.splitlines():
        if section and line.startswith("  ") and not line.startswith("   ") and not line.lstrip().startswith("#"):
            inside = line.strip() == f"{section}:"
        elif inside and line.startswith(f'{indent}"'):
            pattern, action = line.strip().rsplit(":", 1)
            rules.append((pattern.strip('"'), action.strip()))
    return rules


@pytest.mark.parametrize("agent", ["canopy-worker", agents.PRIVATE_WORKER])
def test_workers_may_push_as_their_prompts_say_and_never_force(agent: str) -> None:
    """The prompts push HEAD by refspec from a detached checkout (D109); the definitions must not refuse it."""
    rules = _rules(agent, "bash")
    assert rules
    assert _allowed(rules, "git push origin HEAD:refs/heads/agent/PROJ-1-docs-fix")
    for refused in (
        "git push --force origin HEAD:refs/heads/agent/PROJ-1-x",
        "git push -f origin HEAD:refs/heads/agent/PROJ-1-x",
        "git push origin +HEAD:refs/heads/agent/PROJ-1-x",
        "git push origin :refs/heads/agent/PROJ-1-x",
    ):
        assert not _allowed(rules, refused), refused


LEASED_PUSH: Final = "git push --force-with-lease origin HEAD:refs/heads/agent/PROJ-1-x"


@pytest.mark.parametrize("agent", ["canopy-worker", agents.PRIVATE_WORKER])
def test_with_rebase_workers_may_push_with_a_lease_and_no_other_force(canopy_env: CanopyEnv, agent: str) -> None:
    """`trust.rebase` adds the one forced push the prompts name; every other force, and the rest, stay denied."""
    path = f"agents/{agent}.md"
    rendered = definitions.sources(config.load(canopy_env.root, canopy_env.user_file))[path].decode()
    assert not _allowed(_rules_in(rendered, "bash"), LEASED_PUSH)
    canopy_env.append_user("\n[trust]\nrebase = true\n")
    rendered = definitions.sources(config.load(canopy_env.root, canopy_env.user_file))[path].decode()
    rules = _rules_in(rendered, "bash")
    assert _allowed(rules, LEASED_PUSH)
    assert _allowed(rules, "git push origin HEAD:refs/heads/agent/PROJ-1-x")
    for refused in (
        "git push --force origin HEAD:refs/heads/agent/PROJ-1-x",
        "git push --force-with-lease origin HEAD:refs/heads/agent/PROJ-1-x --force",
        "git push --force-with-lease origin HEAD:refs/heads/agent/PROJ-1-x --force --no-verify",
        "git push --force-with-lease origin HEAD:refs/heads/agent/PROJ-1-x -f",
        "git push --force-with-lease=refs/heads/main origin HEAD:refs/heads/main",
        "git push --force-with-lease origin +HEAD:refs/heads/agent/PROJ-1-x",
        "git push --force-with-lease origin HEAD:refs/heads/agent/PROJ-1-x --delete",
        "git push --force-with-lease origin HEAD:refs/heads/agent/PROJ-1-x --mirror",
        "git push --force-with-lease origin HEAD:refs/heads/agent/PROJ-1-x :refs/heads/main",
        "git push -f origin HEAD:refs/heads/agent/PROJ-1-x",
    ):
        assert not _allowed(rules, refused), refused


#: Each agent whose temperature is rendered from config, with its key in `[runtime]`.
TEMPERATURES: Final = [
    ("canopy-reviewer", "review_temperature"),
    ("canopy-overseer", "overseer_temperature"),
]


@pytest.mark.parametrize(("agent", "rendered"), [("canopy-reviewer", None), ("canopy-overseer", "0.1")])
def test_an_agent_gets_its_default_temperature(canopy_env: CanopyEnv, agent: str, rendered: str | None) -> None:
    """The reviewer sets none, since it often runs on a model that refuses one, such as OpenAI's reasoning models."""
    text = definitions.sources(config.load(canopy_env.root, canopy_env.user_file))[f"agents/{agent}.md"].decode()
    frontmatter = text.split("---")[1]
    if rendered is None:
        assert "\ntemperature:" not in frontmatter
    else:
        assert f"\ntemperature: {rendered}\n" in frontmatter


@pytest.mark.parametrize(("agent", "key"), TEMPERATURES)
@pytest.mark.parametrize(("setting", "rendered"), [("0.1", "0.1"), ("0.7", "0.7"), ("0", "0.0")])
def test_an_agent_gets_its_configured_temperature(
    canopy_env: CanopyEnv,
    agent: str,
    key: str,
    setting: str,
    rendered: str,
) -> None:
    _set_runtime(canopy_env, f"{key} = {setting}")
    text = definitions.sources(config.load(canopy_env.root, canopy_env.user_file))[f"agents/{agent}.md"].decode()
    assert f"\ntemperature: {rendered}\n" in text.split("---")[1]


@pytest.mark.parametrize(("agent", "key"), TEMPERATURES)
def test_a_temperature_of_minus_one_sets_none(canopy_env: CanopyEnv, agent: str, key: str) -> None:
    """-1 leaves the model's own, for a model that refuses a request that sets one; a new snapshot says so."""
    user = canopy_env.user_file.read_text()
    _set_runtime(canopy_env, f"{key} = 0.1")
    sets_one = config.load(canopy_env.root, canopy_env.user_file)
    canopy_env.write_user(user)
    _set_runtime(canopy_env, f"{key} = -1")
    unset = config.load(canopy_env.root, canopy_env.user_file)
    frontmatter = definitions.sources(unset)[f"agents/{agent}.md"].decode().split("---")[1]
    assert "\ntemperature:" not in frontmatter
    assert definitions.digest(unset) != definitions.digest(sets_one)


def _set_runtime(canopy_env: CanopyEnv, line: str) -> None:
    # The user file has a `[runtime]` table already, and TOML forbids repeating a header.
    canopy_env.write_user(canopy_env.user_file.read_text().replace("[runtime]\n", f"[runtime]\n{line}\n", 1))


def _allowed(rules: Iterable[tuple[str, str]], tool: str) -> bool:
    # The last matching rule wins (D021); a tool no rule names keeps what the operator's runtime grants.
    verdicts = [action for pattern, action in rules if fnmatch.fnmatchcase(tool, pattern)]
    return not verdicts or verdicts[-1] != "deny"


@pytest.mark.parametrize(
    "tool",
    [
        "github_merge_pull_request",
        "github_pull_request_review_write",
        "github_create_pull_request_review",
        "github_create_and_submit_pull_request_review",
        "github_submit_pending_pull_request_review",
        "github_add_comment_to_pending_review",
        "github_close_issue",
        "github_close_pull_request",
        "github_sub_issue_write",
        "github_create_branch",
        "github_push_files",
        "github_delete_file",
        "github_fork_repository",
        "atlassian_transitionJiraIssue",
    ],
)
@pytest.mark.parametrize("agent", ["canopy-worker", agents.PRIVATE_WORKER])
def test_workers_deny_dangerous_mcp_tools(agent: str, tool: str) -> None:
    assert not _allowed(_rules(agent), tool)


@pytest.mark.parametrize("tool", ["atlassian_executeWrite", "atlassian_executeDestructive"])
@pytest.mark.parametrize("agent", runtime_definitions.agent_names())
def test_no_agent_may_write_or_delete_through_atlassians_execute_tools(agent: str, tool: str) -> None:
    # Each takes the operation in an argument, so no pattern on a write's own name sees it. As shipped, since an agent's
    # rules for the tracker's server are not rendered for an Atlassian server beside another tracker.
    assert not _allowed(_rules(agent), tool)


@pytest.mark.parametrize("tool", ["github_create_issue", "atlassian_createJiraIssue"])
def test_the_public_worker_may_create_follow_up_tickets(tool: str) -> None:
    # A public worker files follow-ups in its ticket's project (DESIGN §18, TRUST_MODEL T6). The private worker's
    # definition, as shipped, names no tracker's tools: canopy renders them from config, below.
    assert _allowed(_rules("canopy-worker"), tool)
    assert not _allowed(_rules(agents.PRIVATE_WORKER), tool)


@pytest.mark.parametrize(
    ("provider", "tool", "allowed"),
    [
        ("github", "github_issue_write", True),
        ("github", "github_issue_read", True),
        ("github", "github_add_issue_comment", False),
        ("github", "github_sub_issue_write", False),
        ("github", "github_someWriteToolNoPatternNames", False),
        ("jira", "atlassian_createJiraIssue", True),
        ("jira", "atlassian_getJiraIssue", True),
        ("jira", "atlassian_editJiraIssue", False),
        ("jira", "atlassian_addCommentToJiraIssue", False),
        ("jira", "atlassian_transitionJiraIssue", False),
        ("jira", "atlassian_someWriteToolNoPatternNames", False),
    ],
)
def test_the_private_worker_may_create_follow_ups_and_write_nothing_else_to_the_tracker(
    provider: str,
    tool: str,
    *,
    allowed: bool,
) -> None:
    # Its follow-ups are the one thing it writes there (DESIGN §18, §22): the create tools are allowed by name, whole,
    # after the server's wildcard deny; every other write of the server stays denied by it.
    bundled = (resources.agents_dir() / f"{agents.PRIVATE_WORKER}.md").read_text()
    rendered = opencode_definitions.render_private(bundled, config.DEFAULT_TRACKER_TOOLS[provider])
    assert _allowed(_rules_in(rendered), tool) is allowed


#: Tools of Atlassian's server that its `?tools=all` address lists by name and no pattern of the worker's sees.
ATLASSIAN_UNNAMED_WRITES: Final = (
    "manageJiraSprint",
    "manageJiraProjectVersion",
    "convertJiraIssueHierarchy",
    "copyConfluenceContent",
    "removeConfluenceContentPermissions",
    "enableConfluencePublicLink",
    "someWriteToolNoPatternNames",
)


def _worker_rules(canopy_env: CanopyEnv) -> list[tuple[str, str]]:
    files = definitions.sources(config.load(canopy_env.root, canopy_env.user_file))
    return _rules_in(files[f"agents/{agents.WORKER}.md"].decode())


def test_the_public_worker_may_call_only_the_tools_named_for_it_on_jiras_server(canopy_env: CanopyEnv) -> None:
    # Its reads, and the writes its prompt asks for (TRUST_MODEL T6, #2805); any other tool of the server fails closed.
    rules = _worker_rules(canopy_env)
    jira = config.DEFAULT_TRACKER_TOOLS["jira"]
    assert jira.writes is not None
    for tool in (*jira.allowed, *jira.writes):
        assert _allowed(rules, f"atlassian_{tool}"), tool
    for tool in (*ATLASSIAN_UNNAMED_WRITES, "transitionJiraIssue", "executeRead", "executeWrite"):
        assert not _allowed(rules, f"atlassian_{tool}"), tool
    # GitHub's server, which its PRs go through, is another's and stays as it was.
    assert _allowed(rules, "github_create_pull_request")


def test_the_operators_write_tools_replace_the_public_workers_defaults(canopy_env: CanopyEnv) -> None:
    canopy_env.write_private('[tracker]\nwrite_tools = ["editJiraIssue"]\n')
    rules = _worker_rules(canopy_env)
    assert _allowed(rules, "atlassian_editJiraIssue")
    assert _allowed(rules, "atlassian_getJiraIssue")
    assert not _allowed(rules, "atlassian_createJiraIssue")
    assert not _allowed(rules, "atlassian_addOrEditJiraIssueComment")


def test_a_server_whose_writes_nobody_named_leaves_the_public_worker_its_patterns(canopy_env: CanopyEnv) -> None:
    # Denied whole, the worker could neither comment nor label, under names canopy does not know.
    canopy_env.write_private('[tracker]\nmcp_server = "tracker"\nread_tools = ["get_issue"]\n')
    rules = _worker_rules(canopy_env)
    assert _allowed(rules, "tracker_add_comment")
    assert not _allowed(rules, "tracker_delete_issue")
    canopy_env.write_private(
        '[tracker]\nmcp_server = "tracker"\nread_tools = ["get_issue"]\nwrite_tools = ["add_comment"]\n',
    )
    rules = _worker_rules(canopy_env)
    assert _allowed(rules, "tracker_add_comment")
    assert _allowed(rules, "tracker_get_issue")
    assert not _allowed(rules, "tracker_edit_issue")


def test_on_a_github_tracker_the_public_worker_keeps_the_servers_pr_tools(canopy_env: CanopyEnv) -> None:
    _set_provider(canopy_env, "github")
    canopy_env.write_private('[tracker]\nwrite_tools = ["issue_write"]\n')
    rules = _worker_rules(canopy_env)
    for tool in ("issue_write", "create_pull_request", "update_pull_request", "pull_request_read"):
        assert _allowed(rules, f"github_{tool}"), tool


def test_the_planner_gets_no_create_tool() -> None:
    bundled = (resources.agents_dir() / f"{agents.PLANNER}.md").read_text()
    rendered = opencode_definitions.render_private(
        bundled,
        config.DEFAULT_TRACKER_TOOLS["github"],
        f"agents/{agents.PLANNER}.md",
    )
    assert not _allowed(_rules_in(rendered), "github_issue_write")


@pytest.mark.parametrize(
    "tool",
    [
        "github_create_pull_request",
        "github_update_pull_request",
        "github_pull_request_read",
        "github_get_pull_request_reviews",
        "github_add_reply_to_pull_request_comment",
    ],
)
@pytest.mark.parametrize("agent", ["canopy-worker", agents.PRIVATE_WORKER])
def test_workers_keep_the_pr_tools_they_work_with(agent: str, tool: str) -> None:
    assert _allowed(_rules(agent), tool)


@pytest.mark.parametrize("agent", ["canopy-worker", agents.PRIVATE_WORKER])
def test_workers_may_read_a_pr_and_its_ci_with_gh(agent: str) -> None:
    """A resumed worker reads the review comments it was pointed at, and a fix-ci one the failing checks.

    The private one still cannot reach the ticket.
    """
    rules = _rules(agent, "bash")
    for command in (
        "gh pr view",
        "gh pr view 12 --comments",
        "gh pr view agent/PROJ-1-x --json reviews",
        "gh pr checks 12",
        "gh pr diff 12",
        "gh run view 123 --log-failed",
    ):
        assert _allowed(rules, command), command
    if agent == agents.PRIVATE_WORKER:
        for refused in ("gh", "gh issue view 12", "gh issue comment 12 --body x", "gh pr comment 12 --body x"):
            assert not _allowed(rules, refused), refused


@pytest.mark.parametrize("agent", ["canopy-worker", agents.PRIVATE_WORKER])
def test_workers_may_edit_their_pr_with_gh(agent: str) -> None:
    """`gh pr edit` writes to a PR, as the PR update tool both keep does.

    The private one still cannot edit the ticket.
    """
    rules = _rules(agent, "bash")
    for command in ("gh pr edit", "gh pr edit 12 --title 'PROJ-1: x'", "gh pr edit agent/PROJ-1-x --body-file body.md"):
        assert _allowed(rules, command), command
    if agent == agents.PRIVATE_WORKER:
        for refused in ("gh issue edit 12 --title x", "gh pr comment 12 --body x", "gh pr editx"):
            assert not _allowed(rules, refused), refused


@pytest.mark.parametrize("agent", ["canopy-worker", agents.PRIVATE_WORKER])
def test_workers_may_search_their_memory_and_run_no_other_canopy_command(agent: str) -> None:
    """The memory digests name `canopy memory search` (DESIGN §28); the loop's other commands stay the overseer's."""
    rules = _rules(agent, "bash")
    assert _allowed(rules, "canopy memory search retry backoff")
    for refused in ("canopy decide", "canopy memory forget 3", "canopy memory search", "canopy reply chore:x hi"):
        assert not _allowed(rules, refused), refused


@pytest.mark.parametrize(
    "tool",
    [
        "github_add_issue_comment",
        "github_issue_read",
        "github_issue_write",
        "atlassian_getJiraIssue",
        "atlassian_editJiraIssue",
        "atlassian_addCommentToJiraIssue",
        "atlassian_addOrEditJiraIssueComment",
        "atlassian_addGraphContext",
    ],
)
def test_the_worker_keeps_the_ticket_tools_it_works_with(tool: str) -> None:
    assert _allowed(_rules("canopy-worker"), tool)


@pytest.mark.parametrize(
    "tool",
    [
        "github_add_issue_comment",
        "github_add_reply_to_pull_request_comment",
        "github_add_comment_to_pending_review",
        "github_pull_request_review_write",
        "github_issue_write",
        "github_update_pull_request",
        "github_create_or_update_file",
        "atlassian_addCommentToJiraIssue",
        "atlassian_editJiraIssue",
        "linear_create_comment",
    ],
)
def test_the_reviewer_posts_nothing(tool: str) -> None:
    # Its result line is the whole review; nothing of it reaches the PR or the ticket (DESIGN §21, D114).
    assert not _allowed(_rules("canopy-reviewer"), tool)


@pytest.mark.parametrize(
    "tool",
    ["github_pull_request_read", "github_issue_read", "github_get_pull_request_reviews", "atlassian_getJiraIssue"],
)
def test_the_reviewer_keeps_its_read_tools(tool: str) -> None:
    assert _allowed(_rules("canopy-reviewer"), tool)


#: The agents example chores come with, copies of `canopy-chore` that `canopy chore install` puts in the workspace: the
#: commands their prompts run, and canopy's reports they read through tools (DESIGN §27).
CHORE_AGENTS: Final[Mapping[str, tuple[Sequence[str], Sequence[str]]]] = {
    "canopy-introspect": (
        (),
        (
            reports.HEALTH,
            reports.SPEND,
            reports.DECISIONS,
            reports.SHOW_RUN,
            reports.SHOW_CHORE,
            reports.CONFIG_SHOW,
            reports.AGENTS,
        ),
    ),
    "canopy-memory-tickets": ((), (reports.MEMORY_LESSONS, reports.MEMORY_PROPOSALS, reports.MEMORY_LIST)),
    "canopy-briefing": ((), (reports.WAITING,)),
}


@pytest.mark.parametrize("agent", sorted(CHORE_AGENTS))
def test_an_example_chores_agent_is_canopy_chore_with_its_prompts_commands_and_reports(agent: str) -> None:
    """Everything but bash and its reports is `canopy-chore`'s (DESIGN §19).

    So it can write nothing `canopy-chore` could not.
    """
    definition = (resources.example_chores_dir() / "agents" / f"{agent}.md").read_text()
    commands, reads = CHORE_AGENTS[agent]
    allows = {f'  "{servers.tool_name(reports.SERVER, tool)}": allow' for tool in reads}
    outside = [line for line in _outside_bash(definition) if line not in allows]
    assert outside == _outside_bash((resources.agents_dir() / "canopy-chore.md").read_text())
    tools = _rules_in(definition)
    assert _allowed(tools, CHORE_HISTORY)
    for tool in reports.TOOLS:
        assert _allowed(tools, servers.tool_name(reports.SERVER, tool)) is (tool in reads), tool
    if not commands:
        # No shell at all: a scalar, which a repository's config cannot loosen (D044).
        assert "\n  bash: deny\n" in definition
        return
    rules = _rules_in(definition, "bash")
    for command in commands:
        assert _allowed(rules, command), command
    for refused in (
        "canopy health --json",
        "canopy spend --json",
        "canopy memory forget 3",
        "canopy memory promote 3",
        "canopy decide PROJ-1 wait --rationale x",
        "canopy reply chore:x hi",
        "canopy dismiss chore:x id",
        "canopy chore try x",
        "canopy show PROJ-1",
        "opencode run --agent canopy-worker x",
        "gh issue create",
        "rm -rf .canopy",
    ):
        assert not _allowed(rules, refused), refused


def _outside_bash(definition: str) -> list[str]:
    """The definition's frontmatter lines but its description, its comments, and its `bash` rules."""
    kept: list[str] = []
    in_bash = False
    for line in definition.split("---")[1].splitlines():
        if line.lstrip().startswith("#") or line.startswith("description:"):
            continue
        if line.startswith("  ") and not line.startswith("   "):
            in_bash = line.strip().partition(":")[0] == "bash"
        if not in_bash:
            kept.append(line)
    return kept


@pytest.mark.parametrize(
    ("tool", "allowed"),
    [
        ("atlassian_getJiraIssue", True),
        ("atlassian_listJiraIssueComments", True),
        ("atlassian_addCommentToJiraIssue", False),
        ("atlassian_editJiraIssue", False),
        ("atlassian_transitionJiraIssue", False),
        ("atlassian_createJiraIssue", False),
        ("atlassian_someWriteToolNoPatternNames", False),
        ("github_add_issue_comment", False),
        ("github_create_pull_request", False),
        ("github_issue_write", False),
        ("github_pull_request_read", True),
    ],
)
def test_the_planner_reads_the_ticket_and_writes_nothing(canopy_env: CanopyEnv, tool: str, *, allowed: bool) -> None:
    # Rendered with the tracker's server and read tools: every other tool of the server is denied by its wildcard, so
    # a write tool no pattern names fails closed (DESIGN §25, TRUST_MODEL T6).
    path = f"agents/{agents.PLANNER}.md"
    rendered = definitions.sources(config.load(canopy_env.root, canopy_env.user_file))[path].decode()
    assert _allowed(_rules_in(rendered), tool) is allowed


#: A chore's one tool of canopy's, its own history (DESIGN §19), as the runtime names it.
CHORE_HISTORY: Final = history.tool_name()


#: canopy's read-only reports, whose server a chore's run is also given (DESIGN §27), as the runtime names them.
REPORTS: Final = reports.tool_names()


@pytest.mark.parametrize("provider", ["github", "jira"])
def test_a_chore_may_call_its_history_tool_alone_and_has_no_shell(canopy_env: CanopyEnv, provider: str) -> None:
    """The shipped chore reads its history through its tool alone: its shell is gone (ROADMAP M48, Stage 1b).

    canopy's reports are for an agent of the operator's that allows each by name.
    """
    _set_provider(canopy_env, provider)
    ruleset = _ruleset(canopy_env, agents.CHORE)
    assert _opencode_action(ruleset, CHORE_HISTORY, "*") == "allow"
    assert [tool for tool in REPORTS if not _opencode_disabled(ruleset, tool)] == []
    assert _opencode_disabled(ruleset, "bash")
    assert _opencode_action(ruleset, "bash", "canopy chore history build-health") == "deny"


@pytest.mark.parametrize("provider", ["github", "jira"])
@pytest.mark.parametrize("agent", sorted(set(runtime_definitions.agent_names()) - {agents.CHORE}))
def test_no_other_agent_may_call_a_chores_history_tool_or_canopys_reports(
    canopy_env: CanopyEnv,
    agent: str,
    provider: str,
) -> None:
    _set_provider(canopy_env, provider)
    ruleset = _ruleset(canopy_env, agent)
    assert [tool for tool in (CHORE_HISTORY, *REPORTS) if not _opencode_disabled(ruleset, tool)] == []


#: canopy's read-only git tools, the reviewer's and the planner's (DESIGN §27), as the runtime names them.
GIT_TOOLS: Final = git_tools.tool_names()
#: The agents that read git through them, having no shell.
GIT_READERS: Final = {agents.REVIEWER, agents.PLANNER}


@pytest.mark.parametrize("provider", ["github", "jira"])
@pytest.mark.parametrize("agent", sorted(GIT_READERS))
def test_the_reviewer_and_the_planner_may_call_canopys_git_tools_and_have_no_shell(
    canopy_env: CanopyEnv,
    agent: str,
    provider: str,
) -> None:
    """Each tool by its exact name, whatever pattern before it denies, such as `*merge*` (#1130)."""
    _set_provider(canopy_env, provider)
    ruleset = _ruleset(canopy_env, agent)
    assert [_opencode_action(ruleset, tool, "*") for tool in GIT_TOOLS] == ["allow"] * len(GIT_TOOLS)
    assert _opencode_disabled(ruleset, "bash")
    # Allowed by name, never by a pattern: a tool of the server it does not serve is no one's.
    assert _opencode_action(ruleset, "canopy_git_merge", "*") == "deny"


@pytest.mark.parametrize("provider", ["github", "jira"])
@pytest.mark.parametrize("agent", sorted(set(runtime_definitions.agent_names()) - GIT_READERS))
def test_no_other_agent_may_call_canopys_git_tools(canopy_env: CanopyEnv, agent: str, provider: str) -> None:
    _set_provider(canopy_env, provider)
    ruleset = _ruleset(canopy_env, agent)
    assert [tool for tool in GIT_TOOLS if not _opencode_disabled(ruleset, tool)] == []


#: The agents that keep a card through canopy's `status` tool (DESIGN §41).
CARD_KEEPERS: Final = {agents.WORKER, agents.PRIVATE_WORKER, agents.PLANNER, agents.REVIEWER}


@pytest.mark.parametrize("provider", ["github", "jira"])
@pytest.mark.parametrize("agent", sorted(CARD_KEEPERS))
def test_workers_planners_and_reviewers_may_call_the_status_tool_by_name(
    canopy_env: CanopyEnv,
    agent: str,
    provider: str,
) -> None:
    _set_provider(canopy_env, provider)
    ruleset = _ruleset(canopy_env, agent)
    assert _opencode_action(ruleset, cards.tool_name(), "*") == "allow"
    # By name, never by a pattern: another tool of the server, or a server named like it, is no one's.
    assert _opencode_action(ruleset, "canopy_run_status2", "*") == "deny"


@pytest.mark.parametrize("provider", ["github", "jira"])
@pytest.mark.parametrize("agent", sorted(set(runtime_definitions.agent_names()) - CARD_KEEPERS))
def test_no_other_agent_may_call_the_status_tool(canopy_env: CanopyEnv, agent: str, provider: str) -> None:
    _set_provider(canopy_env, provider)
    assert _opencode_disabled(_ruleset(canopy_env, agent), cards.tool_name())


#: The agents the operator may send a message while they run, which they read through canopy's `messages` tool (§44).
MESSAGE_TAKERS: Final = {agents.WORKER, agents.PRIVATE_WORKER, agents.PLANNER}


@pytest.mark.parametrize("provider", ["github", "jira"])
@pytest.mark.parametrize("agent", sorted(MESSAGE_TAKERS))
def test_workers_and_planners_may_call_the_messages_tool_by_name(
    canopy_env: CanopyEnv,
    agent: str,
    provider: str,
) -> None:
    _set_provider(canopy_env, provider)
    ruleset = _ruleset(canopy_env, agent)
    assert _opencode_action(ruleset, run_inbox.tool_name(), "*") == "allow"
    assert _opencode_action(ruleset, "canopy_run_messages2", "*") == "deny"


@pytest.mark.parametrize("provider", ["github", "jira"])
@pytest.mark.parametrize("agent", sorted(set(runtime_definitions.agent_names()) - MESSAGE_TAKERS))
def test_no_other_agent_may_call_the_messages_tool(canopy_env: CanopyEnv, agent: str, provider: str) -> None:
    """A reviewer keeps a card but takes no message, nor does any agent that keeps none."""
    _set_provider(canopy_env, provider)
    assert _opencode_disabled(_ruleset(canopy_env, agent), run_inbox.tool_name())


#: The agents that report their result through `result`, a tool of their run's own server (DESIGN §13).
RESULT_REPORTERS: Final = {agents.WORKER, agents.PRIVATE_WORKER, agents.PLANNER, agents.REVIEWER}


@pytest.mark.parametrize("provider", ["github", "jira"])
@pytest.mark.parametrize("agent", sorted(RESULT_REPORTERS))
def test_each_agent_that_reports_may_call_the_result_tool_by_name(
    canopy_env: CanopyEnv,
    agent: str,
    provider: str,
) -> None:
    _set_provider(canopy_env, provider)
    ruleset = _ruleset(canopy_env, agent)
    assert _opencode_action(ruleset, run_result.tool_name(cards.SERVER), "*") == "allow"
    assert _opencode_action(ruleset, "canopy_run_result2", "*") == "deny"


@pytest.mark.parametrize("provider", ["github", "jira"])
def test_the_chores_agent_reports_through_its_history_server(canopy_env: CanopyEnv, provider: str) -> None:
    _set_provider(canopy_env, provider)
    ruleset = _ruleset(canopy_env, agents.CHORE)
    assert _opencode_action(ruleset, run_result.tool_name(history.SERVER), "*") == "allow"
    assert _opencode_disabled(ruleset, run_result.tool_name(cards.SERVER))


#: What an exploration's round must not reach, as the runtime names each tool or asks for it: the built-in tools of
#: both versions and what they ask besides, the tools that read an MCP server's resources, one a later version may add,
#: and tools of a server of the operator's, of one named like canopy's, and of its own that serves the chores' history.
CLOSED_TO_A_ROUND: Final = (
    *("read", "list", "glob", "grep", "lsp", "edit", "write", "patch", "apply_patch", "bash", "shell"),
    *("task", "subagent", "skill", "question", "todowrite", "todoread", "webfetch", "websearch", "codesearch"),
    *("execute", "batch", "plan_enter", "plan_exit", "external_directory", "doom_loop", "invalid"),
    *("list_mcp_resources", "read_mcp_resource", "a_tool_of_tomorrow"),
    *("notes_search", "slack_post_message", "louvre_artifact_publish", "canopy_result", "canopy_run_result"),
    *("canopy_chore_history", "canopy_chore_result2", "canopy_chore2_result", "xcanopy_chore_result"),
)


@pytest.mark.parametrize("provider", ["github", "jira"])
def test_a_rounds_agent_reaches_no_tool_but_its_result(canopy_env: CanopyEnv, provider: str) -> None:
    """TRUST_MODEL T6: a source can steer a round, so nothing it could call carries what it read anywhere (DESIGN §47).

    The rules hold after any of the operator's own, whatever they allow, since the last that matches wins (D021).
    """
    _set_provider(canopy_env, provider)
    _publish(canopy_env)
    allowed = [("*", "*", "allow"), *((tool, "*", "allow") for tool in CLOSED_TO_A_ROUND)]
    for operators in (allowed[:0], allowed):
        ruleset = [*operators, *_ruleset(canopy_env, agents.EXPLORATION)]
        everything = {*CLOSED_TO_A_ROUND, *GITHUB_TOOLS, *CANOPY_TOOLS, *STORE_TOOLS}
        assert {tool for tool in everything if not _opencode_disabled(ruleset, tool)} == set()
        assert not _opencode_disabled(ruleset, run_result.tool_name(history.SERVER))
    # Nothing canopy renders for a tracker, a store, or anything else is added to it.
    assert _ruleset(canopy_env, agents.EXPLORATION) == [
        ("*", "*", "deny"),
        (run_result.tool_name(history.SERVER), "*", "allow"),
    ]


@pytest.mark.parametrize("provider", ["github", "jira"])
def test_the_overseer_reports_no_result(canopy_env: CanopyEnv, provider: str) -> None:
    _set_provider(canopy_env, provider)
    ruleset = _ruleset(canopy_env, agents.OVERSEER)
    for server in (cards.SERVER, history.SERVER):
        assert _opencode_disabled(ruleset, run_result.tool_name(server))


#: The artifact store's tools as the runtime names them on a server called `louvre` (DESIGN §38), the feed among them.
STORE_TOOLS: Final = tuple(f"louvre_{tool}" for tool in (*config.ARTIFACT_TOOLS, "comment_feed"))
#: The store's skill, which every definition denies but a publishing worker's.
STORE_SKILL: Final = "canopy-artifacts"


def _publish(canopy_env: CanopyEnv, roles: str = '["worker"]') -> None:
    canopy_env.write_private(f'[artifacts]\nmcp_server = "louvre"\npublish_roles = {roles}\n')


@pytest.mark.parametrize("provider", ["github", "jira"])
def test_a_worker_publish_roles_names_may_call_the_stores_tools_by_name(canopy_env: CanopyEnv, provider: str) -> None:
    _set_provider(canopy_env, provider)
    _publish(canopy_env)
    ruleset = _ruleset(canopy_env, agents.WORKER)
    allowed = [tool for tool in STORE_TOOLS if _opencode_action(ruleset, tool, "*") == "allow"]
    assert allowed == [f"louvre_{tool}" for tool in config.ARTIFACT_TOOLS]
    # By exact name, after the server's wildcard: the feed and a tool the contract does not have are denied.
    assert _opencode_action(ruleset, "louvre_comment_feed", "*") == "deny"
    assert _opencode_action(ruleset, "louvre_artifact_delete", "*") == "deny"
    assert _opencode_action(ruleset, "skill", STORE_SKILL) == "allow"


@pytest.mark.parametrize("provider", ["github", "jira"])
@pytest.mark.parametrize("agent", sorted(set(runtime_definitions.agent_names()) - {agents.WORKER}))
def test_no_other_agent_may_call_the_store_or_load_its_skill(canopy_env: CanopyEnv, agent: str, provider: str) -> None:
    """The planner and a private ticket's worker never publish, and the others publish nothing (DESIGN §38)."""
    _set_provider(canopy_env, provider)
    _publish(canopy_env)
    ruleset = _ruleset(canopy_env, agent)
    assert [tool for tool in STORE_TOOLS if not _opencode_disabled(ruleset, tool)] == []
    assert _opencode_action(ruleset, "skill", STORE_SKILL) == "deny"


@pytest.mark.parametrize("agent", runtime_definitions.agent_names())
def test_a_store_no_role_publishes_to_is_denied_to_every_agent(canopy_env: CanopyEnv, agent: str) -> None:
    _publish(canopy_env, "[]")
    ruleset = _ruleset(canopy_env, agent)
    assert [tool for tool in STORE_TOOLS if not _opencode_disabled(ruleset, tool)] == []
    assert _opencode_action(ruleset, "skill", STORE_SKILL) == "deny"


@pytest.mark.parametrize("agent", runtime_definitions.agent_names())
def test_without_a_store_no_definition_names_one_and_none_may_load_its_skill(canopy_env: CanopyEnv, agent: str) -> None:
    rendered = definitions.sources(config.load(canopy_env.root, canopy_env.user_file))[f"agents/{agent}.md"].decode()
    assert "louvre" not in rendered
    assert _opencode_action(permission_rules(rendered), "skill", STORE_SKILL) == "deny"


@pytest.mark.parametrize("agent", sorted(CHORE_AGENTS))
def test_an_example_chores_agent_may_call_its_history_tool_too(agent: str) -> None:
    """Copied at install, it keeps its shell for its prompts' commands, and gets the tool every chore's prompt names."""
    definition = (resources.example_chores_dir() / "agents" / f"{agent}.md").read_text()
    assert _allowed(_rules_in(definition), CHORE_HISTORY)
    # `canopy_*`, which also matches that tool, is denied before it: none of the overseer's tools is reopened.
    assert not [tool for tool in CANOPY_TOOLS if _allowed(_rules_in(definition), tool)]


def test_the_planner_has_no_shell_or_subagent_tools() -> None:
    frontmatter = (resources.agents_dir() / f"{agents.PLANNER}.md").read_text().split("---")[1]
    # Its shell denies every command, but those `runtime.allow_bash` names for it, rendered after.
    assert '\n  bash:\n    "*": deny\n' in frontmatter
    for tool in ("task", "external_directory"):
        assert f"\n  {tool}: deny\n" in frontmatter


@pytest.mark.parametrize(
    ("path", "allowed"),
    [
        # Relative to the project, as OpenCode matches it: `/` for a desk outside a checkout, else the checkout.
        (".canopy-new-plan.md", True),
        ("desks/PROJ-1/.canopy-new-plan.md", True),
        ("home/op/acme/desks/PROJ-1/.canopy-new-plan.md", True),
        ("desks/PROJ-1/.canopy-plan.md", False),
        ("desks/PROJ-1/api/src/app.py", False),
        ("desks/PROJ-1/.canopy-new-plan.md.bak", False),
        ("desks/PROJ-1/notes.md", False),
    ],
)
def test_the_planner_may_edit_only_its_plan_file(canopy_env: CanopyEnv, path: str, *, allowed: bool) -> None:
    # Evaluated as OpenCode 1.19 does: every key matches the permission's name as a wildcard, so `*edit*` is an edit
    # rule too, and the last rule matching both the name and the path wins (D021).
    rendered = definitions.sources(config.load(canopy_env.root, canopy_env.user_file))[f"agents/{agents.PLANNER}.md"]
    ruleset = permission_rules(rendered.decode())
    assert _opencode_action(ruleset, "edit", path) == ("allow" if allowed else "deny")


def test_the_planner_keeps_its_edit_tool_and_loses_its_shell(canopy_env: CanopyEnv) -> None:
    # OpenCode leaves a tool out of the model's toolset when the last rule for its permission denies `*`
    # (`Permission.disabled`): a `*edit*` after the edit rules would take away the only way to write the plan.
    rendered = definitions.sources(config.load(canopy_env.root, canopy_env.user_file))[f"agents/{agents.PLANNER}.md"]
    ruleset = permission_rules(rendered.decode())
    assert not _opencode_disabled(ruleset, "edit")
    # The file `_run` reads the plan from is the one the definition lets the planner write.
    assert _opencode_action(ruleset, "edit", f"desks/PROJ-1/{plans.WRITTEN}") == "allow"
    for permission in ("bash", "task", "webfetch"):
        assert _opencode_disabled(ruleset, permission)


#: The operator's home, where a pattern's `~/` is expanded.
HOME: Final = OPERATOR_HOME


def _opencode_action(ruleset: Iterable[tuple[str, str, str]], permission: str, path: str) -> str:
    # OpenCode's `Wildcard.match` is a whole-string match where `*` crosses `/`, as fnmatch's does.
    matching = [
        a for p, pattern, a in ruleset if fnmatch.fnmatchcase(permission, p) and fnmatch.fnmatchcase(path, pattern)
    ]
    return matching[-1] if matching else "allow"


def _opencode_disabled(ruleset: Iterable[tuple[str, str, str]], permission: str) -> bool:
    matching = [(pattern, a) for p, pattern, a in ruleset if fnmatch.fnmatchcase(permission, p)]
    return bool(matching) and matching[-1] == ("*", "deny")


#: The directory of each file a tool reads under the operator's skills, as OpenCode asks `external_directory` for it.
BESIDE_SKILLS: Final = (
    f"{HOME}/.claude/skills/*",
    f"{HOME}/.claude/skills/deploy/*",
    f"{HOME}/.claude/skills/deploy/references/*",
    f"{HOME}/.agents/skills/deploy/scripts/*",
    f"{HOME}/.config/opencode/skills/deploy/*",
    f"{HOME}/.config/opencode/skill/deploy/*",
)
#: The directory of each file the runtime saves a cut result's whole output in, as OpenCode asks for it: a tool's, a
#: shell command's under its project's directory, and either under a sandboxed role's data directory.
SAVED_OUTPUT: Final = (
    f"{HOME}/.local/share/opencode/tool-output/*",
    f"{HOME}/.local/share/opencode/shell/df102f7e/*",
    f"{HOME}/.local/share/canopy/sandbox/worker/opencode/tool-output/*",
    f"{HOME}/.local/share/canopy/sandbox/worker/opencode/shell/df102f7e/*",
)
#: Directories outside the agent's own that hold no skill and no saved output: secrets, the runtime's config and
#: data, its sessions and logins among them, and look-alikes.
NOT_SKILLS: Final = (
    f"{HOME}/.ssh/*",
    f"{HOME}/.claude/*",
    f"{HOME}/.config/opencode/*",
    f"{HOME}/.config/canopy/*",
    f"{HOME}/.claude/skills-old/deploy/*",
    f"{HOME}/.local/share/opencode/*",
    f"{HOME}/.local/share/opencode/storage/*",
    f"{HOME}/.local/share/opencode/tool-output-old/*",
    "/etc/*",
)


@pytest.mark.parametrize("agent", [agents.REVIEWER, agents.CHORE, *sorted(CHORE_AGENTS)])
def test_an_agent_that_writes_nothing_reads_beside_the_operators_skills_and_nowhere_else_outside(
    canopy_env: CanopyEnv,
    agent: str,
) -> None:
    """A skill in the operator's home may keep references and scripts beside its SKILL.md (REQUIREMENTS R7)."""
    ruleset = _read_only_ruleset(canopy_env, agent)
    assert [d for d in BESIDE_SKILLS if _opencode_action(ruleset, "external_directory", d) != "allow"] == []
    # Its saved output is the plugin's to decide (below).
    assert [d for d in SAVED_OUTPUT if _opencode_action(ruleset, "external_directory", d) != "ask"] == []
    assert [d for d in NOT_SKILLS if _opencode_action(ruleset, "external_directory", d) != "deny"] == []
    # What it may read there it can never change.
    assert _opencode_disabled(ruleset, "edit")
    assert _opencode_disabled(ruleset, "bash")


@pytest.mark.parametrize("agent", [agents.WORKER, agents.PRIVATE_WORKER])
def test_a_worker_leaves_its_saved_output_and_the_operators_skills_to_the_plugin(
    canopy_env: CanopyEnv,
    agent: str,
) -> None:
    """The plugin lets the read tool alone reach them, and of saved output only the session's own (DESIGN §33).

    An `ask` reaches the plugin's hook, and is refused when nothing answers it; a `deny` never reaches the hook. Its
    edit tool would reach whatever `external_directory` allows, and a skill rewritten there steers every later run.
    """
    ruleset = _ruleset(canopy_env, agent)
    assert [
        d for d in (*SAVED_OUTPUT, *BESIDE_SKILLS) if _opencode_action(ruleset, "external_directory", d) != "ask"
    ] == []
    assert [d for d in NOT_SKILLS if _opencode_action(ruleset, "external_directory", d) != "deny"] == []


@pytest.mark.parametrize("agent", [agents.PLANNER, agents.OVERSEER])
def test_an_agent_that_writes_reads_nothing_outside_its_directory(canopy_env: CanopyEnv, agent: str) -> None:
    # The planner's edit tool would reach whatever `external_directory` allows. The overseer loads no skill.
    ruleset = _ruleset(canopy_env, agent)
    assert [
        d
        for d in (*BESIDE_SKILLS, *SAVED_OUTPUT, *NOT_SKILLS)
        if _opencode_action(ruleset, "external_directory", d) != "deny"
    ] == []


def _read_only_ruleset(canopy_env: CanopyEnv, agent: str) -> list[tuple[str, str, str]]:
    # An example chore's agent is copied into the operator's config at install, not rendered.
    if agent in CHORE_AGENTS:
        return permission_rules((resources.example_chores_dir() / "agents" / f"{agent}.md").read_text())
    return _ruleset(canopy_env, agent)


def test_the_overseer_definition_carries_its_prompt_and_no_trackers_skill(canopy_env: CanopyEnv) -> None:
    # The prompt is the agent's system prompt, cached across ticks; the tick's message is the state block (DESIGN §6).
    # The `tracker` source reads the tracker, so the overseer has no skill for it (DESIGN §39).
    snapshot = definitions.ensure(canopy_env.state_dir, config.load(canopy_env.root))
    text = (snapshot / "agents" / "canopy-overseer.md").read_text()
    bundled = (resources.agents_dir() / "canopy-overseer.md").read_text()
    head = opencode_definitions.render_temperature(bundled, "canopy-overseer", 0.1).split(PROMPT_MARKER)[0]
    # It has nothing to load (`"*": deny` among its skill rules, below).
    head = head.replace(SKILL_MARKER, f'{SKILL_MARKER}    "*": deny\n', 1)
    assert text.startswith(head)
    prompt = prompts.render_overseer(config.load(canopy_env.root)).strip("\n")
    assert text.removeprefix(head) == f"{prompt}\n"
    # The skill stays a skill, for the workers.
    skill = (resources.skills_dir() / "tracker-jira" / "SKILL.md").read_text()
    assert (snapshot / "skills" / "tracker-jira" / "SKILL.md").read_text() == skill


def test_an_overseer_override_makes_a_snapshot_of_its_own(canopy_env: CanopyEnv) -> None:
    cfg = config.load(canopy_env.root)
    shipped = definitions.ensure(canopy_env.state_dir, cfg)
    overrides = canopy_env.user_file.parent / "prompts"
    overrides.mkdir()
    (overrides / "overseer.md").write_text("# my overseer\n\nDecide my way.\n")
    snapshot = definitions.ensure(canopy_env.state_dir, cfg)
    assert snapshot != shipped
    text = (snapshot / "agents" / "canopy-overseer.md").read_text()
    assert text.endswith("\n---\n\n# my overseer\n\nDecide my way.\n")
    assert "# canopy overseer" not in text
    # The snapshot a run may be loading is never changed.
    assert "# canopy overseer" in (shipped / "agents" / "canopy-overseer.md").read_text()


def test_an_overseer_override_canopy_cannot_read_refuses_the_snapshot(canopy_env: CanopyEnv) -> None:
    overrides = canopy_env.user_file.parent / "prompts"
    overrides.mkdir()
    (overrides / "overseer.md").write_bytes(b"\xff\xfe not UTF-8")
    with pytest.raises(definitions.DefinitionsError, match="cannot read the overseer prompt"):
        definitions.ensure(canopy_env.state_dir, config.load(canopy_env.root))


#: A run's prompt as canopy renders one: fixed instructions, the marker, then the run's own.
RUN_PROMPT: Final = f"# canopy worker\n\nWork.\n\n{prompts.RUN_MARKER}\n\n## Run\n\nPROJ-1\n"


def test_a_runs_fixed_instructions_are_its_agents_body_and_the_rest_its_message() -> None:
    assert definitions.run_prompt(RUN_PROMPT, "opencode run --agent canopy-worker") == (
        {agents.WORKER: "# canopy worker\n\nWork.\n"},
        "## Run\n\nPROJ-1\n",
    )


@pytest.mark.parametrize("command", ["opencode run --agent my-worker", "my-agent --prompt"])
def test_an_agent_canopy_does_not_ship_is_sent_the_whole_prompt(command: str) -> None:
    # Its definition is the operator's, which canopy renders nothing into: the instructions travel in the message.
    assert definitions.run_prompt(RUN_PROMPT, command) == ({}, "# canopy worker\n\nWork.\n\n## Run\n\nPROJ-1\n")


def test_runs_with_one_body_share_a_snapshot_and_another_body_makes_its_own(canopy_env: CanopyEnv) -> None:
    cfg = config.load(canopy_env.root)
    shared = definitions.ensure(canopy_env.state_dir, cfg, bodies={agents.WORKER: "Work.\n"})
    assert definitions.ensure(canopy_env.state_dir, cfg, bodies={agents.WORKER: "Work.\n"}) == shared
    assert (shared / "agents" / f"{agents.WORKER}.md").read_text().endswith("\n---\n\nWork.\n")
    other = definitions.ensure(canopy_env.state_dir, cfg, bodies={agents.WORKER: "Work harder.\n"})
    assert len({shared, other, definitions.ensure(canopy_env.state_dir, cfg)}) == 3


JIRA_CLI_READS: Final = ("jira issue list *", "jira issue view *")


def test_the_overseer_may_run_the_commands_config_allows_it_and_its_snapshot_says_so(canopy_env: CanopyEnv) -> None:
    before = config.load(canopy_env.root, canopy_env.user_file)
    canopy_env.configure(canopy_env.user_file, {"runtime": {"allow_bash": {"overseer": list(JIRA_CLI_READS)}}})
    cfg = config.load(canopy_env.root, canopy_env.user_file)
    rendered = definitions.sources(cfg)
    rules = _rules_in(rendered["agents/canopy-overseer.md"].decode(), "bash")
    assert rules[-2:] == [(pattern, "allow") for pattern in JIRA_CLI_READS]
    for allowed in ("jira issue list -q 'project = PROJ'", "jira issue view PROJ-1 --plain"):
        assert _allowed(rules, allowed), allowed
    # The overseer acts through canopy's tools, never its commands, so an allow does not bring back `canopy *`.
    refused = ("jira issue create", "sh -c 'jira issue list'", "canopy decisions", "treehouse status", "rm -rf /")
    for command in refused:
        assert not _allowed(rules, command), command
    # Only the overseer's definition changes, and so the snapshot's digest: a run loading the old one keeps it (D040).
    shipped = definitions.sources(before)
    assert [rel for rel in rendered if rendered[rel] != shipped[rel]] == ["agents/canopy-overseer.md"]
    assert definitions.digest(cfg) != definitions.digest(before)
    canopy_env.configure(canopy_env.user_file, {"runtime": {"allow_bash": {"overseer": []}}})
    assert definitions.digest(config.load(canopy_env.root, canopy_env.user_file)) == definitions.digest(before)


def test_the_private_worker_may_run_the_tracker_reads_config_allows_it_and_no_more(canopy_env: CanopyEnv) -> None:
    before = config.load(canopy_env.root, canopy_env.user_file)
    canopy_env.configure(canopy_env.user_file, {"runtime": {"allow_bash": {"worker-private": ["jira issue view *"]}}})
    cfg = config.load(canopy_env.root, canopy_env.user_file)
    rendered = definitions.sources(cfg)
    rules = _rules_in(rendered[f"agents/{agents.PRIVATE_WORKER}.md"].decode(), "bash")
    assert rules[-1] == ("jira issue view *", "allow")
    assert _allowed(rules, "jira issue view PROJ-1 --plain")
    for refused in (
        "jira issue comment add PROJ-1",
        "acli jira workitem view PROJ-1",
        "gh issue view 1",
        "canopy tick",
    ):
        assert not _allowed(rules, refused), refused
    shipped = definitions.sources(before)
    assert [rel for rel in rendered if rendered[rel] != shipped[rel]] == [f"agents/{agents.PRIVATE_WORKER}.md"]


def test_the_planner_may_run_the_tracker_reads_config_allows_it_and_no_more(canopy_env: CanopyEnv) -> None:
    # A fallback for the tracker's MCP server while it is down: the planner reads the ticket with its CLI instead.
    before = config.load(canopy_env.root, canopy_env.user_file)
    canopy_env.configure(canopy_env.user_file, {"runtime": {"allow_bash": {"planner": list(JIRA_CLI_READS)}}})
    cfg = config.load(canopy_env.root, canopy_env.user_file)
    rendered = definitions.sources(cfg)
    ruleset = permission_rules(rendered[f"agents/{agents.PLANNER}.md"].decode())
    rules = _rules_in(rendered[f"agents/{agents.PLANNER}.md"].decode(), "bash")
    assert rules == [("*", "deny"), *((pattern, "allow") for pattern in JIRA_CLI_READS)]
    assert not _opencode_disabled(ruleset, "bash")
    assert _allowed(rules, "jira issue view PROJ-1 --plain")
    for refused in ("jira issue comment add PROJ-1", "acli jira workitem view PROJ-1", "git log", "canopy tick"):
        assert not _allowed(rules, refused), refused
    # It still writes nothing but its plan.
    assert _opencode_action(ruleset, "edit", "desks/PROJ-1/notes.md") == "deny"
    shipped = definitions.sources(before)
    assert [rel for rel in rendered if rendered[rel] != shipped[rel]] == [f"agents/{agents.PLANNER}.md"]


@pytest.mark.parametrize("agent", runtime_definitions.agent_names())
def test_each_agent_definition_as_rendered(
    canopy_env: CanopyEnv,
    markdown_snapshot: SnapshotAssertion,
    agent: str,
) -> None:
    # What each agent runs on, as a run loads it: its rules, and the overseer's whole prompt and tracker skill.
    files = definitions.sources(config.load(canopy_env.root))
    assert files[f"agents/{agent}.md"].decode() == markdown_snapshot


@pytest.mark.parametrize("agent", [agents.WORKER, agents.PRIVATE_WORKER])
def test_each_worker_definition_as_rendered_with_a_store_the_worker_publishes_to(
    canopy_env: CanopyEnv,
    markdown_snapshot: SnapshotAssertion,
    agent: str,
) -> None:
    # The public worker may call the store's tools by name and load its skill; the private one is denied both.
    canopy_env.write_private('[artifacts]\nmcp_server = "louvre"\npublish_roles = ["worker"]\n')
    files = definitions.sources(config.load(canopy_env.root))
    assert files[f"agents/{agent}.md"].decode() == markdown_snapshot


#: GitHub's MCP tools, as its server v2.0.2 lists them on its default toolsets, in OpenCode's `<server>_<tool>` form.
GITHUB_TOOLS: Final = tuple(
    f"github_{tool}"
    for tool in (
        "get_me",
        "get_team_members",
        "get_teams",
        "ui_get",
        "assign_copilot_to_issue",
        "request_copilot_review",
        "add_issue_comment",
        "get_label",
        "issue_read",
        "issue_write",
        "list_issue_fields",
        "list_issue_types",
        "list_issues",
        "search_issues",
        "sub_issue_write",
        "update_issue_comment",
        "add_comment_to_pending_review",
        "add_reply_to_pull_request_comment",
        "create_pull_request",
        "list_pull_requests",
        "merge_pull_request",
        "pull_request_read",
        "pull_request_review_write",
        "search_pull_requests",
        "update_pull_request",
        "update_pull_request_branch",
        "create_branch",
        "create_or_update_file",
        "create_repository",
        "delete_file",
        "fork_repository",
        "get_commit",
        "get_file_contents",
        "get_latest_release",
        "get_release_by_tag",
        "get_tag",
        "list_branches",
        "list_commits",
        "list_releases",
        "list_repository_collaborators",
        "list_tags",
        "push_files",
        "search_code",
        "search_commits",
        "search_repositories",
        "search_users",
    )
)
#: The ones no canopy prompt asks for: teams, users, UI data, releases, tags, repository search and creation, forks,
#: collaborators, and Copilot.
UNASKED_GITHUB_TOOLS: Final = (
    "github_get_teams",
    "github_get_team_members",
    "github_search_users",
    "github_ui_get",
    "github_list_releases",
    "github_get_latest_release",
    "github_get_release_by_tag",
    "github_list_tags",
    "github_get_tag",
    "github_search_repositories",
    "github_list_repository_collaborators",
    "github_create_repository",
    "github_fork_repository",
    "github_assign_copilot_to_issue",
    "github_request_copilot_review",
)
#: GitHub's reads of its issues, which are the tickets only when the tracker is GitHub.
GITHUB_ISSUE_READS: Final = {"github_issue_read", "github_list_issues", "github_search_issues"}


def _ruleset(canopy_env: CanopyEnv, agent: str) -> list[tuple[str, str, str]]:
    rendered = definitions.sources(config.load(canopy_env.root, canopy_env.user_file))[f"agents/{agent}.md"]
    return permission_rules(rendered.decode())


#: The overseer's tools, as the runtime names them to it: `canopy_dispatch`, ... (DESIGN §27).
CANOPY_TOOLS: Final = [servers.tool_name(mcp.SERVER, tool.name) for tool in mcp.TOOLS]


@pytest.mark.parametrize("provider", ["jira", "github"])
def test_the_overseer_may_call_each_of_canopys_tools_by_name_and_has_no_shell(
    canopy_env: CanopyEnv,
    provider: str,
) -> None:
    _set_provider(canopy_env, provider)
    ruleset = _ruleset(canopy_env, agents.OVERSEER)
    assert [_opencode_action(ruleset, tool, "*") for tool in CANOPY_TOOLS] == ["allow"] * len(CANOPY_TOOLS)
    # Each by its exact name: a pattern would also allow another server's tools, one named `canopy_x` say.
    assert sorted(p for p, _, action in ruleset if p.startswith("canopy") and action == "allow") == sorted(CANOPY_TOOLS)
    # No command, `canopy`'s and `treehouse status` included: the state block holds the pool.
    for command in ("canopy decide PROJ-1 wait --rationale x", "treehouse status --json", "ls"):
        assert _opencode_action(ruleset, "bash", command) == "deny", command


@pytest.mark.parametrize("agent", sorted(set(runtime_definitions.agent_names()) - {agents.OVERSEER}))
def test_no_other_agent_may_call_canopys_tools(canopy_env: CanopyEnv, agent: str) -> None:
    ruleset = _ruleset(canopy_env, agent)
    for tool in [*CANOPY_TOOLS, "canopy_anything"]:
        assert _opencode_disabled(ruleset, tool), tool


@pytest.mark.parametrize("agent", sorted(set(runtime_definitions.agent_names()) - {agents.CHORE}))
def test_no_agent_is_sent_the_github_tools_no_prompt_asks_for(canopy_env: CanopyEnv, agent: str) -> None:
    # OpenCode leaves a tool its rules deny whole out of the request (MEASUREMENTS 2026-10-19 F42), which is what this
    # cuts: each schema is sent on every call.
    ruleset = _ruleset(canopy_env, agent)
    assert [tool for tool in UNASKED_GITHUB_TOOLS if not _opencode_disabled(ruleset, tool)] == []


def test_a_chore_keeps_githubs_reads_and_loses_copilot(canopy_env: CanopyEnv) -> None:
    # A chore's prompt is the operator's, and may ask for any read, such as the tags since a release; Copilot writes.
    ruleset = _ruleset(canopy_env, agents.CHORE)
    for tool in ("github_list_tags", "github_get_latest_release", "github_get_teams", "github_search_repositories"):
        assert not _opencode_disabled(ruleset, tool), tool
    assert _opencode_disabled(ruleset, "github_request_copilot_review")
    assert _opencode_disabled(ruleset, "github_assign_copilot_to_issue")


@pytest.mark.parametrize("provider", ["jira", "github"])
def test_the_overseer_is_sent_no_github_tool(canopy_env: CanopyEnv, provider: str) -> None:
    # Every tool of every server but canopy's is denied (TRUST_MODEL T6): the sources read the tracker and GitHub for
    # it (DESIGN §39).
    _set_provider(canopy_env, provider)
    ruleset = _ruleset(canopy_env, agents.OVERSEER)
    assert {tool for tool in GITHUB_TOOLS if not _opencode_disabled(ruleset, tool)} == set()


def _set_provider(canopy_env: CanopyEnv, provider: str) -> None:
    canopy_env.write_shared(canopy_env.shared_file.read_text().replace('provider = "jira"', f'provider = "{provider}"'))


#: Tools of Atlassian's server that write to Jira, and the `execute` ones that run another by name, read or write.
JIRA_WRITES: Final = (
    "addCommentToJiraIssue",
    "addWorklogToJiraIssue",
    "createIssueLink",
    "createJiraIssue",
    "editJiraIssue",
    "transitionJiraIssue",
    "execute",
    "executeJiraTool",
)


#: Tools of servers the operator's runtime config may grant, named as OpenCode names them, `<server>_<tool>`: the
#: tracker's, GitHub's, Slack's, a store's, and ones canopy knows nothing of, a `_` and a `-` in a name among them.
OTHER_SERVERS_TOOLS: Final = (
    "atlassian_getJiraIssue",
    "linear_list_issues",
    "github_get_me",
    "github_create_pull_request",
    "slack_post_message",
    "artifacts_artifact_publish",
    "my-server_do-anything",
    "my_server_read",
    "canopyx_decide",
)


@pytest.mark.parametrize("provider", ["jira", "github"])
def test_the_overseer_reaches_no_mcp_server_but_canopys_and_has_no_skill(canopy_env: CanopyEnv, provider: str) -> None:
    """It reads the journal for both worlds (DESIGN §39, TRUST_MODEL T6): no server's tool is sent it but canopy's."""
    _set_provider(canopy_env, provider)
    ruleset = _ruleset(canopy_env, agents.OVERSEER)
    jira = config.DEFAULT_TRACKER_TOOLS["jira"]
    tools = (*jira.allowed, *jira.create, *jira.pr_writes, "someToolNoPatternNames")
    for tool in (*(f"{jira.server}_{tool}" for tool in tools), *GITHUB_TOOLS, *OTHER_SERVERS_TOOLS):
        assert _opencode_disabled(ruleset, tool), tool
    # canopy's own tools are its to call still, and the built-in tools it reads with.
    for tool in (*CANOPY_TOOLS, "read", "grep", "glob"):
        assert not _opencode_disabled(ruleset, tool), tool
    # No server's resources either, which OpenCode asks `read` for: a file's read is not refused.
    assert _opencode_action(ruleset, "read", "mcp:github:repo://acme/api/contents/README.md") == "deny"
    assert _opencode_action(ruleset, "read", "/workspace/repo/README.md") == "allow"
    snapshot = definitions.ensure(canopy_env.state_dir, config.load(canopy_env.root))
    text = (snapshot / "agents" / "canopy-overseer.md").read_text()
    assert "The skill `tracker-jira` follows" not in text
    assert f'{SKILL_MARKER}    "*": deny\n' in text


def test_no_tracker_config_reopens_a_server_to_the_overseer(canopy_env: CanopyEnv) -> None:
    # The operator's `read_tools` may name anything, a write among them: nothing of the tracker's is rendered into it.
    writes = ("create_pull_request", "update_pull_request", "add_reply_to_pull_request_comment", "issue_write")
    for server in ("github", "linear"):
        names = ", ".join(f'"{write}"' for write in writes)
        canopy_env.write_private(f'[tracker]\nmcp_server = "{server}"\nread_tools = [{names}]\n')
        ruleset = _ruleset(canopy_env, agents.OVERSEER)
        for write in writes:
            assert _opencode_disabled(ruleset, f"{server}_{write}"), (server, write)


def test_the_reviewer_may_call_exactly_the_jira_read_tools(canopy_env: CanopyEnv) -> None:
    # It reads the ticket and posts nothing (DESIGN §21, TRUST_MODEL T6): Atlassian's `execute` tools, which run any
    # other by name, and a tool no pattern names fail closed under the server's wildcard deny.
    ruleset = _ruleset(canopy_env, agents.REVIEWER)
    jira = config.DEFAULT_TRACKER_TOOLS["jira"]
    reads = {f"{jira.server}_{read}" for read in jira.allowed}
    tools = (*reads, *(f"{jira.server}_{write}" for write in JIRA_WRITES), "atlassian_getConfluencePage")
    assert {tool for tool in tools if not _opencode_disabled(ruleset, tool)} == reads


@pytest.mark.parametrize(("provider", "issues"), [("jira", False), ("github", True)])
def test_the_reviewer_is_sent_githubs_issue_reads_only_when_they_are_the_tickets(
    canopy_env: CanopyEnv,
    provider: str,
    *,
    issues: bool,
) -> None:
    # It reads the PR, its discussion among it, with `pull_request_read`, and the ticket through the tracker's server.
    # On a GitHub tracker that server is the PR's too, so its GitHub tools stay as shipped.
    _set_provider(canopy_env, provider)
    sent = {tool for tool in GITHUB_TOOLS if not _opencode_disabled(_ruleset(canopy_env, agents.REVIEWER), tool)}
    shipped = permission_rules((resources.agents_dir() / f"{agents.REVIEWER}.md").read_text())
    expected = {tool for tool in GITHUB_TOOLS if not _opencode_disabled(shipped, tool)}
    assert sent == (expected if issues else expected - GITHUB_ISSUE_READS)
    assert {"github_pull_request_read", "github_get_commit", "github_list_commits"} <= sent
    # Nor what only filing or labelling an issue needs: it writes nothing.
    assert not {"github_list_issue_types", "github_list_issue_fields", "github_get_label"} & sent


@pytest.mark.parametrize(
    ("tool", "allowed"),
    [
        ("linear_list_issues", True),
        ("linear_get_issue", True),
        ("linear_create_issue", False),
        ("linear_add_comment", False),
        ("linear_save_comment", False),
        ("github_list_issues", False),
        ("github_pull_request_read", True),
    ],
)
def test_the_reviewer_keeps_a_trackers_reads_and_no_write_its_read_tools_name(tool: str, *, allowed: bool) -> None:
    # The tracker's rules sit above the reviewer's patterns (D021), so an operator's `read_tools` that names a write
    # reopens none they close, and the tracker's writes canopy knows are left out of the allows.
    bundled = (resources.agents_dir() / f"{agents.REVIEWER}.md").read_text()
    linear = agents.McpTools("linear", ("list_issues", "get_issue", "create_issue", "add_comment"), ("create_issue",))
    ruleset = permission_rules(opencode_definitions.render_reviewer_reads(bundled, linear, "linear"))
    assert _opencode_disabled(ruleset, tool) is not allowed


def test_with_no_tracker_tools_known_the_reviewer_is_rendered_as_shipped() -> None:
    # Nothing is rendered, as for the overseer: with no names to allow again, a pattern could take a read it needs.
    bundled = (resources.agents_dir() / f"{agents.REVIEWER}.md").read_text()
    assert opencode_definitions.render_reviewer_reads(bundled, None, "linear") == bundled


def test_the_chore_may_call_exactly_the_jira_read_tools(canopy_env: CanopyEnv) -> None:
    # As the reviewer: OpenCode sends none of the server's other tools, Confluence's among them, and a write no pattern
    # names fails closed under the wildcard deny (TRUST_MODEL T6).
    ruleset = _ruleset(canopy_env, agents.CHORE)
    jira = config.DEFAULT_TRACKER_TOOLS["jira"]
    reads = {f"{jira.server}_{read}" for read in jira.allowed}
    tools = (*reads, *(f"{jira.server}_{write}" for write in JIRA_WRITES), "atlassian_getConfluencePage")
    assert {tool for tool in tools if not _opencode_disabled(ruleset, tool)} == reads


@pytest.mark.parametrize("provider", ["jira", "github"])
def test_the_chore_is_sent_githubs_reads_whatever_the_tracker(canopy_env: CanopyEnv, provider: str) -> None:
    # Its prompt is the operator's, which may read GitHub's issues even when they are not the tickets.
    _set_provider(canopy_env, provider)
    sent = {tool for tool in GITHUB_TOOLS if not _opencode_disabled(_ruleset(canopy_env, agents.CHORE), tool)}
    shipped = permission_rules((resources.agents_dir() / f"{agents.CHORE}.md").read_text())
    assert sent == {tool for tool in GITHUB_TOOLS if not _opencode_disabled(shipped, tool)}
    assert sent >= GITHUB_ISSUE_READS


#: GitHub's issue tools, which only the `tracker-github` skill names: its issue reads, and what filing or labelling an
#: issue takes.
GITHUB_ISSUE_TOOLS: Final = GITHUB_ISSUE_READS | {
    "github_issue_write",
    "github_list_issue_types",
    "github_list_issue_fields",
    "github_get_label",
}
ISSUES_MARKER: Final = "  # canopy: github issue tools\n"


@pytest.mark.parametrize("provider", ["jira", "github"])
@pytest.mark.parametrize("agent", [agents.WORKER, agents.PRIVATE_WORKER, agents.PLANNER])
def test_workers_and_the_planner_lose_githubs_issue_tools_off_a_github_tracker_and_nothing_else(
    canopy_env: CanopyEnv,
    agent: str,
    provider: str,
) -> None:
    # OpenCode sends no tool a rule denies whole (MEASUREMENTS 2026-10-21 F54): each run's request is smaller by their
    # schemas. Compared with the same definition rendered without them, every other tool is sent or not as it was.
    _set_provider(canopy_env, provider)
    rendered = definitions.sources(config.load(canopy_env.root, canopy_env.user_file))[f"agents/{agent}.md"].decode()
    head, marker, tail = rendered.partition(ISSUES_MARKER)
    denials, _, rest = tail.partition("  # ")
    without = permission_rules(f"{head}{marker}  # {rest}")
    ruleset = permission_rules(rendered)
    jira = config.DEFAULT_TRACKER_TOOLS["jira"]
    tools = (*GITHUB_TOOLS, *(f"{jira.server}_{tool}" for tool in (*jira.allowed, *JIRA_WRITES)), *GIT_TOOLS)
    sent = {tool for tool in tools if not _opencode_disabled(ruleset, tool)}
    before = {tool for tool in tools if not _opencode_disabled(without, tool)}
    if provider == "github":
        assert not denials
        assert sent == before
    else:
        assert before & GITHUB_ISSUE_TOOLS
        assert sent == before - GITHUB_ISSUE_TOOLS
    assert "github_pull_request_read" in sent


#: The tracker's tools each agent's prompt names, by provider: a run must be sent each.
JIRA: Final = config.DEFAULT_TRACKER_TOOLS["jira"]
JIRA_READS: Final = frozenset(f"{JIRA.server}_{read}" for read in JIRA.allowed)
#: The overseer's names none it may call: the sources read both worlds for it (DESIGN §39).
PROMPT_TRACKER_TOOLS: Final[dict[tuple[str, str], AbstractSet[str]]] = {
    (agents.WORKER, "jira"): JIRA_READS
    | {
        f"atlassian_{tool}" for tool in ("addCommentToJiraIssue", "editJiraIssue", "createJiraIssue", "createIssueLink")
    },
    (agents.PRIVATE_WORKER, "jira"): JIRA_READS | {"atlassian_createJiraIssue"},
    (agents.REVIEWER, "jira"): JIRA_READS,
    (agents.PLANNER, "jira"): JIRA_READS,
    (agents.CHORE, "jira"): JIRA_READS,
    (agents.WORKER, "github"): GITHUB_ISSUE_READS | {"github_issue_write"},
    (agents.PRIVATE_WORKER, "github"): GITHUB_ISSUE_READS | {"github_issue_write"},
    (agents.REVIEWER, "github"): GITHUB_ISSUE_READS,
    (agents.PLANNER, "github"): GITHUB_ISSUE_READS,
    (agents.CHORE, "github"): GITHUB_ISSUE_READS,
}
#: GitHub's tools each agent's prompt names for its PRs, whatever the tracker.
PROMPT_GITHUB_TOOLS: Final[dict[str, AbstractSet[str]]] = {
    agents.WORKER: {"github_pull_request_read", "github_create_pull_request", "github_update_pull_request"},
    agents.PRIVATE_WORKER: {"github_pull_request_read", "github_create_pull_request", "github_update_pull_request"},
    agents.REVIEWER: {"github_pull_request_read", "github_get_commit", "github_list_commits"},
    agents.PLANNER: {"github_pull_request_read"},
    agents.CHORE: {"github_pull_request_read", "github_list_pull_requests", "github_get_commit", "github_list_tags"},
}


@pytest.mark.parametrize(("agent", "provider"), sorted(PROMPT_TRACKER_TOOLS))
def test_each_agent_is_sent_each_tool_its_prompt_names(canopy_env: CanopyEnv, agent: str, provider: str) -> None:
    # The rules leave out every tool no prompt asks for; a run that lost one its prompt names would fail on it, with
    # `tool not found`. On defaults, workers drafting their PR replies.
    _set_provider(canopy_env, provider)
    ruleset = _ruleset(canopy_env, agent)
    named = PROMPT_TRACKER_TOOLS[agent, provider] | PROMPT_GITHUB_TOOLS[agent]
    assert sorted(tool for tool in named if _opencode_disabled(ruleset, tool)) == []


#: GitHub's tools the planner may call when the tracker is GitHub: its reads of issues and PRs,
#: and the signed-in user. The code they read in their desks.
PLANNER_GITHUB_READS: Final = {
    "github_get_me",
    "github_issue_read",
    "github_list_issues",
    "github_search_issues",
    "github_list_issue_types",
    "github_get_label",
    "github_pull_request_read",
    "github_list_pull_requests",
    "github_search_pull_requests",
}
#: The tools the private worker opens, updates, and replies on its PRs with, through GitHub's server.
GITHUB_PR_WRITES: Final = ("create_pull_request", "update_pull_request", "add_reply_to_pull_request_comment")


def test_with_a_github_tracker_the_planner_reads_and_writes_nothing(canopy_env: CanopyEnv) -> None:
    # GitHub's server is the tracker's, the one the private worker's PRs go through too: of its tools, the planner gets
    # only the reads (DESIGN §25, TRUST_MODEL T6).
    canopy_env.configure(canopy_env.shared_file, {"tracker": {"provider": "github"}})
    path = f"agents/{agents.PLANNER}.md"
    rendered = definitions.sources(config.load(canopy_env.root, canopy_env.user_file))[path].decode()
    rules = _rules_in(rendered)
    assert {tool for tool in GITHUB_TOOLS if _allowed(rules, tool)} == PLANNER_GITHUB_READS


def test_the_planner_gets_no_write_canopy_knows_from_an_operators_read_tools(canopy_env: CanopyEnv) -> None:
    # An operator's list as canopy's default for GitHub once was, the private worker's PR tools among the reads, and
    # its create tool too.
    canopy_env.configure(canopy_env.shared_file, {"tracker": {"provider": "github"}})
    read_tools = ["issue_read", *GITHUB_PR_WRITES, "issue_write"]
    canopy_env.configure(canopy_env.user_file, {"tracker": {"read_tools": read_tools}})
    # Its replies posted, so that the private worker keeps the reply tool: drafting them denies it.
    canopy_env.write_private('[trust]\nreview_replies = "post"\n')
    files = definitions.sources(config.load(canopy_env.root, canopy_env.user_file))
    rules = _rules_in(files[f"agents/{agents.PLANNER}.md"].decode())
    assert [tool for tool in read_tools if _allowed(rules, f"github_{tool}")] == ["issue_read"]
    private = _rules_in(files[f"agents/{agents.PRIVATE_WORKER}.md"].decode())
    assert [tool for tool in read_tools if _allowed(private, f"github_{tool}")] == read_tools


@pytest.mark.parametrize("agent", [agents.PLANNER, agents.PRIVATE_WORKER])
def test_an_operators_read_tools_leave_the_private_worker_its_pr_tools(canopy_env: CanopyEnv, agent: str) -> None:
    # `tracker.read_tools` names the reads; the PR tools are the provider's, as its create tools are.
    canopy_env.configure(canopy_env.shared_file, {"tracker": {"provider": "github"}})
    canopy_env.configure(canopy_env.user_file, {"tracker": {"read_tools": ["issue_read"]}})
    canopy_env.write_private('[trust]\nreview_replies = "post"\n')
    rendered = definitions.sources(config.load(canopy_env.root, canopy_env.user_file))[f"agents/{agent}.md"].decode()
    rules = _rules_in(rendered)
    assert _allowed(rules, "github_issue_read")
    assert not _allowed(rules, "github_list_issues")
    for tool in GITHUB_PR_WRITES:
        assert _allowed(rules, f"github_{tool}") is (agent == agents.PRIVATE_WORKER), tool


def test_the_overseer_has_no_todo_list_and_no_skill_tool() -> None:
    # It reads no tracker, so it has no skill to load (DESIGN §39).
    bundled = (resources.agents_dir() / f"{agents.OVERSEER}.md").read_text()
    ruleset = permission_rules(opencode_definitions.render_overseer(bundled, "Decide.\n"))
    assert _opencode_disabled(ruleset, "todowrite")
    assert _opencode_disabled(ruleset, "skill")


@pytest.mark.parametrize(
    ("agent", "provider", "tracker_posts", "issue_comments"),
    [
        ("canopy-worker", "jira", False, True),
        ("canopy-worker", "jira", True, False),
        (agents.PRIVATE_WORKER, "jira", False, False),
        # GitHub's server is the tracker's then, and the tracker's rules allow the private worker its PR tools by name:
        # the reply tool among them is denied after them.
        (agents.PRIVATE_WORKER, "github", False, False),
    ],
)
def test_under_approve_workers_lose_the_tools_that_comment(
    canopy_env: CanopyEnv,
    agent: str,
    provider: str,
    *,
    tracker_posts: bool,
    issue_comments: bool,
) -> None:
    """Under `trust.review_replies = "approve"` a worker drafts its comments (DESIGN §29); denied by name in depth."""
    path = f"agents/{agent}.md"
    canopy_env.configure(canopy_env.shared_file, {"tracker": {"provider": provider}})
    canopy_env.write_private('[trust]\nreview_replies = "post"\n')
    before = definitions.sources(config.load(canopy_env.root, canopy_env.user_file))[path].decode()
    assert _allowed(_rules_in(before), "github_add_reply_to_pull_request_comment")
    # The private worker's bash already denies every `gh` command but those that read a PR.
    assert _allowed(_rules_in(before, "bash"), "gh pr comment 7 --body x") is (agent == "canopy-worker")
    canopy_env.configure(
        canopy_env.private_file,
        {"trust": APPROVE, **({"connect": TRACKER_POSTS} if tracker_posts else {})},
    )
    rendered = definitions.sources(config.load(canopy_env.root, canopy_env.user_file))[path].decode()
    tools, bash = _rules_in(rendered), _rules_in(rendered, "bash")
    assert not _allowed(tools, "github_add_reply_to_pull_request_comment")
    assert not _allowed(tools, "github_add_comment_to_pending_review")
    assert not _allowed(bash, "gh pr comment 7 --body x")
    assert _allowed(tools, "github_add_issue_comment") is issue_comments
    assert _allowed(bash, "gh issue comment 1 --body x") is issue_comments
    assert _allowed(tools, "github_create_pull_request")
    assert _allowed(tools, "github_update_pull_request")
    assert _allowed(bash, "git push origin HEAD:refs/heads/agent/PROJ-1-x")


#: Each key of `runtime.models`, and the agents it chooses for.
MODEL_ROLES: Final = [
    ("worker", (agents.WORKER, agents.PRIVATE_WORKER)),
    ("planner", (agents.PLANNER,)),
    ("reviewer", (agents.REVIEWER,)),
    ("overseer", (agents.OVERSEER,)),
    ("chore", (agents.CHORE, agents.EXPLORATION)),
]


@pytest.mark.parametrize(("role", "chosen"), MODEL_ROLES)
def test_each_agents_model_is_rendered_into_its_definitions_and_no_others(
    canopy_env: CanopyEnv,
    role: str,
    chosen: Collection[str],
) -> None:
    before = config.load(canopy_env.root, canopy_env.user_file)
    canopy_env.configure(canopy_env.user_file, {"runtime": {"models": {role: "acme/fake-model-1"}}})
    cfg = config.load(canopy_env.root, canopy_env.user_file)
    rendered = definitions.sources(cfg)
    for agent in runtime_definitions.agent_names():
        frontmatter = rendered[f"agents/{agent}.md"].decode().split("---")[1]
        assert ('\nmodel: "acme/fake-model-1"\n' in frontmatter) == (agent in chosen), agent
    # Only those definitions change, so each set of models gets a snapshot of its own (D040).
    shipped = definitions.sources(before)
    assert sorted(rel for rel in rendered if rendered[rel] != shipped[rel]) == sorted(f"agents/{a}.md" for a in chosen)
    assert definitions.digest(cfg) != definitions.digest(before)


def test_no_model_chosen_renders_none_and_the_runtimes_default_stands(canopy_env: CanopyEnv) -> None:
    rendered = definitions.sources(config.load(canopy_env.root, canopy_env.user_file))
    assert not [rel for rel in rendered if rel.startswith("agents/") and b"\nmodel:" in rendered[rel]]


def test_each_set_of_models_gets_a_digest_of_its_own(canopy_env: CanopyEnv) -> None:
    digests = set()
    for model in ("acme/fake-model-1", "acme/fake-model-2"):
        canopy_env.configure(canopy_env.user_file, {"runtime": {"models": {"worker": model}}})
        digests.add(definitions.digest(config.load(canopy_env.root, canopy_env.user_file)))
    assert len(digests) == 2


def test_the_worker_definition_as_rendered_with_a_model(
    canopy_env: CanopyEnv,
    markdown_snapshot: SnapshotAssertion,
) -> None:
    canopy_env.write_private('[runtime.models]\nworker = "acme/fake-model-1"\n')
    files = definitions.sources(config.load(canopy_env.root))
    assert files[f"agents/{agents.WORKER}.md"].decode() == markdown_snapshot


def test_each_set_of_variants_gets_a_digest_of_its_own(canopy_env: CanopyEnv) -> None:
    digests = set()
    for model in ("acme/fake-model-1", "acme/fake-model-1@high", "acme/fake-model-1@low"):
        canopy_env.configure(canopy_env.user_file, {"runtime": {"models": {"worker": model}}})
        digests.add(definitions.digest(config.load(canopy_env.root, canopy_env.user_file)))
    assert len(digests) == 3


def test_a_chores_own_copy_as_rendered_with_its_model_and_variant(
    canopy_env: CanopyEnv,
    markdown_snapshot: SnapshotAssertion,
) -> None:
    """A chore with a model of its own gets a copy of the chore's definition, `canopy-chore-<name>` (DESIGN §19)."""
    canopy_env.write_private(
        '[runtime.models]\nchore = "acme/fake-model-1"\n\n'
        '[chores.triage]\nprompt = "~/triage.md"\nevery_minutes = 60\nmodel = "acme/fake-model-2@high"\n',
    )
    files = definitions.sources(config.load(canopy_env.root))
    copy = files[f"agents/{agents.chore_agent('triage')}.md"].decode()
    assert copy == markdown_snapshot
    # Nothing else of it differs from the chore's definition, which keeps `runtime.models.chore`.
    chore = files[f"agents/{agents.CHORE}.md"].decode()
    assert copy.replace('"acme/fake-model-2"\nvariant: "high"', '"acme/fake-model-1"') == chore
