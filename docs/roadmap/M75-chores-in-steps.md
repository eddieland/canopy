# M75. Chores in steps

DESIGN §4, §13, §19, §20, §24, §27, and §37, TRUST_MODEL T1, T3, T6, and T7, D010, D020, D023, D026, D036. Asked
for by the operator (2026-12-03): a chore that chains several steps, some of them a model's reasoning and some not. A
sketch: its design, a few sentences in §19, comes with stage 1's code, and the points under Open are the operator's to
settle first.

Today a chore is one agent run (§19). Everything it reads it reads by calling tools, so each run pays for those
tools' schemas and a model round per read, on one model, whether or not anything changed since the last run; and
whether a due run is worth it is the overseer's reading of `when`, a model's judgment spent on what is often a fact
(did main move). A chore can already run the operator's own script as its `cmd`, with any steps inside, but canopy
then sees one opaque run: no step's cost, model, log, or timeout.

So a chore may, optionally, be a small graph of **steps** the operator writes in its private table. A step is a
command, which no model runs, or an agent, with a prompt and a model of its own. The harness walks the graph in code,
inside the one chore run a tick started, so every guard on a chore holds as it does (§4): the overseer and the tick
see a chore, never its steps. A chore with no steps is unchanged.

## The config

```toml
[chores.build-health]
every_minutes = 120
hours = "08:00-18:00"
timeout_minutes = 15

[chores.build-health.steps.moved]     # a gate: costs nothing, and exit 1 ends the run `skipped`
run = ["main-moved-since"]
gate = true

[chores.build-health.steps.checks]    # a command: its stdout is its output
run = ["red-checks", "--json"]
needs = ["moved"]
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
- **A chore with steps** sets no `prompt`, `cmd`, or `model` of its own. When it may start, `when`, `max_findings`,
  `whole_summary`, `cwd`, and `workspaces` stay the chore's.
- **What a step is given.** A command reads one JSON object on stdin: the chore, the step, `now`, when the latest run
  and the latest `ok` run started and ended, and `inputs`, each needed step's output by name. An agent step reads its
  inputs in the section canopy generates, which its prompt file cannot drop, each marked as data (T1), beside everything
  that section holds for a chore today (§19): the operator's notes, the latest run, the open findings with their ids,
  and the result contract, so the last step keeps a standing problem's id. A step's output is never put into an argv, an
  environment variable, a path, or the instructions of a prompt, and the config has no way to ask for it: no `{steps.x}`
  in any key.
- **What a step gives.** A command's output is its stdout, text, or JSON when it says `output = "json"`, which must
  then parse. It is bounded, and a step past the bound fails rather than being cut, since half a document reads as a
  whole one. Exit 0 is success and anything else a failure. A non-final agent step reports a bounded text through
  the result tool (stage 3).
- **A gate** is a command with `gate = true`: exit 0 goes on, exit 1 ends the run there, and anything else is a
  failure. A run a gate ended is `skipped`, a new status: the open findings stand, as after a run that failed, since
  nothing was checked; it raises nothing, records no event for a sink, and is no failure to health or spend; and the
  next run waits `every_minutes` from it, as from
  any run. A chore whose every condition a gate can check needs no `when`, so the harness runs it and no overseer run
  is spent on it (§37).
- **Failure.** A step that fails or times out ends the run with that status, the steps after it are recorded as not
  run, and `chore_failed` names the step. Nothing retries.

## Stages

Each in its own PRs, in order. The milestone is done at stage 2; stages 3 and 4 follow it, each on its trigger.

- **Stage 0, what the operator's chores spend today.** From the journal, with no code shipped, for
  `MEASUREMENTS.md`: for each chore the operator runs, a run's cost and what its first call reads; the tool calls a
  run makes and the share of its tokens their results are; the share of `ok` runs whose findings were the run
  before's; and the overseer's `chore run` and `chore wait` decisions per day. It says which of stage 1's two gains,
  the gate or the collected input, is the larger, and is what stage 2's live check is compared with.

- **Stage 1, commands before one agent.** The whole config above, held to one shape by a config error: every step
  but the last is a command, and the last is an agent step. So no model's text reaches a command, and the only new
  things canopy runs are the operator's own commands, named in private config, as a sink or a connector is.
  - `canopy _chore` walks the steps one at a time, in an order that respects `needs`; `capacity.max_chores` counts
    runs, as it does.
  - A command step runs through `procs`, in the chore's `cwd`, with the run's environment, so the operator's
    commands refuse inside it as inside any run (§22); a sandbox prefix (§24) wraps it as it wraps the agent.
  - The journal gains a row per step of a run: its kind and status, both closed vocabularies, its times, its
    output, and for an agent step what the runtime reported of its cost. The run's row keeps the sum. `skipped` joins
    the run's statuses. Reconcile closes a dead run's open step with it.
  - `canopy show chore:NAME` and `canopy chore history` list a run's steps, each with its status, time, and cost; a
    run printed whole prints each step's output, as data.
  - `canopy chore try NAME --until STEP` runs up to a step and prints its output, recording nothing: how a command
    is got right before a model is paid to read it. It is refused while the chore runs, as any try is, and what it
    prints has control characters dropped, as every page that prints a step's output does. `try` with no flag is a
    real run, as today.
  - A dry run checks the same guards and starts nothing (D036). Gates are not run by it.

- **Stage 2, shown and used.** The web UI's page of a chore's run lists its steps as the CLI does, with each output
  behind a click, as text (D113), and the guide's chore page says how to write one. One of the shipped examples gains
  a version in steps, with the commands it needs, for `canopy chore install`, beside the one-agent version.

- **Stage 3, more than one agent step.** On the operator's first chore that wants it: a cheap model sorting what a
  stronger one then judges. An agent step may come anywhere after the commands, and a non-final one reports
  `{"status":"ok|failed","output":"..."}` through the chore's result tool, validated (D026), its text bounded.
  - It may also report that the run should stop there, which ends it `skipped`, as a gate does: a model choosing
    between two outcomes the harness defines, never among steps.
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
  the steps of a chore and the size of each output are bounded; each step has its timeout and the run its own; the graph
  is the config's, so no step adds, drops, reorders, or repeats one; nothing retries.

- **Not in this milestone, with what would bring each:**
  - Steps side by side: when a chore's independent steps, run in turn, pass its timeout in real use. It needs a
    count of its own beside `max_chores`.
  - A step run once per item of an input, a cheap model reading each failing check's log: when a stage 3 chore's one
    agent step is measured spending most of its tokens on items it reads one after another. Bounded by a count in
    code, since it multiplies spend by what a command printed.
  - A step that writes, a ticket for a finding: §19's open question, the operator's to open, never by way of a `run`.
  - A branch chosen by a step's output, beyond stopping: when two chores exist that differ only in their last step.
  - A note to one step: when a note to the chore, which every agent step reads, proves too blunt.

- **Rejected:**
  - ticks advancing a chore a step at a time: each step would wait a tick, and a half-done chore would be state the
    overseer reads;
  - a step's output substituted into a command line or a prompt's text: a steered step would write the next one's
    arguments or instructions (T1);
  - expressions in config (`if`, loops, variables): a language to guard and to teach, where a gate's exit status
    and the operator's own script already say it;
  - a graph a model plans or changes: the graph is what the operator authorized (T7);
  - steps defined in a repository: chores are private (T7);
  - a workflow engine as a dependency: a topological order over at most a few steps is a function;
  - a schedule or a capacity per step: a step is not a chore.

- **TRUST_MODEL**, changed by stage 1's PR, which says what it lets the loop do: run commands the operator's private
  config names, as steps of a chore.
  - T1: a step's output is data to every step after it, an agent's or a command's, and to the operator's pages.
  - T3: the guards above.
  - T6: unchanged through stage 3, since the last step's result is still a chore's only output; stage 4 states its
    own residual.
  - T7: `steps` is private with the rest of a chore's table, and no write of the web's sets a key that names a
    command (D128).
  - §7: the operator answers for what a step's command does and for where it sends what it is given.

- **Tests with the fakes:** fake commands a test puts on the path (`executable`), and the fake agent.
  - Stage 1: each graph error, naming its step; a chore with steps that sets `prompt`, and one whose command would
    follow an agent step, refused; steps run in an order that respects `needs`, each given the others' output and
    nothing else; a command's stdin, whole; output past the bound, and JSON that does not parse, failing the step; a
    gate's three exits, with a `skipped` run leaving the open findings, raising nothing, sending no sink an event,
    counted as no failure by health and spend, and holding the next run by `every_minutes`; the last step's prompt
    holding the open findings and their ids; `try --until` refused while the chore runs, and a control character in a
    step's output not printed; a failed step's later steps recorded as not run; a step's timeout and the run's; a run
    killed mid-step reconciled; each guard a one-agent chore has, on a chore with steps; `try --until` recording
    nothing; a chore with no steps as before, in the journal and in the overseer's state block (a snapshot); the
    migration's companion, the row type, and `test_layers.py`.
  - Stage 2: the run's page through the web's mock `backend`, and the UI's own tests and spec.
  - Stage 3: two agent steps, each on its model, each cost on its row and their sum on the run's; a non-final
    step's result that does not validate failing the step; a step that stops the run; the tool-less definition
    offered the result tool alone; `test_prompt_sizes.py` for its prompt.

## Open

The operator's to settle before stage 1 starts.

- Whether stage 1's shape, commands and then one agent, covers the first chore they mean to write, or that chore
  already needs a model in the middle, which would bring stage 3 before stage 2.
- The names: `steps`, `run`, `gate`, `needs`, `output`, and the status `skipped`.
- Whether a gated chore should also keep a `when`, so the overseer judges first and the gate runs after, or the two
  are refused together as two answers to one question.
- The bounds: steps per chore (8 proposed) and the size of an output (64 KiB proposed), each for config to lower.

Accept: Stage 0's figures in `MEASUREMENTS.md` before stage 1 starts. Live, once stage 2 is built: the operator
rewrites one chore they run today as steps, a gate and a command before its agent, and runs it in the loop for a
week beside their other chores; its runs on days nothing changed end `skipped` at no model cost, and the overseer
decided nothing about it; a run that goes through reports the findings the one-agent version did, and what it cost is
in `MEASUREMENTS.md` beside stage 0's; a step's command made to fail shows as `chore_failed` naming the step, with
the open findings standing; and a chore of theirs with no steps behaves as before.

Status: not started. Drafted 2026-12-03 at the operator's ask, from the design and the chore code as they stood;
nothing was measured, so that a gate and a collected input save what this says they do is stage 0's to confirm.
Chosen conservatively, for the operator to change: steps in turn, never side by side; no model's text into a command
until stage 4; no writes; and the milestone done on commands before one agent, with several agents after it.
