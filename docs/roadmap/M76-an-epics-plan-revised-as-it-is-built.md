# M76. An epic's plan revised as it is built

REQUIREMENTS R28, DESIGN §14, §43, TRUST_MODEL T1, D030. Asked for by the operator (2026-12-18): M67 built an epic whose
plan is settled first and approved once, and they ran none through it. Sometimes they know what they want up front,
and M67's path serves that as it is. As often they find the design by building it, write the design doc by hand, and
carry what one agent session found to another, and nothing serves that. Takes over M67: what M67 built stays, the plan
settled first among it, and its Accept is this one's. A sketch: each stage's design, a few sentences in §43, comes
with its code, and PRIOR_ART "A plan revised as it is built" is what it starts from.

## Stages

In order, each in its own PRs, and each used on the operator's real work before the next is built: M67 built six
pieces before the first was used.

- **Stage 1, a worker's route to the epic.** A member's `implement` or `resume` names in its result the requirements
  and contracts of the approved epic plan that could not hold as written, each with a sentence saying what it built
  instead, as its planner names `drift` (§43). The harness holds the ids to the plan's, records each as a finding on
  the epic, and raises one attention item about them (§14). A finding is data (T1): it changes no plan and reaches no
  other member. The operator's reply to the epic starts its next plan run, as today, and that run reads the open
  findings as data beside the reply, so the operator says "take these" and carries no text. A finding ends when a
  plan written after it is approved, or when the operator dismisses it.
- **Stage 2, revisions that do not run out.** An epic's plan runs the operator's reply asked for are counted apart from
  its first, with a bound of their own, as a feedback plan's are (§32), never reset (D030). Three runs ever, first plan
  included, does not hold a plan revised through a quarter.
- **Stage 3, the plan held to what was built.** When a member's PR merges, the operator hears once if the plan may be
  behind it, and one action asks the planner to read the merged diff with the plan and propose a revision. Nothing is
  revised alone, and the revision is approved as any is. Whether the harness can tell a merge that touched a contract
  from one that did not is the design's to say; if it cannot, the item is raised on every member's merge.
- **Stage 4, a plan written from what exists.** A submission may name a branch or merged PRs for the planner to read,
  so an epic can start from a first version the operator already built, its plan saying what is there.

**Unchanged:** an epic planned whole before any ticket exists, M67's path, for work the operator knows up front; the
plan is approved by the operator, by hash; one worker per ticket; a changed plan reaches members as
§43 says. **Rejected:** a worker editing the plan (Codex's ExecPlans, Augment's living specs: approval by hash exists to
prevent it, and every member reads the one file); agents messaging each other (Claude Code's agent teams, Gas Town's
mail: one agent's words would be another's instruction, T1).

**The test of epics themselves.** If, with stage 1 in use, the operator still writes the design doc by hand and carries
it between sessions, epics are taken out of canopy, not extended again.

- **Tests with the fakes**, stage 1: a member's worker naming a contract, recorded on the epic and raised once; an id
  the plan does not hold dropped; the next plan run given the findings as data; a finding ended by a later approval,
  and by the operator; none recorded for a ticket that left the epic.

Accept: live, on the operator's workspace, their next real work that spans several tickets, run as an epic: a member's
worker names a contract that had to change, a schema say; the operator replies to the epic without copying anything
between sessions; the revised plan is approved; and a member not yet built is planned against the change while one
already merged is left alone.

Status: not started.
