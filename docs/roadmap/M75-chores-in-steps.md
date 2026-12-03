# M75. Chores in steps

DESIGN §4, §6, §13, §18, §19, §20, §24, §26, §27, §30, and §37, TRUST_MODEL T1, T3, T6, and T7, D010, D020, D023,
D026, D036. Asked for by the operator (2026-12-03): a chore that chains several steps, some of them a model's
reasoning and some not. A sketch: its design, a few sentences in §19, comes with stage 1's code, and the points under
Open are the operator's to settle first.

Today a chore is one agent run (§19). Everything it reads it reads by calling tools, so each run pays for those
tools' schemas and a model round per read, on one model, whether or not anything changed since the last run; and
whether a due run is worth it is the overseer's reading of `when`, a model's judgment spent on what is often a fact
(did main move). A chore can already run the operator's own script as its `cmd`, with any steps inside, but canopy
then sees one opaque run: no step's cost, model, log, or timeout.

So a chore may, optionally, be a small graph of **steps** the operator writes in its private table, behind a
**gate**. A step is a command, which no model runs, or an agent, with a prompt and a model of its own. The harness
walks the graph in code, inside the one chore run a tick started, so every guard on a chore holds as it does (§4):
the overseer and the tick see a chore, never its steps. A gate is a command asked before a run exists, which says
whether one is worth starting. A chore with neither is unchanged.

## The config

```toml
[chores.build-health]
every_minutes = 120                   # between two runs, as today
hours = "08:00-18:00"
timeout_minutes = 15
gate = ["main-moved-since"]           # asked before a run, at no model's cost: its "no" starts none
gate_every_minutes = 15               # how often it is asked while a run could start

[chores.build-health.steps.checks]    # a command: its stdout is its output, and its files stay for the next step
run = ["red-checks", "--json"]
output = "json"

[chores.build-health.steps.report]    # the one step nothing needs: its result is the chore's
prompt = "~/.config/canopy/chores/build-health.md"
needs = ["checks"]
model = "provider/model@high"
```

- **A step** is a table under the chore's `steps`, keyed by its name, so two cannot share one. It has `run`, an argv
  with no shell (D023), or `prompt`, an agent step, which may set `model` and `cmd` as a chore does today; never
  both. `needs` names the steps whose output it reads. `timeout_minutes` bounds it, inside the chore's own.
- **The graph** is checked when config loads, each a config error naming the step: a `needs` that names no step, a
  cycle, more steps than a bound in code, or anything but one step that nothing needs. That last step's result is the
  chore's result, under the contract it has today (§19), so findings, attention, dismissals, and sinks are untouched.
  It is an agent step, or a command whose stdout is the result, read as the last line of a chore that runs the
  operator's own command is today: a chore no model reads at all, an audit of a lockfile, may still be in steps.
- **A chore with steps** sets no `prompt`, `cmd`, or `model` of its own. When it may start, `when`, `max_findings`,
  `whole_summary`, and `workspaces` stay the chore's.
- **Where a run works.** Each run of a chore with steps gets a directory of its own, private in the state directory,
  where every step starts; a chore that sets `cwd` starts them there instead, as today, and answers for what earlier
  runs left in it. A file a command writes in the run's directory is there for the steps after it: a log too long for
  a prompt, which an agent step reads a part at a time with its read tools, as data (T1). canopy reads none of it.
  Its size is bounded, checked after each step: a guard against a command that keeps too much, not a quota, since a
  command is the operator's own program and its timeout is what stops it (§7). The directory is removed when the run
  ends, however it ended, and by reconcile when the run died (§26), so no step reads what an earlier run left; a
  sandboxed command may write there and nowhere else (§24). It is also where a chore that names repositories would
  find their worktrees (Not in this milestone).
