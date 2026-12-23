# M79. Whether a change to a model, prompt, or persona helped

REQUIREMENTS R23 and R24, DESIGN §13, §21, §25, §28, §31, §37, §42, and §48, TRUST_MODEL T1, T2, T3, and T7, D003, D020,
D026, D036, D114, D125. Asked for by the operator (2026-12-23), from
[issue 1417](https://github.com/eddieland/canopy/issues/1417),
[2434](https://github.com/eddieland/canopy/issues/2434), [2435](https://github.com/eddieland/canopy/issues/2435),
[2436](https://github.com/eddieland/canopy/issues/2436), and
[1871](https://github.com/eddieland/canopy/issues/1871): one design for all five, and only the reviewer's eval set and
its scorer, stage 1, built first.

The pieces built so far each answer part of the question in their own terms. `canopy review eval` scores the reviewer on
the operator's cases and prints bare counts, "4 of 6", with nothing to say that 4 of 6 and 5 of 6 are the same result.
It has no cases until the operator finds some, no bound on what it spends, and its spend is in no report. The workers'
trial marks an arm under ten tickets as too few and compares nothing above that. A PR can be reviewed on several models
and the reviews are not compared. `canopy tick --dry-run --model` runs the overseer on a candidate and compares it with
nothing. So §48 names the four shared parts, a case, an arm, the read, and the budget, and each stage puts one more role
on them.

## Stages

Each in its own PRs, in order, and each used before the next is built.

- **Stage 1, the reviewer's eval set and its scorer** (issue 1417). What it builds is what the others stand on.
  - **The read**, in `core`: a rate with its count and 95% Wilson interval, by case; two arms compared on the cases both
    were given, at equal repeats, by an exact paired sign-flip test, with Holm's correction over every comparison an
    eval makes; and the words for each, "too few" among them. The rule that puts a finding on a line moves there too,
    for stage 2.
  - **The record**: an eval, its arms, and its runs in journal tables of their own, in place of a JSON file, with each
    run's findings, minutes, cost, and the model that served it, read from its session as any run's is. `canopy spend`
    counts them as `evals`. Prompts and logs stay files, and are removed as a run's are (§26).
  - **The budget**: `evals.monthly_budget_usd`, 0 until set, and a bound an eval may be given for itself. A dry run says
    about what the eval would cost, from what that model's reviews have cost, or that nothing says.
  - **The starter set**: public PRs later reverted or fixed forward, and ones that stood, mined from open source
    repositories and each checked against git by a second reader, with links to its evidence.
  - **Arms and repeats**: several models in one eval, each case run more than once if asked, and two evals compared
    after the fact, which is how a prompt or a persona is judged: score, change it, score again.
  - **Misses offered as cases**: a person's comment on a line of a PR the reviewer had called clean, as the entry to
    paste. A candidate the operator turns down is not offered again.
  - **A page** beside the other reports: each eval's arms with their intervals, what can and cannot be told between
    them, each case's result, and the candidates. It only reads.

- **Stage 2, several models on one PR, compared** (issue 2434). A request already reviews one head on several models.
  Its reviews are read side by side, in `canopy review show` and on the PR's page: findings by severity, the ones in
  common by the three-line rule, cost, and minutes, per model. No recall: nobody has labeled the PR. A finding the
  operator dismisses as `wrong`, or confirms, is a label, and with enough of them a model's precision is a rate like any
  other.

- **Stage 3, trials of the reviewer and the planner** (issue 2436). `[runtime.trials]` gains both roles, drawn as the
  workers' is or replayed: a share of live runs also run on the candidate, on the same head or plan input, and only
  recorded, under the eval budget. `until` ends each with `trial_ended`, as today. `canopy trial report` reads every
  role through §48's read, the workers' included, whose tickets are drawn and so are two groups, not pairs: an exact
  test stratified by plan size, one verdict, and only once `until` has passed, since a look after every ticket finds
  differences that are not there. An arm that is the live model measures the role's own spread.

- **Stage 4, the overseer replayed** (issue 2435). One live tick in N, once it closes `ok`, has its overseer's own
  prompt and state replayed on a named model, with tools that record and do nothing. The comparison is per ticket, the
  live action against the replay's with both rationales, and per side cost, minutes, and duties left undone. It needs
  the answers a live overseer's tools gave to be the ones the replay gets, which nothing keeps today; what that takes is
  measured before the stage is built.

- **Stage 5, proposals from the operator's plan edits** (issue 1871). A digest made in code, the planner's text against
  the approved one with the operator's comments, and a chore that reads digests and proposes: a checklist item where a
  diff could show the correction kept, a lesson where it is guidance, each citing the edits behind it and proposed only
  once more than one plan shows it. Each waits for the operator, as a memory proposal does (§28); canopy still never
  writes the checklist (§42).

**Not in this milestone:** gating anything on a score; an eval the loop starts; changing `runtime.models` from a result;
scoring a worker's code on cases; a general before-and-after report for any setting (the first comment on issue 2436),
which the settings recorded per tick already allow and which cannot randomize.

**Rejected:** scores kept only in files (no spend, no page, and stage 3's runs come from the loop, which records in the
journal); the starter set's code vendored into canopy (its licenses, its size, and a wheel full of known bugs); planted
bugs (they measure the planter); "shadow" for a recorded-only run, which already names three other things; one score per
model across recall, noise, and cost; `packages/canopy-review-bench` merged in: it scores any bot through GitHub and
takes nothing from canopy, on purpose.

**TRUST_MODEL**, in the PRs that build stage 1: T1 (an eval is in the journal now, in tables no worker, draft, overseer,
or notification reads; a starter case is a stranger's code, reviewed as data by canopy's own reviewer, which cannot run
it, and refused to a reviewer of the operator's own); T2 (canopy fetches from the public hosts its own case file names,
only when the operator asks for that set); T3 (the budget, checked in code before each run); T7 (one more private key,
which spends).

**Tests with the fakes**, stage 1: the read against values worked by hand and properties (an interval holds its rate, a
swap of arms swaps the verdict, a repeat never adds a case); an eval at a budget of 0 refused with nothing started; one
stopped at its bound with the rest listed as not run; a run whose cost is unknown stopping it; its spend in `canopy
spend` and the month's budget; two models on the same cases, one missing a bug the other finds; a crashed review leaving
its case out of both sides; the starter set's file well formed, and a case of it reviewed from a local repository
standing in for the public one, its checkout holding nothing after the commit and its reviewer given no tool that
reaches the PR; a starter case refused to a reviewer of the operator's own; nothing of an eval in the loop's state,
limits, attention, or drafts; a miss offered, turned down, and not offered again; a comment's text never in the entry to
paste.

Accept, stage 1: live, the operator sets a budget, runs the starter set on the reviewer as configured and on one other
model, and reads which found what and whether the two can be told apart; the eval's spend is in `canopy spend` and
within the budget; they add one case of their own from a miss canopy offered; and after a real change to the reviewer's
prompt they score it again and compare. The numbers go in `MEASUREMENTS.md`. Each later stage is accepted on its own.

## Settled

By the operator, 2026-12-23:

- `evals.monthly_budget_usd` defaults to 0, so once the budget is built, a `canopy review eval` that ran before asks for
  the key first.
- Eval results get journal tables of their own, and the PR that adds them changes TRUST_MODEL T1's sentence that an eval
  records nothing in the journal.
- Starter cases may be public PRs, used only to compare setups and never shown as a score for a model.

## Open

The operator's to settle, each with what was chosen meanwhile:

- **Scores saved before this milestone**, as files, are left where they are and not read: each scored a handful of cases
  once, under no version of the read. `canopy status` asks for a new one.
- **Three lines.** Kept from the first scorer. Each hit's title is shown, so one near the bug and about something else
  can be seen; whether the operator can overrule a hit waits until they want to.
- **Issue 2435's sampling** (stage 4): what a replay needs kept of a live tick, and so what it costs in disk.

Status: in progress. Drafted 2026-12-23 at the operator's ask, from the issues, their comments, and the code as it
stood. Of stage 1, a score's interval and "too few", and the rule that puts a finding on a line, are built; the
comparison, the record, the budget, the starter set, arms and repeats, misses, and the page are not. The later stages are
sketches for their own sessions.
