# M81. A reading guide for each prepared review

REQUIREMENTS R33, DESIGN §21 and §34, TRUST_MODEL T1, D020, D035, D114. Asked for by the operator (2026-12-23). A
sketch, after M77's stage 2, which prepares the reviews this would guide: M77 settles which PRs need the operator and in
what order, and nothing here changes that. The research behind it is PRIOR_ART, "Reading for a staff engineer".

A prepared review says what canopy found. It does not help the operator find what canopy missed, and may do the
opposite: in the one controlled study found, reviewers handed an AI review looked mostly where it pointed, found no more
serious defects, and saved no time. What the evidence says limits a reviewer is understanding the change, most of all in
files they have not reviewed before. So the guide sells context, not findings, and keeps the findings back until the
operator has had their own look.

## Stages

- **Stage 0, what it would have changed.** For a dozen PRs the operator reviewed, a guide written afterwards and set
  beside what they did: whether its first files were the ones that mattered, whether its questions were ones they asked,
  and what it called mechanical that was not. No code shipped. If the first files are no better than largest first,
  stop.
- **Stage 1, the guide.** Fields of the reviewer's result, optional, off by default.
  - What changed and why, in a few plain sentences, and where the diff and the PR's own description disagree.
  - At most three places to read first, in order, each a `path:line` of the diff with its reason.
  - One or two questions for the author, only where the answer would change the verdict.
  - Who else has worked on these files, from history, since the operator need not be the one.
  - canopy's own, computed in code and never by a model: which files are generated, lockfiles, pure moves, or deletions
    (§45), listed as mechanical, never as safe; and which files the reviewer did not say it read.
- **Stage 2, findings after the first look.** On the review's page the guide comes first and the findings are folded,
  one action away, with their number and severity shown. The operator can turn that off.

**Rejected:** a risk score, which readers of such scores did not act on, where a named reason ("no test changed",
"touches a migration") they can check; "safe to skim", which no study found supports and one wrong label would spoil; a
checklist per PR; a time saved, which is not claimed until it is measured.

**Open, the operator's to settle:** whether folding the findings helps them or only gets in the way; whether the guide
belongs on reviews of the loop's own PRs; whether a PR too large to review well should come with a drafted comment
asking its author to split it.

Accept: live, for two weeks. For each PR reviewed with a guide, the operator says whether they would have started
where it sent them, and whether something it called mechanical mattered. Time to a first review falls with no more
reviewed PRs reverted or fixed forward than before, both counted, not felt.

Status: not started. A sketch drafted 2026-12-23 from the research alone; nothing was measured.