- **What a step is given.** A command reads one JSON object on stdin: the chore, the step, `now`, when the latest run
  and the latest `ok` run started and ended, the run's directory, the gate's answer and the cursor before it (below),
  and `inputs`, each needed step's output by name. An agent step reads its inputs in the section canopy generates,
  which its prompt file cannot drop, each marked as data (T1), beside everything that section holds for a chore today
  (§19): the operator's notes, the latest run, the open findings with their ids, and the result contract, so the last
  step keeps a standing problem's id. A step's output is never put into an argv, an environment variable, a path, or
  the instructions of a prompt, and the config has no way to ask for it: no `{steps.x}` in any key.
- **What a step gives.** A command's output is its stdout, text, or JSON when it says `output = "json"`, which must
  then parse. It is for what the next step needs whole, a list of failing checks, and it is bounded: a step past the
  bound fails rather than being cut, since half a document reads as a whole one, and what is larger belongs in a
  file. Exit 0 is success and anything else a failure. Its stderr is the operator's: it goes to the run's log and to
  no step, prompt, or sink, and a failed step's row keeps its exit status and the end of its stderr, bounded as it
  is read, which is what `chore_failed` and the run's page say went wrong. A non-final agent step reports a bounded
  text through the result tool (stage 3).
- **A gate** is a command the chore names in `gate`, asked before a run exists: whether one is worth starting, a fact
  no model need judge.
  - It is asked as a source is run (§30), by a tick and by the loop's poll between ticks (§6), at no model's cost: at
    most every `gate_every_minutes`, and only while a run could start, inside the chore's days and hours,
    `every_minutes` after its latest run, with none running and `max_chores` not full.
  - It reads one JSON object on stdin: the chore, `now`, when the latest run and the latest `ok` run started and
    ended, and its cursor (below); nothing of a run, since none exists. It answers with one on stdout,
    `{"go": true|false, "reason": "one line", "cursor": "what it saw"}`, validated (D026) and bounded whole, as a
    step's output is.
  - `go` makes the chore due, which ends the loop's wait as a due chore does, and the tick starts the run through its
    guards. A `no` starts no run, wakes no tick, and records only the chore's latest answer: a quiet day costs no
    model run, the overseer's included, and leaves no run in the chore's history.
  - A gate that exits non-zero, times out, or prints no valid answer has failed, and raises `chore_failed` naming
    it, with its exit status and the end of its stderr, until it answers. So a script that crashed, or a login that
    lapsed, never reads as nothing new.
  - `cursor` is the gate's own bounded text for what it last saw, such as a commit. canopy keeps the one whose run
    ended `ok` and gives it back on stdin, so a change is asked about again until a run has checked it, and a gate
    keeps no file of its own.
  - The chore's page and `canopy status` say what the gate last answered and when a run last got past it.
  - A chore whose every condition a gate can check needs no `when`, so the harness runs it and no overseer run is
    spent on it (§37). One with both is listed to the overseer only once its gate says go.
- **Failure.** A step that fails or times out ends the run with that status, the steps after it are recorded as not
  run, and `chore_failed` names the step. Nothing retries: a command retries what it must itself, as an agent retries
  a failed read today.

## Stages

Each in its own PRs, in order. The milestone is done at stage 2; stages 3 and 4 follow it, each on its trigger.

- **Stage 0, what the operator's chores spend today.** From the journal, with no code shipped, for
  `MEASUREMENTS.md`: for each chore the operator runs, a run's cost and what its first call reads; the tool calls a
  run makes and the share of its tokens their results are; the share of `ok` runs whose findings were the run
  before's; the overseer's `chore run` and `chore wait` decisions per day; and the ticks, with the overseer's runs
  among them, that a chore coming due or its run ending woke. It says which of stage 1's two gains, the gate or the
  collected input, is the larger, and is what stage 2's live check is compared with.

