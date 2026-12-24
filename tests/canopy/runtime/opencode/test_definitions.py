"""canopy's agent definitions in OpenCode's format: what is rendered into them, and a file that cannot take it."""

from collections.abc import Callable
from dataclasses import replace
from typing import Final

import pytest

from canopy.infra import resources
from canopy.runtime import agents
from canopy.runtime.opencode import definitions

PROMPT_MARKER: Final = "<!-- canopy: overseer prompt -->\n"
BODY_MARKER: Final = "<!-- canopy: prompt -->\n"
SKILL_MARKER: Final = "    # canopy: skill rule\n"
READS_MARKER: Final = "  # canopy: tracker reads\n"
ISSUES_MARKER: Final = "  # canopy: github issue tools\n"
ARTIFACT_TOOLS_MARKER: Final = "  # canopy: artifact tools\n"
ARTIFACT_SKILL_MARKER: Final = "    # canopy: artifact skill\n"
#: The denial of GitHub's issue tools, as rendered for both workers and the planner off a GitHub tracker.
ISSUE_DENIALS: Final = "".join(
    f'  "*{tool}*": deny\n'
    for tool in (
        "issue_read",
        "list_issues",
        "search_issues",
        "issue_write",
        "list_issue_types",
        "list_issue_fields",
        "get_label",
    )
)
#: The agents that deny GitHub's issue tools off a GitHub tracker.
ISSUE_AGENTS: Final = [agents.WORKER, agents.PRIVATE_WORKER, agents.PLANNER]
TEMPERATURE_AGENTS: Final = [agents.REVIEWER, agents.OVERSEER]


def test_the_bundled_files_are_the_agents_skills_and_plugins_by_their_place_in_a_config_directory() -> None:
    files = definitions.bundled()
    for name in definitions.agent_names():
        assert files[f"agents/{name}.md"] == (resources.agents_dir() / f"{name}.md").read_bytes()
    for skill in resources.skills_dir().iterdir():
        assert files[f"skills/{skill.name}/SKILL.md"] == (skill / "SKILL.md").read_bytes()
    # OpenCode loads a config directory's `plugins/*.js` (DESIGN §33).
    assert files["plugins/canopy.js"] == (resources.plugins_dir() / "canopy.js").read_bytes()
    assert [rel for rel in files if rel.startswith("plugins/")] == ["plugins/canopy.js"]
    assert agents.WORKER in definitions.agent_names()
    assert agents.OVERSEER in definitions.agent_names()


#: Rules that render nothing but the overseer's prompt; a test replaces what it renders.
PLAIN: Final = agents.Rules(
    tracker_tools=None,
    rebase=False,
    worker_drafts=agents.Drafts(approve=False, ticket_comments=True),
    private_drafts=agents.Drafts(approve=False, ticket_comments=False),
    temperatures={},
    overseer_prompt="Decide.\n",
    tracker_provider="no-such-tracker",
    bash_allows={},
    artifacts=None,
    models={},
    chore_agents=(),
    bodies={},
)


