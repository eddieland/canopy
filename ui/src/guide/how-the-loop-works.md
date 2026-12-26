# How the loop works

The few ideas every page of the UI assumes you know: ticks, runs, phases, and guards. Ten minutes here saves an hour of
wondering why the loop did, or didn't, do something.

## Ticks

The loop runs in ticks. A tick tidies up after the last one (a worker that died is marked, a worktree nobody holds is
returned), then runs the overseer, an agent that reads the world fresh: your tracker and GitHub, through the agent
runtime's MCP servers, and the worktree pools. For each ticket it works out where things stand and decides what comes
next: start a worker, wait, skip, or put something on the attention list. Every one of those is a decision, recorded
with the overseer's reasons, and the [ticks page](ticks#the-ticks-page) under Workspace shows them all.

Some of that needs no judgment, and canopy decides it in code before the overseer starts: a ticket whose worker is
still running waits, and a chore with no `when` runs when it comes due. When that leaves the overseer nothing at all,
no ticket to decide, no chore with a `when` due, no query to run, and no review to start, the tick doesn't run it. It
makes canopy's own dispatches, closes `ok`, and leaves the attention list as it was. That tick costs nothing, which is
the right price for being told nothing happened.

When something changed on one ticket, the others are usually where they were. So on a tick a change woke, canopy
repeats the overseer's own wait on every ticket that looks just as it did when the overseer last waited on it, and the
overseer reads only what's new. The tick's page says so: `unchanged`, with the tick the wait came from. Canopy repeats a
wait for `loop.idle_max_minutes` at most, and a tick you ask for, or one that comes round on the timer, still reads
everything.

Between ticks the loop waits `loop.interval_minutes`, 15 by default. When a tick finds nothing new, the next wait is
longer, doubling up to `loop.idle_max_minutes`, so a quiet afternoon doesn't cost a tick every quarter hour. Anything
you do that the loop should hear about ends the wait early: a reply, a start or stop, a grant, a notice to workers.
So does a run ending, a cooldown running out, a chore coming due, a notice lapsing, or the end of a hold on a failing
runtime. Even then no tick starts sooner than `loop.min_gap_minutes` after the last one started, one minute by
default. So when a tick takes longer than that, a reply you sent meanwhile, or a run that ended, starts the next as
soon as it's over. A change in your tracker or on GitHub starts it once a poll has read it. **Tick now** in the header
skips even the gap.