- **Stage 1, commands before one agent.** The whole config above, held to one shape by a config error: every step is
  a command but the last, which may be an agent step. So no model's text reaches a command, and the only new things
  canopy runs are the operator's own commands, named in private config, as a sink or a connector is.
  - `canopy _chore` walks the steps one at a time, in an order that respects `needs`; `capacity.max_chores` counts
    runs, as it does.
  - A command step runs through `procs`, in the run's directory, with the run's environment, so the operator's
    commands refuse inside it as inside any run (§22); a sandbox prefix (§24) wraps it as it wraps the agent, and
    the `chore` role, which writes nowhere today, may write in the run's directory.
  - A gate runs through `procs` as a source's command does (§30), outside any run, under the tick lock, so its
    timeout is short and bounded in code, as a sink's hold on the lock is (§20). It is in no run, but its environment
    is marked as a run's is, so the operator's commands refuse inside it too (§22).
  - The journal gains a row per step of a run: its kind and status, both closed vocabularies, its times, its
    output, a failed one's exit status and the end of its stderr, and for an agent step what the runtime reported of
    its cost. The run's row keeps the sum, and a run's statuses are unchanged. Each gated chore's latest asking is
    kept, its answer or how it failed, with the cursor of its latest `ok` run: `chore_failed` is raised from a failed
    asking as from a failed run, and cleared by the next answer. Reconcile closes a dead run's open step with it and
    removes its directory.
  - `canopy show chore:NAME` and `canopy chore history` list a run's steps, each with its status, time, and cost; a
    run printed whole prints each step's output, as data.
  - `canopy chore try NAME --until STEP` is a `--no-record` try that stops after STEP and prints its output and
    where its directory is, which stays for the operator to read until the chore's next try replaces it: how a
    command is got right before a model is paid to read it. `--gate` asks only the gate and prints its answer, moving
    no cursor. What either prints has control characters dropped, as every page that prints a step's output does.
    `try` with neither is a real run, as today, and asks no gate: the operator's word is enough.
  - A dry run checks the same guards and starts nothing (D036). It asks no gate.

- **Stage 2, shown and used.** The web UI's page of a chore's run lists its steps as the CLI does, with each output
  behind a click, as text (D113), and the guide's chore page says how to write one. One of the shipped examples gains
  a version in steps, with the commands it needs, for `canopy chore install`, beside the one-agent version.

- **Stage 3, more than one agent step.** On the operator's first chore that wants it: a cheap model sorting what a
  stronger one then judges. An agent step may come anywhere after the commands, and a non-final one reports
  `{"status":"ok|failed","output":"..."}` through the chore's result tool, validated (D026), its text bounded.
  - It may also report that the run should stop there, which ends it `skipped`, a new status and this stage's own:
    the open findings stand, as after a run that failed, since nothing was judged; it raises nothing, records no
    event for a sink, and is no failure to health or spend. A model choosing between two outcomes the harness
    defines, never among steps.
  - canopy ships a definition for a step that only reads its inputs: no tool but the result's, so its prefix is
    small and a steered one can only answer wrongly. A step that needs tools runs `canopy-chore`, or the operator's
    copy, as a chore does.
  - Each agent step's model is written into its own copy of its definition, as a chore's is (§13).

- **Stage 4, a command after an agent step.** Only when the operator names the chore that needs it, since it is the
  one step in which text a steered model chose reaches a program of the operator's. The command reads it on stdin
  alone, as every input. `TRUST_MODEL.md` changes in its PR, which says what that lets the loop do; canopy goes on
  assuming a chore's commands only read (§7), and whether one may write stays §19's open question, settled apart.

- **Guards in code** (§4, T3): only a tick or the operator's try starts a chore's run, and a step starts only inside its
  chore's run; one run of a chore at a time, no sooner than `every_minutes`, within its days and hours and `max_chores`;
  a gate is asked no sooner than `gate_every_minutes`, which code bounds below, and its answer only holds a run back,
  never starts one another guard refuses; the steps of a chore, the size of each output and of a gate's answer, what
  is kept of a step's stderr, and the size of a run's directory are bounded; each step has its timeout and the run its
  own; the graph is the config's, so no step adds, drops, reorders, or repeats one; nothing retries.