def test_render_writes_the_rules_into_the_agents_it_names() -> None:
    files = definitions.bundled()
    rendered = definitions.render(
        files,
        replace(
            PLAIN,
            tracker_tools=agents.McpTools("tracker", ("read",)),
            rebase=True,
            worker_drafts=agents.Drafts(approve=True, ticket_comments=True),
            temperatures={agents.REVIEWER: 0.3, agents.OVERSEER: None},
        ),
    )
    text = {name: rendered[f"agents/{name}.md"].decode() for name in definitions.agent_names()}
    assert '  "tracker_*": deny\n  "tracker_read": allow\n' in text[agents.PRIVATE_WORKER]
    assert '  "tracker_read": allow\n' in text[agents.PLANNER]
    # Both workers and the planner deny GitHub's issue tools: the tracker is not GitHub.
    for agent in ISSUE_AGENTS:
        assert f"{ISSUES_MARKER}{ISSUE_DENIALS}" in text[agent], agent
    # The overseer is rendered nothing of the tracker's: it denies every server but canopy's as shipped (DESIGN §39).
    assert "tracker_" not in text[agents.OVERSEER]
    # The reviewer denies GitHub's issue reads, ahead of its patterns.
    assert (
        f'{READS_MARKER}  "*issue_read*": deny\n  "*list_issues*": deny\n  "*search_issues*": deny\n'
        '  "tracker_*": deny\n  "tracker_read": allow\n'
    ) in text[agents.REVIEWER]
    assert "--force-with-lease" in text[agents.WORKER]
    assert '"*reply_to_pull_request_comment*": deny' in text[agents.WORKER]
    assert '"*reply_to_pull_request_comment*": deny' not in text[agents.PRIVATE_WORKER]
    # And the chore, keeping GitHub's issue reads: its prompt is the operator's.
    assert f'{READS_MARKER}  "tracker_*": deny\n  "tracker_read": allow\n' in text[agents.CHORE]
    assert "\ntemperature: 0.3\n" in text[agents.REVIEWER]
    assert "\ntemperature:" not in text[agents.OVERSEER]
    assert text[agents.OVERSEER].endswith("---\n\nDecide.\n")
    # The input is left as it was.
    assert files == definitions.bundled()


def test_the_overseer_gets_no_trackers_skill_though_canopy_ships_one_and_no_skill_tool() -> None:
    # The `tracker` source reads the tracker (DESIGN §39): nothing is left to load, and OpenCode sends no tool a rule
    # denies whole.
    files = {
        "agents/canopy-overseer.md": (
            f"---\npermission:\n{SKILL_MARKER}{READS_MARKER}{ARTIFACT_TOOLS_MARKER}---\n{PROMPT_MARKER}".encode()
        ),
        "skills/tracker-jira/SKILL.md": b"---\nname: tracker-jira\n---\nUse JQL.\n",
    }
    overseer = definitions.render(files, replace(PLAIN, tracker_provider="jira"))["agents/canopy-overseer.md"].decode()
    head, reads = overseer.split(READS_MARKER)
    assert head == f'---\npermission:\n{SKILL_MARKER}    "*": deny\n'
    assert reads.endswith(f"{ARTIFACT_TOOLS_MARKER}---\nDecide.\n")


@pytest.mark.parametrize("agent", TEMPERATURE_AGENTS)
def test_a_definition_without_its_temperature_line_is_refused(agent: str) -> None:
    bundled = (resources.agents_dir() / f"{agent}.md").read_text()
    with pytest.raises(agents.DefinitionsError, match="no line"):
        definitions.render_temperature(bundled.replace("# canopy: temperature\n", ""), agent, 0.1)


def test_a_worker_definition_without_its_rebase_line_is_refused() -> None:
    bundled = (resources.agents_dir() / "canopy-worker.md").read_text()
    with pytest.raises(agents.DefinitionsError, match="no line"):
        definitions.render_rebase(bundled.replace("    # canopy: rebase rules\n", ""), "canopy-worker", rebase=False)


def test_the_overseer_prompt_stands_alone_and_its_skill_tool_is_denied() -> None:
    head = f"---\npermission:\n{SKILL_MARKER}---\n\n{PROMPT_MARKER}"
    assert definitions.render_overseer(f"{head}stub\n", "# canopy overseer\n\nDecide.\n") == (
        f'---\npermission:\n{SKILL_MARKER}    "*": deny\n---\n\n# canopy overseer\n\nDecide.\n'
    )


@pytest.mark.parametrize("marker", [PROMPT_MARKER, SKILL_MARKER])
def test_an_overseer_definition_without_a_marked_line_is_refused(marker: str) -> None:
    bundled = (resources.agents_dir() / "canopy-overseer.md").read_text()
    with pytest.raises(agents.DefinitionsError, match="no line"):
        definitions.render_overseer(bundled.replace(marker, ""), "# canopy overseer\n")


