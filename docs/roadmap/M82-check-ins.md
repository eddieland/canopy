# M82. Scheduled check-ins

[Operator's page and contract](../design/CHECK_INS.md)
· [Trust](../TRUST_MODEL.md#scheduled-check-ins)
· [Runtime trial](../MEASUREMENTS.md#2026-12-27-m82-opening-a-session-again)
· [Cache arithmetic](../MEASUREMENTS.md#2026-12-27-m82-the-cost-of-keeping-a-prefix)

## What already waits

Read against `fcc8b25c`. Paths below start at `src/canopy`. Times and counts are defaults in `core/config.py`.
Separate the agent's **result**, the process's **exit**, and the **next decision**. A worker can finish its part
while the ticket stays open. A ticket's `blocked` phase can mean a dependency without any run reporting `blocked`.

### The bill today

- **Inside a run.** A local build, a shell sleep, or a CLI waiting on a remote job uses one of two workers and one
  lease per repository. Twenty minutes on two repositories costs 20 worker-minutes and 40 slot-minutes. Silence
  itself costs zero model tokens. Checking repeatedly buys another input, including earlier context and tool output,
  and more output each turn. At 45 minutes of agent time a worker, task or planner is killed. Setup has its own
  timeout (30 minutes). On 2 the plugin warns on successful calls in the last fifth, at most ten minutes, and cuts
  shell timeouts (§33). Silence can instead hit `stall_minutes` when enabled. No result can bring a local process,
  uncommitted changes or a build directory back in a later lease.
- **An answer during work.** The progress question (§41) offers 2–5 choices. The plugin can deliver a letter at the
  next tool or, on 2, hold the idle turn from the ask for up to five minutes, short of the warning. It still costs
  the worker, leases and clock, then a model turn if answered. A task asks in its final result. A message to a
  running worker or task (§44) is fetched through the inbox. `core/run_inbox.HEARD` counts it answered only if
  fetched and followed by `done` or `blocked`. It otherwise remains an instruction for the subject.
- **At exit.** `core/run_result.reported` reads the last valid result call from events (D133). Prose cannot schedule
  anything. On a clean zero exit without one, no runtime error, a session id and at least 60 seconds left,
  `core/ask_again.run` asks once in that session for the missing result. Same row, slots, extra tokens, remaining
  time. A normal later `resume` is a new attempt, fresh prompt, session and timeout. Re-reading a 50k context
  cold costs 50k input tokens even if the answer takes one line. Three model turns at that size send 150k input
  tokens ($0.45 plain or $0.045 at the assumed Sonnet read rate, plus new text and output).
- **Outside a run.** After successful release, every ending below costs zero waiting slots, agent minutes and
  tokens. A connector poll every two minutes uses no model. A tick can still buy an overseer run (15 minutes,
  potentially one per undecided subject), a review (20 minutes, one worker and a review place), or a fresh worker.
  With nothing to judge there is no overseer call. `loop/carried.py` can repeat an unchanged wait for a bounded time.

### Where the next decision comes from

| Ending or unfinished thing | What happens without a check-in |
| --- | --- |
| `done`, branch pushed | `runs/worker._work` records the result, including work left. A missing PR, a conflict and a change of base each have their own route back. One `resume` can take CI, trusted feedback and replies together. A task's optional draft PR gets no such service. |
| PR build or deploy represented by checks | Exit. Fresh observations drive the PR phases. CI alone has a 30 min cooldown, feedback waits up to 30 min on checks, stale feedback plans have a 10 min quiet period. The overseer judges whether a notice explains a failure. A flaky check needs attention unless a bounded kick is enabled. No agent should poll CI. |
| Another ticket, review or human | A blocker can hold implementation or permit stacking. Review requests have head settlement and limits. Untrusted feedback, an approval, merge and plan review need a person. A successful plan needs a valid file and follows its own approval rules. Epic membership alone authorizes no work. |
| `blocked` | A real question. Public workers ask and label for a human, private work stays local. Authorized feedback or an operator reply can bring a ticket back. Tasks await operator input. An epic without a plan raises attention. No clock on any answer. |
| `failed`, `unknown`, `timeout` | Unfinished at wind-down, missing or invalid report, or hard kill (including stall or observed cost stop). No deferred permission. Failure needs attention. A ticket still goes through phase and attempt checks. A failed task or epic plan needs new operator input. |
| `crashed`, `unpushed`, `stopped` | Setup or process loss, changed git links, failed checkpoint, operator stop or change to private work take precedence where applicable. Reconcile cleans dead runs by lifelock. An untidy slot stays leased with `slot_kept` until recovery. No timer repairs any of these. |
| Remote build without a source, rollout, external quota reset at a known hour | No observation or timer for this job. Today stay live, give up the next look or ask a human. A model already rate-limited may never report. Optional `policy.outage_runs` in `runs/policy.outage` holds ticket dispatch after repeated pre-work errors across tickets, then lets a probe through (30 min hold). It does not know a reset time or protect tasks. |

`loop/repeat`, `pacing.gate` and `outlook` shorten the 15–120 minute idle wait. A whole poll can see new work.
With idle pacing on, run ends wake it and future CI cooldown, chore, review settlement, notice, outage and exploration
times bound it. Other intervals such as the feedback wait are evaluated on a read. `loop/harness`
decides running, private needs-human, stale, closed, unlabeled and some blocked cases, and narrow uniform CI-running,
green, approved and merged rows. `loop/harness_items` raises `check_stuck` on a tick after an hour with CI pending
or missing and no new CI activity at that head. It also knows when a reviewer, merge or trust decision is needed.
The ticket dispatch table `loop/harness_dispatches.ROWS` is empty. A poll never authorizes a worker. Recorded
dispatches are guarded at ask and start. After an interrupted tick, `loop/spawns.settle` records a proven start
with its cursors before reconcile. Unstarted asks close without spending attempts (§40).

`runs/tasks.queued` and `runs/epic_runs.due` take operator submissions and newer replies before the overseer. Leave
chores to their windows and shortest interval (one separate place, 15 minutes, automatic when eligible without a
`when`), explorations to their budgeted rounds and stuck rule, reviews to their head and revision gates, and the
overseer to the next tick. None gets this result. No check-in for a routine retry or to finish a long local build.

## Stages

### 1. One timed return for one task

**Built.** See [§50](../design/CHECK_INS.md) for the shipped scope. The CLI flag is `--allow-check-in`.
One task row owns the authorization and the single child. A claim spends it even if spawn fails. The existing
clock polls absolute deadlines, and the existing export and priced events verify an isolated OpenCode 2.6.7
session. Other safe launches start fresh and record why. Treehouse assigns its own slot. Dollar caps preclude
opt-in. Stage 2 extends new grants and preserves the one-return limit on existing grants.

Original acceptance criteria follow.

An operator submitting a task can allow **one** check-in. Default off. A task waiting for
a remote comparison can finish tomorrow without a reply. Use the existing result tool, task launch, report and
branch, loop, CLI and journal. No event watches, ticket dispatch changes, web writes or new service. Start with
OpenCode 2 and the supported default command. Limit reuse here to a settled parent with complete priced events
on one model and a verifiable session. Use the fresh handoff below where safe separation of charges would otherwise
need a new reader. Broaden runtime support in stage 2. Never advertise a result a runtime cannot honor.

- **Contract.** Add the §50 alternative to the task's result schema. Only `waiting` takes `check_in`. Require a
  nonempty summary naming the dependency and one line of intent, each at most 240 printable characters. No
  question, follow-up request or free-form options. Refuse unknown fields, relative or ambiguous times and a
  deadline outside 3 minutes through 24 hours from close. Accept an RFC 3339 instant with offset, normalize to UTC
  and allow for cleanup when asking. The clock's warning is too late to ask. Check the bounds against the harness
  clock in the tool while the agent can correct them, then independently at close from this invocation's events.
  A request alone records nothing.
- **Checkpoint (D005).** Require a clean exit, no runtime error, no stop, no process left using the slot, valid git
  links, a saved report if promised, clean index and tree including nonignored untracked files, and verified remote
  heads for every change. Reuse `checkpoint.ensure_pushed` under the role's push rules. It checks commits and can
  miss loose edits. Refuse dirty work before exit so the worker can commit. Check again before tidying. On failure
  keep the real failure and raise attention, never promise to recover loose files. No stash, ignored-file handoff,
  background command, extra push privilege or lease across a wait. Keep ordinary failed-cleanup recovery separate.
- **One durable handoff.** In the guarded close of `task_run` / `tasks.close_run`, record the terminal run, report,
  charges and one pending check-in together, conditional on still running, consent and unchanged subject. Include
  the parent run, operator authorization, deadlines, remaining budget, checkpoint and session evidence. Keep
  waiting text out of `task.ended` deliveries. No invented message or `awaiting_reply`. Enforce one pending or
  claimed return per workspace and subject in the journal. Only a live tick can claim it. In `task_starts`,
  apply the normal guards and bind the claim and child id together under the dispatch lock before spawning.
  A confirmed start spends it once. Recover a dead starter as in `loop/spawns.settle` and `runs/reconcile`.
  Only proven non-starts may return to pending. If a child might have acted, settle it or raise attention.
  Never replay a spawn from a dead tick.
- **Time.** Check absolute UTC due times in `loop/repeat._wait` and at every live tick, including startup and after a
  long tick. Recompute after a close or edit, clock jump and system resume, even with idle pacing off. A future-only
  `pacing.gate` misses a crossed deadline. Invalidate carried waits on a change. Pause holds automatic ticks,
  while a manual live tick still works. Dry runs only explain. A loop that is off wakes nothing. After downtime
  take one overdue look, with lateness shown. Expire to attention 48 hours from the first start, including
  postponements. No catch-up burst or timer per run.
- **Budget.** Reserve the original allowance once. Subtract elapsed active seconds across launches including
  question holds and `ask_again`, and meter setup against its own original allowance. Sleep buys no active time.
  Use monotonic elapsed time while running, persisted debits across processes and the earlier of the remaining
  time and absolute expiry. Refuse with under one minute left. Apply tighter current limits. Pass only the
  remainder to timeout, plugin and live cost stop. Count every real launch, even one that fails. Never reset on
  a new id, cold start or changed reason. Include cache reads, writes and output. `spend.monthly_budget_usd`
  alerts only.
- **Money.** Carry any `runtime.max_run_cost_usd` across the entire job. Settle costs before admitting a return.
  Unknown, exhausted or inconsistent spend under a cap blocks it. Today's `core/progress.check_cost` acts **after**
  priced calls and can miss events. A hard dollar ceiling needs an enforceable provider limit or a conservative
  pre-call reservation for every call, including the one in flight. Where that cannot be guaranteed, decline
  check-ins under that ceiling. Do not claim the present CLI can enforce one. Without a dollar cap the time and
  return limits still apply. The [session checks](#session-checks) below apply from the first return.
- **Control.** Show the next local time with offset, reason and waiting/due/held state in `status`. In `show` add UTC,
  next step, budget, blocker, old or fresh and why, and links by run id. Offer `canopy check-in wake|postpone|cancel`
  on a pending subject. Wake makes it due. Postpone sets a new bounded instant and suppresses earlier signals
  until then. Cancel retires the return. None creates a run, refills a budget or lifts a guard. Keep the history.
  An operator reply replaces the return with normal input. Stop revokes it and still stops a starting or live run.

**Accept.** With the loop restarted, one task returns once and finishes from its report on a new lease. Between
runs another task uses the slot. A 12-minute first turn leaves at most 33 of 45 minutes. Exercise early wake,
postponement, cancel, new input, competing ticks, stop at claim, kill on each side of close and spawn, and expiry
with a fake clock. A bad result, a dirty file, no budget or a second sleep request never buys a run. No change to
existing tasks without consent. The operator can stop here.

### Session checks

Use `runtime.invocation.continuing` with the recorded id, new process and current definitions and environment (§13,
D009). No open server. An hour or a day alone is no reason to discard history. The
[trial](../MEASUREMENTS.md#2026-12-27-m82-opening-a-session-again) found the old answers, **new** permissions,
and reads from the **old** directory even when launched elsewhere.

1. Reauthorize first. Repeat project config checks, including `runtime.project_config.enclosing_checkout` for
   a desk. The runtime could otherwise treat the whole workspace as its project. Fetch, verify git links and
   compare repository, base, branch, PR and saved heads, including the expected absence of a branch. Never
   silently fall back to base on deletion. Prefer the old slot if free without delaying anyone.
   Require the same canonical runtime working directory and project. A desk can be rebuilt
   at its stable path. Changed link targets require confinement that also excludes old absolute paths. Otherwise
   use a fresh session on the lease available. Never redirect someone else's slot.
2. Verify the session in the right home or sandbox role store before sending anything. Bind the observed id to the
   parent, exact conversation end and content, with exclusive use through launch. A shared writable database or an
   id printed by a worker alone proves nothing. If history cannot be verified and protected, go fresh. Compare the
   effective agent, permissions, tools and servers, model/provider/variant, sandbox, instructions, notice, inputs
   and approvals. Use a new snapshot. A changed canopy or runtime build requires known compatibility, else fresh.
   Never pass an id across runtime majors. An unreadable journal entry goes to attention.
   A changed definition, provider, removed instruction, extra turn, lost store, compaction that lost the handoff or
   incompatible template likewise rules out replay. Never expose old history to a different model on that basis.
3. Both paths get the current contract, clock, checkout facts, operator instructions and a short account as quoted
   data (reason, next step, verified heads and report reference). Reconstruct from the journal, cap at 1 KiB and
   use no agent-supplied paths. On continuation append the current turn, never duplicate old operator messages.
   A fresh start costs the same attempt. A failed continuation after possible work gets **no** automatic fresh retry.
4. Record per-launch event ranges and stable reply boundaries before reuse. Change `core/run_models` and the
   runtime readers to attribute only this run's replies, tokens, compactions and cost even when one model served
   both or an old read is retried. Preserve the session-wide total once in Sessions. If boundaries are unavailable
   use separate sessions from the outset. Test the two-launch $0.01260 fixture, missing final events and delayed
   reads against both majors. A missing price is never zero.

### 2. Two returns, both runtimes and the operator's controls

**Built for tasks on OpenCode 2.** One authorization covers up to two timed returns. Each has its own
checkpoint, claim, edits and session decision. Both draw on the first run's time. The signed-in operator
can opt in and manage waits on the web. Work, Tasks, the task page and the CLI show what comes next.
Attention explains a refusal once and links back to the task. See [§50](../design/CHECK_INS.md).

**Still open.** OpenCode 1, partial or multi-model session attribution and the live S99 trials on both
runtimes. Plans, tickets and waking early on events remain proposals for stages 3 and 4.

Original acceptance criteria follow.

- Allow **two** sleeps at most on one operator authorization. Count at acceptance, including a canceled wait, across
  all kinds and units of a ticket. A third request, expiry, spent guard or unresolved failure ends the chain with
  one durable attention reason and a way to reply. Only an explicit new operator authorization replenishes it.
  No reset by agent text, elapsed time, event, commit, grant of an attempt or a different session.
- Extend per-run attribution to incomplete events and multiple models. Carry the guards to OpenCode 1 while
  supported. No TTL setting there. Enforce every guard outside the plugin, including the wind-down boundary.
  Prove the command and its actual tool set or fall back.
- Render the CLI state and actions on web lists, detail and run history. Require the pending id and revision on
  every edit. A stale page cannot affect a replacement. Once claimed, show the live run and offer stop instead.
  Record who changed what and when.
- A reply to a sleeping subject takes the ordinary, fresh route. At close a newer instruction, even one fetched
  during the run, wins over sleep. Keep §44's `HEARD` rule. Do not consume or replay a reply, progress answer or
  message cursor on a wake. No wait alongside an unresolved question. Do not carry live answer files between runs.

**Accept.** Race a reply with close, poll, postpone and spawn. Get one next action and one delivery. Prove the
limits across two wakes and fallback. Run S99 on both versions. Record the fallback reason and cost of each leg.

### 3. Plans and tickets under their existing guards

- Accept a check-in allowance on an operator's start, named ticket or epic submission. Scope it to that job.
  Add epic plans through `epic_runs.due` and `close_run`, ticket plans and implementation through `runs/worker`,
  `core/conversation.close_run` and `db.finish_ticket_run`. First give `epic_run._run_agent` live spend checks. Its
  line callback currently only echoes. A waiting planner publishes nothing and changes no proposal or approval.
  Exclude feedback plans and ordinary `resume` for now. Their initiating evidence or one-use approval may already
  be spent. Never invent a CI failure, `no_pr`, reply or cursor to make a return fit.
- An armed check-in suppresses duplicate dispatch for that work, including `ready` and `pushed_no_pr`. Keep reading
  the world and showing attention. Give the harness a recorded wait until due. On return validate the original
  kind, scope and exact units. Reuse `loop/claims.check` and `runs/dispatch._checked` at reservation and spawn.
  Recheck source freshness, queue or private start, trust, plan hash, epic changes, notices, outage, conflicts,
  cooldown, model, disk and capacity. Keep the worker's own authorization check. No blanket new dispatch reason
  or cursor movement.
- Stop, closure, lost label or revoked consent cancels. Changed checkpoint, new actionable feedback or changed
  approval retires the stale return and re-derives the normal route once. If no authorized route remains for
  unfinished work, raise attention. A task with a changed remote head needs its operator. Never automatically
  spend old permission on someone else's commit. Cancel alone creates no ordinary retry.
- Check for an attempt left before arming and again at dispatch. Charge starts under `runs/policy` (D030).
  Defaults give two implements per unit and three plans per ticket or epic. An initial implement can ordinarily
  return only once. Resume has six attempts per unit including old CI fixes, feedback planning six of its own.
  Grants only raise the limit named. No transfer between kinds.
- Coalesce a minute's wakes into one tick. Merge eligible work into the existing priority and reservation counts,
  oldest due first within priority, stable tie by id. Keep §7 order, with ticket returns at the original work's
  rank, tasks within their share (one by default). Rotate equal-priority queues so ordinary work gets a turn.
  One worker per subject, all leases or none. Count running, recorded and starting work against the same caps.
  Keep overflow pending without reservations. Recheck on release, recovery or next spaced tick. A past-due row
  alone cannot spin the loop or bypass the one-minute minimum gap.

**Accept.** Wake 100 together with two workers and a busy multi-repository pool. Prove no overbooking, starvation,
lost stop or second launch. Race approval, branch deletion, stale reads, a queued dispatch and changed head.
Verify the exact refusal and remaining attempt count. A canceled wait cannot be revived by settle.

### 4. Earlier on evidence, only where it saves a turn

Offer one optional `on` only for a dependency already visible and allowed for this job. For example,
`"on":{"kind":"check","ref":"c7"}` names a pending check. The harness binds the reference to the parent and
repository, PR, head and context. The other tags are `ticket_done` (a known open ticket by key) and `run_ended`
(a running job by table and id), also by issued reference. Refuse self, arbitrary lookups, private
cross-subject reads and already satisfied conditions. No new source or faster poll. Keep the timer mandatory.

Compare against the recorded baseline on close and on each poll or tick, including journal changes while waiting.
A fresh complete read showing the same check concluded, the ticket marked done, or the exact run durably ended
makes it due, no earlier than the three-minute floor. Failure is an outcome too. Missing, stale, partial, replaced
or unrelated evidence cannot fire it. A poll only wakes a tick. Coalesce with the deadline, operator action and
normal gates by pending id. Prefer the ordinary route if it already has the work. No change to ordinary CI or
blocker handling. The timer lets the worker look again without claiming success or waiving any required freshness.

**Accept.** Replay the same event, lose it across restart, change the PR head, fail a source and race time with
an early event. One eligible return at most. Compare saved waiting time, extra turns, fallback frequency, actual
cache reads and total spend to time-only tasks before adding another signal. No keep-alive calls at any stage.

Status: in progress. Stage 1 and the task and web parts of stage 2 are built.
