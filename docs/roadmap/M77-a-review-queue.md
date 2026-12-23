# M77. A review queue: watched PRs, ranked, with a review prepared for the ones worth it

REQUIREMENTS R30 and R17, DESIGN §14, §18, §20, §21, §30, §34, and §37, TRUST_MODEL T1, T2, T7, and §7, D003, D020,
D036, D114. Asked for by the operator (2026-12-20): canopy should watch PRs without being asked and prepare code
reviews, chosen by risk, value, and ownership. A sketch: its design, a few sentences in §21, comes with stage 1's
code, and the points under Open are the operator's to settle first.

Today canopy reviews someone else's PR in two ways (§21). `review.query` reviews every match, each at a review's
cost, in the order the search returns them, so the query has to be narrow enough that every match is worth one. A
request (M42) is the operator's own act, after they have already found the PR and judged it worth reading. Neither
answers the question the operator asks each morning: of the PRs open around me, which need my review, and in what
order. They answer it by reading GitHub's list, and the review canopy could have had ready is started only once they
ask.

So canopy keeps a **review queue**. A **watch** is a search the operator names in private config; the `vcs` source
observes its PRs into the journal as facts, at no model's cost (§30). The harness **ranks** them in code, from those
facts and the operator's config, by three signals. It **prepares** a review, with its draft (§34), for the ones that
rank above a bar, inside a budget of their own, and shows the rest ranked, each with one action to ask for a review.
Nothing is posted that the operator has not approved word for word (D114), and nothing is approved.

What the operator wants from it (2026-12-20) is a list of PRs **ready to approve**: ones canopy has read and found
nothing in, each there because it is low risk, so a glance is enough, or high value, so it is worth their time first.
The approval stays theirs, given on GitHub.

## The three signals

Each is a set of facts, shown to the operator beside the PR as the reasons for its place: "requested of you; touches
`billing/`; 1,240 lines; waiting 3 days". No model reads a PR to rank it.

- **Ownership**: whether the review is the operator's to give. A review is requested of the operator, or of a team
  they name; the PR touches paths they name as theirs. GitHub already turns a repository's CODEOWNERS file into
  review requests, so canopy reads no CODEOWNERS itself.
- **Risk**: what a miss would cost. The diff touches `.github/workflows/` or the repository's `high_impact_paths`
  (§18), which already make a review `high` (§21); its size, in lines and files; and whether it touches both code
  and a migration, or whatever paths the operator lists as risky for themselves alone.
- **Value**: what a review now would buy. Nobody has reviewed the PR at its head; how long it has waited; its author
  is someone the operator names, a new teammate say; it is not a draft, and its checks pass, so a review is not
  spent on code about to change. Value is the least settled of the three (Open).

A PR already merged, closed, approved by enough reviewers, or the loop's own is not in the queue. A PR the operator
has reviewed at its head, on GitHub or by publishing a draft, leaves it until its head moves.

## Stages

Each in its own PRs, in order, and each used before the next is built.

- **Stage 0, what a queue would have shown.** With no code shipped, for `MEASUREMENTS.md`: over the operator's last
  four weeks, the PRs a watch over the workspace's repositories would have matched per day; which of them the
  operator reviewed, and how long each waited for it; and, for each signal above, whether it would have put the
  reviewed ones above the rest. It says which signals rank and which are noise, where the bar sits, and what a day
  of prepared reviews would cost at the reviewer's measured price. A signal that does not tell the reviewed PRs from
  the rest is cut before stage 1. It also settles whether a model must sort the PRs (Open): the same four weeks
  sorted by a cheap model that reads each diff, beside the sort from facts, each compared with what the operator
  did, and the count of PRs a day against what reviewing every one would cost.