def test_a_runs_fixed_instructions_replace_its_agents_stub_and_no_other_agents() -> None:
    files = definitions.bundled()
    rendered = definitions.render(files, replace(PLAIN, bodies={agents.WORKER: "\n# canopy worker\n\nWork.\n\n"}))
    head, _, _ = files[f"agents/{agents.WORKER}.md"].decode().partition(BODY_MARKER)
    assert rendered[f"agents/{agents.WORKER}.md"].decode() == f"{head}# canopy worker\n\nWork.\n"
    private = files[f"agents/{agents.PRIVATE_WORKER}.md"].decode()
    assert rendered[f"agents/{agents.PRIVATE_WORKER}.md"].decode() == private.replace(BODY_MARKER, "")


@pytest.mark.parametrize("agent", agents.BODIED)
def test_without_a_body_a_definition_keeps_its_stub_and_loses_only_the_marked_line(agent: str) -> None:
    shipped = definitions.bundled()[f"agents/{agent}.md"].decode()
    rendered = definitions.render(definitions.bundled(), PLAIN)[f"agents/{agent}.md"].decode()
    assert BODY_MARKER in shipped
    assert rendered == shipped.replace(BODY_MARKER, "")


@pytest.mark.parametrize("agent", agents.BODIED)
def test_a_definition_that_takes_a_body_without_its_marked_line_is_refused(agent: str) -> None:
    bundled = (resources.agents_dir() / f"{agent}.md").read_text()
    with pytest.raises(agents.DefinitionsError, match="no line"):
        definitions.render_body(bundled.replace(BODY_MARKER, ""), agent, "Work.\n")


#: The agents whose tracker reads are rendered as the reviewer's, and the function that renders them.
READERS: Final[dict[str, Callable[[str, agents.McpTools | None, str], str]]] = {
    agents.REVIEWER: definitions.render_reviewer_reads,
    agents.CHORE: definitions.render_chore_reads,
}


@pytest.mark.parametrize("agent", sorted(READERS))
@pytest.mark.parametrize("tools", [None, agents.McpTools("tracker", ("read",))])
def test_a_readers_definition_without_its_tracker_reads_line_is_refused(
    agent: str,
    tools: agents.McpTools | None,
) -> None:
    bundled = (resources.agents_dir() / f"{agent}.md").read_text()
    with pytest.raises(agents.DefinitionsError, match=rf"{agent}\.md has no line"):
        READERS[agent](bundled.replace(READS_MARKER, ""), tools, "jira")


@pytest.mark.parametrize("agent", sorted(READERS))
def test_a_github_tracker_leaves_a_readers_rules_as_shipped(agent: str) -> None:
    # The server is the one it reads PRs through; its patterns govern it.
    bundled = (resources.agents_dir() / f"{agent}.md").read_text()
    assert READERS[agent](bundled, agents.McpTools("github", ("issue_read",)), "github") == bundled


def test_the_chore_keeps_githubs_issue_reads_off_a_github_tracker() -> None:
    # Unlike the reviewer's: a chore's prompt is the operator's, and may read GitHub's issues whatever the tracker.
    bundled = (resources.agents_dir() / f"{agents.CHORE}.md").read_text()
    rendered = definitions.render_chore_reads(bundled, agents.McpTools("atlassian", ("getJiraIssue",)), "jira")
    rules = rendered.split(READS_MARKER, 1)[1].split("  # ", 1)[0]
    assert rules == '  "atlassian_*": deny\n  "atlassian_getJiraIssue": allow\n'


def test_a_worker_definition_without_its_reply_lines_is_refused() -> None:
    bundled = (resources.agents_dir() / "canopy-worker.md").read_text()
    with pytest.raises(agents.DefinitionsError, match="reply rules"):
        definitions.render_replies(
            bundled.replace("  # canopy: reply tools\n", ""),
            "canopy-worker",
            approve=False,
            ticket_comments=True,
        )


BASH_ALLOWS_MARKER: Final = "    # canopy: bash allows\n"


