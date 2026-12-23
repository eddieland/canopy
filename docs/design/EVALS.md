# Whether a change helped

Part of the canopy design, normative like all of it: how the operator learns whether a new model, prompt, or persona
made an agent better, before or while it does live work. Sections are numbered across the whole design; the
[README](README.md) has the map. Previous: [The comment on a done ticket](DONE_COMMENTS.md).

## 48. Whether a change helped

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
- **A run** is one arm on one case, once, made to judge the arm. It is recorded in journal tables of its own, with what
  it answered, how it scored, its minutes, and its cost, never as a live run. So nothing it says reaches a worker, a
  draft, a PR, the attention list, or a notification, and nothing the loop reads changes (as D036 holds for a dry
  tick). It starts only in capacity live work leaves free, and is not counted as live work once it runs.
- **The read** is the statistics, in one place and the same for every report.

### What a number may claim

- **The case is the unit.** Running a case again steadies its score, the share of its runs that got it right, and never
  adds a case.
- **A rate is shown with its count and its 95% interval**, and under ten cases as too few to read as a rate at all.
- **Arms are compared on the same cases, run the same number of times**, each against the control; arms live work was
  drawn into, which share no case, are compared as groups. A difference is called one only when an exact test says
  chance would rarely make it, corrected for everything the eval compares: every arm, on bugs found and on false alarms.
  Otherwise canopy says it cannot tell them apart, how many cases differed and which way, and that this does not show
  they are equal.
- **A run that did not finish is no score**, and is counted beside the rate. It cannot win a comparison either: a
  difference that the unfinished cases could account for is not called one, or an arm would gain by crashing on the
  hard ones.
- **What a score cannot see is said beside it.** A finding near the bug's lines may name something else. Agreement
  between two agents is not correctness. Cost and minutes are shown, not tested.

A score gates nothing and changes no setting: `runtime.models` is the operator's (§13). Rejected: a composite number
over recall, noise, and cost, which hides the trade the operator is making; a model judging whether a finding names the
bug, a second unmeasured reviewer.

### What it may spend

`evals.monthly_budget_usd`, private (T7), is what every such run may cost in a calendar month, all roles together. It is
0 until the operator sets it, and at 0 none starts, from a command or from the loop. canopy checks it before each run
and ends a run whose spend passes what is left, so it overshoots by a model call at most; a run that says nothing of its
cost is bounded by its timeout and ends the eval, since canopy could not keep the promise after it. An eval can be given
less for itself. This spend is a kind of its own in `canopy spend` and counts toward `spend.monthly_budget_usd` as
canopy's other runs do.

### The reviewer's cases

`canopy review eval` reviews each case as a PR's first review (§21), once per arm, and scores it. A bug case is found by
a finding on or beside its lines; on a clean case every finding is a false alarm. Only the operator runs one, in
their shell, never in a tick or a run (T1). Cases come from two places, never mixed in one rate:

- **The operator's**, in private config: PRs of the workspace's own repositories, reviewed in a slot of their pools.
  canopy offers candidates, a person's comment on a line of a PR its reviewer had called clean, as the entry to paste,
  and only the operator adds one.
- **The starter set**, which canopy ships so the first eval needs no cases of one's own: public PRs that were later
  reverted or fixed, and ones that stood, each with links to its evidence. canopy ships links, commits, and line
  numbers, never the code. Asked for by name, and then only, it fetches those commits from their public repositories
  into a cache of its own, with no history after the commit reviewed, and gives the reviewer no way to look the PR up,
  since its page names the revert. The code is a stranger's, read as data as any PR is (T1): a reviewer the operator has
  given a way to run it is refused there. A model may have met a public PR's fix in training, so the starter set only
  compares setups: canopy shows what each arm did on each case and whether the arms can be told apart, and never shows
  the result as a score for a model.

`canopy status` says when the reviewer as configured now has no score on the operator's cases.

### How the other roles use it

Each brings its cases and a way to score them, and takes the arms and the read as they are. Only a run made to judge an
arm uses the record and the budget; live work is read where it already is.

- **Several models on one live PR** (§21, §31) are arms on an unlabeled case: their findings are matched to each other
  by the same rule, beside each one's cost and minutes.
- **A trial** (§13) draws live tickets into arms, and its report uses the same read. Where a role can be run twice, a
  reviewer or a planner, a trial may **replay** a share of its live runs instead: the candidate gets the prompt and
  commit the live run had, though what its tools read may have moved, and its answer is only recorded. A worker is never
  replayed: one that does not push has no CI, review, or merge to judge it by.
- **The overseer** is replayed on what a live tick's overseer was given, not on the world as it is a minute later, and
  its decisions are set beside the live ones, ticket by ticket. A replay on the live model itself measures how often the
  overseer disagrees with itself, the floor any other model is read against. It is not a dry run (D036), which observes
  the world again and leaves what the next status shows.
- **The operator's plan edits** (§25) are cases that arrive labeled: what the planner wrote and what the operator
  approved. A proposed checklist item (§42) or lesson (§28) cites the edits behind it, and stays a proposal until the
  operator takes it.

Rejected: review runs for evals, which would count against a PR's limits and make drafts.
