# Scheduled check-ins

A task can give its slot back while a remote job runs. Allow up to two returns when you submit it.
The worker can then leave you a time, a reason and a next step. If it needs a decision it still asks you.

```text
08:40  You submit task 27 with --allow-check-in to compare two rollouts.
08:44  It saves the baseline in its report. The rollout is still running elsewhere.
08:45  It says “Waiting for rollout 91. By 09:15 I'll compare the error rates.”
08:45  Its run ends. The slot is free. No question lands in your inbox.
08:46  Another task takes the slot.
09:00  You see the rollout slip and put the check-in off until 09:40.
09:22  The dashboard goes green. You run canopy check-in wake task:27.
09:23  The loop checks the budget and leases the now free slot.
09:23  The old conversation continues if it passes the session checks.
09:25  The comparison is in the report. Both runs and their costs are on the task.
```

The operator decides per job. Only tasks support it. The worker can ask for a time three minutes to one day
away and spend only what remains of the original budget. Keep the conversation wherever safe. Leave cache
lifetime to the provider setting. No ping, process, lease, reserved capacity or model call keeps the wait alive.

## 50. A run waiting for a result

Use this for something that can finish without the worker. Ordinary PR checks, feedback, blockers, notices and
cooldowns stay with the loop (§6–8). Ask a person with `blocked` (§36). Running short of time means winding down (§33).

Opt in at submission with **Allow check-ins** or `canopy task submit --allow-check-in TEXT`.
Both are off by default. This requires OpenCode 2 and the
default private worker command. Decline under `runtime.max_run_cost_usd` because a stop after a priced call cannot
enforce a hard ceiling. Monthly spend alerts still only alert.

The last accepted `result` call (§13) can say

```json
{"status":"waiting","summary":"Rollout 91 is running","check_in":{"by":"2026-12-28T09:15:00Z","next":"Compare errors."}}
```

Require an RFC 3339 instant with offset, and one nonempty printable line each for summary and intent, at most
240 characters each. Allow checklist answers when asked. No question, tickets, event, command or extra option.
The tool checks the time and tree while the worker can correct them. The harness reads only this launch's events.
A clean exit before wind-down, no runtime error or leftover process, intact git links, clean index and tree
(including nonignored untracked files), and the usual verified push (§8) are required before cleanup. Keep the
report if present. No stash or transfer of ignored files. Failure to keep a report or return the slot prevents
the wait. Ordinary cleanup recovery still applies.

### One record per return

The journal keeps one row per return. Reusing the same row would overwrite the previous deadline, checkpoint
and launch decision, and let an old page mistake a new wait for the one it showed. Each edit names the return
and keeps the previous deadline. A unique task and ordinal pair limits the history to two rows. A partial
unique index allows only one grant, wait, claim or unresolved refusal. The second row must start pending,
from the finished first row's child, with the same expiry and remaining balances. Migration 0070 preserves
the older grant, waiting checkpoint and CLI edits, using the task id for the first return's id.
At run close a single transaction checks consent and time again, records the report hash and launch charges,
and arms the wait.
A waiting run is finished (`done`), with a separate pending check-in. It creates no message, cursor movement,
question or `task.ended` delivery.
A new instruction replaces the pending return. A reply after claim uses the ordinary running task inbox.
Even a fetched reply wins over another wait. Only a report can answer it (§44). Stop wins.

Spend a return **at acceptance**, including a wait later cancelled. Only the first returning run can ask
again, once, at its own clean close. Its child starts from this new checkpoint and balance. No reply,
cancellation, fresh session or failed start restores a return. Earlier one-return submissions keep their limit.

The existing loop wait compares UTC against the journal on its normal steps even without idle pacing. A crossed
deadline wakes a live tick subject to pause and the minimum gap. A manual tick can still run. Every live tick
considers overdue work after ordinary tasks, even on restart. A capacity, disk, model, clone or pool hold waits
for the next tick without repeated immediate wakes. A dry tick only logs. Changes invalidate carried waits.
The timer promises no free slot.