def test_bash_allows_are_the_last_of_the_overseers_bash_rules() -> None:
    # The last matching rule wins (D021): each allow beats `"*": deny`, and no rule of canopy's comes after to beat it.
    allows = ("jira issue list *", "jira issue view *")
    rendered = definitions.render(definitions.bundled(), replace(PLAIN, bash_allows={agents.OVERSEER: allows}))
    text = rendered[f"agents/{agents.OVERSEER}.md"].decode()
    bash = text.split("\n  bash:\n", 1)[1].split("\n  todowrite:", 1)[0]
    rules = [line for line in bash.splitlines() if line.startswith('    "')]
    # The overseer has no shell of its own (DESIGN §27): only the operator's allows follow the deny.
    assert rules == [
        '    "*": deny',
        '    "jira issue list *": allow',
        '    "jira issue view *": allow',
    ]
    assert f'{BASH_ALLOWS_MARKER}    "jira issue list *": allow\n    "jira issue view *": allow\n  #' in text


def test_no_bash_allows_render_the_overseer_as_none_did() -> None:
    files = definitions.bundled()
    none = definitions.render(files, PLAIN)
    assert definitions.render(files, replace(PLAIN, bash_allows={agents.OVERSEER: ()})) == none
    assert f"{BASH_ALLOWS_MARKER}  #" in none[f"agents/{agents.OVERSEER}.md"].decode()


@pytest.mark.parametrize("agent", [agents.WORKER, agents.PRIVATE_WORKER])
def test_bash_allows_are_the_last_of_a_workers_bash_rules(agent: str) -> None:
    # A worker's shell runs every command but those it denies; an allow comes after every deny, so it beats them.
    rendered = definitions.render(definitions.bundled(), replace(PLAIN, bash_allows={agent: ("jira issue view *",)}))
    text = rendered[f"agents/{agent}.md"].decode()
    bash = text.split("\n  bash:\n", 1)[1].split("\n  #", 1)[0]
    rules = [line for line in bash.splitlines() if line.startswith('    "')]
    assert rules[-1] == '    "jira issue view *": allow'


def test_bash_allows_are_the_planners_only_bash_rules_but_its_deny() -> None:
    # The planner's shell denies every command, so an allow, after the catch-all, is all it runs.
    allowing = replace(PLAIN, bash_allows={agents.PLANNER: ("jira issue view *",)})
    rendered = definitions.render(definitions.bundled(), allowing)
    text = rendered[f"agents/{agents.PLANNER}.md"].decode()
    bash = text.split("\n  bash:\n", 1)[1].split("\n  #", 1)[0]
    rules = [line for line in bash.splitlines() if line.startswith('    "')]
    assert rules == ['    "*": deny', '    "jira issue view *": allow']


@pytest.mark.parametrize("agent", [agents.REVIEWER, agents.CHORE])
def test_no_agent_without_a_shell_takes_bash_allows(agent: str) -> None:
    rules = replace(PLAIN, bash_allows={agent: ("jira issue list *",)})
    with pytest.raises(agents.DefinitionsError, match=rf"{agent}\.md has no line '# canopy: bash allows'"):
        definitions.render(definitions.bundled(), rules)


@pytest.mark.parametrize("allow", ['jira": allow\n    "*', "sh -c 'x'", "*", "jira issue list ", ""])
def test_a_bash_allow_canopy_would_not_render_is_refused(allow: str) -> None:
    rules = replace(PLAIN, bash_allows={agents.OVERSEER: (allow,)})
    with pytest.raises(agents.DefinitionsError, match="is not a bash rule canopy renders"):
        definitions.render(definitions.bundled(), rules)


@pytest.mark.parametrize("agent", ISSUE_AGENTS)
@pytest.mark.parametrize("tools", [None, agents.McpTools("tracker", ("read",))])
def test_a_definition_without_its_github_issue_tools_line_is_refused(agent: str, tools: agents.McpTools | None) -> None:
    bundled = (resources.agents_dir() / f"{agent}.md").read_text()
    with pytest.raises(agents.DefinitionsError, match=rf"{agent}\.md has no line '# canopy: github issue tools'"):
        definitions.render_github_issues(bundled.replace(ISSUES_MARKER, ""), f"{agent}.md", tools, "jira")


