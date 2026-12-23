# Prompts, one per idea

Each block below is a whole prompt: paste it into a fresh session on this repository. The numbers match
[the ranked list](README.md#the-ranked-list). Every prompt ends in one open draft PR and merges nothing.

Ideas marked **your decision** change trust, security, or what the loop may do. Pasting the prompt is your ask to build
it; merging the PR is your approval.

File and function names are as of [6a195ec](https://github.com/eddieland/canopy/commit/6a195ec), so each prompt has the
session check them first.

## 1. Hold new runs while the provider is down

**Your decision.** Size M. Milestone M82, stage 1. [#2655](https://github.com/eddieland/canopy/pull/2655) is open and
builds a narrower form, off by default, in which a run that crashed does not count: decide on that one first.

```text
Build issue #2618 in eddieland/canopy, "Hold new runs while the runtime is failing every run the same way". I am the
operator and I am asking for it. Follow AGENTS.md, and read the issue whole: it has the rule, the config keys, and a
"Done when" list, which is the acceptance test.

First check that nothing on main already does this, and that the files it names still exist. If the code has moved,
keep the behavior and say in the PR what you changed from the issue.

Limits:
- The check is in the harness, derived from the journal. No agent can clear it, and no attempt is given back (D030).
- Runs only. Leave reviews and chores for later.
- Do not read a reset time out of a provider's error message.

Add the scenario tests the issue lists, a mock journal state for the new attention item, and the guide's line about it.
Mark the matching open question in docs/PRIOR_ART.md as answered. Open one draft PR and do not merge it.
```

## 2. Record what a returned worktree threw away

Size S. Milestone M83, stage 1.

```text
In eddieland/canopy, a slot goes back to the pool with `return --force`, which discards whatever the run did not commit,
and nothing records it. Make the run say so. Follow AGENTS.md.

Behavior: when a worker's or a task's run ends, before its slots are returned, look in each slot for tracked files with
uncommitted changes. If there are any, add one short line to the run's harness note, such as "api: 3 tracked files left
uncommitted, such as a.py, b.py". Name at most three paths. A clean slot adds nothing. If the check fails, say that it
failed rather than reading as clean.

Where to look: src/canopy/runs/worker.py, after the push check that calls checkpoint.ensure_pushed.

Limits:
- Paths only, never contents. An agent chose the file names, so put them through the helper in src/canopy/infra/text.py
  that keeps text on one line and drops control characters, and bound the length.
- Every git command goes through the slot's hardened git (hostgit), as its neighbors do.
- Where canopy already refuses to run git because the worker rewrote the slot's git directory, run none.
- Leave untracked files out, since build output would drown the signal. Say so in the PR.
- No migration, and no change to what is discarded.

Tests, with the scenario fixture: a worker that edits a tracked file and does not commit; a clean run; a file name with
a control character; a run that times out in the middle of an edit. Open one draft PR and do not merge it.
```

## 3. Stop re-running an `implement` that pushed nothing

Size S. Milestone M82, stage 2.

```text
In eddieland/canopy, an `implement` run whose worker reports done, but which made no commit and has no branch on origin,
is recorded as `done`. The ticket then reads as ready and is dispatched again until its attempts run out. Fix that.
Follow AGENTS.md.

First reproduce it with a scenario test: a worker that reports done and pushes nothing, then a second tick.

Then make that run end in a state that raises attention and does not start again by itself. The smallest way is to close
it as `unpushed`, with the note "the worker reported done, but pushed no branch and made no commit", since attention
already covers `unpushed`. Check what else counts `unpushed` runs, such as the trials and health reports. If reusing it
would mislead one of them, say so in the PR and propose a separate status instead of adding it quietly.

Limits: only `implement`. A `resume` may rightly commit nothing, and plans and tasks are unchanged. A joint run counts
as empty only if every repository is.

Tests: the story above; a `resume` that commits nothing and still ends `done`; a joint run that pushed in one
repository. Mark the gap in docs/PRIOR_ART.md as closed. Open one draft PR and do not merge it.
```

## 4. Try Paseo beside canopy for two weeks

Size S, no code. Your own time, on your own machine.

```text
Help me run a two-week trial of Paseo beside canopy, on my own computer. Read docs/field-report/README.md, the Paseo
section, first. canopy keeps the ticket loop; Paseo is only for sessions I steer myself and for my phone.

1. Read Paseo's current install and security docs and changelog, since it changes every couple of days. Tell me what
   you will install and wait for my yes before installing anything.
2. Set it up with a daemon password, the relay off, and Hub not installed. For my phone, use my own private network.
3. Check that the two do not collide: ports (canopy 8765, Paseo 6767), worktree folders, and that Paseo writes nothing
   into the configuration canopy's workers read.
4. Do not open a worktree canopy has leased, and do not import or resume a canopy worker's session in Paseo. Its agent
   rules may be missing there. If I ask for that later, test it on a toy repository first.
5. Give me a one-line daily log: did I open it, from where, and for what.

After ten working days, read the log with me. Keep Paseo if I opened it on five or more of them. If I mostly used it to
answer canopy from my phone, draft a phone-width attention page for canopy instead. Write the result as a dated note in
docs/PRIOR_ART.md, in one draft PR.
```

## 5. Check the cost figures for double counting

Size S. A measurement.

```text
Check that eddieland/canopy's cost and token figures are right. Every report rests on them, and other tools' changelogs
list the same mistakes again and again. Follow AGENTS.md. This is a measurement: change no code unless you find a bug.

I will run anything that needs my real journal, so write read-only queries and give them to me one at a time. Test them
first on a journal built from the migrations.

Check each, and say pass, fail, or cannot tell, with the evidence:
- a resumed or forked session does not count its parent's cost again;
- a retried model call is counted once;
- subagent and compaction calls are counted, once;
- a run that pushed to two PRs is not added twice in any total that is meant to add up;
- a run with no reported cost is shown as missing, not as zero;
- a day's total uses the same time zone on every page.

Compare a few sessions with what the runtime's own record says. Record the result as a dated section in
docs/MEASUREMENTS.md. If you find a bug, fix it in its own draft PR with a failing test first, and leave report pages to
whoever is working on them. Merge nothing.
```

## 6. Give M77 a turn signal and a strict ready list

Size S. Changes a draft milestone only. M77's first stage is PRs #2764 to #2767: the first is merged, the rest are
open, and #2767 edits the same file, so settle those first.

```text
Improve the draft milestone docs/roadmap/M77-a-review-queue.md in eddieland/canopy with three ideas from other tools.
Change only that file: build nothing. Follow AGENTS.md. First read PRs #2764 to #2767, which build its first stage:
if one already settles an idea below, leave that idea out and say so.

1. Whose turn it is, as a value signal. Gerrit keeps an "attention set" for each change: being asked for a review makes
   it your turn, replying passes the turn, a new push alone does not, and bots never hold it. The clock is how long it
   has been your turn, not how old the PR is.
   https://github.com/GerritCodeReview/gerrit/blob/master/Documentation/user-attention-set.txt
2. "Ready to approve" as a list of checks that must all pass, each shown with its result, and a check that cannot be
   read counts as failed. PR-Agent does this and lets the model only make the verdict stricter. Add two checks M77
   lacks: the PR is up to date with its base, and the review covered the whole diff.
   https://github.com/qodo-ai/pr-agent/blob/main/docs/docs/commands/review.md
3. Facts about the shape of the diff, worked out in code, as a fourth answer to M77's open question on whether a model
   must sort: only formatting changed, only a rename, or a sensitive path touched. Add it to stage 0's comparison. The
   reading guide in docs/roadmap/M81-a-reading-guide.md plans to list generated files, pure moves, and deletions worked
   out in code: point to it for those, and do not define them twice.

Say for each whether the journal already has the data. Keep the milestone's order, its trust paragraph, and "canopy
approves nothing". Keep it as short as it is now by tightening other lines. List the choices that are mine under Open.
Open one draft PR and do not merge it.
```

## 7. Watch merged work for reverts and follow-up fixes

Size M. Milestone M84. Start with the count.

```text
I want to know whether work canopy merged held up. Read "M84. After the merge" in docs/field-report/MILESTONES.md in
eddieland/canopy, and do only its stage 0. Follow AGENTS.md. Build no feature yet.

Write a read-only script or a few commands I can run on my own machine. For the loop's PRs merged in the last 90 days,
from the journal's observed_prs and ticket_units tables, they look in each repository's base branch for:
- a commit whose message says "This reverts commit <id>", naming the PR's merge commit, or a merged PR that says it
  reverts that PR's number;
- a later canopy ticket that changed one of the same hand-written files within 30 days (run_change_files).

canopy does not store the commit a PR merged as, so find it with my own `gh` login or from git, and say which. Report
the counts, and list the PRs, so I can say which second kinds were real fixes.

Write the result up as a dated section in docs/MEASUREMENTS.md, with one line on whether stages 1 and 2 are worth
building. Open one draft PR and do not merge it.
```

## 8. Keep workspace files off canopy's import path

**Your decision:** it hardens trust rule T7 and removes nothing. Size S.

```text
In eddieland/canopy, detached processes start as `python -m canopy ...` with the workspace's root as their working
directory. Python puts that directory first on its import path, so a file there named `inspect.py`, or a folder named
`canopy`, would be imported in place of the real one, on the host and outside any sandbox. canopy's MCP servers already
pass `-P`, which prevents this. Make every start do the same. Follow AGENTS.md.

The six places, to check first: chores/start.py, reviews/start.py, loop/daemon.py, runs/dispatch.py,
runs/epic_starts.py, and runs/task_starts.py, all under src/canopy.

- Put one constant in infra/procs.py for "this installation's canopy": (sys.executable, "-P", "-m", "canopy"). Build all
  six command lines from it. Use it for the MCP servers' commands too if that stays small.
- Add a real-process test: a temporary folder holding an `inspect.py` that raises, where canopy's `--version` works
  through the constant and fails without `-P`.
- Add a check to tests/canopy/test_layers.py that fails on any new `"-m", "canopy"` without it.
- Update the sentence in docs/design/README.md that says how detached processes start, and mark the gap in
  docs/PRIOR_ART.md as closed.

An earlier trial of this change passed its tests and lint, so expect no surprises. If there is one, stop and say so.
Open one draft PR, say in its summary that it is trust hardening, and do not merge it.
```

## 9. Remove one worktree's record, not every missing one

Size S. Before M45 makes canopy's own pool the default.

```text
In eddieland/canopy, canopy's own pool (src/canopy/core/pool.py) runs a bare `git worktree prune` in two places: when it
makes a new slot, and when it forgets a slot whose directory is gone. A bare prune drops the record of every worktree
whose directory is missing at that moment, not just the one meant. In a throwaway repository, a worktree that came back
afterwards was "not a git repository", and `git worktree repair` could not fix it. Follow AGENTS.md.

First write a pool contract case that fails: two slots, the second's directory moved away for a moment, the first
forgotten or a third made, the second moved back, and still a working worktree.

Then fix both places to act on one path: `git worktree remove --force <path>` for a slot that is gone, and
`git worktree add --force <path>` where a stale record blocks a new one. Check that each does what you expect on the git
versions canopy supports, for a missing directory and for a locked worktree.

If the case cannot be made to fail, change nothing and tell me why. Run the pool contract tests against every pool they
cover. If treehouse behaves differently, record that in the case as M45 asks. Open one draft PR and do not merge it.
```

## 10. Put the reviewer's record on the Reviews page

Size S to M. Report code, so check with the reports session first.

```text
In eddieland/canopy, `canopy review noise` already counts what became of each finding canopy's reviewer made: fixed,
declined, dismissed and why, or neither, by severity, persona, and model. It is only in the terminal and has no trend.
Show it on the web UI's Reviews page. Follow AGENTS.md and ui/AGENTS.md.

First look at open PRs and recent commits for the reports pages. Another session has been working there. If it already
covers this, stop and tell me.

- Use the tally in src/canopy/reviews/noise.py as it is. Do not count it a second way.
- Show a table by severity, and the share fixed by month. Put the count beside every rate, show a dash and not a zero
  where there is nothing, and mark fewer than ten findings as too few.
- Keep "neither" visible: a large share there means the other rates rest on little.
- Say in one line on the page that "fixed" is the worker's own answer, not a check of the code.
- No single score, and no model that judges.

Add the state to the mock journal, a line to the guide's reports page, and the tests both AGENTS files ask for. Open one
draft PR with a screenshot, and do not merge it.
```

## 11. Compare "pass" claims with what CI then said

Size M. Measure first.

```text
In eddieland/canopy, workers answer a checklist before they push (M66), and canopy later sees CI's result for the same
commit. I want to know how often a worker says "pass" and CI then fails. Follow AGENTS.md. Measure first, build nothing.

Write read-only queries over the journal, tested on one built from the migrations, that I can run on mine. Join
checklist_answers (answer) and checklist_pushes (pushed_sha) to observed_check_runs (head_sha, conclusion). For each
pushed commit give: the items answered pass or fixed, the checks that failed, and the worker's model from run_models.

Take care:
- Only some checklist items match a check. List the pairs you used and let me correct them; do not guess from names.
- Leave out failures later judged flaky, cancelled checks, and failures also present on the base branch where you can
  tell.
- Check results are deleted after 90 days, so say what window you have.
- Show counts, not only rates, and do not rank models on fewer than ten commits each.

Write the result as a dated section in docs/MEASUREMENTS.md, and say whether it deserves a place on the Checklist page.
Open one draft PR and do not merge it.
```

## 12. Hold new tickets while many PRs wait on you

**Your decision.** Size M. Milestone M85, stages 0 and 2.

```text
I may be the bottleneck in my own loop. Read "M85. The operator's time is the limit" in docs/field-report/MILESTONES.md
in eddieland/canopy, and do only its stage 0. Follow AGENTS.md. Build nothing yet.

Write read-only queries, tested on a journal built from the migrations, that I can run on mine. For each day of the last
60: how many of the loop's PRs were open and waiting on a person, split into waiting on me and waiting on a coworker
where the journal can tell. Then compare how long PRs took to merge when many were waiting with when few were.

Say what the journal cannot tell: phases are kept 90 days, and nights and weekends count as waiting. Do not claim that
one causes the other.

Record it as a dated section in docs/MEASUREMENTS.md. End with a yes or no on whether a limit on waiting PRs would have
held anything back, on how many days, and at what number. I will decide from that whether to build stage 2. Open one
draft PR and do not merge it.
```

## 13. Order attention by what one answer releases

Size M. Milestone M85, stage 1.

```text
In eddieland/canopy, the attention list shows what needs me, but not which answer would release the most work. Add that.
Follow AGENTS.md and ui/AGENTS.md. I am asking for it directly.

For each item, work out in code how much is held up behind it: tickets that depend on this one, PRs stacked on its PR,
and tickets that share its epic's unapproved plan. Show it on the item in plain words, such as "releases 3 tickets", and
say nothing when it is none. Offer that order as a way to sort the web UI's list and `canopy status`, and keep today's
order as the default.

Limits: only from facts in the journal, and no model. Do not add a score or weights: sort by the count, then by how long
it has waited. If working it out makes the page slow on a large journal, say so rather than caching it quietly.

Tests: a chain of dependent tickets, a stack of PRs, an item that releases nothing, two equal items, and a dependency
loop, which must end. Add the state to the mock journal and a line to the guide's attention page. Open one draft PR with
a screenshot, and do not merge it.
```

## 14. Wrap up a run whose ticket closed

**Your decision:** it gives the loop a new action. Size M. Milestone M82, stage 4.

```text
In eddieland/canopy, a run keeps going, and still pushes, after its ticket is closed or loses its queue label. Have the
harness ask such a run to wrap up. Follow AGENTS.md, and read docs/TRUST_MODEL.md T1 and T3 first.

- Act only on a fresh reading of the tracker that shows the ticket closed, or without any of `tracker.labels`. A
  missing, failed, or old reading does nothing.
- Use the existing wrap-up request (src/canopy/runs/halt.py), once per run. Never kill the run.
- Record the decision in the journal with its reason, so I can see why a run ended early.
- A private ticket and a task have no tracker state, so leave them alone.

Check whether a ticket canopy itself marked done could trigger this on its own last run, and rule that out with a test.

Tests: a ticket closed during its run and asked once over several ticks; a label removed; a stale reading; a reading
that failed; a dry run, which only records. Open one draft PR. Say in its summary what this newly lets the loop do, and
do not merge it.
```

## 15. Do not count a repeated CI failure at the same commit as new

Size S to M. Milestone M82, stage 3.

```text
In eddieland/canopy, each CI check run has its own number, so when someone re-runs a failed check and it fails again at
the same commit, canopy counts a new failure and can start another `resume`. See `_ci` in src/canopy/loop/phases.py.
Follow AGENTS.md.

First write a failing test: one check fails twice at one commit, and the ticket was already resumed for the first.

Then count a failure as new only if the same check has not already failed at that commit before the unit's `ci` cursor.
Check that the earlier runs at that commit are really available where `_ci` looks. If they are not, say so before adding
a query.

Keep these working, each with a test: a failure at a new commit counts; a different check failing at the same commit
counts; a check that passed and then failed at the same commit counts; canopy's flaky re-runs behave as before.

One thing changes for me: re-running a failed check by hand no longer wakes the worker. Say so in the PR, and tell me
what I should do instead. Open one draft PR and do not merge it.
```

## 16. Let the web UI listen on a Tailscale IPv4 address

**Your decision:** it widens a listener rule, T8. Size S.

```text
In eddieland/canopy, `[serve] bind` accepts loopback and private addresses only (listen_address in
src/canopy/core/config.py). Tailscale gives machines IPv4 addresses in 100.64.0.0/10, which Python does not call
private, so canopy refuses them as public. Its IPv6 addresses are accepted. Allow the IPv4 range. Follow AGENTS.md, and
read TRUST_MODEL T8 and D055 first.

- Accept an address in 100.64.0.0/10 only when it is written out in the private config. Nothing else about binding
  changes: no wildcard and no host name, and the listener secret is still required.
- That range is also used by internet providers for shared addresses, so it is not proof of a private network. Say so in
  the error or the setup docs, wherever the operator will see it.
- Tell me how the Host check treats a Tailscale machine name, but do not loosen it in this PR.

Tests: addresses at both ends of the range and just outside it, and the existing refusals unchanged. Update T8's
sentence to say exactly what is now allowed. Open one draft PR. Say in its summary what it newly exposes, and do not
merge it.
```

## 17. Withhold environment variables you name from agents

**Your decision:** T2 and T4. Size S to M.

```text
In eddieland/canopy, every agent inherits my whole environment, tokens included, apart from a few names about my editor
and display (src/canopy/core/agent_env.py). Let me name variables that agents must not get. Follow AGENTS.md, and read
TRUST_MODEL T2, T4, and T7 first.

First, show me the problem without showing me a secret: a command that prints only the NAMES an agent would inherit.
Never print or log a value.

Then add one private config key, a list of names and prefixes, empty by default, that is removed from the environment of
workers, planners, reviewers, chores, and the overseer. The workspace's shared file may not set it. Apply it in the same
place as today's built-in list, so the sandboxed and unsandboxed paths both get it.

Do not switch to a list of allowed names in this PR: a missing one would break runs in ways that are hard to see. Say in
the docs that removing a variable `gh` or an MCP server needs will make runs fail, and what the failure looks like.

Tests: a name, a prefix, an empty list, the key refused in the shared file, and each kind of agent. Open one draft PR
and do not merge it.
```

## 18. Show how much of a subscription is left

Size S to find out. Worth nothing if your models are billed by use.

```text
Find out whether eddieland/canopy could show how much of a model subscription is left before it resets. Build nothing.
Follow AGENTS.md, and read TRUST_MODEL T2 and D003 first: canopy never reads or stores a token.

First ask me one question: do any of my models run on a subscription with 5-hour or weekly limits, or are they all
billed by use? If all are billed by use, stop there.

Otherwise find out, from source and docs, and say which:
- whether OpenCode reports a plan's usage or reset time anywhere a program can read;
- whether a separate program I already log in to could print it as JSON, as `paseo usage` does, so canopy runs a command
  and holds no login;
- whether the provider allows that use of its login.

Answer in chat, with links and one recommendation. Open a PR only if I ask for one.
```

## The ten report ideas

[REPORT_IDEAS.md](REPORT_IDEAS.md) was written for the session building reports. For any idea it has not taken, put the
idea's number in the first line:

```text
Build report idea number N from docs/field-report/REPORT_IDEAS.md in eddieland/canopy. Follow AGENTS.md and
ui/AGENTS.md. I am asking for it directly.

First check the open PRs and the reports pages on main. Another session has been adding reports, so if this one exists,
stop and tell me.

Take the idea's Question, Show, Reads, and Careful lines as the brief, with the four rules under "Ideas, best first".
Check that every table and column under Reads still exists. If the journal cannot answer the question as written, tell
me what it can answer before you build.

Read only from the journal: no model, no network, and no new table unless you explain why. Add the state to the mock
journal, tests for the counts and for an empty journal, and a section in the guide's reports page saying how each figure
is worked out. Open one draft PR with a screenshot, and do not merge it.
```
