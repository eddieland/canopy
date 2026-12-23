---
# OpenCode agent definition. Agent runs load it from canopy's definitions directory (DESIGN §13, D040).
# Rules follow D021: the last matching rule wins, and `deny` is enforced under `opencode run`. Scalars are used where a
# whole tool is denied, since a repository's config cannot loosen a scalar canopy sets (D044).
# A chore reads and reports (DESIGN §19, TRUST_MODEL T6): its only output is its result. A chore that runs the
# operator's own tools gets its own copy of this definition in the operator's runtime config, with bash allowed for
# exactly those tools, never in a repository's `.opencode/`.
description: canopy chore. Recurring read-only check the operator defines; reports findings, changes nothing.
mode: primary
# canopy: model
model: "acme/fake-model-2"
variant: "high"
permission:
  edit: deny
  # It reads its history through its tool, below, not a shell.
  bash: deny
  # No web tools: fetched and searched pages are text anyone can shape, the easiest way to steer an agent
  # (TRUST_MODEL T1, D077).
  webfetch: deny
  websearch: deny
  codesearch: deny
  # OpenCode 2's code mode runs the model's JavaScript, which can make HTTP requests of its own, so it is a web
  # tool too (D077). An MCP server reached only through it is then out of reach: give it `codemode: false`.
  execute: deny
  # Reads outside its directory are denied, except in the skill directories of the operator's home, where OpenCode 1
  # finds them: loading a skill reads its SKILL.md whatever this says, and these let the agent read the files beside it,
  # its references and scripts. It writes nothing, so reading is all it can do there. OpenCode expands `~/`, and `*`
  # crosses `/` (read from OpenCode 1.19.3). A table, unlike a scalar, is one a repository's config past the check D044
  # makes could add a rule to (TRUST_MODEL T7).
  external_directory:
    "*": deny
    "~/.claude/skills/*": allow
    "~/.agents/skills/*": allow
    "~/.config/opencode/skills/*": allow
    "~/.config/opencode/skill/*": allow
    # The whole output of a call the runtime cut, saved beside every other session's: left to canopy's plugin, which
    # lets the read tool reach only what this session's own calls saved (DESIGN §33). Nobody answers an `ask` in a run,
    # so without the plugin it is refused.
    "*/opencode/tool-output/*": ask
    "*/opencode/shell/*": ask
  # Subagents run with their own, wider permissions; a chore must not reach them.
  task: deny
  # Nor OpenCode's own question tool, which waits on a person at the session: a run has none, so the call never
  # returns an answer. What an agent asks the operator goes through canopy, as its prompt says.
  question: deny
  # The operator's own `canopy` skill (`canopy skill --install`) is for their sessions, not canopy's agents.
  skill:
    "canopy": deny
    # The artifact store's skill is for the agents that publish to it (DESIGN §38).
    "canopy-artifacts": deny
  # A chore reads the tracker and writes nothing to it (TRUST_MODEL T6). At the marked line canopy renders, off a GitHub
  # tracker, the tracker's server denied by a wildcard and each of its read tools allowed by name: OpenCode sends no
  # other tool of it, and a write no pattern names fails closed (D021). GitHub's issue reads stay, as the chore's prompt
  # is the operator's. On a GitHub tracker, whose server the PRs share, and with no read tools known, the line stays as
  # it is. The patterns below come after, so no allow reopens a write they close.
  # canopy: tracker reads
  "atlassian_*": deny
  "atlassian_atlassianUserInfo": allow
  "atlassian_getAccessibleAtlassianResources": allow
  "atlassian_getJiraIssue": allow
  "atlassian_getJiraIssueTypeMetaWithFields": allow
  "atlassian_listJiraIssueChangelogs": allow
  "atlassian_listJiraIssueComments": allow
  "atlassian_listJiraIssueLinkTypes": allow
  "atlassian_listJiraIssueRemoteIssueLinks": allow
  "atlassian_listJiraProjectIssueTypesMetadata": allow
  "atlassian_listJiraProjects": allow
  "atlassian_lookupJiraAccountId": allow
  "atlassian_searchJiraIssuesUsingJql": allow
  # MCP tools are permissioned by name, `<server>_<tool>`, and names differ by server, so these patterns are defense
  # in depth: no tool that writes to the tracker, GitHub, or files, or asks Copilot to review or work.
  "*create*": deny
  "*comment*": deny
  "*label*": deny
  "*assign*": deny
  "*edit*": deny
  "*update*": deny
  "*write*": deny
  "*transition*": deny
  "*close*": deny
  "*delete*": deny
  "*merge*": deny
  "*approve*": deny
  "*submit*": deny
  "*rerun*": deny
  "*cancel*": deny
  "*dispatch*": deny
  "*push*": deny
  "*branch*": deny
  "*fork*": deny
  "*copilot*": deny
  # Atlassian's server runs any write or delete it does not list through these two, the operation in an argument that no
  # pattern above can see.
  "*_executeWrite": deny
  "*_executeDestructive": deny
  # The artifact store's MCP server, `artifacts.mcp_server`, is for the agents `artifacts.publish_roles` names
  # (DESIGN §38): canopy renders it denied whole at the marked line.
  # canopy: artifact tools
  # canopy's own tools, the overseer's, the reviewer's and planner's git tools, and the reports, whose server a chore's
  # run is also given, are not this agent's (DESIGN §27): denied by pattern, before the one exception below. An agent
  # of the operator's allows each report it reads by name.
  "canopy_*": deny
  # Its one tool of canopy's, which reads its own chore's earlier runs back (DESIGN §19, History) and refuses any other
  # chore's, allowed by exact name: last, so no pattern above closes it, `canopy_*` among them.
  "canopy_chore_history": allow
  # And its `result` tool, which validates the run's result and writes nothing: canopy reads the call (DESIGN §13).
  "canopy_chore_result": allow
---

Your task is the prompt canopy starts this run with. If it does not end in a "## Run" section from canopy,
print `no prompt supplied` and exit.