@pytest.mark.parametrize("agent", ISSUE_AGENTS)
@pytest.mark.parametrize(
    ("tools", "provider"),
    [(agents.McpTools("github", ("issue_read",)), "github"), (None, "linear")],
)
def test_a_github_tracker_or_none_known_leaves_githubs_issue_tools(
    agent: str,
    tools: agents.McpTools | None,
    provider: str,
) -> None:
    # On GitHub the issues are the tickets; with no tracker tools known, a pattern could take one of the tracker's.
    bundled = (resources.agents_dir() / f"{agent}.md").read_text()
    assert definitions.render_github_issues(bundled, agent, tools, provider) == bundled


@pytest.mark.parametrize("agent", ISSUE_AGENTS)
def test_a_pattern_that_matches_a_known_tracker_tool_is_left_out(agent: str) -> None:
    # Linear's own `list_issues` would be denied with GitHub's, and the public worker allows no tracker tool by name to
    # win it back: GitHub's `list_issues` stays instead.
    bundled = (resources.agents_dir() / f"{agent}.md").read_text()
    linear = agents.McpTools("linear", ("list_issues", "get_issue"), ("create_issue",))
    rendered = definitions.render_github_issues(bundled, agent, linear, "linear")
    rules = rendered.split(ISSUES_MARKER, 1)[1].split("  # ", 1)[0]
    assert rules == ISSUE_DENIALS.replace('  "*list_issues*": deny\n', "")


#: The agents whose definition is rendered with the store's server: an exploration's round denies every server's tools.
STORE_AGENTS: Final = [name for name in definitions.agent_names() if name != agents.EXPLORATION]
#: A store on a server called `louvre` that the public worker publishes to (DESIGN §38).
STORE: Final = agents.Publishing("louvre", ("artifact_publish", "thread_resolve"), frozenset({agents.WORKER}))


@pytest.mark.parametrize("agent", STORE_AGENTS)
def test_without_a_store_each_definition_stays_as_shipped(agent: str) -> None:
    bundled = (resources.agents_dir() / f"{agent}.md").read_text()
    assert definitions.render_artifacts(bundled, agent, None) == bundled


@pytest.mark.parametrize("agent", STORE_AGENTS)
def test_the_store_is_denied_whole_and_only_a_publishing_agent_gets_its_tools_and_skill(agent: str) -> None:
    bundled = (resources.agents_dir() / f"{agent}.md").read_text()
    rendered = definitions.render_artifacts(bundled, agent, STORE)
    tools = '  "louvre_artifact_publish": allow\n  "louvre_thread_resolve": allow\n' if agent == agents.WORKER else ""
    assert f'{ARTIFACT_TOOLS_MARKER}  "louvre_*": deny\n{tools}' in rendered
    skill = '    "canopy-artifacts": allow\n'
    assert (f"{ARTIFACT_SKILL_MARKER}{skill}" in rendered) is (agent == agents.WORKER)
    assert '    "canopy-artifacts": deny\n' in rendered


def test_a_definition_without_its_artifact_lines_is_refused() -> None:
    bundled = (resources.agents_dir() / f"{agents.WORKER}.md").read_text()
    with pytest.raises(agents.DefinitionsError, match="artifact tools"):
        definitions.render_artifacts(bundled.replace(ARTIFACT_TOOLS_MARKER, ""), agents.WORKER, None)
    with pytest.raises(agents.DefinitionsError, match="artifact skill"):
        definitions.render_artifacts(bundled.replace(ARTIFACT_SKILL_MARKER, ""), agents.WORKER, STORE)


@pytest.mark.parametrize("agent", definitions.agent_names())
def test_each_agent_is_rendered_with_its_model_in_its_frontmatter(agent: str) -> None:
    rendered = definitions.render(
        definitions.bundled(),
        replace(PLAIN, models={agent: agents.Model("acme/fake-model-1")}),
    )
    text = rendered[f"agents/{agent}.md"].decode()
    frontmatter = text.split("---")[1]
    assert '\nmodel: "acme/fake-model-1"\n' in frontmatter
    # No other agent's definition names one.
    assert [rel for rel in rendered if b"\nmodel: " in rendered[rel]] == [f"agents/{agent}.md"]


