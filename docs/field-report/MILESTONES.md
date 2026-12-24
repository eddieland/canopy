# Proposed milestones

Drafted 2026-12-23 from the [field report](README.md), in the roadmap's format. **All four are proposed.** They are here
and not in `docs/roadmap/`, so that no agent working the roadmap in order starts one before you accept it. They start at
M82 because the four before it are taken: M78, explorations, by an open PR
([#2815](https://github.com/eddieland/canopy/pull/2815)); and on the roadmap, M79, evals
([#2816](https://github.com/eddieland/canopy/pull/2816)), and M80 and M81, derisking briefs and a reading guide
([#2819](https://github.com/eddieland/canopy/pull/2819)). None of those covers a proposal here. Where one touches it,
the proposal says so.

To accept one, move it to its own file in `docs/roadmap/`, add its line to that directory's `README.md`, and change its
status to `not started.` I suggest this order: M82, M83, M84, then M85 only if its measurement supports it.

| Milestone | What it gets you | Ideas |
| --- | --- | --- |
| M82 | A bad night at the provider no longer uses up your tickets' attempts | 1, 3, 14, 15 |
| M83 | Work left in a worktree is never lost without a record | 2, 9 |
| M84 | You see which merged work was reverted or fixed again | 7 |
| M85 | The loop stops opening PRs faster than you can read them | 12, 13 |

## M82. Failures that are not the ticket's (proposed)

REQUIREMENTS R1 and R4, DESIGN §7, §8, §14, and §15, TRUST_MODEL T3, D030.

An attempt is meant to count a try at the ticket. Today it also counts a provider outage, a run that did nothing, and a
CI job someone ran again. Each spends attempts that never reset, and the ticket then waits on the operator.

Each stage is its own PR, and each is useful alone.

- **Stage 1, an outage holds new runs.** As designed in
  [#2618](https://github.com/eddieland/canopy/issues/2618): when the last few runs, across at least two tickets, all
  failed before the agent did anything, dispatch is refused for a set time, and one run is then let through as a probe.
  One attention item covers the outage. No attempt is given back. A narrower form, off by
  default, is open in [#2655](https://github.com/eddieland/canopy/pull/2655): a run that crashed does not count there.
- **Stage 2, a run that did nothing says so.** An `implement` that reports `done` with no branch on origin and no commit
  is recorded apart from `done` and raises attention, instead of starting again. A `resume` may rightly commit nothing.
- **Stage 3, a repeated CI failure at one commit is one failure.** The same check failing again at a commit already
  answered starts no new `resume`.
- **Stage 4, a run stops being useful when its ticket closes.** When a fresh reading shows the ticket closed or without
  its queue label, the harness asks the run to wrap up, once. It does not kill it.

**Open, the operator's to settle:** whether stage 4 is wanted at all, since the loop would end work on its own reading
of the tracker; and whether a run refused by the provider should spend an attempt. Kept here: it does.

**Tests with the fakes:** three tickets failing at once, then a fourth refused with its attempts unchanged; the probe
working, and failing; one ticket failing alone, which holds nothing; an `implement` that pushes nothing; a check failing
twice at one commit, then at a new one; a ticket closed during its run, asked once.

Accept: with the worker's model set to one that always refuses, a live queue of four tickets starts no more than the
configured number of runs, raises one item, and picks up again by itself once the model is put back. Stage 2: a live
ticket whose work is already on the base branch ends with an attention item and one run, not several.

Status: proposed 2026-12-23, not accepted.

## M83. Nothing lost with a worktree (proposed)

REQUIREMENTS R2, DESIGN §8, §18, and §23, TRUST_MODEL T1, T3, and T4, D002, D107. Beside M45, which replaces the pool.

A slot goes back to the pool by force. Whatever the run did not commit is gone, and the journal does not say so. That is
the right default, since the pushed branch is the checkpoint, but a run that crashed or timed out may have had an hour
of work there.

- **Stage 1, say what was there.** Before a slot is returned, the run's note names how many tracked files were left
  uncommitted and a few of their paths, never their contents. A failed check says that it failed.
- **Stage 2, measure.** Two weeks of stage 1, for `MEASUREMENTS.md`: how often, after which run statuses, and how large.
- **Stage 3, keep it, if stage 2 says it matters.** For a run that crashed, timed out, or was stopped, save a bounded
  patch beside its log, retired as the log is, and link it on the run's page. Never a git ref or a pushed branch: slots
  share refs, so another agent could read it, and a push is a public act nobody approved.
- **Beside them, for M45's pool:** a slot's worktree record is removed by its path, never by a prune of every record
  whose directory is missing at that moment.

**Rejected:** committing the leftovers for the worker, which would publish work it never called finished.

**Open:** stage 3 reopens a line under Rejected in `docs/design/RUN_CHANGES.md`, and a patch can hold a secret the
worker wrote to a file. The operator settles both before it is built.

**Tests with the fakes:** a run that edits a tracked file and does not commit; a file name with control characters; a
clean run, whose note says nothing; a slot whose git directory was rewritten, where no git is run; two slots, one
missing for a moment, whose record survives.

Accept: live, a worker stopped in the middle of an edit leaves a note naming the file. Stage 2's figures are in
`MEASUREMENTS.md` before stage 3 starts.

Status: proposed 2026-12-23, not accepted.

## M84. After the merge (proposed)

REQUIREMENTS R5, DESIGN §13, §22, and §30, TRUST_MODEL T1 and T2, D003.

canopy stops looking at a PR once it merges, so it cannot say whether the work held up. Several tools now report this.
canopy can do it from facts, because it knows which commits its own runs made.

- **Stage 0, count by hand.** From the operator's repositories, with no code shipped: how many of the loop's merged PRs
  in the last 90 days were later reverted, or had a line fixed again within 30 days. If the answer is close to none,
  stop here and record it.
- **Stage 1, reverts.** The GitHub connector also reads the commit a PR merged as. For 30 days after a merge, canopy
  looks in the base branch's history, already fetched into the clone, for git's own "This reverts commit" line naming
  it. A hit is a fact in the journal, shown on the ticket and its PR.
- **Stage 2, the list.** A report lists merged work that was reverted, or whose files another of canopy's tickets
  changed within 30 days, as pairs to read. It never calls the second kind a defect.

canopy only reports: it reopens no ticket and starts no run. A commit's message is someone else's text, so only the
commit id in it is read, and it is matched against commits canopy already knows (T1).

**Beside M79** ([#2816](https://github.com/eddieland/canopy/pull/2816)): its eval set scores the reviewer on PRs that
were later reverted. A revert found here, on a PR canopy's reviewer had called clean, is a case to offer it. The scoring
stays there.

**Rejected:** a model that judges whether a later change was a fix; tracking each line's survival, which needs far more
data than the question is worth to one operator.

**Tests with the fakes:** a revert found, one naming an unknown commit ignored, one made after 30 days left out, a
revert of a revert, and a repository whose clone is not fetched, which reads as unknown rather than none.

Accept: stage 0's count is in `MEASUREMENTS.md`. Live, a PR reverted on purpose in the toy workspace is listed after the
next tick that fetches.

Status: proposed 2026-12-23, not accepted.

## M85. The operator's time is the limit (proposed)

REQUIREMENTS R3 and R5, DESIGN §8 and §14, TRUST_MODEL T3 and T7.

An engineer who ran a similar loop for a month merged 187 PRs, and one day had 62 waiting on a person
([John Spray, at Neon][spray], read once). "Human review was the bottleneck." canopy limits how
many workers run, not how much finished work waits.

- **Stage 0, is it a problem here?** From the journal, for `MEASUREMENTS.md`: for each day of the last 60, the loop's
  open PRs that waited on a person, and how long PRs took to merge on days when many were open against days when few
  were. If the count is rarely high, stop here.
- **Stage 1, attention in the order that helps.** The attention list can be sorted by what one answer releases: tickets
  that depend on it, PRs stacked on it, runs held by it. Each item says the count. It is worked out in code.
- **Stage 2, a limit, off by default.** `policy.max_prs_waiting`, private: at the limit no new `implement` starts.
  Resumes and reviews go on, since they finish work. The refusal is recorded, and the state is shown once, not per
  ticket.

**Beside M81** ([#2819](https://github.com/eddieland/canopy/pull/2819)): its reading guide makes each review quicker to
read. This limits how many wait. If the guide is built first, run stage 0 after it.

**Rejected:** a daily allowance by a PR's risk, until M77 has shown that risk can be read from facts.

**Open, the operator's to settle:** whether a PR waiting on a coworker counts, or only one waiting on the operator.

**Tests with the fakes:** the limit reached and a new ticket refused, a resume let through, a PR merging and the next
ticket starting; two items of equal age sorted by what they release; the key in the workspace's shared file refused.

Accept: stage 0's figures are in `MEASUREMENTS.md`, and the operator says from them whether to build stage 2. Live, for
a week, the operator works from the top of the sorted list and says where its order was wrong.

Status: proposed 2026-12-23, not accepted.

[spray]: https://github.com/neondatabase/website/blob/f08a865/content/blog/posts/we-let-a-software-factory-work-on-database-storage-for-a-month.md
