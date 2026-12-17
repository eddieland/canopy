# M69. What each run changed, kept and shown

DESIGN §8, §21, §22, §23, §26, §29, §36, §42, and §45, TRUST_MODEL T1, T4, and T5. Every worker's and task's run
records, per slot, the range it changed (where origin's branch stood when it started, where it left it, and the merge
base) and the commits in it with their marks, and keeps its own diff and the branch's beside its log; `canopy show
run:ID` and `task:N` print them, with `--diff`; a run's page has a Diff panel per repository with its commits, a
ticket's runs list names each run's range, and a PR's page shows its threads on the kept diff under every
`trust.review_replies` setting, with the branch's history run by run and the kicks between them.

Status: done 2026-12-17.
Learned: closed on the operator's real use, before Accept's live check and its week of measurement ran: SCENARIOS S91
and S92. The operator's word (2026-11-10) was that a run's Diff page replaced GitHub's compare for judging a run. A
run's start that a rebase no longer holds had to be recorded as rebased, its own change read without the base's.
Measured 2026-11-10: the journal's diff tables took about 160 KiB for 78 runs.
Next: the Diff page's look still wants polish (the operator, 2026-11-10), a follow-up and not a milestone.
