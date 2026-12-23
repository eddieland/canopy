# Whether a change helped

Part of the canopy design, normative like all of it: how the operator learns whether a new model, prompt, or persona
made an agent better, before or while it does live work. Sections are numbered across the whole design; the
[README](README.md) has the map. Previous: [The comment on a done ticket](DONE_COMMENTS.md).

## 47. Whether a change helped

The operator changes an agent's model, prompt, or persona often, and reads the result by hand, from different tickets
and PRs before and after. canopy answers it with four parts every role shares, so a reviewer's score, a trial's report,
and an overseer's agreement mean the same thing by a rate, a difference, and "too few to tell". A role's own rules stay
in its section.

- **A case** is an input an agent can be run on again, with what is known to be right about it. A reviewer's is a PR at
  a commit, from a base: a `bug` case has the lines its bug is on, confirmed from the revert or the fix that followed;
  a `clean` case is one known to be sound. A live PR's head, a tick's state, or a ticket is a case nobody has labeled:
  two agents can be compared on it, and neither scored.
- **An arm** is what is being judged: a role with its model, persona, and prompt, the last two known by the digest of
  their text. The first arm is the control, and every other is read against it.
- **A run** is one arm on one case, once. It is recorded in tables of its own, with what it answered, how it scored,
  its minutes, and its cost, and never as a live run. So nothing it says reaches a worker, a draft, a PR, the attention
  list, or a notification; it counts toward no limit on live work; and nothing the loop reads changes (D036 for a dry
  tick, here for every role).
- **The read** is the statistics, in one place and the same for every report.

### What a number may claim

- **The case is the unit.** Running a case again says how steady an arm is, never that there is more evidence: a case
  run three times counts once, as the share of its runs that got it right.
- **A rate is shown with its count and its 95% interval**, and under ten cases as too few to read as a rate at all.
- **Arms are compared on the same cases.** Only a case the two score differently says anything, so a difference is
  called one only when an exact test of those cases says chance would rarely do it, corrected for how many arms are
  compared; otherwise canopy says it cannot tell them apart, and how many cases differed. It never names a winner from
  two rates side by side.
- **A run that did not finish is no score.** A review that crashed, timed out, or was refused is counted apart and
  leaves its case out of both sides of a comparison.
- **What a score cannot see is said beside it.** A finding near the bug's lines may name something else. A public case
  may be one the model met in training, or can look up, so its score compares two arms and is not how often the
  reviewer finds bugs in the operator's code. Agreement between two agents is not correctness.

A score gates nothing and changes no setting: `runtime.models` is the operator's (§13). Rejected: a composite number
over recall, noise, and cost, which hides the trade the operator is making; a model judging whether a finding names the
bug, a second unmeasured reviewer.

### What it may spend

`evals.monthly_budget_usd`, private (T7), is what every such run may cost in a calendar month, all roles together. It is
0 until the operator sets it, and at 0 none starts, from a command or from the loop. canopy checks it before each run,
stops a run that would pass what is left, and stops the whole eval at a run whose cost it cannot learn, since it could
not keep the promise after one. An eval can be given less for itself. This spend is a kind of its own in `canopy spend`
and counts toward `spend.monthly_budget_usd` as canopy's other runs do.

### The reviewer's cases

`canopy review eval` reviews each case as a PR's first review (§21), once per arm, and scores it. A bug case is found by
a finding within three lines of its bug; on a clean case every finding is a false alarm. Only the operator runs one, in
their shell, never in a tick or a run (T1). Cases come from two places, never mixed in one rate:

- **The operator's**, in private config: PRs of the workspace's own repositories, reviewed in a slot of their pools.
  canopy offers candidates, a person's comment on a line of a PR its reviewer had called clean, as the entry to paste,
  and only the operator adds one.
- **The starter set**, which canopy ships so the first eval needs no cases of one's own: public PRs that were later
  reverted or fixed, and ones that stood, each with links to its evidence. canopy ships links, commits, and line
  numbers, never the code. Asked for by name, and then only, it fetches those commits from their public repositories
  into a cache of its own, with no history after the commit reviewed, so a case does not hold its own answer. The code
  is a stranger's, read as data as any PR is (T1): a reviewer the operator has given a way to run it is refused there.

`canopy status` says when the reviewer as configured now has no score.

### How the other roles use it

Each brings a case and a way to score it, and takes the arms, the record, the read, and the budget as they are.

- **Several models on one live PR** (§21, §31) are arms on an unlabeled case: their findings are matched to each other
  by the same three-line rule, beside each one's cost and minutes.
- **A trial** (§13) draws live tickets into arms, and its report uses the same read. Where a role can be run twice, a
  reviewer or a planner, a trial may **replay** a share of its live runs instead: the candidate gets the input the live
  run had, and its answer is only recorded. A worker is never replayed: one that does not push has no CI, review, or
  merge to judge it by.
- **The overseer** is replayed on what a live tick's overseer was given, not on the world as it is a minute later, and
  its decisions are set beside the live ones, ticket by ticket. A replay on the live model itself measures how often
  the overseer disagrees with itself, the floor any other model is read against. It is not a dry run (D036), which
  observes the world again and leaves what the next status shows.
- **The operator's plan edits** (§25) are cases that arrive labeled: what the planner wrote and what the operator
  approved. A digest of them, made in code, is what a proposed checklist item (§42) or lesson (§28) must cite, and
  each stays a proposal until the operator takes it.

Rejected: "shadow" for these runs, which already names three other things; review runs for evals, which would count
against a PR's limits and make drafts.
