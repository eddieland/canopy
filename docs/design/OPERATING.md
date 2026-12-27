# Operating canopy

Part of the canopy design, normative like all of it: the state model, configuration, the agent runtime, the attention
list, failure handling, and open questions. Sections are numbered across the whole design; the [README](README.md) has
the map. Previous: [The loop](LOOP.md). Next: [Trackers and workspaces](WORKSPACES.md).

- [11. State model](#11-state-model)
- [12. Configuration](#12-configuration)
- [13. Agent runtime](#13-agent-runtime)
- [14. Attention list](#14-attention-list)
- [15. Failure handling](#15-failure-handling)
- [16. Open questions](#16-open-questions)

## 11. State model

The journal records the loop's own facts (§4 principle 1): what each tick saw, decided, and dispatched, and what came
back. The schema is in `migrations/`. A journal at the last migration squashed into 0001 is taken as having applied
0001, and an older one is not upgraded (D068).

What it records, and why:

- **Ticks**: each tick's status, summary, what it read up to (§6 step 3), whether it ran the overseer (step 5), and,
  for a tick `canopy loop` ran, what woke it (§6), so spend can be split by what it bought. Each names the settings it
  ran under, kept once per digest: what `canopy config show` lists, and each role's and chore's model, so a query
  dates a setting's change. A tick that cannot take the lock writes nothing.
- **Tickets and units**: each ticket seen, with its derived phase, its branch, whether it is done or forgotten (§22),
  and its cursors; each unit, a ticket's work in one repository (§18), with its branch, PR, phase, and cursors (§7).
- **Runs**: every worker, plan, review, and chore run (§19, §21), with its status, a summary of its result, and
  each slot it leased. Capacity, crash detection, attempt counts, and the CI cooldown are derived from runs, never
  stored (D030); a unit's limit adds the operator's grants.
- **Cost**: what the runtime reported for each tick's overseer and each run (§13), nothing when it reported nothing.
- **Grants** of attempts, plan runs, and review runs (§21, §22, §25, §43), only ever added to; and the follow-ups a run
  filed, written only from its validated result (§18).
- **Decisions**: each overseer decision and its rationale. The audit log, the attention list's source (§14), and the
  prompt-evaluation corpus.
- **Notifications**: what each sink was told, so an open item is notified once per sink (§14, §20).
- **Messages** (§22), **starts** (§22, never deleted: a stopped ticket stays private), the **pause** (§6), **notices**
  (§8, at most one in force), **plan threads** (§25), and **agent memory** (§28, empty while memory is off).

The journal never stores credentials or raw CI logs, and a run's result is kept only as a summary.

`canopy decisions [TICK]` prints a tick's overseer cost and decisions: the way to read a dry run's plan.

`canopy spend` weighs what agent runs cost against what they got done, by day over a window, so that comparing two
windows tells whether spending more bought more. Every figure counts a run on the day it started, in the local time of
the machine canopy runs on, as the operator's own day is. A ticket counts as done by its newest `done` decision in the
window, `merged` and `closed` alike, since a tracker that closes a ticket when its PR merges closes most before the loop
sees the merge. Spend per ticket done divides the window's whole spend, overseer and chores included. A tool's share of
context is measured in characters it returned, since the runtime does not attribute tokens to tool results, and is
labeled an estimate wherever shown (MEASUREMENTS 2026-10-13). A tick that ran no overseer costs nothing, and counts
at nothing, never among the runs that reported no cost; ticks are split by whether it ran, beside what woke them, so
what an idle tick costs is the overseer's runs that bought nothing.

The web UI's reports page reads the same figures by local calendar month, dollars and tokens by kind and by model,
and the sessions outside canopy beside the kinds, so a month's total is all agent spend, as the budget's is,
beside what each month landed: a ticket the loop marked done as merged, with its worker runs, the comments and reviews
people other than its PR's author left, and how long it took: to its PR's merge, and its wait from when the PR was
ready, or asked for review after, to the first review, each on GitHub's clock as the `vcs` source read it (§30). Where
a PR has no such time, read before canopy kept them, a proxy stands in, the tick that marked the ticket done and its
first worker run that ended `done`; the page says which a figure used, rather than pass a proxy off as GitHub's own
clock. A month that has ended is read once and kept in memory, read again when one of its runs or sessions is added,
reports, ends, or has its cost read late, when a ticket it marked done is reopened or done again, when the config is
read again, and hourly, so what canopy learns later of its tickets' PRs shows within the hour.
Above the months, what changed: a set of those figures over the last 7, 14, or 30 local days against the four times as
many before them, each side with the runs it was read from. One is said to have moved only with 10 samples on each
side, when the difference passes a test that all of them are held to together, and by enough to matter; a failure never
seen in the days before is counted instead, on 3 tickets or more, and said to be untested. It says how many figures it
read, and how many had too few samples, and never why one moved.
The changes page dates what changed of the setup itself, each tick against the one before it: the settings kept once per
digest, the models a role or a chore asks for, and the overseer's definitions snapshot, never a key for a text, command,
or path of the config, even where the journal holds one. It compares those figures over as many days on each side of any
day, by the same tests, a failure on one side alone included, and lists what else changed in either window, since a
comparison is not proof of cause.
The spend page, by day, sits under it, and the health page, `canopy health`'s report over the same local days
with each day's failed runs by kind, and the CI page: each check's red runs from the check runs canopy keeps (§35),
whether a `resume` for `ci` turned them green on the next head, whether a rerun on the same head did, which tells a
flaky check without anyone's say-so, how long each PR stayed red, approximate because it runs on when a source
observed the runs, and whether flaky kicks (§23) came back red. A commit status has no run id, so canopy tells its runs
apart by what it saw of the status at a head; a rerun that ended as the last did, seen only ended, is not counted.
The Connectors page reads the sources' runs (§30) over the same local days, a tick's and each poll's alike: how each
source's runs ended, how long they took against its timeout, the lines canopy refused, and each source now, as
`canopy status` names it. It counts runs the attention list never shows, since only a tick's raises `connector_failed`.
The Reviews page counts feedback as the monthly report does, by reviewer, trusted or not, with each first review's wait
on GitHub's clock alone: a PR with no such time is counted apart, never given a proxy. Beside it, the feedback rounds:
each feedback plan (§32) with how it was approved and the planner's estimate beside the resumes that followed, and,
where no plan covers it, each `resume` for a review or a reply, so `policy.feedback_plan = "off"` still has rounds; and
canopy's own reviewer's runs, dismissals, and drafts.
The Plans page sorts each ticket plan by how it went (the planner's approval, the operator's as written or after a
change, sent back) and by the level of `policy.planner_may_approve` its run was
offered (§25), which the run keeps, with the time to approve against the plan's length and the `resume` runs its ticket
needed after, so the key is loosened on what each level let through. A length is measured from the plan's file as its
planner wrote it, never the operator's edit: its words, and the lines it fills in the plan editor, an estimate fitted
to what the editor draws. It is measured once and kept in the journal, when its run records it or, for a plan without,
by a live tick, a few a tick; the page measures what is not kept yet, so a read never writes. The Skills page reads
what each run was offered and its calls of the skill tool (§13), by agent and skill: a skill's entry in the list rides
in every model call, so its cost is that length for each call, counted only over the runs where both are on record.
The Tools page reads the same offers for MCP servers and the runtime's own tools, and the runs' calls by tool; an
offer names a server, not its tools, so a server's tool is known once called, and no definition's cost is counted.
What the journal cannot say, a run not asked about or an offer with no length, is counted apart, never as nothing.

`spend.monthly_budget_usd` is what the operator means a local calendar month of agent spend to cost: canopy's runs and
the runtime's sessions outside canopy (§13, Every session's spend), canopy's share shown beside the whole. `canopy
spend` and the spend page track the month so far against it, with the pace it is on once its first day is over, and a
sink that takes
`loop` hears once when the month reaches it, again only for a budget raised past it. `spend.budget_alerts` adds other
percentages of the budget, each told once a month: one message for the highest reached, and only for more dollars than
the sink was last told, so a raised budget or an added alert is news when the month reaches it and a lowered one is not.
It is a number to watch, never a brake: nothing pauses or refuses a run over it (ROADMAP's deferred spend-paced loop
would be that). The one brake on spend is per run: `runtime.max_run_cost_usd`, unset by default, ends a run whose
spend passes it as a timeout ends one (§15).

`canopy health` reads the same window for how runs ended: each kind's runs by status and cost, the newest failures,
every failure grouped by the harness's note on it (an agent's own words never repeat, so they count as one `other`),
the overseer's asks a guard refused, by what each named, and how long each sort of run took against its timeout. A
failure is a run that did not do what it was started for: a tick not closed `ok`, or a run ended `failed`, `unknown`,
`unpushed`, `crashed`, or `timeout`. With `canopy spend --json`, it is what a chore that looks at canopy itself reads
(`examples/chores/`). Its text ends, for the operator alone, with where the sandbox stands (§24): each command in it
or not, and, when any is, whether `srt` is the pinned one and the templates load. It flags nothing when none is, since
the sandbox is opt-in. When canopy was installed from git, it then asks the install source with `git ls-remote` which
commit the branch installed from is at, and flags another than the one installed, with the command that reinstalls;
without a fetch it cannot tell newer from older, so it says only that they differ. An install pinned to a tag or a
commit follows no branch, and is said so unflagged. It is the operator's alone, as the sandbox's is, so no run's report
reaches the network.

Two more read-only commands serve those chores. `canopy config show` lists each number, switch, and choice in the
merged config with its default, bounds, and the file that set it, and the list of trusted reviewers; other text,
commands, and paths are left out, since they may carry a host or a token and an agent reports what it reads.
`canopy config commands` shows those commands, rendered as a run would start them, to the operator alone: it is
refused inside a tick or a run. `canopy agents` asks the runtime what each of canopy's agents is offered, MCP servers,
skills, and its own tools, once it has merged the operator's own runtime config into canopy's definitions, so a
recommendation to deny one rests on the merge the runtime makes, not on canopy's files alone.
The Skills page under Settings (§22) asks the runtime for its skills alone, with each one's file, description, and
text, and not which agent is offered each, which would start the runtime again for every agent.

## 12. Configuration

Configuration is layered. Each layer overrides the one before it, key by key:

1. Built-in defaults.
2. **Workspace file**, `canopy-workspace.toml` at the workspace root (§18): shared by everyone who runs canopy on the
   workspace, and committed when the workspace is itself a repository. canopy reads no config from a code repository:
   there is no `canopy.toml` (D016).
3. **User file**, `$XDG_CONFIG_HOME/canopy/config.toml`: personal, never committed, optional. It serves every
   workspace, so it holds what is the same in all of them.
4. **Private file**, `<state_dir>/config.toml`: the workspace's own file for the operator alone, never committed. It
   holds what belongs to one workspace, such as its queue labels, its repliers and reviewers, and its capacity.

At least one of the user file and the private file must exist. `examples/config.toml` lists every key.

**Scope.** Every key is shared or private. A shared key may be set in any file; a private key only in the user file or
the private file, and a workspace file that sets one is a config error naming the key, so canopy refuses to run.
Whoever controls a shared workspace file (anyone who can push to the repository holding it) must not run commands,
choose prompts or models, spend money, authorize anyone, decide what is said in the operator's name, or loosen a
guard; every key that does is private (TRUST_MODEL T7). Among them are every `runtime`, `notify`, `connect`,
`chores`, `review`, `serve`, `memory`, `paths`, `capacity`, `loop`, `sessions`, and `telemetry` key, the queue labels,
the repliers and trusted reviewers, the comment marks and commit trailer, `trust.rebase`, and `trust.max_flaky_kicks`.
Unknown keys are errors in every file, and a removed key is an error that says what to do instead.

**The private file's provenance.** The private file is under the workspace root, which may be a checkout of a shared
repository, and its keys run commands. So whenever config is loaded, canopy refuses a state directory any of whose
files git tracks, and refuses when git cannot say; the private file must be a regular file of the operator's, not a
symlink, that no one else can write (§18, D053). A sandboxed run can neither read nor write it (§24).

Secrets (the listener secret, Slack credentials) and the sandbox templates are files in the user config directory, not
keys, shared by every workspace's runs.

**From the web UI.** The Loop settings page under Settings (§22) edits a few keys of the workspace's private file in
place, and no others (D128, TRUST_MODEL T8). They are named one by one in `canopy/serve/config_edit.py`, never by
section, so a key added to a section later is not editable until it is named there. A named key may be set to anything
the loader takes: the page's own ceilings, and then its rule that a trust key only tightens, got in the operator's way
more than they held back a stolen session, whose changes the log names. A retention alone keeps a floor, since what a
shorter one removes is gone; the file can set any value, and the page may still lengthen one the file set under it.

| Key | From the page |
|---|---|
| the counts in `capacity`, `loop.min_free_disk_mib`, and `policy`'s attempt, follow-up, epic, and attachment limits | anything the loader takes |
| the paces and waits in `loop`, `policy`, `tracker`, `connect`, and `review`, and `runtime`'s timeouts | anything the loader takes |
| `pools`' upkeep: `git_maintenance`, its thresholds and spacing, and an idle slot's age and timeout | anything the loader takes |
| `review.agent_prs`, `paths.plan_archive_every_minutes`, and the archive's prompts, conversations, and comments | anything the loader takes |
| `spend.monthly_budget_usd`, `spend.budget_alerts` | anything the loader takes; the 100% alert is sent whatever the alerts hold |
| `policy.stacking`, `policy.plan`, `policy.feedback_plan`, `policy.planner_may_approve` | any value, looser or stricter |
| `trust.authorized_repliers`, `trust.trusted_reviewers`, `artifacts.authorized_authors`, `artifacts.publish_roles` | entries added or removed |
| `trust.review_replies`, `trust.rebase`, `trust.max_flaky_kicks`, `trust.commit_trailer` | any value, looser or stricter |
| `memory.ticket_notes`, `memory.proposals`, `sessions.search` | any value |
| `retention.run_files_days`, `retention.tick_files_days`, `retention.journal_days`, `retention.memory_days` | at least 7, 1, 30, 7, or 0 (forever) |
| `retention.log_max_mib`, `retention.log_keep` | at least 50, 3, or 0 (forever) |
| `runtime.models`, a role at a time, from Settings' Models panel | a model the runtime lists, at a variant it lists, or none |

With no ceiling of the page's own, a stolen session can turn spend up as far as the file could. That raise outlives a
new secret, and the residual is spend, which the page and the log show. `capacity.repo_slots` is edited as its entries:
the page lists the repositories with a count of their own and takes a name to give another one, so a workspace of many
repositories shows the few that differ from `capacity.slots_per_repo`. A save:

- writes the private file only, never the workspace file (T7), a shared `policy.*` key included, nor the user file,
  which serves every workspace. A key whose value comes from the user file is written to the private file whole, where
  it shadows the user file's for this workspace alone: a list keeps the entries the page did not drop, and
  `capacity.repo_slots` the repositories it did not change. The page names a key's file and says so before the save. A
  private file not there yet is made, the operator's alone (`0600`);
- is edited in place with tomlkit (D129), so the operator's comments, order, and layout stay; a list loses its removed
  entries where they stand, keeping the rest and their comments. A file tomlkit would not write back byte for byte, as
  read, is refused `not_roundtrip` before anything changes, so a save differs from the file only in the values set;
- keeps the file as it was beside it, `config.toml.bak` with the file's mode, replacing the previous save's: the way
  back from a save is to move it over the file and Reload. A save that made the file keeps no backup;
- carries the hash of the private file as the page read it, an empty file's when there is none, and holds a lock
  beside the file (`config.toml.lock`) from reading the file to replacing it, so two saves made on one read cannot
  both pass; a file whose hash differs is refused `stale`, checked again just before the replace, so a hand edit is
  lost only if it lands in that last moment;
- applies the change to a copy beside the file, which `config.load` validates as any `canopy` command would read it,
  and checks every bound on the values the copy loads to, so the rules hold whatever the request's shape; a refusal
  writes nothing and gives the loader's message, naming the private file;
- replaces the file atomically, keeping its mode, and refuses one that is a symlink or not the operator's (D053's
  check, `unsafe_file`), and inside a tick or run (`inside_run`), as the CLI's verbs do;
- logs each change with channel `web`, the key, and its old and new values, then asks the loop to read its config
  again through the same path as Reload (§6). A save whose reload is refused, or never asked for because the server
  stopped between the two, takes effect at the next reload.

A model picked in Settings' Models panel is saved the same way, once it is checked against the runtime's list, as a
ticket's override is (§13): a session can choose only among the providers the operator already set up.

There is no CLI verb for it: the operator's editor is the CLI's way, and a `canopy config set` would be in reach of
the overseer's `canopy *` bash rule. To help that editor, `canopy config schema` prints a JSON Schema of each file,
built from the models alone, so it reads no config and holds nothing of the operator's. Pools: a changed
`capacity.slots_per_repo` or `capacity.repo_slots` bounds leases from the next tick; making or removing slots is still
`canopy workspace sync`, which the page does not run.

Rejected: a file of canopy's own layered after the private file (a hand edit to the private file would be silently
overridden), writing the file anew with the stdlib (its comments lost), and writing the user file, whose change would
reach every workspace.

Rules:

- **Queues are per operator.** A ticket carrying any of `tracker.labels` is in this operator's queue. Two operators
  must never share a label: the guards (one worker per ticket, attempt limits, cooldowns) see only the local journal.
  canopy cannot detect sharing; it is the operator's responsibility (TRUST_MODEL §7).
- **The repository may only tighten policy.** A workspace file's `policy.*` value is used only if stricter than the
  built-in default; the user and private files may set any value. This stops a commit from loosening limits for
  operators who never set them (TRUST_MODEL §3). Scope and tighten checks run per file, so an error names its file.
- Values that reach git's argv, a prompt, or the web UI's links (`trust.branch_prefix`, the comment marks, the commit
  trailer, `tracker.ticket_url`) are validated at load.
- The commit trailer keys set the `Co-authored-by` trailer git adds to a worker's commits, through canopy's hooks (§8,
  TRUST_MODEL T5). It names agent work, never a person: it is how a reader tells the work is an agent's.
  Left as the default, its name credits the model canopy chose for the worker (§13, Each agent's model), and a
  second trailer that of the planner whose approved plan it follows (§25). A router is named as one,
  `provider/auto (router, canopy worker)`, so it does not read as the model that wrote the code: the trailer is
  written before the run, and what the router sent it on to is known only once its session is read, so the run's
  ticket comment canopy posts (§29) names those models instead. `trust.commit_prefix`, private too, is text git puts
  before each subject, `{key}` naming the ticket.
- `trust.rebase` lets workers rebase and push with `--force-with-lease` instead of merging a base in, for hosts that
  refuse merge commits; `_run`'s own push leases the commit the run started from (§8, TRUST_MODEL T1).
  `trust.max_flaky_kicks` lets `_run` rebase and lease a branch to rerun checks a worker judged flaky, that many times
  per pushed head (§23).
- `canopy init` sets up a workspace in the current directory or fills in the one it is inside (§18). Never in the home
  directory or one that already has a `.canopy/`, and in a git checkout only with `--workspace`: canopy writes nothing
  into a code repository. It writes the private file, readable only by the operator, and a workspace file where
  missing, never the user file, never over a file, and no key whose default serves, since a written default is pinned
  and a later canopy's never reaches it. It warns about copies of canopy's agent definitions in the OpenCode config
  (§13) and, unless `worker_cmd` is sandboxed, prints the prefix to add: the sandbox is opt-in (§24).
- `canopy sandbox setup` copies the sandbox templates to the user config directory, never over one there, installs the
  pinned `srt`, and checks what needs root to install; it exits 1 while anything left would make the sandbox weaker
  than §24 says. It writes no config (D117).
- `canopy sandbox check` tries, through the wrapper and the operator's worker template, what a sandboxed worker must
  not do and what it must still do, in a worktree it makes and removes, and exits 1 where the sandbox did not hold.
- `canopy doctor` checks, for the operator alone, what a first tick depends on, each with its fix, and exits 1 when one
  fails: it runs local commands only, writes nothing, and starts no agent, so it is safe to run again after an upgrade.
- Pool sizes (`capacity.slots_per_repo`, `[capacity.repo_slots]`) are private, so a team's map cannot grow the
  operator's disk use; unset leaves pools unmanaged (§18). `pools.backend` may be switched with runs in flight.
- Remotes should be HTTPS with a credential helper: a sandboxed worker cannot reach the SSH agent socket. `canopy
  workspace sync` and `canopy doctor` warn about push URLs over SSH; nothing else checks the remote.

**Command templates.** A template is split into words with `shlex`, and `{prompt}`, `{definitions_dir}`, and
`{title}` are replaced inside each word. No shell runs, so the prompt is always exactly one argument, or, in a
template that places no `{prompt}`, as the defaults do, the command's stdin, where no argument limit applies (D023).
Every agent template contains `{prompt}` at most once and `{definitions_dir}` (§13) at least once. canopy cannot tell
where the runtime reads it: a custom template, such as a sandbox wrapper's, must still set `OPENCODE_CONFIG_DIR` to it,
or OpenCode runs its default agent, which allows everything (D040). `notify.cmd` is split the same way and takes no
`{prompt}`. `runtime.worker_cmd_prefix` and `worker_cmd_suffix` wrap every command a worker run starts (worker, private
worker, and plan) from one key, so a sandbox wrapper (§24) cannot miss one; they may not hold `{prompt}`. The
overseer's, a chore's, and a review's templates are not wrapped: each takes a different sandbox role, or none.

**Prompt overrides** in `paths.prompt_overrides` replace files of the same name in `prompts/`. An override must keep
what the guards rely on: an overseer override passes `label` on every `dispatch`, and a worker override
includes `{{LABELS}}` and the authorization check that uses it, or the dispatch is refused as `bad_prompt` (§8, D051).
In the user file, `paths.*` values must be absolute or start with `~`, since a relative path would let a shared
workspace supply them; in the private file a relative value resolves against the state directory, never the workspace
root (TRUST_MODEL T7). The state directory is always `<workspace>/.canopy/` (§18), written `<state_dir>` here.

`paths.worker_instructions` names a short file of the operator's standing instructions, rendered into every worker
prompt, after the obligations (§8). Prefer it to an override, and a skill for know-how (§13). A file
canopy cannot use refuses the dispatch as `bad_prompt` rather than running a worker without it. A passing condition,
such as a CI outage, belongs in a notice to workers (§8). `paths.overseer_instructions` is the same for the overseer:
rendered at the end of its prompt, which comes first, and a file canopy cannot use fails the tick before the overseer
starts. `paths.reviewer_instructions` and `paths.chore_instructions` are the same for every review and every chore run,
which a file canopy cannot use refuses as `bad_prompt`; a chore's follow its own prompt, which comes first. Each file
reaches only its own role's prompts, and a role without one has no section for them. A role whose key is unset reads
`<agent>.md` in `paths.instructions` (`instructions/` in the user config directory) while it is there, and none
otherwise. The settings' instructions page (§22) edits each role's file, makes and deletes such a default, never a
file a key names, never chooses which file, and keeps the newest ten versions of each in the state directory
(TRUST_MODEL T8, D134). `canopy instructions check` says whether a run would take a text before it is saved, by the
check every run's prompt makes, and names a character that hides text, which refuses nothing.

`tracker.provider` is a free-form name the harness never branches on; prompts use it to name the `tracker-<provider>`
skill the workers load (§17). `tracker.query` finds candidates; it does not authorize them (§17). It is shared: the
`tracker` source reads it, and a ticket it returns that is not a candidate reaches the overseer by key and why alone
(TRUST_MODEL T7).

**Traces.** canopy records what it does as OpenTelemetry spans only once the operator's `telemetry.traces` turns them
on; off, no span is made and OpenTelemetry is not loaded. Each tick is a trace of its own, with a span for each of its
steps, and so is each run it starts, in a process of its own, linked to the step that started it: every process canopy
starts is given the current span as `TRACEPARENT`. A run's span says what canopy chose for it (its role, kind, attempt,
model, and sandbox), and a tick or run that ends in a failing status is a failed span, as one that raised is. Each
command canopy runs and waits for is a span, named for its program and subcommand, `git fetch`, with its exit code,
never its other arguments or what it read or printed; each try of an HTTP request a program canopy ships sends through
`canopy-http` is a client span under it, with its method, host, status or error's kind, and resend count, which the
program writes to a file canopy names and canopy checks field by field as it reads it back (D132). A moment inside a
step is an event on its span: each decision recorded (its id, kind, outcome, decider, and a refusal's guard), each lease
taken or returned, and each process group killed, by a timeout or not. Each of the overseer's tool calls is a span in
canopy's MCP server, under the overseer's run, so a decision it records is in the tick's trace. Each span adds up the
journal queries run under it and how long they took, and a query slower than 50 ms is a span of its own, holding its
SQL, which is canopy's code alone, never a value bound to it. Within a run, the overseer's included, each model call and
each tool call is a span, at the times the runtime printed, under OpenTelemetry's conventions for generative AI: a
call's tokens and cost, or its tool's name and whether it failed, never what the model was sent or wrote, nor a tool's
input or output. Each request the web UI's server answers is a trace of its own, a server span named for its method and
its route as canopy spells it, with the status it was answered with, never the path's values, the query, a header, or
the body, and never joining a trace a client names. A span holds canopy's own facts (ids, kinds, statuses, counts,
cost), never text canopy read, which is untrusted and may be private (TRUST_MODEL T2). Spans go to
`<state_dir>/traces.jsonl`, readable by the operator alone, as OTLP JSON for a collector they run to read, or, with
`traces = "otlp"`, are posted to the OTLP/HTTP endpoint the operator names, or the URL they name for spans: in gzipped
batches, following no redirect, with the headers a hosted backend asks for read from the operator's own
`telemetry-headers` file, never config, and dropped when the endpoint does not take them, so a collector that is down
costs a span, never a step (D132). While traces are on, each line of `canopy.log` names the trace and span it was
logged in, which no caller can set.

**Metrics.** `telemetry.metrics` does the same for metrics: how many runs of each role ended and how, how long they ran,
what they cost, and their tokens, by model; each tick, how long it and each of its steps took, and its decisions, made
or refused, by kind; each delivery to a sink, by whether it was taken; each connector's run, by how it ended; and, as
each tick closes, what the loop holds, so a collector can tell it still ticks and whether work piles up: when a tick
last closed, the open tickets by phase, the runs at work against each role's capacity, the attention list's length, and
the state directory's free disk. A run is counted where its row is closed, in whatever process closes it, a tick's
reconcile for one whose process died, and a tick whose process died is counted as the next closes it, so what is
counted is what the journal holds. A metric that cannot be recorded is logged and lost, never failing what it counts.
A label is a word of one of canopy's closed vocabularies or a configured model, never a key or text, so series stay
few. Counts and times go as deltas, which a collector adds up across canopy's many short processes, to
`<state_dir>/metrics.jsonl` or the same endpoint (D132). Nothing is lost silently: the metrics count each signal's
exports, taken or not, and the spans a full queue dropped, riding the next export taken; `canopy status` says where
each signal goes and whether its last export was taken.
Every span and metric names canopy, its version, and its workspace, by a random id rather than its path, so one
collector tells workspaces and machines apart, with attributes the operator adds themselves, and no others.

## 13. Agent runtime

OpenCode: OpenCode 2, 2.1.4 or later, by default, or OpenCode 1, deprecated, when `runtime.version` is 1. The harness
depends on one capability: run a named agent non-interactively in a given cwd with a prompt and read its stdout. MCP
connectivity, OAuth, and tool permissions are the runtime's job. The runtime is swappable by editing the command
templates (§12) and the `runtime` package (§5). Its surface, which the rest of canopy calls, names no runtime, and
holds what any runtime's output is bounded by; its implementations alone know OpenCode, one per major version: its
events, the format of canopy's definitions, and the config files the shadowing check reads (D009). `runtime.version`
chooses which one every call goes to, and the default templates are that version's. A new runtime is a new
implementation beside them. No interface: one runtime at a time.

Agent definitions ship in `agents/`:

- `canopy-overseer`: read-only tools plus canopy's own tools, each allowed by name (§27); no shell but the commands the
  operator names in `runtime.allow_bash` (private, T7), nothing outside the workspace, one command per bash call.
  canopy renders those last of its bash rules, after the deny of every other command, since the last match wins and
  its definition is merged after the operator's runtime config, and refuses one that runs a command it is given or is
  the loop's own (TRUST_MODEL T1). Rules `deny`, never `ask`: an `ask` ends the run under `opencode run` (D021) and
  loses every decision not yet recorded. MCP: no server but canopy's (T6), every other server's tools and
  resources denied whatever the operator's runtime config grants: it reads the world from the journal alone (§30), so
  it has no tracker or GitHub server to call.
- `canopy-worker`: edit and bash within the worktree; `runtime.allow_bash` names commands that beat its bash denies,
  rendered last, with the overseer's checks, and the private worker's the same. MCP: the tracker (comments, labels,
  follow-ups), GitHub (open and update a PR, read reviews and checks, and its issue tools only when they are the
  tickets); merge, review submission, closing, transition, delete, fork, API file and branch writes, and other agents
  or workflow runs denied by name (D084). Off a GitHub tracker, where the writes a public worker needs are known, the
  tracker's server is denied whole but its read tools and those, by name (TRUST_MODEL T6).
- `canopy-reviewer`: no edits, shell, or subagents; MCP read tools only (§21): of the tracker's server, its read tools
  by name, and of GitHub, issue reads only when they are the tickets.
- `canopy-chore`: no edits or subagents, and no shell but its own history; MCP write tools denied by name, and of the
  tracker's server, its read tools only, by name (§19).
- `canopy-exploration`: no tool but its result, denied by one rule and not by name (§47).

Every definition but the overseer's denies canopy's own tools, `canopy_*`; a chore's then allows its history, and the
reviewer's and the planner's canopy's read-only git tools, each by exact name (§27).

None has web tools: every definition denies `webfetch`, `websearch`, and `codesearch`, and code mode's `execute`,
whose code can fetch, so an MCP server an agent needs is set to `codemode: false` (TRUST_MODEL T1, D077).
A tool an agent never calls is denied whole, since the runtime sends every schema it allows on every call and none it
denies: GitHub's tools no prompt asks for, by name, as the server's own name is the operator's, and its issue tools,
from both workers and the planner too, off a GitHub tracker. A pattern that would take one of the tracker's own tools
canopy knows is left out.

Every rule that leaves a call at `ask`, the runtime's own or the operator's, holds only while a run refuses it (D021),
so config refuses a template, prefix, suffix, or chore command of canopy's agents that passes `--auto` or an alias of
it, which approves every one instead.

### What a run prints

Every agent but the overseer reports its result by calling `result`, a tool of a server canopy gives its run: beside
`status` (§41) for a worker, planner, reviewer, or task's worker, and beside a chore's history (§19). Its arguments are
the result's fields (§8, §18, §19, §21, §25, §36), so the runtime writes the JSON, and the tool's input schema, not the
prompt, says what each field holds: the fields of the run's kind, and those this run is asked for, such as memory's
while a tier is on (§28). It refuses any other field, and a result that does not validate, while the agent can still
send it again; an epic planner's `done` is refused so too while canopy cannot read its plan (§43). The server writes
nothing: the harness reads the last call the server took from the events the run prints, as it reads an update, holds it
to the same input, and then checks it as untrusted (D026). So config refuses a template of these agents that does not
ask for the runtime's events, and nothing an agent prints is its result. The definitions allow the tool by exact name
(§27). A worker's, planner's, or task's run that exits cleanly with none, with no error in its session and time left, is
asked for it once more in that session, in canopy's own words that name the tool and nothing else. A run that reports
none is `unknown`.

A chore that runs the operator's own command or agent prints its result instead, one JSON line, the last of its text
that starts with `{`: a line that is not JSON only for a few closing brackets, outside any string, is read with them
put right. The overseer's done token is a plain line anywhere in its final message (§6).

From the events the harness also reads, each validated (D026), the session id, the cost, the context used, and the
tool calls by tool, a skill's by the skill it loaded, and records them on the tick or run (§11) with the digest of the
definitions it loaded, so a prompt or definition change splits runs into before and after. Each call is also recorded
in the order it ended, so what followed a failed or refused call is a query rather than a read of a log retention
deletes. Figures that do not
validate make the run report no cost rather than too little, and a template that asks for no events records no cost.
Either takes the cost its session's record gives once that is read (Each agent's model), as every OpenCode 2 run does,
since 2 never prints its last call's.

What the run was offered is recorded beside them: MCP servers, with the rules that leave it only some of one's tools,
skills, each with the length of its entry in the runtime's list of them, and the runtime's own tools. The runtime is
asked as `canopy agents` asks it, while the agent starts, by the run's own command with its agent's run swapped for the
runtime's commands that say what it offers, so it is asked where the agent starts and inside any sandbox that wraps it.
A run whose command canopy cannot read so, or that the runtime could not answer for, records why instead, and the run
goes on either way.

The default templates title each session as canopy names it: a worker run by ticket, kind, and title; a tick by its id,
what woke it, and what it faces; a chore or review by its name or PR. A title never starts like an option.

### Where the runtime finds canopy's definitions

canopy snapshots its bundled agents, skills, and plugin into the state directory, named for a digest of their contents,
and the templates point the runtime at it (§12). The snapshot is written whole, never changed, unwritable once written
(§33), and readable only by the operator, so overlapping runs never load a partial set; one that is a symlink, someone
else's, or open to others is refused, failing the tick or making the run `crashed` (D040). Definitions are rendered
from config, and a run's from its prompt's fixed instructions (below), so a change to their inputs makes a new
snapshot. OpenCode 2 reads the snapshot in place of the
operator's own config directory, where 1 reads both, so its snapshot links to each config file of theirs, which stays
theirs: their MCP servers, providers, and rules reach every run, as they would their own sessions, but for the servers
they keep out of canopy's runs, for every role or each its own, which never start there. Among them:

- `canopy-worker-private` gets the tracker's MCP server and only the tools of it a private worker may call (§22).
- `canopy-overseer` gets the overseer's prompt, or the operator's override (§12), as its body, and nothing of the
  tracker's, no server and no skill, its skill tool denied, since it reads no tracker (§30). The body is the system
  prompt the provider caches across ticks; a tick's message is its state block alone (§6). An override canopy cannot
  read fails the tick and every run started from it, rather than running without the prompt.
- `canopy-worker`, `canopy-worker-private`, `canopy-planner`, and `canopy-reviewer` get, as their body, the fixed
  instructions of the prompt their run starts with: what is above its run marker, which holds nothing of one run's
  own, no ticket, slot, branch, or attempt. So every run of a kind under one config shares a body, a snapshot, and the
  prefix the provider caches, as the overseer's ticks do: OpenCode caches an agent's tools and body apart from the
  run's environment, a sandboxed run's included (MEASUREMENTS 2026-10-23). The run's message is the rest: `## Run`,
  with its values, then the sections only some runs get. A prompt without the marker, an older override's, or a
  template that runs an agent canopy does not ship, is sent whole as the message, and the definition keeps its stub.
- Every definition gets the artifact store's MCP server denied whole, and an agent `artifacts.publish_roles` names its
  tools by exact name and its skill (§38).

Nothing is installed into repositories. OpenCode merges canopy's definitions after the repository's config, so a
repository's definition of a canopy agent could loosen its rules (D044). The harness refuses to start an agent where the
config the runtime reads there, in its start directory and, under OpenCode 2, any directory above it, defines one of
canopy's agents: the overseer's refusal fails the tick, and a worker's is a `crashed` run whose slot is returned. A
private run (§22) is also refused where that config names any tool of the tracker's MCP server, since a rule merged
after canopy's could reopen a write tool.

Customizing canopy is adding skills where the runtime already looks, in the repository or the operator's home; canopy
turns none off, but for the overseer, which reads no tracker and so loads no skill, and the operator's skill below. A
repository can also define its own agents under other names, MCP servers, and permissions (TRUST_MODEL T7). A worker
or the planner, which reaches nothing outside where it starts, gets its own copy there of each skill it is offered from
elsewhere, made afresh for each run, and loads, reads, and runs that copy, so a run never changes the operator's skill;
the reviewer and chores, which write nothing, read the skill's own files beside its `SKILL.md`, as a worker's read tool
does (§33).
`runtime.pr_skill` names a skill workers open PRs with (§8); prefer that to a prompt override.

canopy ships one plugin, `canopy.js`, whose jobs include a clock that tells a running agent the minutes left, holding
a session's first prompt until its MCP tools are registered and its agent's model is listed, and explaining a call
its permission rules refuse; they,
and what OpenCode does with a plugin, are §33.

### Each agent's model

Built: each agent's default in `[runtime.models]`, a chore's own model, variants, the ticket's override from
`canopy model` or the ticket's page, a review request's model, the check of a model and its variant before every run
the loop starts and a tick's overseer, and recording what served (REQUIREMENTS R23).

The operator wants to override one ticket's model, running its workers on another and comparing what they did and cost,
and to choose each agent's model on its own, such as a reviewer on another model than the worker's (§21). The design
promises:

- **The operator alone chooses.** A run's model is its ticket's override for its agent, else that agent's default in
  `[runtime.models]`, else the runtime's default, fixed when the run starts; a chore's own `model` comes before the
  chore's default (§19). A review request may name a model for its reviews, in every persona, which comes before
  the ticket's override, as the more specific and more recent ask (§21), and is checked as the override is; or
  several models, one review on each of the same head, side by side, with one persona at most. A model
  may name the variant it runs at, such as a reasoning effort, as
  `provider/model@variant`. `runtime.models` is private (T7): a model
  is what the operator's spend buys, and its provider is sent the ticket and the code. The web UI's settings page
  sets a role's default there, in the private file alone (§12). The override is set only by the
  operator's `canopy model`, the ticket's page, or the web UI's start of the ticket, with the start or not at all,
  through one function refused inside an agent run (T1); the overseer, a dispatch, and ticket text choose none.
- **A worker's model can follow its plan's size.** Rules in private config choose a ticket's worker model, the first
  that matches, between the ticket's override and `runtime.models.worker`. A rule matches only facts of the ticket's
  approved plan: its step count, which the harness measures, and its planner's effort, which counts only on a plan
  the operator approved, so no agent's word picks a model (T1). It chooses once, at the plan's first implement, and
  the ticket's later worker runs on that plan keep the model and the rule it recorded, so one ticket's runs read as
  one model's work; a new approved plan chooses again. Rejected: a resume stepping up to a stronger model for a large
  review round, which would mix models within a ticket.
- **A trial tries worker models on tickets drawn at random.** A trial in private config names its arms, the share of
  tickets drawn into them, and its last day. A ticket is drawn at its first implement once its plan is approved, never
  after an implement has run, and its workers keep the arm for the ticket's life; the rest are the control, which runs
  as it would without the trial. The draw is balanced within each plan size, its planner's effort, so a few large
  plans cannot make one arm look costly; the size chooses no model, so the planner's word counts there. An arm comes
  after the ticket's override and before the rules. Past its last day a trial draws no more and raises `trial_ended`
  until the operator removes it; `canopy trial report` compares each arm with the control within each size, with the
  sample sizes beside every rate. Nothing changes `runtime.models` but the operator.
- **What is recorded is what served.** No event names the model a call went to, so canopy reads each run's session
  from the runtime's own record once the run ends: the process that ran it reads it as it closes the run, and the wait
  after a live tick reads the rest, one at a time, never-read runs the newest first, past ones among them. A read
  records each model that wrote a run's replies, a variant other than its default named with it, and what they cost;
  for a run more than one model served, also which wrote each reply, keyed as the log's events key each call. It
  records how many times the runtime compacted the session, and each model's window as the list a run's model is
  checked against last gave it, so a run's peak reads against the window it ran in, not a later listing's.
  `canopy spend` breaks each kind's cost down by model, with how many of each model's runs failed, as `canopy health`
  counts them, and the web UI names each run's models on its page, and a
  split run's on its transcript, at each call where the model changed. One read of that breakdown narrows to a
  ticket, beside the workspace's, so a model tried on one ticket's workers reads against what it costs elsewhere. A
  sandboxed run's session is in its role's own data (§24), where the host's runtime is never pointed, so canopy reads
  it there, as it reads every session's spend. A read never fails a run or a tick; a session the runtime no longer
  keeps leaves its run unattributed, or as a read before found it, and a failed read is tried again later, a few times
  at most.
- **canopy's choice is the one made.** canopy writes the model, and its variant, into the agent's rendered
  definition, so each set of models gets its own snapshot (D040); a chore with a model of its own runs a copy of the
  chore's definition made for it. A template's model or variant option would override it unseen, so any `runtime`
  template, prefix, or suffix that passes one is a config error, as is a chore's own command that does while it runs
  canopy's chore agent. A chore that runs an agent of the operator's own takes its model there, not from canopy.
- **No silent fallback.** Before a run starts, canopy checks its model against the list OpenCode would look it up in,
  and its variant against the model's, since OpenCode drops an unlisted variant without a word. An unlisted model or
  variant, or a list that cannot be read, refuses the run with an attention item, spending no attempt and leasing no
  slot, so the work resumes once the model is back: a task waits, and a tick closes without its overseer (§6 step 5).
  It never falls back to the default, since a run on a model nobody chose would read as the one the operator chose.
  A list that times out or fails is asked for again twice, after a short wait, before the run is refused, since such
  a failure often passes; the item then names the attempts, and, on OpenCode 1, ends with the runtime's stderr. A
  model missing from a list that was read is refused at once.
  The list is OpenCode's once its providers have listed their own models, which one that fetches them, such as
  GitHub Copilot with its router `github-copilot/auto`, does only after it starts: canopy gives a model it looks up
  seconds to be listed, and a run's first prompt waits the same way (§33). A run on a router records the models it was
  routed to, as any run records what served.
- **What was asked is kept beside what served.** A run records the model canopy asked for; a session of the runtime's
  own, the model the runtime says it was set to, where it says. So where a router was used is told from what it
  routed to: the list of sessions names both, and narrows to a model asked for or served, a run on a router reads
  as sent on, not as served by the wrong model, and spend by model sets a model's runs that asked for another apart,
  under what they asked for, and sums them by what they asked for too, each run once, so a router at one variant reads
  against another. A router is a model whose id ends in `/auto`, or one `runtime.routers` names.
- **Hiding narrows only what is shown.** `runtime.hide_models` leaves models and variants matching its globs out of the
  lists canopy shows, `canopy models` and the web UI's menus, never out of the check above: config or a ticket may
  still name a hidden one, and its runs run.

The PR that builds the choosing proposes T1, T5, T7, and T8 to match. Rejected: a model chosen by the overseer or
ticket labels (T1); a list of models shipped with canopy; one override for all of a ticket's agents; recording only the
model asked for, which leaves every run on the default unattributed and splits no run's cost between models.

### Every session's spend

The operator wants spend tracked in canopy and out of it: what canopy's runs cost beside what the same runtime cost in
the operator's own sessions. While it waits between live ticks, `canopy loop` records every session the runtime keeps,
in every directory, subagents' included, from the runtime's own record, each sandbox role's included (§24): read-only,
a page at a time from where the last read stopped, so a session updated since is read again and its row replaced.
Each keeps its cost and tokens, as the runtime summed them, each model's share, its directory, and the session it ran
for. What the record holds is not canopy's to trust, since a run can write the runtime's data, so a session canopy
cannot read is passed over and counted, and a sandbox role's record canopy cannot read, or that takes too long, is
passed over whole: a run can keep only its own role's sessions from being read. `canopy spend` splits the window's
sessions into canopy's, a session one of the journal's runs names or that ran in the workspace's state directory,
where only canopy starts agents, and its subagents', and the rest, by directory; another workspace's runs are
outside, since its journal is another; the spend page lists them so too.
The budget, the web UI's counters, and the spend breakdown's totals, the sessions outside canopy a series of their own,
are all agent spend: canopy's runs and the sessions outside canopy, each canopy session counted once, as its run, and
each says when the sessions were last read, since with the loop stopped none is. Rejected:
listing sessions through the runtime's commands, which list one project's top-level sessions only.

The same read keeps each session's title, and whether the runtime archived it, while the private `sessions.search` is
`titles`, so the operator can find one of their own among canopy's many: `canopy sessions` lists every session newest
first, a subagent's under the one it ran for, the archived only when asked, or finds the newest whose title holds every
word given. Those outside canopy are listed apart from canopy's, each with the command that reopens it in the runtime
in its directory, and each of canopy's names the run that made it. The web UI's Sessions page lists the same, opening
on the operator's own so canopy's count never buries them, each of canopy's opening its run's page, and the search
page finds them in two panels of their own (§22). A title is data: one line, bounded, nothing hidden in it, rendered
as text and put in no prompt, and no tool serves the list to an agent. At `off`, the default, no title is read, kept,
or served; a directory the private
`sessions.exclude` names keeps no title and is listed nowhere. A change to
either drops, on the loop's next read, every title kept that the setting now keeps none of, and starts the read again
from the first session, so every session is read as the setting now says.

At `text`, the loop's wait between live ticks also keeps an index of what every session said, did, and read, in
`sessions.db` in the state directory: a cache, never the journal, dropped and built again whole when its shape, its cut,
or `sessions.exclude` changes, and removed below `text`. It holds words and no text: a hit's snippet is read from the
runtime's record when the search is made, so the index shows nothing the runtime no longer keeps. Of canopy's sessions
it never holds what one was sent, the journal's text rendered, which the journal's search finds already. Each step of
keeping it is bounded in time, never in a tick, a dry run, or a pause: what changed since the last read, then, until the
first build is done, older sessions newest first; once a day it drops the sessions the runtime no longer keeps. Each
message and session is indexed up to a bound, and a hit past one says so. A session is found when its title and one
message hold every word between them, each matched as a word, so no query is an error; a word in a title weighs more,
and words close together more than the same words apart. A name is found however it is written: `ValidationManager` by
`validation manager`, and by `validation_manager`, which asks for the two next to each other.
Under OpenCode 1, or a SQLite too old to delete from an index of no text, `text` searches titles and says why.

### The operator's skill

`canopy skill` prints a skill that teaches an agent in the operator's own session the canopy CLI and how to read the
journal read-only: a short `SKILL.md` every session reads, and references, one per job, it reads only when a task needs
one, as the Agent Skills spec's progressive disclosure has it. A test holds every command to the command reference, so
none ships unknown to the skill. canopy installs it only when asked, whole, replacing an older copy; it is not in the
snapshot and grants nothing, and every agent canopy ships denies it by name, wherever it is installed. Shell
completion leaves out ticket keys, which would open the journal on every Tab. `--help` and completion leave out the
commands only the overseer runs, though each still answers its own `--help`.

## 14. Attention list

After every tick the list is rendered to `<state_dir>/attention.md`, readable only by the operator, one line per item
grouped by ticket. Items disappear when their cause is gone; none is dismissed by hand. `canopy status` prints it
too, with the loop's state and the running and recent runs, and the web UI lists it in the same order.

A ticket's items come together, whatever their repository, the one that holds the others up first: a run that broke,
then what stands still until the operator acts, `flaky_rerun` among them, then drafts of theirs, then the rest, and a
PR waiting on its reviewer or its merge last. Tickets come by their worst item, then by which has had one that severe
open longest; an item about a chore, a repository, or the workspace is grouped as one about a ticket is, and chores'
findings come last. Why: by reason, `ready_to_merge` reads as all there is while the item its merge waits on is under
another heading.

The operator can hide a ticket, with `canopy hide KEY` or in the web UI, for a duration or until they take it back.
While the hide holds, none of the ticket's items is listed or notified, those raised later included. It changes only
what the operator is shown: the loop works the ticket as before, and the overseer's state block still lists its items.
When it ends, the items still open are listed again and notified as new. `canopy status` and the web UI name the
tickets hidden, so a hidden ticket is not mistaken for a quiet one. No agent canopy runs can hide one (TRUST_MODEL
T1).

Taking a ticket out of the queue, by its label, does the same for the items about its next step: while the latest
`ok` tick read it whole as open and no candidate (§17), with no worker of it running, the overseer's items, its run's
ending, `work_remains`, a held review finding, and a run's question are not listed. An item that asks something of
its own, such as an unsent draft or a follow-up canopy did not file, still is; the journal keeps them all, and a
ticket labeled again has those that still hold listed again.

Reasons are the phase table's attention rows (§7), the run reasons below, `attempt_limit`, and those the sections that
raise them define: `canopy_unavailable` and `disk_low` (§6), `fix_ci_override`, `notice_rerun`, and `work_remains`
(§8), `slot_kept` (§8 step 6), `repo_missing`,
`auto_maintenance_on`, `multi_repo`, and `follow_up_unrecorded` (§18), `chore_failed` and chore findings (§19),
`review_failed`, `review_limit`, `review_rebuttal`, and `review_late` (§21), `awaiting_reply` (§22, §25),
`flaky_rerun` (§23), `plan_review`, `plan_changed`, `ticket_changed`, and `archive_unpushed` (§25), `memory_proposal`,
`lesson_review`, and `lesson_wrong` (§28), `epic_changed` and `epic_plan_failed` (§43),
`drafts_waiting` (§29), `connector_failed` and `check_stuck` (§30), `persona_missing` and `bad_persona` (§31),
`model_missing`, `model_list_failed`, and `trial_ended` (§13), `git_too_old` (§8),
`review_waiting` and `review_unsettled` (§34),
`upkeep_failed` (§26), `runtime_failing` (§15), `task_ticket_unrecorded` (§36), `untrusted_artifact_comment` (§38),
`unobserved_pr` (§37), `epic_drift` (§43), and `exploration_changed`, `exploration_stuck`, `exploration_ended`,
and `exploration_source_stale` (§47). An item about one unit names its repository, shown as `KEY (repo)`. An item
about a PR whose latest reviewed commit has a `high` review (§21), or about its ticket, comes first among the
tickets as severe on the list and in a notification.

**Raised by the harness.** Every tick, after reconcile, for a ticket not done, its latest run's status maps to a
reason: `crashed`, `unpushed`, `unknown_result` (for `unknown` or `timeout`), or `worker_failed` (for `failed`). The
cause is gone when a newer run starts or the ticket is done. The overseer does not dispatch such a ticket again until
an authorized replier comments, or the operator sends a message, after the run ended (§22, D093): that is how a human
says "try again". For a run that found its ticket without a queue label, adding one is: the cause is also gone once
the `tracker` source observes a queue label added after the run ended, and the state block says so on the run.
`blocked` and `stopped` raise nothing, nor does a ticket the operator stopped (§22). The harness also
raises `awaiting_reply` for a started ticket's, a planner's, or a task's unanswered question (§22, §25, §36),
`plan_review` on `epic:N` for an epic's plan waiting on the operator (§43),
`repo_missing` for a mapped repository with no clone and `auto_maintenance_on` for a clone whose config leaves git's
automatic maintenance on (§18), `git_too_old` while the git on `PATH` is too old for canopy's commit hooks (§8),
`connector_failed` about the workspace, one item naming
every source whose run that tick read less than it was asked (§30), and `canopy_unavailable`, `disk_low`,
`model_missing`, or `model_list_failed` for a tick whose check of the overseer's tools, free disk, or model failed (§6
step 5), the last two also about the workspace while queued tasks wait on their model (§13). Follow-ups a run filed
are an event, not an item: the sinks hear of them once, as `follow_ups.filed` (§20), since nothing canopy watches tells
when the operator has decided on one. It raises `follow_up_unrecorded` about a ticket whose runs reported tickets the
journal did not record, until the ticket is done or forgotten (§18), and `untrusted_artifact_comment` about a ticket
with a comment on its artifacts by an author the operator does not list, until the operator replies on the ticket after
it (§38).

From their causes, before the overseer runs, the harness raises the phase table's items and those of reviews and plans
(§37): `needs_reviewer` and `ready_to_merge` for a unit whose phase is `green_unreviewed` or `approved`,
`untrusted_review` while that row holds on a unit, `attempt_limit` for a unit or a ticket's plan whose next run is past
its limit, `review_limit` for one of the loop's PRs unreviewed at its limit, `review_failed` while a PR's latest review
run failed, and `plan_review` and `plan_changed` while a plan waits on the operator or its file is no longer what they
approved; and five the overseer never recorded: `ticket_changed`, while a ticket's text is not what it was when its
plan was approved (§25), `epic_changed`, while a change of its epic's plan holds a member's `implement` (§43),
`epic_drift`, while a member's plan that departs from its epic's waits on the operator (§43),
`check_stuck`, for a unit held at `ci_running` with nothing at its
head changing for an hour (§30), and `unobserved_pr`, for a unit whose PR URL names no PR, which no source reads, so
its ticket waits (§37) until the unit names a PR or the operator forgets the ticket's work. Each is open while its
cause holds in the journal and the observations (§30). One resting on an observation is kept while that observation
is stale, and goes only when a fresh one shows its cause gone, or its ticket is done, stopped, or seen closed or
unlabeled: a tick that could not read a cause drops nothing. A guard that refuses the overseer a dispatch or a review
past its limit records `attempt_limit` or `review_limit` too.

**Recorded by the overseer.** The overseer records the items that are judgment with its `attention` tool (§27), with a
reason and a detail; the tool refuses it a reason the harness raises. Items are stored as decisions, not a table of
their own (D020). `needs_author`, `multi_repo`, `notice_rerun`, and `flaky_rerun` it records once, naming what each is
about, and the harness holds each until what it names ends it (§37). Any other it records every tick its cause holds:
the current list is the attention decisions of the latest `ok` tick, so such an item disappears the first tick that does
not record it, and a failed tick, or an older release's `skipped` one, leaves the previous list standing; a halted
tick's item (§6 step 5) is added to it while it is the latest tick's. The harness holds such an item of the overseer's,
and a guard's, through a tick that did not give the overseer its subject, such as a ticket the harness decided (§37),
since the overseer cannot record again what it was not shown; the item goes the first tick that gives the overseer its
subject and leaves it out, or once its ticket is done or stopped. The state block lists the overseer's open items on
what it is given (§6 step 4), each it keeps with what it names, so it records none of those twice and each other again
until it sees the cause gone. An item's age runs from the first tick of its unbroken run.

**Notification.** An item is identified by its ticket, reason, and repository; rewording its detail does not make it
new. Each sink (§20), `notify.cmd` among them, keeps its own record of what it was told, and each tick sends it the new
and resolved items, updating the record only when the sink succeeds. So a failed notification is retried next tick, an
open item is never notified twice, and an item that returns after going away is new again.

## 15. Failure handling

- Worker crash: detected in reconcile; what is left of the worker is killed, every slot tidied (§8 step 6) and
  returned, and the ticket goes to attention with `crashed`. The harness never restarts a run; the overseer waits for an
  authorized reply (§14), and every kind's attempt limit in code stops an overseer that redispatches anyway (D030).
- Worker exits without a result, times out, reports `failed`, or leaves commits unpushed: `_run` returns the slot and
  records the status; the ticket goes to attention (§14). A run that prints nothing for `runtime.stall_minutes`, when
  set, is ended as a timeout, its note naming the silence rather than the timeout; one whose spend passes
  `runtime.max_run_cost_usd` likewise, its note naming what it spent. A note of a worker or a planner with no result
  names what the runtime reported, so `canopy health` counts one outage's runs as one cause.
- The agent's runtime failing, a rate limit or its provider down: with `policy.outage_runs` set (off by default), when
  at least that many of the newest runs to end, in a row, all ended with an error the runtime reported before their
  agent made a tool call or spent anything, on two tickets or more, every dispatch is refused `runtime_failing` until
  `policy.outage_hold_minutes` after the newest ended, as the overseer's state block says; the run after that goes
  through to try the runtime, the hold stands until that run gets to work, after which the failures before it count no
  more, and failing the same way starts the hold again. One item about the workspace says so until a run gets to work.
  A run that crashed or timed out is no outage's. So an outage spends one attempt a hold, not every ticket's (D030).
  The item's detail is canopy's words alone; what the runtime said is in each run's note. Reviews, chores, an
  exploration's rounds, tasks, and epic plans are not held.
- Stale lease without a run: returned in reconcile, tidied first; one that cannot be is kept (§8 step 6).
- treehouse unavailable or failing in reconcile: the tick closes `reconcile_failed`; the overseer does not run.
- The server of the overseer's tools does not answer `initialize`: the tick closes `canopy_unavailable`, the overseer
  does not run, and the item of that name stays until a tick ends otherwise (§6 step 5).
- The overseer's model is not listed, or the list cannot be read: the tick closes `model_missing` or
  `model_list_failed` the same way (§13).
- Too little free disk: the tick closes `disk_low` the same way. Runs already going keep going; none starts until a
  tick finds the space.
- Overseer timeout or bad output: the tick closes `overseer_failed`; nothing is dispatched; the next tick retries.
  Three consecutive ticks not `ok` send a `loop.failing` notification once per streak, and `loop.recovered` at the next
  `ok` (§20); no attention item, since a failing loop cannot add to the latest `ok` tick's list.
- Overseer left a duty undone (a ticket's decision, a due chore's): the tick closes `overseer_failed`, naming each
  (§6 step 5). What it dispatched stands, and the next tick owes the same duties.
- Tick code raises an unexpected exception: the tick closes `error`, its summary the exception's type and message, so
  the journal keeps the cause when the logs cannot; the traceback goes to `canopy.log`, and the loop goes on.
- A source down: the tick raises `connector_failed` (§30), and what the source left stale is the harness's `wait`
  (§37); the overseer, which reads no server (§13), has no outage of its own to skip a tick over.
- Overseer asks for something the guards refuse: the refusal is recorded as a decision with the guard's reason.
- An unhandled error in a tick `canopy loop` runs: the traceback is logged and the loop goes on; the next tick closes
  the row as `abandoned` (§6).

## 16. Open questions

- Whether `ask` permissions in OpenCode agent definitions block or auto-deny under `opencode run`. Answered from
  OpenCode's source: `ask` is auto-rejected and `deny` is enforced (D021). The live canary is opt-in; its first real
  run confirms or overturns this.
- Whether a Slack notification path should use a sink command or the overseer posting via MCP. Answered (§20, D035): a
  sink command, with a Slack sink shipped in canopy. The overseer does not post.
- Whether `merged` should trigger a tracker transition. Default no; humans own ticket state.
- One operator on several repositories. Answered by the workspace (§18): one queue, and state per workspace under its
  root. Repositories that are not one queue go in separate workspaces, each with its own journal and locks.