- **Not in this milestone, with what would bring each:**
  - A desk (§18) for a chore that names repositories, as a plan run has (§25): when a chore's command needs the code
    at its base, an audit of a lockfile or a check of links, and the operator would otherwise keep a checkout
    current by hand. The run leases a slot of each, all or nothing, once its gate says go, linked into its directory
    and returned when it ends. It takes slots workers want, seeds them as a worker's are, and runs the base's code
    if a command does (§7), and it changes §19's "no worktree": a milestone of its own.
  - Steps side by side: when a chore's independent steps, run in turn, pass its timeout in real use. It needs a
    count of its own beside `max_chores`.
  - A step run once per item of an input, a cheap model reading each failing check's log: when a stage 3 chore's one
    agent step is measured spending most of its tokens on items it reads one after another. Bounded by a count in
    code, since it multiplies spend by what a command printed.
  - A step that may fail without ending the run, the steps after it told what was not read: when a chore reads
    several sources and one of them down hides the rest.
  - A retry of a failed command: when `chore_failed` for a passing failure, a network error, outnumbers the real
    ones.
  - An alarm for a gate that has said no too long: when one that should have said go is found to have said no for
    days.
  - A try from a step on, given an earlier run's recorded outputs: when a prompt is being got right behind commands
    slow to run again.
  - A step that writes, a ticket for a finding: §19's open question, the operator's to open, never by way of a `run`.
  - A branch chosen by a step's output, beyond stopping: when two chores exist that differ only in their last step.
  - A note to one step: when a note to the chore, which every agent step reads, proves too blunt.

- **Rejected:**
  - ticks advancing a chore a step at a time: each step would wait a tick, and a half-done chore would be state the
    overseer reads;
  - a gate as a step, its no a run that ends `skipped`: asked every few minutes it fills the chore's history with
    runs that did nothing, the loop's pacing counts each one's start and end as work (§6), and its place among the
    steps rests on `needs`;
  - exit 1 as a gate's no: it is what a crashed script and a failed login exit with, so a broken gate would read as
    a quiet day;
  - a directory the runs of a chore share: a file the last run left reads as this run's, and what persists is the
    cursor, which canopy keeps;
  - a step's output substituted into a command line or a prompt's text: a steered step would write the next one's
    arguments or instructions (T1);
  - expressions in config (`if`, loops, variables): a language to guard and to teach, where a gate's answer and the
    operator's own script already say it;
  - a graph a model plans or changes: the graph is what the operator authorized (T7);
  - steps defined in a repository: chores are private (T7);
  - a workflow engine as a dependency: a topological order over at most a few steps is a function;
  - a schedule or a capacity per step: a step is not a chore.

- **TRUST_MODEL**, changed by stage 1's PR, which says what it lets the loop do: run commands the operator's private
  config names, as steps of a chore and as its gate.
  - T1: a step's output and the files a command leaves are data to every step after it, an agent's or a command's,
    and to the operator's pages, and so are a gate's reason and cursor.
  - T3: the guards above.
  - T6: unchanged through stage 3, since the last step's result is still a chore's only output; stage 4 states its
    own residual.
  - T7: `steps` and `gate` are private with the rest of a chore's table, and no write of the web's sets a key that
    names a command (D128).
  - §7: the operator answers for what a step's command or a gate does and for where it sends what it is given.

