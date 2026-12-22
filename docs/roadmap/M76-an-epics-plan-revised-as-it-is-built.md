# M76. An epic's plan revised as it is built

REQUIREMENTS R28, DESIGN §14, §43, TRUST_MODEL T1, D030. Asked for by the operator (2026-12-18): M67 built an epic whose
plan is settled first and approved once, and they ran none through it. Sometimes they know what they want up front,
and M67's path serves that as it is. As often the work has begun before it is known to be an epic, the design is found
by building it, and they write the design doc by hand and carry what one agent session found to another. Takes over
M67: what M67 built stays, the plan settled first among it. A sketch: each stage's design, a few sentences in §43, comes
with its code, and PRIOR_ART "A plan revised as it is built" is what it starts from.

Why no epic ran is not known. Two causes are as likely as each other: the plan approved once, and the cost of starting
one, a goal, a plan run, an approval, tickets filed and each registered, for work already under way. The stages are
ordered so the trial tells them apart: the way in first.

**The trial.** One initiative of the operator's, named here with its start date before stage 1's code: "their next
real work" is the wording that let six weeks pass. Not yet named.

## Stages

In order, each in its own PRs, and each used on the trial before the next is built: M67 built six pieces before the
first was used.

- **Before any code.** `policy.max_epic_tickets` (25 by default since #2782, 8 before) and `policy.max_plan_attempts`
  (3) are raised in the operator's own config for the trial; a quarter passes both in its first weeks. A bound of an
  epic's own for revisions, apart from a ticket's plan attempts and never reset (D030), is built only if raising the
  shared one costs something.
- **Stage 1, an epic from what exists.** A submission may name branches, merged PRs, and tickets in flight, which
  become members; the planner reads them with their plans and writes down the design that is there, so an epic starts
  from a ticket that grew (M74's "an epic instead") or from a first version. The outline lets the plan say what it
  does not know: a breakdown entry marked not yet designed, for the later waves of a quarter, and a contract marked
  provisional. Members are registered by the planner's proposal as the operator approves it, never one command each.
- **Stage 2, findings reach the epic.** A member's `implement` or `resume` names in its result the requirements and
  contracts of the approved plan that could not hold, each with a sentence, as its planner names `drift` (§43); a
  `resume` for a reviewer's comment does too, which is how a plan most often changes in a team. The rule for the
  worker: a departure from a contract another member uses stops and asks (§8) before it is built; any other is built
  and reported. The harness holds the ids to the plan's, records each as a finding on the epic, and raises one
  attention item (§14); a finding against a provisional contract is recorded and raises none. A finding is data (T1):
  it changes no plan and reaches no other member. The operator's reply starts the next plan run, as today, and that
  run reads the open findings beside it, so the operator carries no text.
- **Stage 3, a revision in one act.** Today a revision costs a reply, a plan run, an approval by hash, and then an
  approval or a new plan for each reached member with no branch: with five members open, up to six acts. The aim is
  one: the revision shown as its changes by id, each with the finding that caused it, and the reached members whose
  plans the operator keeps settled by the same approval. A revision that unsettles merged work adds breakdown
  entries for what follows, a migration or a backfill, since nothing built is rewritten. The plan keeps each
  revision's reasons, which is the status the operator otherwise writes by hand.
- **Stage 4, the plan held to what merged.** When a member's PR merges, the operator hears once if the plan may be
  behind it, and one action asks the planner to read the merged diff and propose a revision. It covers a member a
  coworker built by hand, which has no worker and yields no finding; how canopy learns of that merge is the design's
  to say.

**Unchanged:** an epic planned whole before any ticket exists, M67's path; the plan approved by the operator, by hash;
one worker per ticket. **Rejected:** a worker editing the plan (Codex's ExecPlans, Augment's living specs: approval by
hash exists to prevent it, and every member reads the one file); agents messaging each other (Claude Code's agent
teams, Gas Town's mail: one agent's words would be another's instruction, T1).

**Open, the operator's to settle:** the epic's plan published as an artifact people comment on (R26, §38). A design doc
has readers who are not agents, and an epic is private, so today the operator writes that doc whatever canopy does.
Publishing shows a private plan to whoever it is shared with, and their comments come back as data.

**The test of epics themselves.** By the end of the trial and one initiative after it: did the operator paste text
between agent sessions, and did they start the second epic unprompted. If they still carry text by hand, or did not
start it, epics are taken out of canopy, not extended again. Writing a doc for people is no part of the test.

- **Tests with the fakes**, stage 1: an epic submitted over two tickets in flight and a merged PR, its plan naming
  them as members of its entries; an entry not yet designed and a provisional contract read from the outline. Stage
  2: a worker naming a contract, recorded and raised once; a `resume` for a review comment naming one; a provisional
  contract's finding raising none; an id the plan does not hold dropped; the next plan run given the findings.

Accept: live, on the trial. Stage 1: the epic begun from work already under way, its plan approved with no ticket
registered by hand. Stage 2: a contract that had to change, a schema say, reaching the epic from a worker's own
finding or from a reviewer's comment on a member's PR, the operator replying without copying anything between
sessions. Stage 3: that revision approved in one act, a member not yet built planned against it, and a follow-up
entry for a member already merged. Stage 4 is accepted on its own, on the first merge that leaves the plan behind.

Status: in progress. Stage 1 is started, built on the operator's word to build M76 as a stack (2026-12-19), before
the trial is named. Built: an entry the plan only sketches, `Designed: no`, never trivial, and a contract whose text
opens `Provisional:`, read from the outline and named by `canopy show epic:N`; the epic planner's prompt says when to
use each. An epic submitted from what exists, `canopy epic submit --member KEY --branch [REPO:]BRANCH --pr URL`: its
tickets in flight become members in the same act, within `policy.max_epic_tickets`, and the branches and merged PRs
are kept (migration 0053); its plan runs read each member's branches, PRs, and current plan, copied into the desk, and
the branches and PRs it was begun from. Members registered by the plan as it is approved: an entry's `Members:` line
names the members that fulfil it, and the approval registers each against every entry naming it. Chosen
conservatively, for the operator to change: the web form names none of what an epic is begun from yet, and a plan
naming a ticket that is not a member is refused (`not_member`) rather than making it one. Stage 2 is built: a member's
`implement` or `resume` with an approved epic plan is asked for `findings`, the requirements and contracts that could
not hold, and told to stop and ask before changing a contract another entry uses; the harness holds the ids to the plan
it worked within and records them (migration 0054); `epic_finding` on `epic:N` while one against what the plan does not
mark provisional is newer than the operator's last reply; `canopy show epic:N` lists the open ones, and the next plan
run reads them. Chosen conservatively, for the operator to change: an approval of a revision settles every open
finding, and the web UI gives `epic_finding` no meaning line and the mock journal no finding yet. Stage 3 is built:
the approval shows each changed id with the findings it answers, and `canopy plan epic:N --approve --keep KEY` (or
`--keep-all`) keeps the held members' approved plans in the same act, approving each again as `canopy plan KEY
--approve` does, which clears its notice of the changed ids, and names any `--keep` that matched no held member; the
epic planner adds follow-up entries for what a revision changes of merged work, and keeps a `## Revisions` record of
why. Chosen conservatively, for the operator to change: no member is kept unless named, a kept member's next run is not
told the ids, as after any approval of its plan, and the web UI's approval keeps none yet. Stage 4 is built: a member's
PR merged after the plan's latest approval, as the harness records it (`unit_changes`), raises `epic_behind` on
`epic:N` until the operator's next reply, and `canopy epic revise epic:N` writes that reply for them, naming what merged
and the findings still open, for the next plan run to propose a revision. Left out: a member a coworker built by hand,
which canopy never worked, has no unit, so its merge is not read; how canopy should learn of it is still the design's
to say.