While it waits, the loop also polls: every `connect.every_minutes`, two by default, it runs the connectors that read
your tracker and GitHub into canopy's own record, and the comments on your artifacts if you set up a source for them.
A poll runs no overseer, so it keeps that record fresh however long you set the wait between ticks. The sources read
side by side. A tick can take the latest completed poll once if every source finished within a minute
(`connect.reuse_poll_seconds`) and together they covered everything that tick needs. A minute covers the handoff and
local reconciliation before a tick reads its sources. Changes since the poll's reads wait for the next read. The
dispatch claims check still applies each observation's original age. `canopy status` names the tick that reused each
source's run. A poll cut short or with a failed source makes the tick read again. After a whole poll, canopy works
out what a tick would make of it, and when that's something the last tick didn't have, a ticket new to the queue, a
new comment, a check gone red, a decision canopy would now make itself, the poll ends the wait, still no sooner
than `loop.min_gap_minutes`. A poll that reads
the same world again ends nothing, and neither does an edit to a comment the last tick already had: nobody pays for an
overseer run to learn that nothing happened. A source that fails ends the wait once. The tick tries it again if it
can and tells you if it's still down. When GitHub refuses a read for its rate limit, canopy tells you when it can
read again and skips that source until then. The loop keeps to its timer until a poll reads everything again, and
that poll ends the wait too. A [reply from Slack](slack#replying-from-slack) is yours, so it ends the wait like any
other.

All of that, one turn of the loop at a time:

```mermaid
flowchart TD
    accTitle: The loop: a tick, then a wait until the next one
    news["You act, a run ends, a poll finds news"]
    wait["Wait, longer while nothing is new"]
    tidy["Tidy up, read your sources"]
    overseer["The overseer decides each ticket, when any are left to decide"]
    start["Start the runs it asked for, and canopy's own"]
    close["Close the tick, publish attention"]
    news -. ends the wait early .-> wait
    wait --> tidy --> overseer --> start --> close --> wait
```

## Runs

A run is a worker agent doing one piece of work on one ticket. The tick can start it as soon as the overseer records
the ask. It checks the guards again and starts the remaining asks after the overseer exits, in order with canopy's
own dispatches. An early finish or refusal leaves the ask's capacity held for the rest of the overseer's turn. Runs
already started survive the overseer's exit. The run leases a worktree from
its repository's pool, does the work, pushes a branch, opens or updates a PR, and hands the worktree back. Runs
outlive the tick that started them, so a long one spans many ticks. Each run has a kind:

- `implement`: the first pass at a ticket.
- `resume`: back to a PR for whatever came back to it: failed checks, review comments or canopy's own review findings,
  your reply, a conflict with its base, a branch with no PR yet, or a blocker that merged. A resume names its reasons,
  and the run's chip shows them, as in `resume (ci, review)`. One resume takes all of a PR's reasons at once, so a red
  build and a reviewer's comment get one run and one push, not two runs racing for the same branch.
- `plan`: writes a plan for you to approve before the first implement. See [Plans](plans).
- `feedback-plan`: with `policy.feedback_plan = "approve"` in your own config, a plan for what came back to a PR,
  approved before the resume that acts on it. It reads the PR and pushes nothing.

Older runs may say `fix-ci`: that was a kind of its own before a resume took over fixing CI. They still show as they
ran, and count toward the ticket's resume limit. Older still, a `split` run broke a ticket into child tickets, before
workers filed follow-ups (below) instead; those show as they ran and count toward no limit.

A run ends `done`; `waiting on you`, when the worker stopped to ask you something; `stopped`, when you ended it; or
failed, in one of several ways: `failed`, `crashed`, `timeout`, `unpushed` (it said done, with work it never pushed),
or `unknown` (its last words weren't a result canopy could read). Every failed run reaches the attention list.

```mermaid
stateDiagram-v2
    accTitle: A run, from the worktree it leases to how it ends
    state "waiting on you" as blocked
    state "failed, crashed, timeout, unpushed, or unknown" as failed
    [*] --> running: the tick starts it, leasing a worktree
    running --> done: its work is finished
    running --> blocked: the worker asks you something
    running --> stopped: you stop it
    running --> failed: it went wrong
    note right of failed: Every one reaches the attention list
```

Every run has a timeout, and near it, each tool call tells the agent how many minutes it has left, so a worker pushes
what it has rather than losing it with its slot. That's advice: the timeout is still what ends the run.

Reviews and chores are runs too, of their own kinds, with their own pages: a review reads one PR at one commit and
reports findings, and a chore is recurring work no ticket asked for. Runs, under [Workspace](/workspace), lists them
beside the workers; [Pull requests and reviews](pull-requests) and [Chores](chores) cover them.

Run `canopy latency --days 7` before and after an upgrade to compare the median and 90th percentile wait by run kind.
Ask to start begins when the overseer records the ask. Event to start ends at the first run on that ticket in the
acting tick that started after canopy observed the event. The report reads one snapshot of confirmed launches even
while the loop is busy.

## Phases

Every ticket has a phase, and so does each of its PRs: where it stands, as the overseer last worked it out. A ticket
is `ready`, `running`, `needs human`, `human replied`, `blocked` (on another ticket), or `plan proposed`. A PR
goes through phases such as `ci running`, `ci red`, `review pending`, `review findings`, `changes requested`,
`green unreviewed`, `approved`, and `merged`. The UI writes them with spaces; hover over one, or Tab to it, for the
CLI's spelling and what the phase means.

Most tickets take some version of this path. It's the usual way through, not every way: a conflict, a stacked
blocker, or a plan adds a phase or two of its own. canopy's own review runs only with `review.agent_prs` set; without
it, passing checks go straight to `green unreviewed`.

```mermaid
flowchart TD
    accTitle: A ticket's usual path, from ready to merged
    ready(["ready"]) -- implement --> running("running")
    running -- the worker opens the PR --> ci_running("ci running")
    ci_running -- checks pass --> review_pending("review pending")
    review_pending -- the review is clean --> green_unreviewed("green unreviewed")
    green_unreviewed -- a reviewer approves --> approved("approved")
    approved -- you merge it --> merged(["merged"])
    ci_running -- a check fails --> ci_red("ci red")
    review_pending -- canopy's review finds something --> review_findings("review findings")
    green_unreviewed -- a reviewer asks for changes --> changes_requested("changes requested")
    running -- the worker asks you --> needs_human("needs human")
    needs_human -- you reply --> human_replied("human replied")
    ci_red & review_findings & changes_requested & human_replied -. resume .-> running
```

The overseer derives a phase from live state every tick and never takes the journal's word for it. If a PR merged at
lunch, the next tick knows, whatever canopy last wrote down.

## Public and private tickets

A ticket is **public** when its queue label brings it in, `agent-ready-` and your name by default. Its conversation
lives on the tracker, where workers write their reports and questions, and canopy keeps a copy.

A worker may file **follow-up** tickets: a TODO its change leaves, a bug it tripped over and didn't fix. Each one is
created in the ticket's project, linked to it, with no labels and nobody assigned, and that is all it is: a request.
canopy works none of them until you say so, the usual way, with your queue label or `canopy start`. Your
notification sinks hear about them once, when the run that filed them ends, and the worker's report lists them too.
They don't sit on the [attention list](attention): ignoring one, or closing it in the tracker, is a perfectly good
answer, and canopy has no business nagging you about it. At most five a run (`policy.max_follow_ups`; 0 turns them
off), and a follow-up files none of its own. A private ticket's worker files them too, the one thing it writes to the
tracker, so anyone on the tracker can read them. Want a ticket cut into pieces? Reply asking for it, and its next run
files the pieces as follow-up tickets, for you to label or start.

A ticket is **private** when you start it in canopy, from [Tickets](tickets#starting-a-ticket) or with
`canopy start KEY`. It needs no label, and its conversation stays in canopy: workers read the ticket and write nothing
to it. That's how you deliver a ticket a client filed without them reading the agent's working notes.

You can still answer a private ticket's worker on the tracker, if you'd rather. List your own tracker account id in your
`tracker` source's `operators`, and a comment you write on a private ticket after starting it counts as your reply, as
if you'd sent it from canopy. Anyone else's comment there stays something its worker reads, never an instruction, and
so does yours without the list.

You can reply to either kind in canopy. On a public ticket your reply reaches its workers and never the ticket. That's
also how you answer a review from someone outside `trust.trusted_reviewers`, whose comments wait for your word before
any worker acts on them.

## Guards

Judgment is the overseer's; limits are canopy's own, in code, and no prompt talks its way past them. When the overseer
asks for something a guard won't allow, the decision is recorded as `refused` with the guard's name, and the UI shows
it as the CLI does. The ones you'll meet most:

- `capacity`: at most `capacity.max_workers` runs and reviews at once. A refused ticket waits for a slot.
- `attempt_limit`: each kind of run has a limit per ticket, such as `policy.max_resume_attempts`, six by default.
  Every run counts, however it ended, and nothing resets the count. A ticket at its limit reaches the attention list,
  and **Allow one more** on its page grants it another run.
- `cooldown`: a resume for failed checks alone waits `policy.ci_cooldown_minutes` after the last run that worked on
  CI. A resume with review comments or your reply goes at once, and fixes the build on the way.
- `runtime_failing`: off until you set `policy.outage_runs`. When that many runs in a row die in the agent's runtime
  before their agents do a thing, on two tickets or more, it isn't the tickets: no ticket's run starts for
  `policy.outage_hold_minutes`, 30 by default, and then one goes ahead of the rest to see if it lives. Reviews,
  chores, and tasks go on.
- `running`: one run per ticket, a worker's or a planner's. A second one would only argue with the first.

And the guard that never lifts: canopy never approves or merges a PR, and never moves a ticket to Done. Those stay
yours.

## The attention list

Each tick ends by listing what needs a human: a question waiting on you, a run that failed, a ticket at its limit, a
PR ready for its reviewer. The list is rebuilt every tick, and an item leaves when its cause is gone, not when you
look at it. You'll read it on [Attention](attention), and it's the reason you can leave the loop running and get on
with your day.