- **Tests with the fakes:** fake commands a test puts on the path (`executable`), and the fake agent.
  - Stage 1: each graph error, naming its step; a chore with steps that sets `prompt`, and one whose command would
    follow an agent step, refused; steps run in an order that respects `needs`, each given the others' output and
    nothing else; a command's stdin, whole; output past the bound, and JSON that does not parse, failing the step; a
    failed step's exit status and the end of its stderr on its row, and its stderr given to no step; a last step
    that is a command, its stdout the chore's result; a file one command writes read by the next, a run's directory
    empty when it starts and gone when it ends, and one past its bound failing the run; the last step's prompt
    holding the open findings and their ids; a failed step's later steps recorded as not run; a step's timeout and
    the run's; a run killed mid-step reconciled, its directory removed; each guard a one-agent chore has, on a chore
    with steps; `try --until` and `try --gate` recording nothing, an `--until` try's directory left until the next,
    and a control character in what they print dropped; a chore with no steps as before, in the journal and in the
    overseer's state block (a snapshot); the migration's companion, the row type, and `test_layers.py`.
  - Stage 1, the gate: a go starting the run and ending the wait; a no starting no run, waking no tick, and kept as
    the latest answer; a non-zero exit, a timeout, and an answer that does not validate each raising `chore_failed`
    naming the gate, cleared by its next answer; an answer past its bound failing as one that does not validate; a
    cursor given back only after its run ended `ok`; a gate asked no sooner than `gate_every_minutes` and not at all
    outside the chore's hours, before `every_minutes`, while it runs, or while `max_chores` is full; a gate's
    stdin, whole, and an operator's command refusing inside one; a chore with a gate and a `when` listed to the
    overseer only past the gate; a dry run asking none.
  - Stage 2: the run's page through the web's mock `backend`, and the UI's own tests and spec.
  - Stage 3: two agent steps, each on its model, each cost on its row and their sum on the run's; a non-final
    step's result that does not validate failing the step; a step that stops the run, its `skipped` run leaving the
    open findings, raising nothing, sending no sink an event, and counted as no failure by health and spend; the
    tool-less definition offered the result tool alone; `test_prompt_sizes.py` for its prompt.

## Open

The operator's to settle before stage 1 starts.

- Whether stage 1's shape, commands and then one agent, covers the first chore they mean to write, or that chore
  already needs a model in the middle, which would bring stage 3 before stage 2.
- The names: `steps`, `run`, `gate`, `gate_every_minutes`, `needs`, `output`, the gate's `go`, `reason`, and `cursor`,
  and stage 3's status `skipped`.
- Who asks a gate. Proposed: the tick and the poll, so a no wakes nothing and leaves no run, at the price of the
  tick lock for its timeout. Or the detached `canopy _chore`, which holds no lock but makes each asking a run that
  starts and ends.
- Whether a gated chore may also keep a `when`. Proposed: yes, the gate asked first and the overseer shown the chore
  only past it. Or the two refused together as two answers to one question.
- Whether steps are tables ordered by `needs`, as above, or an array run in the order written, where `needs` only
  names what a step reads: with steps only ever in turn, a chore in a line then writes none.
- Whether a try that records nothing may start while the chore runs, as `--no-record` does today, each in a
  directory of its own, or a chore with steps refuses it, since its commands would then run twice at once.
- The bounds, each for config to lower: steps per chore (8 proposed), the size of an output (64 KiB proposed) and of
  all an agent step is given, the size of a run's directory, and a gate's shortest interval and its timeout.

Accept: Stage 0's figures in `MEASUREMENTS.md` before stage 1 starts. Live, once stage 2 is built: the operator
rewrites one chore they run today as a gate and a command before its agent, and runs it in the loop for a week
beside their other chores; on days nothing changed its gate says no, no run starts, and no tick or overseer run was
woken for it; a run that goes through reports the findings the one-agent version did, and what it cost is in
`MEASUREMENTS.md` beside stage 0's; a gate made to crash, and a step's command made to fail, each show as
`chore_failed` naming it, with what its stderr said and the open findings standing; and a chore of theirs with no
steps behaves as before.

Status: not started. Drafted 2026-12-03 at the operator's ask, from the design and the chore code as they stood;
nothing was measured, so that a gate and a collected input save what this says they do is stage 0's to confirm.
Chosen conservatively, for the operator to change: steps in turn, never side by side; no model's text into a command
until stage 4; no writes; and the milestone done on commands before one agent, with several agents after it.
