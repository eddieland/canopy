# One-off tasks

Part of the canopy design, normative like all of it: work the operator hands canopy in their own words, about no
ticket. Sections are numbered across the whole design; the [README](README.md) has the map. Previous: [The overseer
reads the journal](READING_THE_JOURNAL.md). Next: [The harness decides](HARNESS_DECIDES.md).

## 36. One-off tasks

Built (ROADMAP M61), and checked against the fakes; its live check is SCENARIOS S77.

A **task** is one-off work the operator submits in canopy, in their own words, about no ticket: exploring a question in
the code, trying an approach, or planning the tickets that should follow. A worker runs it once in a worktree of one
repository. What it leaves is a report, a branch, and perhaps a draft PR and some tickets, all of throwaway quality
until the operator gives them a pass of their own. A task is private like a started ticket (§22): its conversation
never touches the tracker. It is neither a ticket, which a label or a start authorizes and the loop drives to a PR, nor
a chore (§19), which recurs, reads only, and reports findings.

### Submitting

The operator submits a task's text, naming the repository when the workspace has more than one; `task:N` names it
afterwards (D075). The submission is the authorization: only the operator's channels write it, the CLI and the web UI
behind the listener secret, refused inside a tick or any agent's run (TRUST_MODEL T1), and its text is the operator's
instruction; a reply and a stop take the same channels. A task never reaches the overseer, which neither sees its
text nor decides whether it runs, so no tracker or PR text can start, steer, or stop one.

### Starting

A submitted task waits for the next tick, which starts it in code, before the overseer runs, oldest first; a dry run
starts nothing (D036). Guards in code hold it (§4): one run per task at a time, and task runs count against
`capacity.max_workers` with everything else, of which `capacity.max_tasks` may be tasks, so tickets are not starved. A
task the guards hold waits, rather than being refused; the operator's submission or reply ends the loop's wait (§22).
Each run follows an operator's word. [§50](CHECK_INS.md) proposes letting that word cover a bounded return after a
wait. A run that fails stays failed until the operator replies.

### The run

A task's run leases a slot in its repository's pool (§18), starts from the task's branch once one is pushed and from the
base branch before that, and runs the private worker's definition (§22) with a prompt of its own: the operator's text
and replies as instructions, earlier runs' summaries and the latest report as data, and the result contract. Reconcile
(§6) treats a task's run as a worker's, so one whose process died is closed and its slot returned. canopy names its
branch, `<branch_prefix>task/N`, a shape no ticket's branch can take (§8), so nothing that reads canopy's branches
mistakes it for a ticket's work. The prompt names that branch, so a planning task's tickets can say where its code is.
Push verification (§8) holds the run to it as to a ticket's, and it is never pushed with force, whatever `trust.rebase`
says: it has no base to keep up with, and a ticket may already cite its commits. A run that commits nothing pushes
nothing, and that is not a failure.

The loop never adopts a task's branch. A ticket uses it by naming it in its text, and that ticket's worker reads it as
it reads any branch of the repository; so each run's pushed head commit is kept and shown, for a ticket to cite exactly
after later replies move the branch, with the range it went from and to and its diffs, as a worker run's are (§45).

- It may open one PR for its branch, a draft, only when the operator's text asks for one. canopy never drives it: no
  `resume`, no CI fix, no review reply. It is the operator's PR like any other, so it is reviewed only when
  `review.query` or a request names it (§21), which is one way to give it its pass.
- It may file tickets only when its submission names a tracker project, and only in that project, with no queue label,
  as follow-ups are filed (§18), at most `policy.max_follow_ups` per run. They authorize nothing; canopy records their
  keys against the task, checking only their text (D003), and the operator labels or starts the ones worth working. A
  reported key outside the named project, as far as its text shows, or past the bound, or any key from a task that
  names none, is not recorded and raises `task_ticket_unrecorded` (§14) until the operator replies to the task or
  stops it, so a steered worker's ticket elsewhere is not silent; the item names the task and how many, and
  `canopy show` the keys. One it files and never reports is T6's residual for follow-ups, unchanged.
- It may leave a report, a markdown file at the slot's root, excluded from git. canopy keeps it as it keeps a plan
  (§25): an operator-only file in the state directory, copied out before the slot is returned, never read through a
  link, never sent anywhere. The next run gets a copy, as a worker gets its plan. The result's summary stays short;
  the report holds what a planning or exploring task found.

Result contract, the arguments of its `result` call (§13), validated (D026); anything else is `unknown`:

```json
{"status":"done|blocked|failed","summary":"...","question":"<only when blocked>","branch":"<only when pushed>","prs":["..."],"created":["..."]}
```

### The conversation

A reply to a task (§22) queues its next run, which continues its branch, or starts one if none was pushed. A `blocked`
run's question raises `awaiting_reply` for the task (§14) until the operator replies; the item names the task, not the
question, which the operator reads in canopy. Stopping a task ends its run as `canopy stop` ends a ticket's, and drops
what was queued; it is never deleted, so its runs, report, and spend stay to read.

Each run that ends is a `task.ended` event (§20) with its summary, its question when `blocked`, its branch, pushed head
commit, PR, and the tickets recorded from it, never its report. Its group, `tasks`, reaches only the sinks the operator
lists it for, as `runs` does: a task's work is private, and a sink's audience may not be.

### Trust model changes

TRUST_MODEL holds them: T1 (a task's text and replies are the operator's, written only through the operator's
channels; its summaries, questions, and reports are data; its branch is never pushed with force, whatever
`trust.rebase` says), T3
(`capacity.max_tasks`, one run per task, one run per operator word), and T6 (a task's worker is the private worker,
which may also open a PR for its own branch and file unlabeled tickets in the project its submission names; the PR's
draft state and the project are the prompt's rules, a ticket reported outside the project is caught after the run, and,
as on a private ticket, only its create tool writes to the tracker, which on GitHub also edits issues; `task.ended`
reaches only sinks that list its group).

### Open

- A task across several repositories, in a desk (§18), when one asks for it.