- **Stage 1, observed and ranked, in shadow.** Nothing is reviewed that is not reviewed today.
  - `review.watch`, private (§12): a search, as `review.query` is, with the accounts and teams that are the
    operator's, the authors they name, and the paths they own or count as risky. A watch alone authorizes no review.
  - The `vcs` source is given the watch and prints, for each PR it matches, facts only (§30): its author, head, and
    state, whether it is a draft, who was asked to review and who has, its size, and the paths it changes, bounded,
    with a PR past the bound marked so. Never its title beyond what a review already shows, its description, or
    its diff. A watched PR last observed open is read again, so none stays open unread.
  - The rank is computed in code from the observations and config, the same on every read, and recorded nowhere but
    as what it was when a review was prepared from it (stage 2). A dry run computes it too (D036).
  - `canopy review queue` and the web UI's reviews page list the queue in rank order, each PR with its reasons, its
    age, and whether canopy has a review of its head. One action asks for a review, which is M42's request and
    nothing new. The mock journal holds a queue.
  - The operator uses it for two weeks in place of GitHub's list, and says where its order was wrong.

- **Stage 2, prepared.** The watch gains a bar, set from stage 1's use (Open), and a PR whose rank passes it is
  reviewed without being asked: the harness
  decides it in code (§37), as it does a `review.query` match, under every guard of a review (§21), and the review
  makes its draft (§34).
  - A budget of its own, reviews a day, inside the daily limit: the loop's own PRs, `review.query`'s, and the
    operator's requests start first, and the queue takes what is left, highest rank first. A PR past the bar that
    the budget did not reach stays listed as waiting on it.
  - `review.settle_minutes` holds as it does, and a watched PR is prepared once per head at most, within
    `policy.max_reviews_per_pr`. Whether a prepared PR is reviewed again when its head moves is stage 3.
  - The queue shows a prepared review with its verdict and `impact`, and ranks a `high` one first. A sink hears
    once that a review is ready (§20), batched as other events are; findings stay off the attention list, as today.
  - **Ready to approve** is the queue's first group: a PR whose prepared review is `clean` at its head, with checks
    passing, not a draft, and no reviewer's request for changes open. Each says which it is. Low risk: the review's
    `impact` is `low` and no fact says otherwise, since a PR's text can talk the reviewer's `impact` down (T1) and
    the harness never lowers it: a PR that touches a risky path or passes a size the operator sets is never low
    risk, whatever the reviewer said. High value: it ranks there by the signals. The rest are in two groups after
    it: reviewed with findings or `high`, to read with the draft, and not reviewed.
  - So the bar admits both ends, a PR small and plain enough to clear and one that matters, and the budget is
    divided between them as the operator sets, since a low-risk PR is the cheapest review and the likeliest to end
    in the first group.
  - A PR leaves the first group when its head moves, a check fails, or someone asks for changes. The link goes to
    the PR, where the operator approves; canopy approves nothing (D114).
  - The reviewer's prompt and definition are unchanged: it is told nothing of the rank or the signals.

- **Stage 3, followed to the merge.** On its trigger, the deferred list's "Watching a PR": a prepared PR whose head
  moves is reviewed again once it settles, the earlier review's findings given to the new one as an `own` review's
  are, until it merges, closes, or reaches its limit. Built only when the operator asks again after a push often
  enough to want it.

**Unchanged:** `review.agent_prs`, `review.query`, and requests; what a review is and may do (§21); the draft and
how it is published (§34). canopy posts nothing unasked, approves nothing, requests no changes, and merges nothing.

**Trust.** A watch aims the operator's spend at other people's PRs, in their name, so it is private and the
repository cannot set or widen it (T7), as `review.query` (TRUST_MODEL §7). The rank reads facts a PR's author
partly controls: its paths, its size, and who they ask to review. An author can raise their PR in the queue, which
costs the operator at most a review inside the budget, and can lower it by splitting a change, which costs nothing
they could not already do: human review stays the gate (§3), and the queue only orders the operator's attention.
The harness learns of the PRs only from observations (D003, T2). No agent's run can add a watch or ask for a review
(§21).

**Rejected:** a webhook for new PRs (the deferred list): the source's poll is enough until tick
latency is measured as a cost. Watching repositories outside the workspace: a review needs a checkout.

**Open, the operator's to settle:**

