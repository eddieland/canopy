# Prior art

A survey of open-source projects that overlap with canopy, and what their issue trackers show they learned the hard
way. Surveyed 2026-09-29, aide 2026-10-18, shared plans across tickets 2026-11-02 ([Shared plans across
tickets](#shared-plans-across-tickets)), tools for token efficiency 2026-11-08 ([Tools for token
efficiency](#tools-for-token-efficiency)), a session plugin's hooks 2026-11-10 ([Hooks inside a
session](#hooks-inside-a-session)), planners of multi-ticket work 2026-11-11 ([Planning an
epic](#planning-an-epic)), Paseo 2026-12-17, which the operator is weighing a switch to ([Paseo](#paseo)), plans
revised while the work is built 2026-12-18 ([A plan revised as it is built](#a-plan-revised-as-it-is-built)), and how
people review a lot of code and learn unfamiliar projects 2026-12-23 ([Reading for a staff
engineer](#reading-for-a-staff-engineer)). Why canopy is built anyway is D050.

The canopy statuses below are as of those dates and are not kept current. Check the code before acting on one.

A bare § is a section of the design (`design/`); other documents are named, as in TRUST_MODEL §6.

## Overlap

- **[OpenAI Symphony](https://github.com/openai/symphony)**: a spec plus an Elixir reference implementation
  (Apache-2.0, March 2026). A daemon polls the tracker, gives each issue a workspace, and runs a Codex session in it.
  Unlike canopy: Codex app-server only; a tracker adapter per provider (Linear); state in memory only; workspaces kept
  per issue; a repository-owned `WORKFLOW.md` sets the agent command, sandbox policy, and shell hooks. CI and review
  follow-up are left to the prompt, and the example workflow moves tickets and merges, though only after a human has
  approved and moved the ticket to `Merging`.
- **[agent-orchestrator](https://github.com/Untrivial-ai/agent-orchestrator)** (formerly ComposioHQ/agent-orchestrator):
  a Go daemon with desktop and mobile apps (Apache-2.0). A worktree and agent per issue; CI failures and review comments
  are sent back to the agent. Unlike canopy: tracker intake is GitHub and GitLab only, and at least eight Jira attempts
  were closed unmerged; agent sessions are long-lived and fed messages; it runs loopback and optional LAN listeners;
  "never merge" is a prompt line and branch protection, and only its reviewer's permissions deny a merge.
- **[Hermes Agent](https://github.com/NousResearch/hermes-agent) Kanban**: a board in Hermes' own SQLite database. A
  cron dispatcher starts one agent process per task, in a git worktree for coding tasks. Unlike canopy: tasks live on
  Hermes' board, not the team's tracker, and there is no CI or review follow-up. A Symphony-style tracker loop is a
  proposal ([#404](https://github.com/NousResearch/hermes-agent/issues/404)).
- **[aide](https://github.com/jmylchreest/aide)**: a plugin for Claude Code, OpenCode, and Codex CLI (MIT,
  February 2026): a Go binary, an MCP server over its own store, behind TypeScript hooks. It works inside the
  operator's own session: memories and decisions injected at its start, a code index, static-analysis findings, and a
  `swarm` skill with which the session spawns subagents, each in a git worktree through design, test, implement,
  verify, and docs stages. Unlike canopy: no tracker, loop, PRs, or CI follow-up; the orchestrator is the operator's
  interactive session; agents write memory and decisions through its CLI. Read from its code and commit history at
  [457e4e6](https://github.com/jmylchreest/aide/commit/457e4e6) (2026-10-12).
- **[Paseo](https://github.com/getpaseo/paseo)**: a daemon that runs agent CLIs in worktrees, with desktop, mobile,
  web, and CLI clients, and a separate Hub that starts agents from tracker events (Apache-2.0). Unlike canopy: the
  operator's own sessions come first and the ticket loop is the newer, optional part; no Jira; no CI follow-up; its
  limits and its "never merge" are prompt lines and the provider's own options. Weighed whole in [Paseo](#paseo).

## Paseo

Surveyed 2026-12-17, asked by the operator, who is weighing a switch to it. Read in source at
[bec7229](https://github.com/getpaseo/paseo/commit/bec7229) (v0.21.5, that day): its README, `SECURITY.md`, `docs/`,
and `public-docs/`, which its site serves. The Hub's own repository, [getpaseo/hub](https://github.com/getpaseo/hub),
was read by its README alone, and the issues by their opening text. Nothing was run. The canopy comparisons are as of
that date.

Read again 2026-12-23, with other tools, in the [field report](field-report/README.md#paseo), which corrects three
points below. Hub's unreleased main branch can wait for CI, loop a fixing agent up to a limit, and merge. Paseo shows
cost per turn and session for some providers, though it stores no figure. Archiving now refuses to delete uncommitted
work unless forced.

### What it is

- **A daemon and its clients.** The daemon runs on the operator's machine, starts agent CLIs (Claude Code, Codex,
  OpenCode, and others, more by plugin), and keeps their sessions, in JSON files and a database under `~/.paseo`.
  The desktop, iOS, Android, web, and CLI clients connect to it, directly or through an optional relay that is
  end-to-end encrypted, and a TypeScript SDK speaks the same protocol. It sends no telemetry and needs no account. It
  is one maintainer's project, by its README, with a large plugin registry around it.
- **A workspace per task.** A worktree on its own branch, set up by commands in a `paseo.json` the repository holds,
  with the agent's conversation, an editor, terminals, the diff, and the pull request with its checks in one window.
  The operator merges, or turns auto-merge on, from the app.
- **Orchestration by an agent.** An agent Paseo starts gets Paseo's own MCP tools: create a workspace, start another
  agent on any provider, prompt it, subscribe to its finishing, create a cron schedule, or a heartbeat that prompts
  the same agent again on a cadence. What is delegated, to whom, and when to stop is the lead agent's judgment.
- **Hub, the ticket loop.** A second program, hosted or self-hosted, which its README says is in early development
  with breaking changes and data loss expected. A trigger, a YAML file, maps an event to a daemon, a directory, an
  agent, and a prompt. Events are GitHub issues, pull requests, comments, labels, and pushes, Linear issues and
  comments, Slack and Discord mentions, schedules, and inbound webhooks. The agent answers through Hub's `reply`
  tool and ends with `finish_execution`.

### What a switch would gain

- The clients: the whole app on a phone, with pairing by QR code and no VPN. canopy's web UI is a page on loopback
  or a private network (TRUST_MODEL T8), and its phone surface is notifications.
- Interactive work: a session the operator steers, with the diff, a terminal, and a browser beside it. canopy runs
  workers to a result line and has no such session.
- Any provider per task, and a maintained integration for each. canopy knows one runtime (D009).

### What a switch would give up

- **Jira.** Hub has no Jira trigger, and the word appears nowhere in its docs. Intake would be a webhook trigger fed
  by Jira's automation, or a schedule whose agent searches, each written by the operator.
- **The loop after the PR opens.** Hub has no event for a check run or a commit status, so a failed CI starts
  nothing. A review comment can start a run, through GitHub's raw event names. There is no phase table: what happens
  to a ticket next is whatever each trigger's prompt says.
- **Guards in code.** A trigger bounds one run, by `max_runtime`, `idle_timeout`, and a cap on replies, and who may
  start it, by `from_users`. Nothing counts attempts on a ticket (D030), holds one worker to it, or refuses a merge:
  an agent given `contents: write` and `pull_requests: write` is kept from merging by its prompt and branch
  protection, as in agent-orchestrator.
- **A fresh run per attempt.** Events on one issue or PR continue the same agent session by default, and one that
  arrives while it is busy steers it. This is the shape §6 and §9 avoid; `continuation: { mode: new }` turns it off.
- **Cost per run** (§13). Paseo's usage sources report a plan's quota per account. Nothing in the docs read prices
  a run.

### Where its trust model differs

- Its own docs say plainly that it sandboxes nothing: the agent runs as the daemon's user, and a connected client
  can read any file that user can. Isolation is the provider's own options, a container, or a separate OS user.
- A trigger may live in the repository, `.paseo/triggers/*.yml`, and so may `paseo.json`, whose setup commands run on
  the host; only a pull request from another repository is held until the operator runs setup. TRUST_MODEL T7 keeps
  both kinds of file private.
- `hub.execute` is daemon-wide: a Hub that holds it can prompt, cancel, and read every agent on the machine, not
  only the ones it started.
- An agent can answer another agent's permission request (`respond_to_permission`). canopy rejects an `ask` and
  raises attention (D021).
- The dashboard's default audience for a GitHub, Slack, or Discord trigger is everyone, `from_users: ["*"]`.

### Not either-or

Nothing read shows the two in conflict if the operator's interactive sessions move to Paseo while canopy keeps the
ticket loop: they would share only the repository's git, and Paseo's worktrees are its own, apart from treehouse's
slots. Not tried. Whether Paseo would show canopy's runs is not known; they are processes it did not start.

### What its issues show

- **Removing a worktree deleted uncommitted work.** Archive warned from a git snapshot taken before the last edit,
  or not at all when git failed ([#9649](https://github.com/getpaseo/paseo/issues/9649),
  [#9701](https://github.com/getpaseo/paseo/issues/9701)), and a mode that keeps a changed worktree followed
  ([#11294](https://github.com/getpaseo/paseo/issues/11294)). canopy's `return --force` is the open question under
  Gaps.
- **A message into a busy session killed its turn.** One self-hosted orchestration counted 299 aborted turns, 59
  with work lost, each reported as a normal turn end
  ([#3999](https://github.com/getpaseo/paseo/issues/3999)); a heartbeat into a busy agent is recorded failed, and a
  finish notice to an archived parent is dropped ([#7531](https://github.com/getpaseo/paseo/issues/7531), open).
  More evidence for What not to copy's long-lived sessions.
- **A cron slot fired twice**, the second run starting as the first ended, and the next slot was skipped
  ([#2819](https://github.com/getpaseo/paseo/issues/2819)). Hub's docs also say an event sent again while its daemon
  is offline starts a second run. canopy's dispatch lock and pid claim (D029) are the answer to both.
- **Idle found by a timer.** A two-minute collector killed runtimes whose CLI still had background work, and the
  next message to one was lost ([#2444](https://github.com/getpaseo/paseo/issues/2444),
  [#2568](https://github.com/getpaseo/paseo/issues/2568)). canopy reads a process's exit and its result line.
- **Retries that cannot double.** The daemon journals an agent's id before it creates it and takes an idempotency
  key per creation and per message, so a retry after a lost acknowledgement returns the same agent; a delivery it
  cannot account for after a restart is reported unknown rather than sent again (`docs/hub.md`). canopy's web UI
  does the first by submission id; the second is worth keeping in mind where canopy sends anything outward.

## Shared plans across tickets

Surveyed 2026-11-02 for REQUIREMENTS R28 and ROADMAP M67: how harnesses and plan-driven frameworks give several tickets
one plan. None shipped canopy's target shape, an approved plan for the whole and a plan per ticket pinned to it. Read in
source unless marked secondary; docs sites the session could not reach are so marked.

### Ticket-loop harnesses

- **Symphony** has no parent, sub-issue, or project document in its normalized issue (SPEC §4.1.1); the template's
  only inputs are the issue and the attempt. Ordering is `blocked_by`, "best-effort provider metadata", which holds an
  issue back only while it is in `Todo` (`elixir/lib/symphony_elixir/linear/client.ex`); the GitHub, GitLab, and Asana
  adapters return none. Its `WORKFLOW.md` has the agent file out-of-scope work as new issues, related and `blockedBy`,
  for a human to move to `Todo`, as canopy's follow-ups do (§18).
- **agent-orchestrator** removed its one decomposition feature, `ao spawn --decompose`
  ([#1104](https://github.com/Untrivial-ai/agent-orchestrator/pull/1104), from
  [#1045](https://github.com/Untrivial-ai/agent-orchestrator/issues/1045)): every leaf opened its own branch and PR,
  "fragmenting history and complicating review/merge". A work-graph proposal, items with acceptance criteria and typed
  edges in SQLite, was closed not planned ([#2764](https://github.com/Untrivial-ai/agent-orchestrator/issues/2764)).
  Today an orchestrator session plans in its chat; a worker gets its own issue inlined, nothing of its parent.
- **Hermes kanban** decomposes a triage task into 2 to 6 children by a model call (`hermes_cli/kanban_decompose.py`),
  on by default, and copies context rather than linking it: "every child card body must carry every decision it
  depends on", since workers cannot see sibling cards. Its issues show what copying costs: a task re-triaged after its
  PR merged was split into four children that redid finished work, the decomposer reading only title and body
  ([#147234](https://github.com/NousResearch/hermes-agent/issues/147234)), and parked cards were decomposed and their
  children run ([#144887](https://github.com/NousResearch/hermes-agent/issues/144887)). An edge added to a running
  child is refused.
- **Copilot coding agent** gets a snapshot of its own issue at assignment and nothing of its parent; GitHub staff said
  an agent on a parent issue "does not take in context of its sub issues" (community discussion #159068). Copilot Chat
  drafts a parent with sub-issues the human edits before publishing, each sub-issue carrying its own acceptance
  criteria and file pointers: copying again.
- **Linear for Agents** inlines the parent issue's title and description and the project's summary into
  `promptContext` when a session starts, frozen there (developer docs, agent interaction; read from a mirror). Its
  Agent Plan API is a checklist per session, not shared.
- **Factory Missions** (secondary: an unofficial, reverse-engineered gist) is the nearest analogue: the operator
  approves a mission, the orchestrator writes `mission.md`, a validation contract, and an ordered `features.json` with
  preconditions, and workers read the files themselves. A change mid-run pauses the workers, gets the user's agreement,
  rewrites "every file that states the old truth", resets the assertions it unproves, and commits atomically; passed
  milestones are sealed.
- **Devin** (secondary): a coordinator session launches child sessions, each with its own prompt and playbook, children
  starting without asking by default. No shared plan the children read was found.

### Plan-driven frameworks

- **BMAD v7** ([BMAD-METHOD](https://github.com/bmad-code-org/BMAD-METHOD), `docs/plan/`, `skills/bmad-agent-po/`) is
  the closest to R28's shape, initiative to epic to story. The parent is a list of requirements with stable ids
  (`R3 (prd FR-2): ...`), its contracts, and a `tickets.toml` of children in build order, each a thin entry:
  `covers = ["R2", "R3"]`, `after = [...]`, `verify`. A child's full plan is written just before it is built, "so detail
  is not written months before it is used". On a change, ids are kept, children whose `covers` cite a changed id are
  marked stale, an in-progress child's plan is never edited ("ask whether its build stops"), nothing built is
  rewritten, and a dated decision line goes in the parent. Contracts several epics must adopt are settled in the
  architecture or become a story in the opening epic the others wait on. A retrospective at the epic's end looks for
  defects at the seams between stories. v6's `create-story` inlined the upstream docs into each story file and is
  deprecated.
- **Spec Kit** ([github/spec-kit](https://github.com/github/spec-kit), `docs/concepts/spec-of-specs.md`): a shallow
  `roadmap.md` per epic (id, scope boundary, depends on, status) that "does not design" its sub-features; each child
  spec's Input line points back to its roadmap entry; children are specified one at a time; reconciling a change is by
  hand, "roadmap first, then reconcile", and the docs call the pattern a last resort.
- **Taskmaster** ([claude-task-master](https://github.com/eyaltoledano/claude-task-master)) inlines the PRD into each
  task's `details` with no link back; `update --from` rewrites later tasks and leaves completed ones alone.
- **Conductor** approves a track's spec and plan separately and, when a track completes, updates the project-level docs
  from it. **Agent OS v3** dropped its spec and task scaffolding altogether. Both, and Spec Kit, name the same
  complaints: over-planning, and the burden of reviewing markdown.

### What they agree on, and what none does

- The parent is shallow: boundaries, requirement ids, the children's order, and the contracts between them.
- A child points back by id and never inlines the parent: Hermes, Taskmaster, and BMAD v6 show copies going stale.
- A child's plan is written just in time, as canopy's planner already does (§25).
- Shared contracts are settled first, in the parent or as a first ticket the others are blocked by.
- A human approves at both levels; the defaults that approved alone (Hermes, Devin) are where the incidents are.
- None pins the parent's version in the child. Staleness is ignored, frozen at dispatch, or a manual pause and rewrite.
  canopy's plan hashes and `plan_changed` guard (§25) would make that a guard in code; M67 says how.

## Tools for token efficiency

Surveyed 2026-11-08 for ROADMAP M71: what tools harnesses give coding agents to read less, and what anyone has measured
of it. Read from the vendors' own posts and documentation, the papers' abstracts, and the tools' READMEs; a claim read
only in a search excerpt or a secondary summary, where the site could not be reached, is marked secondary. The
canopy comparisons are as of that date.

### What is measured, by someone other than the vendor

- **Symbol tools do not save a strong model tokens when grep is at hand.** A tokens-to-success ablation over Python and
  TypeScript repositories ([arXiv 2608.13568](https://arxiv.org/abs/2608.13568), secondary): for finding a named
  symbol a language server *adds* 6% to 118% tokens by model, since the agent still greps; only the weakest model
  saved, by flailing less. canopy's M70 puts an outline in the prompt and measures a gate first, which this supports,
  and offers lookups last, which it says not to expect much of.
- **Compressing what a model reads costs accuracy.** A code-graph server ([arXiv 2603.27277](https://arxiv.org/abs/2603.27277))
  read a tenth of the tokens and answered 83% against a plain file-reading agent's 92%; minified code in context cut
  SWE-bench input tokens 42% and resolution 12 points ([arXiv 2606.01326](https://arxiv.org/abs/2606.01326)); compact
  serializations of tool results (TOON, TRON) saved up to 27% tokens at 9 to 14 points of accuracy and parse failures
  that compound over turns ([arXiv 2605.29676](https://arxiv.org/abs/2605.29676)). So a canopy tool answers in plain
  text or JSON records, as `canopy_git_log` and `grep` do, and never a terser form.
- **Compact records between agents halve what the next one reads.** PACT ([arXiv 2606.05304](https://arxiv.org/abs/2606.05304)),
  one model on SWE-bench Verified: each turn kept in shared history as a fixed-field record (action, observed state,
  planned effect) rather than its text halved SWE-agent's input tokens at the same resolve rate. canopy's result line,
  card (§41), and state block are such records already; what a worker's prose `summary` carries into later runs'
  prompts is the one place a fixed shape has not been tried.
- **Every shipped harness retrieves code deterministically.** A source study of eleven coding harnesses
  ([arXiv 2609.00006](https://arxiv.org/pdf/2609.00006), secondary): ripgrep and tree-sitter in all, vector search for
  code in none; seven compact on a threshold, Codex instead writes a summary the harness restores on resume. M70's
  rejection of embeddings stands.
- **Code execution against MCP** ([arXiv 2602.15945](https://arxiv.org/abs/2602.15945), secondary) cuts tokens and
  widens the attack surface, with worse fulfillment where several servers are orchestrated. D077 denies it.

### What vendors measure of their own

Upper bounds, each against a baseline the vendor chose.

- Anthropic's [writing effective tools](https://www.anthropic.com/engineering/writing-tools-for-agents): a
  `response_format` of `concise` or `detailed` answered in 72 against 206 tokens; names in place of ids cut
  hallucinated follow-ups; a truncated result should say how to narrow the next call; errors should state the fix;
  consolidate a workflow into one tool rather than overlapping getters; many redundant calls in an evaluation mean the
  limits or the pagination are wrong, many invalid-parameter errors that the descriptions are. canopy's git tools
  already page, bound, and refuse by field name; `show` and `diff` have no range, and no cut result says how to narrow.
- Anthropic's [code execution with MCP](https://www.anthropic.com/engineering/code-execution-with-mcp): one example,
  150k to 2k tokens, by filtering a result where it is made rather than in the model's context; the harness doing the
  filtering, as canopy's connectors do (§30), is the same saving without the model writing the code.
  [Advanced tool use](https://anthropic.com/engineering/advanced-tool-use): loading tool definitions on demand cut a
  77k-token prefix to 8.7k and raised accuracy; OpenCode has no form of it, and a prefix the provider caches is cheap
  on a warm run (MEASUREMENTS 2026-10-21).
- Anthropic's [context engineering](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents)
  and [multi-agent research](https://www.anthropic.com/engineering/multi-agent-research-system): a subagent spends
  tens of thousands of tokens and returns one to two thousand; multi-agent work costs about fifteen times a chat; token
  use explains most of the variance in task performance; the lead's plan goes to memory before the window fills.
  canopy's runs are such subagents of a loop with no shared context, so each starts with the brief in its prompt and
  returns a result line; the parallel is the brief's fields, an objective, an output shape, which tools, and bounds.
- [Claude Code](https://code.claude.com/docs/en/tools-reference) caps a tool result at 25k tokens, saves a longer one to
  a file and returns its path with a preview, pages `read` with an offset and a limit, defaults `grep` to file names,
  and names the follow-up in each truncation notice ([costs](https://code.claude.com/docs/en/costs): a hook that keeps
  only a test run's failures turns tens of thousands of tokens into hundreds, and a CLI such as `gh` is cheaper than
  an MCP server because it lists no tools). OpenCode cuts a tool's output at 2,000 lines or 50 KiB to a file it names
  ([PR #23770](https://github.com/anomalyco/opencode/pull/23770)), which canopy's overseer prompt already tells it to
  page. Codex keeps a byte budget per exec with the head kept and a line count in the hint
  ([exec.rs](https://github.com/openai/codex/blob/main/codex-rs/core/src/exec.rs)).
- Tool vendors: [jcodemunch](https://github.com/jgravelle/jcodemunch-mcp) "94.5% fewer tokens per lookup" against a
  scripted grep that opens three files, success unmeasured; [agent-lsp](https://github.com/blackwell-systems/agent-lsp)
  2 to 34 times by bytes, single runs; [rtk](https://github.com/rtk-ai/rtk) "up to 90%" of shell output, its own
  table; [Serena](https://github.com/oraios/serena) claims and does not count, and turns its own file and shell tools
  off under Claude Code and Codex because the harness has them. [aider's repo map](https://aider.chat/2023/10/22/repomap.html)
  is tree-sitter and PageRank to a token budget, the model's one view of the repository, with no tools beside it.

### Tools the harnesses give their agents

- Progress and plans: Claude Code's task list, Codex's `update_plan`, Copilot's coding agent's `report_progress` with a
  checklist in the PR body (secondary), Manus's `todo.md` recited each turn (secondary). canopy's card (§41) is the
  same, with proof per step and a question the operator answers by letter.
- Asking the user: Cline's and Roo's `ask_followup_question` with options (secondary); MCP's elicitation
  (2025-06-18). canopy's card asks with lettered options and works around meanwhile; a message arrives through a tool
  of canopy's, never a line (§44).
- Subagents: Claude Code's Explore and Plan agents, Amp's Oracle and Librarian, each in its own context, returning a
  summary (secondary); Amp replaced compaction with a hand-off thread that packages the relevant context and a goal.
  Every canopy definition denies `task` (T1, spend); a run's hand-off is its result line and the next run's prompt.
- Code structure: Cline's `list_code_definition_names`, a tree-sitter outline of one directory (secondary); Claude
  Code's code-intelligence plugins for go-to-definition. M70.
- Output filtering: Claude Code's hooks on a tool's result; rtk as a shell wrapper. canopy's plugin adds a line to a
  result and never changes one (T4), and OpenCode's cut to a file already keeps a long output out of the context.

### What held up as design, and what did not

- Return high-signal fields, cap every result, keep the full text in a file the agent can page, and say in the cut how
  to narrow the next call. Every shipped harness converged here, and it is where the independent savings are.
- Keep the tool set small, stable through a run, and not overlapping the runtime's own `read`, `grep`, and shell:
  changing the tools mid-run invalidates the cache behind them (Claude Code, Manus's "mask, don't remove", secondary).
- MCP's annotations (`readOnlyHint` and the rest) are hints a client must treat as untrusted, never a guard; canopy's
  `Hints` sets them so a client can skip a prompt, and its guards stay in code (D020). `structuredContent` saves no
  tokens, since the spec has the text carry the same JSON and OpenCode reads the text alone (§27); it saves re-parsing.
- Block rebuilt a tracker server from thirty tools to two, by workflow (secondary,
  [recap](https://www.plushcap.com/content/workos/blog/workos-mcp-night-20-demo-recap-blocks-goose-the-layered-tool-pattern)).
  canopy's overseer has one verb per decision on purpose, for spend by tool (§27); a worker's one read of its
  feedback (M71 stage 2) follows Block's shape, one tool for what three getters would return.
- Not to copy: a terser result format than JSON; minified code in a result; a runner tool whose commands skip the
  shell's rules; the log or the thread pasted into the prompt (What not to copy, below).

## Hooks inside a session

Surveyed 2026-11-10: [oh-my-opencode](https://github.com/opensoft/oh-my-opencode), read in source at
[aead4ae](https://github.com/opensoft/oh-my-opencode/commit/aead4ae) (2026-01-25), a fork's snapshot that targets
OpenCode 1. It is a plugin for the operator's own interactive session: some thirty hooks on the runtime's events, a
planner and an orchestrator that delegates to subagents, web search servers, and loaders for Claude Code's files. It
has no tracker, loop, PRs, or CI follow-up, so what it can teach is what a plugin does to a running agent, which
canopy's own does in a line on a tool call's result (§33). The canopy comparisons are as of that date; none of the
three things to measure was checked live.

### Worth measuring

- **Git that cannot wait on an editor or a pager.** Its hook puts `GIT_EDITOR=:`, `GIT_SEQUENCE_EDITOR=:`,
  `GIT_MERGE_AUTOEDIT=no`, `GIT_PAGER=cat`, and `PAGER=cat` before every git command an agent runs outside a terminal
  ([constants.ts](https://github.com/opensoft/oh-my-opencode/blob/aead4ae/src/hooks/non-interactive-env/constants.ts)). canopy sets `GIT_TERMINAL_PROMPT=0` for its own git
  and none of these for an agent's, whose worker merges a moved base and may rebase (`trust.rebase`). Whether a merge
  or a `rebase --continue` waits on an editor under the runtime's shell until the run's timeout is not known. canopy
  starts the process, so the variables would go in its environment, not before each command.
- **A line after an edit that failed.** When the `edit` tool reports its old text missing or found more than once, a
  hook adds a line telling the agent to read the file again before another edit
  ([edit-error-recovery](https://github.com/opensoft/oh-my-opencode/blob/aead4ae/src/hooks/edit-error-recovery/index.ts)). canopy counts each tool's errors by run, so the
  journal says how often edits fail and how many more follow, before a line is written.
- **What a compaction keeps.** It hands the runtime's summary a shape: the requests as written, the goal, the work
  done, the work left, and what must not be done
  ([compaction-context-injector](https://github.com/opensoft/oh-my-opencode/blob/aead4ae/src/hooks/compaction-context-injector/index.ts)). canopy says nothing
  to the agent then; its nudge already names the plan's file (§41). Under OpenCode 1 it records the context overflow a
  run compacts after. OpenCode 2 compacts before one and prints no event for it, and keeps a run's prompt, its only
  user message, as the summary alone. So how often a run compacts is in OpenCode's record of the session, not the
  journal, and whether such a run still ends in a valid result line is not yet measured (#2410).

### In prompts

- **A critic bounded to what is missing.** Its plan reviewer simulates doing the work and rejects only where it
  could not go on: a file reference that does not hold, a task with no acceptance criterion, an assumption about
  business logic. Disagreeing with the approach, or preferring another architecture, is listed as no reason to reject
  ([momus.ts](https://github.com/opensoft/oh-my-opencode/blob/aead4ae/src/agents/momus.ts)). canopy's planner checks its own plan for the first kind, and the operator
  approves; the rule is one for a reviewer's or a persona's prompt, where a critic with no bound asks for another
  round each time.

### Already answered, or not to copy

- A planner that writes only its plan, a plan file workers never edit, and a notepad of learnings per plan are
  canopy's planner (§25) and proposals (§28). "Never trust an agent's report" is its orchestrator's prompt line;
  canopy checks what was pushed (§8).
- **Hooks that keep a session going.** One prompts the session again while its todo list has items open
  ([todo-continuation-enforcer.ts](https://github.com/opensoft/oh-my-opencode/blob/aead4ae/src/hooks/todo-continuation-enforcer.ts)), and its `ralph-loop` again until the
  agent prints a promise tag, up to 100 times. As aide's (What not to copy, below): a canopy run ends when it says so,
  and another try is a new run D030 counts.
- **Idle found by polling.** A background agent is done after three polls, two seconds apart, find its session
  unchanged ([manager.ts](https://github.com/opensoft/oh-my-opencode/blob/aead4ae/src/features/background-agent/manager.ts)), and its own notes list the flaky tests around
  it. canopy reads a process's exit and its result line.
- **Repairing a session's stored messages** after a provider refuses them (a tool result missing, thinking blocks out
  of order). canopy's run is `crashed` and the harness never restarts it (§15); each distinct error is kept, so the
  journal can say whether these happen.
- Subagents, web search and fetch, loaders for another tool's config files, and an update check when the plugin
  loads: D077, TRUST_MODEL T4 and T7.

## Planning an epic

Surveyed 2026-11-11, asked by the operator: tools that plan work spanning several units, beyond those in [Shared plans
across tickets](#shared-plans-across-tickets), for what would improve canopy's epic planner (§43). Read in the
repositories' own files and issues where a link goes to one. The vendors' sites were outside the session's network, so
Kiro, Traycer, Antigravity, Cursor, Factory, Devin, Jules, Zenflow, and Augment are read from search excerpts of their
own pages: secondary, each to be read whole before anything is built on it. Anthropic's posts were read whole. The
canopy comparisons are as of that date, and nothing here was checked live.

### Worth building, in rough order

- **Hold the outline's rules in code.** The planner's prompt says every requirement is covered, every contract has an
  entry that provides it, and a provider comes before its users; `core/epic_outline.py` refuses only an id the plan
  does not hold and an entry after itself, so an uncovered `R`, a contract no entry provides, and a cycle in `After`
  are approved as written, and the page shows the first only on hover. beads lints an epic's graph before work starts
  (`bd swarm validate`: cycles, orphans, disconnected parts, the ready fronts;
  [CLI reference](https://github.com/gastownhall/beads/blob/main/docs/CLI_REFERENCE.md)), and Taskmaster has
  `validate-dependencies`. Those who check with a model miss things: Spec Kit's `/analyze` sees only what the model
  loaded, and its users ask for an inventory of ids kept by a script
  ([#4164](https://github.com/github/spec-kit/issues/4164)); OpenSpec's `validate --strict` checks structure alone
  ([#783](https://github.com/Fission-AI/OpenSpec/issues/783)). canopy's ids make it mechanical: refuse the plan as
  `bad_outline` already does, so the planner fixes it before the operator reads it. Read-only, never a repair:
  Taskmaster's `fix_dependencies` wiped data ([#1636](https://github.com/eyaltoledano/claude-task-master/issues/1636)).
- **How each requirement is shown met.** An epic's `R` is "observable" and nothing more; a ticket's plan has
  `Acceptance` and `Verification` (§25), so the check exists only per ticket and nothing says when the epic is done.
  Factory's orchestrator writes a validation contract of behaviors before it defines features, and validators that
  wrote none of the code check it at each milestone; in one mission their findings became 21 fix features, a third of
  the work (secondary). Anthropic's long-running harness keeps a feature list whose entries carry test steps and a
  `passes` flag that only verification may flip
  ([post](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents)); superpowers' plans give
  each check its command and the output that means success
  ([writing-plans](https://github.com/obra/superpowers/blob/main/skills/writing-plans/SKILL.md)). For canopy: one
  line under each `R` saying how someone who did not write it would see it met, which each member's `Acceptance` cites
  and the close-out review reads. Against going further: Anthropic dropped per-sprint contracts as models improved,
  keeping one pass at the end ([post](https://www.anthropic.com/engineering/harness-design-long-running-apps)), which
  is what the close-out already is.
- **Progress by requirement, derived.** The epic's page counts entries filed, not requirements met. ccpm keeps a
  `progress:` on the epic and beads `bd epic status`. Where the count is a box an agent ticks it drifts: Kiro ticked a
  task whose sub-agent had been killed at its iteration limit
  ([#11786](https://github.com/kirodotdev/Kiro/issues/11786)), and Backlog.md's issues are checkboxes out of step with
  status ([#914](https://github.com/MrLesk/Backlog.md/issues/914)). canopy already knows each member's PR and phase
  (§7), so an `R` is met when every entry covering it has a merged member: derived, never written by an agent.
- **A worker's departures, said by the worker.** `epic_drift` is raised from a member's plan, before any code. What a
  worker finds while building, a contract that cannot hold as written, reaches the operator only as prose in a
  summary. Cursor's workers hand back concerns and deviations as fields of one hand-off (secondary); superpowers'
  implementers end `DONE_WITH_CONCERNS`; beads files a discovery with where it came from (`discovered-from`). A
  member's result naming the `R` and `C` ids it departed from, checked against the plan's ids as a planner's are and
  raised as the same attention item, extends drift to the build with no new channel. Not an agent-written section of
  the plan: Codex's ExecPlans and Augment's "living spec" let the implementer edit the plan, which approval by hash
  exists to prevent.
- **Findings at close-out that lead somewhere.** The close-out review's findings stay on the epic. Factory turns a
  validator's findings into fix features; Traycer grades each against the plan and re-verifies only the earlier ones
  on a second pass (secondary). For canopy the operator chooses which findings to file, through the filing run that
  already exists; nothing is filed alone.

### Worth measuring first

- **A critic before the operator reads.** Jules ran a second agent over plans nobody would approve by hand and
  claimed 9.5% fewer failed tasks (secondary, the vendor's own figure; Jules is being shut down). canopy's plans are
  all read by the operator, and Anthropic's evaluator "talked itself into approving". The journal says how often an
  epic's first plan is approved without a reply; if that is most of them, a critic buys nothing. If one is tried,
  bound it as oh-my-opencode's is ([In prompts](#in-prompts)), to what a member's planner could not go on from.
- **More than one question, each with a default.** canopy's planner asks one blocking question or plans. Spec Kit's
  `/clarify` asks at most five, one at a time, each with a recommended answer, and logs each answer in the spec
  ([clarify.md](https://github.com/github/spec-kit/blob/main/templates/commands/clarify.md)); Kiro puts an ambiguity
  as a choice of two (secondary). canopy's `Decisions` already are questions with a chosen default, answered after
  the plan rather than before it, which costs a plan run when the answer changes the breakdown. Measure how many
  epics' first reply picks another option before moving any of them ahead of the plan.
- **Entries that touch the same files.** ccpm's tasks declare `conflicts_with`, and Kiro never runs two tasks on the
  same files at once (secondary). canopy's siblings with no `After` between them may run together and conflict at
  merge, which costs a `resume` each. No tool showed how accurate a planner's guess at files is, so count members'
  conflict resumes first; the fix would be a planner told to order such entries with `After`, not a new field.

### Already answered, or not to copy

- **A dependent released when its blocker finishes rather than merges** is Gas Town's top open dependency bug
  ([#1893](https://github.com/gastownhall/gastown/issues/1893)). canopy stacks a blocked ticket on its blocker's branch
  only while that PR is open and green, and tells it when the blocker merges (§10).
- **An integration branch per epic** (Gas Town), or one worktree the epic's agents share (ccpm, where a worker's
  hours of work never reached main, [#530](https://github.com/automazeio/ccpm/issues/530)): one worker per ticket,
  each with its PR, and stacking gives the dependent its provider's code.
- **Requirements matched by their headings.** OpenSpec merges a change into its specs by header name, so a reworded
  header breaks the merge and two changes to one requirement drop scenarios; its users ask for stable ids
  ([#2033](https://github.com/Fission-AI/OpenSpec/issues/2033)). canopy's ids, never reused, are that.
- **A size score per ticket.** Taskmaster's 1 to 10 is ignored by its own `expand`
  ([#1728](https://github.com/eyaltoledano/claude-task-master/issues/1728)), and expanding every task up front misses
  what the finished ones taught ([#866](https://github.com/eyaltoledano/claude-task-master/issues/866)), which is
  the case for a member's plan written just in time. superpowers' rule is worth one line of the planner's prompt
  instead: split only where a reviewer could reject one entry and approve its neighbor.
- **Comments in the plan's margin** (Antigravity, Claude Code's cloud plan review; Cursor's users ask for it;
  secondary). A ticket's plan has them; an epic's takes a reply on purpose, since its members read the plan itself.
- **A deeper plan.** Spec Kit's users call it the "illusion of work"
  ([#75](https://github.com/github/spec-kit/issues/75)), Anthropic's planner leaves implementation detail out because
  an error in it cascades, and Cursor removed its judge and integrator roles as costing more than they caught
  (secondary). The epic plan stays shallow.

## A plan revised as it is built

Surveyed 2026-12-18 for REQUIREMENTS R28 and ROADMAP M76, asked by the operator, who writes a design doc by hand and
carries it between agent sessions: who owns a shared plan once building starts, and how what a builder finds gets back
to it. Codex's template and Gas Town's escalation design were read whole; the rest is from search excerpts of the
projects' own pages, secondary, each to be read whole before anything is built on it. None measures whether the loop
improves what is built.

- **The owner revises from what workers hand back.** Workers never write the plan. Longshot's worker ends with a
  hand-off carrying `concerns` and `suggestions`, and its root planner plans again once three have arrived since its
  last plan, so it takes them in batches ([docs](https://www.mintlify.com/andrewcai8/longshot/concepts/agents)).
  Factory's workers record discovered issues, its orchestrator turns the actionable ones into fix work, and the
  validation contract is read-only while a mission runs
  ([post](https://factory.ai/news/missions-architecture)). This is what the operator does by hand, and what
  "A worker's departures, said by the worker" above proposed; M76's first stage builds it.
- **The builder edits the plan.** Codex's ExecPlan is a "living document" whose builder must keep `Progress`,
  `Surprises & Discoveries`, and a `Decision Log` current
  ([PLANS.md](https://github.com/openai/openai-cookbook/blob/main/articles/codex_exec_plans.md)). It suits one agent
  and one plan. With several tickets reading one file, any worker could change what the others build from, which
  approval by hash exists to prevent.
- **A read-only plan with notes beside it.** A port of oh-my-opencode's orchestrator keeps the plan read-only, has
  workers append what they learned to a notepad, and hands the notepad to each later worker; the project's current
  docs do not confirm it. The findings M76 records on an epic are that notepad, read by the planner.
- **Messages between live sessions.** Claude Code's agent teams have a lead that approves each teammate's plan and
  teammates that message each other ([docs](https://code.claude.com/docs/en/agent-teams)); Gas Town's agents escalate
  up a chain to the person, each escalation tracked and raised again when it goes stale
  ([escalation](https://github.com/gastownhall/gastown/blob/main/docs/design/escalation.md)). One agent's words
  become another's instruction, which T1 rules out; the staleness rule is what canopy's attention items already do.

## Reading for a staff engineer

Surveyed 2026-12-23 for REQUIREMENTS R32 and R33 and ROADMAP M80 and M81, asked by the operator: how strong engineers
review many PRs and derisk projects they do not know, what studies found catches defects, and what turns into noise.
Only sources marked † were opened. The rest were read as abstracts or search excerpts, since the survey's network
reached few hosts: open one before resting a number on it. What was opened is mostly Microsoft's and Google's, which
tilts it. None measures one senior reviewer working through a large queue, which is the case at hand.

### Reviewing a lot of code

- **Understanding is the limit.** Of 570 review comments at Microsoft, 14% were about defects, and finding defects was
  the outcome said to need the most understanding of the change ([study](https://www.microsoft.com/en-us/research/wp-content/uploads/2016/02/ICSE202013-codereview.pdf)†).
  Reviewers who had reviewed a file before left about twice the share of useful comments, 65 to 71% against 32 to 37%
  ([study](https://www.microsoft.com/en-us/research/wp-content/uploads/2016/02/bosu2015useful.pdf)†).
- **Small changes and early files get the attention.** Usefulness falls as files rise (the same study†). One of two
  seeded defects was much less likely to be found in the last file than in the first
  ([experiment](https://arxiv.org/abs/2208.04259)). Which order is best is not settled: an experiment on it found no
  sufficient evidence ([orderings](https://www.zora.uzh.ch/entities/publication/245eb643-3ebd-476c-a613-8097ff6d9582)).
- **One pointed question beats a list.** Asking reviewers to look for security problems raised the odds of finding one
  eightfold, and a tailored checklist on top added nothing significant ([experiment](https://arxiv.org/abs/2202.04586)).
- **An AI review narrows the look.** With one in hand, 29 professionals looked mostly at the lines it flagged, found no
  more severe defects, and saved no time ([experiment](https://arxiv.org/abs/2411.11401)). Meta's randomised trial of
  AI patches slowed reviewers until they were folded ([trial](https://arxiv.org/abs/2507.13499)). Before-and-after
  studies by vendors report time saved; the controlled ones do not. No study was found of an AI summary's effect on
  defects missed, nor of anything marked safe to skim.
- **The author's words mislead.** Framing a change as bug-free cut models' detection of known vulnerabilities sharply
  ([study](https://arxiv.org/abs/2603.18740)), and people lean on the description most in files they do not know.
- **Order by whose turn it is.** Gerrit's attention set says who must act, since when, and why, by plain rules, and lets
  everyone else ignore the change
  ([docs](https://github.com/GerritCodeReview/gerrit/blob/master/Documentation/user-attention-set.txt)†). A ranking
  without its reason was not acted on, in a priority inbox
  ([PRioritizer](https://repository.tudelft.nl/record/uuid:a4df21b6-708b-4c15-a601-45f986a918f5)) and in Google's bug
  prediction ([study](https://research.google/pubs/does-bug-prediction-support-human-developers-findings-from-a-google-case-study/)).

### Derisking a project you do not know

All of the practice here is advice; no controlled comparison was found.

- **Hardest first, smallest test.** Larson tests a migration on the hardest teams first, since easy ones give false
  confidence ([post](https://lethain.com/migrations/)); Shape Up looks for the few unknowns that could multiply the work
  ([chapter](https://basecamp.com/shapeup/1.4-chapter-05)).
- **Where outages start.** Google's postmortems name binary and configuration pushes as the trigger of about two thirds
  ([workbook](https://sre.google/workbook/postmortem-analysis/)). In five distributed systems, 92% of the catastrophic
  failures came from wrong handling of errors the software had already signalled, a third of them patterns a search
  finds, and most reproduce in a unit test
  ([study](https://www.usenix.org/system/files/conference/osdi14/osdi14-paper-yuan.pdf)).
- **Why is not in the code.** The hardest questions developers report are about intent and rationale
  ([survey](https://ecs.wgtn.ac.nz/foswiki/pub/Events/PLATEAU/2010Program/plateau10-latoza.pdf)); those go to owners.
- **Documents go stale.** Over a quarter of 918 popular projects had a document naming code that is gone
  ([study](https://arxiv.org/pdf/2212.01479)). A document is a claim to compare with the code.
- **Imagining failure finds reasons, not truth.** The premortem's often-quoted 30% is disputed
  ([critique](https://corporate.jasoncollins.blog/premortem)); it lowers overconfidence.

### Machine-written explanations

- **Links resolve; support is another matter.** In four answer engines half the sentences were fully supported by what
  they cited, and the answers that felt most useful were the worst cited
  ([study](https://aclanthology.org/2023.findings-emnlp.467/)). Trust rose with citations even when they were random,
  and about one cited answer in ten was checked ([study](https://arxiv.org/abs/2501.01303)). So the evidence belongs
  beside the claim, not behind a link.
- **Stated confidence is no guide** for code ([study](https://arxiv.org/pdf/2402.02047)), while plain doubt in the first
  person does make readers check ([study](https://arxiv.org/pdf/2405.00623)).
- **Names are believed.** A maintainer saw a repository explainer go wrong where a name no longer fits what the code
  does ([thread](https://news.ycombinator.com/item?id=45884169)). No independent error rate for DeepWiki or Google's
  Code Wiki was found.
- **Repository text is an attack surface**: rare in the wild, effective when tried
  ([study](https://arxiv.org/abs/2611.28763)).

### What becomes noise

Lists that only grow (Google once needed a vice president's approval to add a launch question,
[chapter](https://sre.google/sre-book/reliable-product-launches/)); likelihood-by-impact grids, which rank poorly
([argument](https://onlinelibrary.wiley.com/doi/10.1111/j.1539-6924.2008.01030.x)); threats a model adds because it can,
which groups then accept ([pilot](https://arxiv.org/html/2408.07537v2)); and findings nobody acts on, which Google
counts as false whatever their truth
([article](https://cacm.acm.org/research/lessons-from-building-static-analysis-tools-at-google/)).

### What canopy takes from it

A derisking brief (§49) marks fact or guess by rule, puts the deciding words beside the claim, checks that they are
there, keeps few risks with one experiment each and no score, sends why to people, and says what it did not read. A
reading guide (M81) would give context before findings, name reasons rather than scores, and call nothing safe.

## Lessons canopy's design already answers

- **In-memory claims let a restart run two workers on one issue** (Symphony
  [#97](https://github.com/openai/symphony/pull/97)). canopy: the
  journal (D004), the pid claim and dispatch lock (D029), treehouse leases (D002), no retries in the worker.
- **A retry budget that resets on a state change never escalates** (agent-orchestrator
  [#1531](https://github.com/Untrivial-ai/agent-orchestrator/pull/1531)). canopy: attempts are derived from `runs` and
  never reset (D030); retrying needs an authorized reply.
- **Pushing events into a long-lived orchestrator session duplicates and contaminates it.** agent-orchestrator added
  automatic re-engagement and removed it two days later
  ([#3394](https://github.com/Untrivial-ai/agent-orchestrator/pull/3394)). canopy: a fresh overseer each tick with a
  state block (§6), a fresh worker per run from the pushed branch (§9).
- **Auto-answering an agent's input prompts fabricates answers** (Symphony
  [#10](https://github.com/openai/symphony/pull/10), reversed in [#112](https://github.com/openai/symphony/pull/112)).
  canopy: `ask` is auto-rejected (D021) and the run goes to attention.
- **Intake open to anyone who can file an issue** (agent-orchestrator
  [#2527](https://github.com/Untrivial-ai/agent-orchestrator/pull/2527)). canopy: queue labels are private (§12, §17),
  and a label finds tickets, it does not authorize replies.
- **A reused worktree ran on the previous run's branch** (Hermes
  [#71978](https://github.com/NousResearch/hermes-agent/pull/71978),
  [#68201](https://github.com/NousResearch/hermes-agent/issues/68201)). canopy: every run fetches with `--prune` and
  checks out from `origin`, never from local HEAD (§8).
- **A failed automation step passed a gate silently** (agent-orchestrator
  [#5424](https://github.com/Untrivial-ai/agent-orchestrator/issues/5424),
  [#2827](https://github.com/Untrivial-ai/agent-orchestrator/issues/2827)). canopy: `review_failed`
  (§21); review comments are classified, never filtered by author.
- **Usage read per message, or summed from snapshots, is wrong.** aide found that a Claude transcript's output count
  can be a placeholder written as a response starts ([#78](https://github.com/jmylchreest/aide/pull/78)),
  that OpenCode's message-level usage can omit earlier steps, and that cumulative snapshots must never be summed; it
  now keeps unknown apart from zero
  ([model usage](https://github.com/jmylchreest/aide/blob/457e4e6/docs/docs/reference/model-usage.md)).
  canopy: cost is summed from each model call's `step_finish` (§13), and a step it cannot read makes the run report no
  cost rather than too little.

## Gaps

### In code today

- **`_run` imports from the repository root.** `runs/dispatch.py` spawns `python -m canopy _run` with the repository
  root as cwd, so a top-level `inspect.py`, `sqlite3/`, or `canopy/` there shadows canopy's imports. A branch a worker
  wrote, checked out in the main checkout, would run on the host outside any sandbox. Hermes hit this: a workspace
  `inspect.py` crashed every dispatch ([#126896](https://github.com/NousResearch/hermes-agent/pull/126896)), and an
  open Hermes PR proposes `python -P`.
- **An `implement` run that commits nothing is recorded as the worker reports it.** `_ensure_pushed` in
  `runs/worker.py` treats "no new commits" as pushed, and nothing checks HEAD, the result's branch, or a dirty tree, so
  a worker that says `done` is recorded `done`. With no branch on origin the ticket derives as `ready` again (§7) and
  is redispatched, spending `implement` attempts on work that never happened. Hermes has an open issue about fabricated
  completions ([#108782](https://github.com/NousResearch/hermes-agent/issues/108782)); a PR that gated completion on
  git was closed unmerged ([#105452](https://github.com/NousResearch/hermes-agent/pull/105452)). A `resume`
  can rightly commit nothing.
- **Harness git in a slot runs the slot's hooks.** `_GIT_ENV` in `runs/worker.py` sets only `GIT_TERMINAL_PROMPT`;
  `checkout` and the fallback `push` run hooks and `core.fsmonitor` from a git directory a worker can write.
  HOST_ISOLATION §5 item 1 already proposes the `-c` flags as correct with or without a sandbox. Hermes kept finding
  call sites that missed its hardened git env ([#126017](https://github.com/NousResearch/hermes-agent/issues/126017)).
- **Agent-written text reaches the terminal with control bytes intact.** `cli/params.truncate` bounds length only;
  `canopy status` echoes attention details, which also go to `attention.md` and `notify.cmd`. Symphony strips ANSI and
  control bytes centrally ([#23](https://github.com/openai/symphony/pull/23)).
- **pid reuse, D029's named residual, has been observed elsewhere.** agent-orchestrator killed users' tmux sessions
  through stale pids and now checks process start times
  ([#3491](https://github.com/Untrivial-ai/agent-orchestrator/pull/3491)). That is D029's revisit trigger.

### In prompts

- **Workers' own comments read back as feedback.** Everything runs as the operator (D010), who is usually an authorized
  replier. `worker-resume.md` has workers reply on the PR after the `review` cursor was set, and nothing in the phase
  table tells a worker's comment from the operator's, so a reply can look like new review feedback and spend a
  `resume` attempt. agent-orchestrator has the same loop open
  ([#5574](https://github.com/Untrivial-ai/agent-orchestrator/issues/5574)). A fixed marker on worker comments that can
  only take authority away, like §21's reviewer marker, fails safe.
- **The tracker search is not paged.** `overseer.md` has the overseer run the configured query and union the result
  with the state block's tickets, but nothing says to page, so a new labeled ticket past the first page (Jira and
  GitHub return 30 to 50) is not seen until earlier ones leave the queue; the union covers only tickets canopy already
  knows. Symphony's refresh of running issues by id truncated at 50 until it paged
  ([#43](https://github.com/openai/symphony/pull/43)).
- **CI newness is keyed on the check run id.** A human re-run or a runner or billing failure makes a newer run and
  another `resume` for CI. agent-orchestrator woke an agent 8 times in 40 minutes from one billing refusal
  ([#5089](https://github.com/Untrivial-ai/agent-orchestrator/pull/5089)). Keying on commit and check name, and raising
  attention for failures the branch did not cause, avoids that.
- **Merge conflicts have no phase** (§7). A conflicting PR may get no CI run and sit in `ci_running` or show a stale
  green. agent-orchestrator tracks mergeability and fixed two bugs in its conflict nudge
  ([#3766](https://github.com/Untrivial-ai/agent-orchestrator/pull/3766)). Its "rebase" instruction does not fit canopy
  by default, whose workers never force-push; merging the base in does. With `trust.rebase` they rebase (C6).

### Open design questions

- **Dependencies are installed before the branch is checked out.** treehouse `post_create` (§9) runs on the base
  branch, before `_run` checks out a stacked or continued branch, and a failing hook does not fail the lease. An open
  Hermes PR proposes a worktree-created hook
  ([#104226](https://github.com/NousResearch/hermes-agent/pull/104226)).
- **A run on a ticket closed or unlabeled mid-run keeps going** to `worker_timeout_minutes`, and still pushes. Symphony
  stops such runs (SPEC §8.5, [#88](https://github.com/openai/symphony/pull/88)), and refreshes an issue just before
  spawning its worker so one that changed since the poll is skipped
  ([#15](https://github.com/openai/symphony/pull/15)).
- **An outage spends every ticket's attempts.** Crashes during a provider or treehouse outage count toward D030 limits,
  one ticket at a time. Hermes logged 3,452 rate-limited runs in a week
  ([#127495](https://github.com/NousResearch/hermes-agent/issues/127495)); agent-orchestrator treats many sessions
  dying at once as one outage (#3491 above). Answered by `policy.outage_runs` (§15), off by default.
- **Returning a slot discards uncommitted work unrecorded.** `return --force` is deliberate (D002, D005), but nothing
  records what was thrown away. An open Hermes issue asks for reclaim to notice uncommitted work
  ([#101788](https://github.com/NousResearch/hermes-agent/issues/101788)); recording paths, never contents, is enough.
- **Child processes inherit the operator's whole environment**, tokens included (`infra/procs._child_env`), and
  the sandbox (DESIGN §24) allowlists files but not variables. Symphony found tracker tokens in env aliases crossing its
  boundary ([#119](https://github.com/openai/symphony/pull/119)).
- **Spend per run.** A looping agent-orchestrator worker used 45M tokens in 45 minutes, canopy's default worker timeout
  ([#6032](https://github.com/Untrivial-ai/agent-orchestrator/issues/6032)). Symphony counts absolute totals, not
  deltas, and has an open PR to persist them ([#60](https://github.com/openai/symphony/pull/60)). Input for M13.
- **A running worker hears nothing after its prompt.** It is told `{{TIMEOUT_MINUTES}}` once and has no clock, a
  notice (M35) reaches only runs rendered after it, and at the timeout what it has not committed goes with the slot.
  aide's PreToolUse hook hands a running subagent a halt, a pause, or an urgent message on its next tool call, and
  warns it in the last five minutes before a soft deadline
  ([agent-signals.ts](https://github.com/jmylchreest/aide/blob/457e4e6/src/hooks/agent-signals.ts)), under Claude
  Code only: its OpenCode plugin has no such signal, and adds context each turn, for memory, through
  `experimental.chat.system.transform`. A warning before the kill would let a worker push what it has (M57).
- **Lessons mined from transcripts, without a model.** §28 leaves open a chore that drafts proposals from transcripts.
  aide's `reflect` makes a first pass with no model at session end: a shell command run four times in 30 minutes, past
  a list where repetition is normal (`git status`, `ls`), or a user's correction between two edits of one file, each
  becomes a draft marked for rewriting and held for the user's approval
  ([pkg/instinct](https://github.com/jmylchreest/aide/blob/457e4e6/aide/pkg/instinct)). canopy already rolls each
  run's tool calls up by tool, errors included (§13), so such a pass stays in the deterministic core. aide cannot see a
  failed native tool under OpenCode, whose plugin API has no failure hook; canopy reads the failure from the event
  stream.
- **The token split is OpenCode's, and OpenCode has changed it.** canopy's new tokens add `output` and `reasoning`
  (`runtime/opencode/events.py`). In OpenCode 1.19.3 `output` already leaves reasoning out (`session.ts`:
  `output: outputTokens - reasoningTokens`), so the sum holds; aide found the overlap differed in earlier releases and
  keeps OpenCode's raw output apart. SCENARIOS S44 checks it on an upgrade.
- **A runtime point release can hang headless agents on a permission prompt**
  ([agent-orchestrator #4810](https://github.com/Untrivial-ai/agent-orchestrator/issues/4810)). D021 revisits only on an
  OpenCode major version.

## What not to copy

- **A repository file that sets commands, sandbox policy, or hooks.** Symphony's `WORKFLOW.md` does; TRUST_MODEL T7
  and TRUST_MODEL §6 keep all of that private.
- **Agents that merge, land, or move tickets.** Symphony's example workflow has a `land` skill, run once a human moves
  the ticket to `Merging`; TRUST_MODEL §6 forbids agents merging at all. canopy's own guard is layered: the prompts, a
  `gh pr merge` deny in canopy's agent permissions, and branch protection, which governs. The deny is defense in depth
  (TRUST_MODEL T4, T7): it names only the `gh` CLI, not MCP merge tools, and a repository that gets past the shadowing
  check can add bash rules after it. aide's `swarm` must end in `worktree-resolve`, which merges each story's branch
  locally.
- **Agent-written memory every later session reads.** aide's swarm agents record decisions and memories with its CLI,
  and both are injected into every later session; `AIDE_SHARE_AUTO_IMPORT` imports teammates' records committed under
  `.aide/shared/` at session start. §28 lets workers only propose, and TRUST_MODEL T7 keeps what configures agents out
  of the repository. aide's own later `reflect` holds its proposals for the user's approval.
- **A hook that refuses to let a session stop.** aide's persistence hook blocks a stop while the session's todo list has
  items open, up to 20 times
  ([persistence-logic.ts](https://github.com/jmylchreest/aide/blob/457e4e6/src/core/persistence-logic.ts)).
  A canopy worker ends when it says it is done, the harness checks what it pushed (§8), and another try is a new run
  that D030 counts.
- **Long-lived sessions fed events, or a service installed with the OS** (D042). agent-orchestrator's own reverted
  re-engagement is the evidence. Listeners are allowed since D055, on loopback or a private network behind the
  operator's secret (TRUST_MODEL T8), for the operator's own input; events are still not pushed into sessions
  automatically.
- **Tracker adapters.** agent-orchestrator has closed at least eight Jira attempts unmerged; canopy's tracker is MCP
  plus a contract (D003, D014).
- **Pasting issue bodies or CI logs into prompts** (T1).