Under the dispatch lock the usual guards and a new lease precede the conditional claim. Insert the child and
claim in one transaction. Never reopen a claim, even for a provable non-start. Reconcile can settle
the recorded run without guessing which side of spawn a dead starter reached. A permanent refusal raises
`check_in_refused` until reply or stop. If the first return runs but its request for a second is refused,
the first row keeps the reason prefixed with `next:`. This names the refused request without recording a
second acceptance or renumbering the run. A third request or failed continuation earns no retry. A rejected
wait on the final leg rules out the missing-result retry before another model invocation.

Reserve active and setup seconds at the first start. Charge elapsed monotonic seconds, rounded up, including
both attempts to obtain a result. Subtract checkout and launch preparation from setup separately. The agent,
plugin and missing-result retry get at most the remaining active allowance, any tighter current limit and the
time to 48 hours after first start. Refuse with less than a minute of active time or no setup time left.

### Returning to the work

At each claim, fetch the same remote and check the same base branch. Its tip may have advanced while the task
waited. Require the last saved commit to be an ancestor of the fetched tip (`git merge-base --is-ancestor` with
replacement objects disabled). A missing branch, changed destination or ancestry we cannot prove stops the
return. Record the exact tip with the claim. Check it again before launch, even if another fetch has moved
the local tracking ref too.

A pushed task branch must still have its saved head. Check it out there and leave incoming changes on the
base. If the task had no branch, require it still to be absent and start from the claimed base. When the base
advances, canopy names both commits in the handoff. Only the branchless checkout moves with it. Start that
checkout fresh (`base moved`) because the session's observations may describe different files. Even an
identical tree can have new history. The unchanged task head remains eligible for continuation.

Recheck the local checkout, report hash and project config on either path. Copy only the report from the
run that asked to return. If it left none, restore none, even when an older run kept one. Tasks have one
repository and no desk, PR cursor or plan approval to restore. canopy's pool tries the old slot first if
reusable. Treehouse chooses its own slot. Neither waits for the old one.

The narrow continuation path uses a private standalone OpenCode 2.6.7 database from the first launch, under
the operator's runtime data directory in `canopy-tasks`. Use it only with a fixed non-router model, a provider
configured independently of a shared login, a plain configuration and no sandbox or attachments. Compare
the canonical directory, git project (one root commit matching the export), prompt including notice, configuration,
snapshot, tools, model, runtime and canopy build. Match the existing session export to the user turn and all
priced reply ids from each launch. Bind the entire closed database by digest. Move it to an exclusive new name and
verify again before passing the id to `runtime.invocation.continuing`. This trusts the unsandboxed local account (T4).

Each launch keeps its own token counts and reply ids. A delayed read cannot assign a whole conversation to
any run. Missing evidence leaves unavailable charges unknown. Sessions reads the
database once for the combined total. No new reader splits old, partial, compacted or multi-model histories.

If only continuity fails, record why and start fresh with the current instructions. Both paths get the current
contract, time and remaining budget, and at most 1 KiB of quoted data from the journal with the reason, intent,
verified heads and report reference. Continuation adds just this turn. Cache hits are never assumed.

### Controls

The Work board, task list, task page and `canopy status` show the first or second return in local time,
how soon or late it is, the reason, next step, any hold and both remaining budgets. The task's run history
shows each cost and session decision. `canopy show task:N` adds UTC, run ids and the edit log.

- **Start now** (`canopy check-in wake task:N`) makes the return due for a live tick.
- **Postpone** (`canopy check-in postpone task:N WHEN`) moves it later within the same bounds from now,
  before expiry. The browser converts local time to an instant with offset.
- **Cancel check-in** (`canopy check-in cancel task:N`) retires the return. It remains spent.

The signed-in browser sends the task, pending id and revision. Compare all three inside the same writer
transaction that records the previous deadline, action, channel and time. Edits and changed holds advance
the revision. A replacement wait has its own id even if its revision is the same. A claim removes the
controls and shows the live run and ordinary stop. Refusal or expiry raises one Attention item with the
reason and a way to reply. A reply or stop clears it.

OpenCode 1, multi-model continuation, plans, tickets and event-triggered returns remain outside this scope.

[Later stages](../roadmap/M82-check-ins.md) · [Trust](../TRUST_MODEL.md#scheduled-check-ins)
· [Session trials](../MEASUREMENTS.md#2026-12-27-m82-opening-a-session-again)
· [Cache costs](../MEASUREMENTS.md#2026-12-27-m82-the-cost-of-keeping-a-prefix) · [Design map](README.md)