- Whether a model sorts the PRs before any is reviewed. The operator doubts facts are enough (2026-12-20), and for
  value and for low risk they are likely not: five lines in an authorization check and five hundred of a rename
  look the wrong way round by size and path. Three shapes, stage 0's to choose among. Review every watched PR, where
  the day's count fits the budget: the review is the model's read, and no sort is needed. Or facts choose what is
  reviewed, as the stages are written. Or a cheap run per PR per head reads the diff, never the description, and
  answers in a closed vocabulary with a line of why; facts may raise its risk and never lower it, as with a
  review's `impact`, and a PR is ready to approve only on a clean review whatever the sort said, so a PR's text
  arguing for its place (T1) costs at most a review inside the budget.
- What value means to them. The list above is a guess from one line; stage 0 tests it, and the operator may mean
  something else, such as the PR unblocking their own work, or its author's time zone ending.
- Whether ownership is GitHub's review requests alone, or also paths the operator lists. The first needs no config
  where CODEOWNERS is kept; the second covers code they care about and do not own on paper.
- Whether `review.query` stays beside the watch. Kept here: a query is a watch whose every match passes the bar.
- The weights. Proposed: no number the operator tunes, but an order, ownership first, then risk, then value, with
  the bar stated in those terms ("requested of me, or touches a risky path"), so a PR's place can be explained in a
  sentence.
- Whether a prepared review should start before checks pass, for a PR requested of the operator.
- Whether the page may approve for the operator, one click on a PR in the first group. Left out: canopy approves
  nothing today (D114, AGENTS.md "Do not build"), and a clean review by an adversarial reader that is wrong often
  enough is the reason. It would change TRUST_MODEL, and is the operator's to ask for once the list has earned it.

**Tests with the fakes**, stage 1: a watch observed into the journal, its PRs ranked by each signal alone and together,
each with its reasons; a PR's title and description changing nothing of its rank; a PR past the path bound; a PR the
operator reviewed leaving the queue and returning at a new head; a watch in the workspace's shared file refused. Stage
2: a PR past the bar reviewed and drafted without a request, under every guard; the budget reached, the rest listed as
waiting; a request and a `review.query` match starting before the queue's; a head still settling; a dry run starting
nothing.

Accept: stage 0's figures in `MEASUREMENTS.md` before stage 1 starts. Live, stage 1: for two weeks the operator
picks what to review from the queue, and the PRs they reviewed were in its top half, or the signals are changed
until they are. Live, stage 2: on a working day the operator finds a review prepared for a PR requested of them
before they opened it, edits and publishes its draft; a PR below the bar is listed and not reviewed; the day's
prepared reviews stay inside the budget; a title written to raise a PR's rank does not; and for a week the operator
approves from the ready-to-approve list, and says of each PR on it whether they would have approved it unread by
canopy, and of each low-risk one whether it was. Stage 3 is accepted on
its own, if it is built.

Status: in progress. Stage 1 is built, on the operator's word to build M77 (2026-12-21), before stage 0's figures:
they need the operator's last four weeks of PRs, so stage 0 stays theirs, and its findings may change the signals.
Built: `[review.watch]` (private: a search, the operator's accounts, and teams, authors, owned and risky paths, the
line count that is large, and migration paths); the GitHub reader prints each PR the search returns as a `watched` line
of facts, never its title, text, or diff, with its first 100 paths; the journal keeps them in `watched_prs` (migration
0058), dropping one the search no longer returns; the harness ranks them in code, ownership, then risk, then value,
then the longest wait, each PR with its reasons; and `canopy review queue` and the reviews page list the queue, each
PR with canopy's review of its head or **Review**, M42's request. Chosen conservatively, for the operator to change:
ownership is a request of one of `accounts` or `teams` (2) or an owned path (1); risk adds a high-impact or risky path
(2), a migration beside other code (1), and `large_lines` or more, or past the path bound (1); value adds a named
author, no one's review at the head, and passing checks off a draft (1 each); and a PR is left out once one of
`accounts` reviewed its head, or the operator published canopy's draft of it. Left for the operator: stage 0's
measurement, and two weeks of picking from the queue, saying where its order was wrong. Stages 2 and 3 wait on that.