def test_a_definition_without_its_model_line_is_refused() -> None:
    bundled = (resources.agents_dir() / "canopy-worker.md").read_text()
    with pytest.raises(agents.DefinitionsError, match="has no line '# canopy: model'"):
        definitions.render_model(bundled.replace("# canopy: model\n", ""), "canopy-worker", agents.Model("acme/x"))


@pytest.mark.parametrize("model", ['acme/x"\npermission: allow', "acme", "/x", "acme/x y", ""])
def test_a_model_canopy_would_not_render_is_refused(model: str) -> None:
    with pytest.raises(agents.DefinitionsError, match="is not a model canopy renders"):
        definitions.render(definitions.bundled(), replace(PLAIN, models={agents.WORKER: agents.Model(model)}))


def test_a_variant_is_rendered_beside_its_model() -> None:
    model = agents.Model("acme/fake-model-1", "high")
    rendered = definitions.render(definitions.bundled(), replace(PLAIN, models={agents.WORKER: model}))
    frontmatter = rendered["agents/canopy-worker.md"].decode().split("---")[1]
    assert '\nmodel: "acme/fake-model-1"\nvariant: "high"\n' in frontmatter


def test_a_model_is_set_in_place_of_the_one_written_before_and_taken_out_again() -> None:
    """What a chore's installed agent gets each time the chore runs (DESIGN §19)."""
    shipped = (resources.agents_dir() / "canopy-chore.md").read_text()
    first = definitions.set_model(shipped, "x", agents.Model("acme/fake-model-1", "high"))
    assert '\n# canopy: model\nmodel: "acme/fake-model-1"\nvariant: "high"\npermission:\n' in first
    second = definitions.set_model(first, "x", agents.Model("acme/fake-model-2"))
    assert second == shipped.replace("# canopy: model\n", '# canopy: model\nmodel: "acme/fake-model-2"\n')
    assert definitions.set_model(second, "x", agents.Model("acme/fake-model-2")) == second
    assert definitions.set_model(second, "x", None) == shipped
    # A definition with no marked line takes none, and is left alone while there is none to write.
    unmarked = shipped.replace("# canopy: model\n", "")
    assert definitions.set_model(unmarked, "x", None) == unmarked
    with pytest.raises(agents.DefinitionsError, match="x has no line '# canopy: model'"):
        definitions.set_model(unmarked, "x", agents.Model("acme/fake-model-1"))


@pytest.mark.parametrize("variant", ['high"\npermission: allow', "1high", "hi gh", ""])
def test_a_variant_canopy_would_not_render_is_refused(variant: str) -> None:
    model = agents.Model("acme/fake-model-1", variant)
    with pytest.raises(agents.DefinitionsError, match="is not a variant canopy renders"):
        definitions.render(definitions.bundled(), replace(PLAIN, models={agents.WORKER: model}))


def test_a_chore_with_a_model_of_its_own_gets_a_copy_of_the_chores_definition_with_it() -> None:
    """One definition holds one model, so a chore on its own runs a copy made for it (DESIGN §19)."""
    own = agents.chore_agent("triage")
    rules = replace(
        PLAIN,
        models={agents.CHORE: agents.Model("acme/fake-model-1"), own: agents.Model("acme/fake-model-2", "low")},
        chore_agents=(own,),
    )
    rendered = definitions.render(definitions.bundled(), rules)
    chore = rendered["agents/canopy-chore.md"].decode()
    copy = rendered[f"agents/{own}.md"].decode()
    assert '\nmodel: "acme/fake-model-1"\n' in chore
    assert '\nmodel: "acme/fake-model-2"\nvariant: "low"\n' in copy
    # Everything else is the chore's, as rendered.
    assert copy.replace('model: "acme/fake-model-2"\nvariant: "low"', 'model: "acme/fake-model-1"') == chore
