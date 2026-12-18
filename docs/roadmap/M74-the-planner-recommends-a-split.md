# M74. The planner recommends a split

REQUIREMENTS R29, DESIGN §18 (Follow-up tickets), §25, TRUST_MODEL T1, D030, D123, D126. Asked for by the operator
(2026-12-01): they file tickets they do not know are too large until the PR is 1800 lines on a mission-critical
service. A sketch: its design, a few sentences in §25 and §18, comes with stage 1's code, and the points under Open
are the operator's to settle first.

Today a split is asked for by a reply (§18), and every one measured came after the PR was open. The planner already
judges `effort`, which nothing reads. MEASUREMENTS 2026-12-01 is what this starts from: review cost more than doubles
past 400 lines changed; a plan of three steps or more held 25 of the 31 tickets past 400 hand-written lines, flagging
40 of 119; `effort: large` was past 400 seven times in seven and caught 7 of the 31; and a split's four pieces, filed as
follow-ups, sat unstarted for three weeks.

## Stages

Two, each in its own PRs, in order.

- **Stage 1, the recommendation.** The plan's outline gains `## Split`, `None.` or the pieces the work divides into:
  each the steps it takes, what it comes after, and why a reviewer could approve it and reject its neighbor
  (PRIOR_ART, "A size score per ticket"). Each piece leaves the repository's checks passing. The prompt tells the
  planner when to look for one: three steps or more, or work it judges past about 400 lines written by hand, generated
  files and lockfiles apart. Its result says `split`, recommended or not, with a one-line reason, validated (D026) and
  kept with the plan as `effort` is; one it does not understand drops alone, never the plan. No run is added: the
  planner has read the ticket and the code (D126).
  The harness says what it can count, whatever the planner said: a plan of three steps or more is marked large where
  the operator reviews it, `plan_review`'s detail and the plan's page. It warns and refuses nothing, as
  `ticket_changed` does. A planner's approval fails closed here too (§25): it counts only when the result says no
  split, so a plan that recommends one, or whose `split` dropped, waits on the operator.
- **Stage 2, the operator's answer.** Beside approving the plan whole, as today, the operator may approve its split,
  an approval of the plan like any other, of the newest plan by its hash, through their own channels alone, refused
  inside any run (T1). The `implement` then does the first piece and files
  the rest as follow-ups (§18): unlabeled, ordered with the tracker's blocker relation, within `policy.max_follow_ups`,
  each authorizing nothing until labeled or started (D123). The parent lists its split's pieces and which have not
  started, and the operator starts those left, in order, in one action: a piece is work the ticket needs, where any
  other follow-up may be left.
- **Guards in code** (§4): only the operator approves a split; the pieces are bounded as follow-ups are; a piece is a
  ticket like any other, one worker at a time; no agent labels or starts one.
- **Rejected:** a size score (Taskmaster's is ignored by its own tool); a split nobody approved (Hermes split a ticket
  whose PR had merged); a bar on raw lines (three of the five PRs past 1500 lines were lockfile, snapshot, or generated
  churn no plan foresaw); a bar per repository (every large ticket measured was in one repository, so it would have
  changed nothing; until another operator's mix asks for it); a triage run before the plan (D126); a refusal by size
  (the bar is a guess at a diff, not a fact about one); a bar in the plan's bytes (it caught 28 of the 31 to the steps'
  25, but measures how much the planner wrote, moves with the persona, and ranked barely better, 0.89 to 0.86).
- **Tests with the fakes:** a plan recorded with its split and its reason, and one with a misspelled `split` kept
  without it; a plan past the bar marked large and one under it not; a split recommended waiting on the operator under
  `policy.planner_may_approve`; the split approved, its `implement` told the first piece and filing the rest in order;
  approving a split refused inside a run, and for a plan that recommends none; the parent listing the pieces unstarted;
  `test_prompt_sizes.py` for the prompts, `core/test_db.py` and `test_records.py` for the rows.

## Open

For the operator, before stage 1:

- **The bar.** Three steps or more, the operator leaving it to the sketch (2026-12-01): it is the plan's structure,
  which the prompt already sizes alike. It marks about one plan in three, so it is a note beside the plan, never an
  alarm. Every plan measured had one persona and one planner model, so whether the count holds for another is
  unmeasured; whether it is a key in config waits on that.
- **Whether a plan marked large may be approved on its planner's word.** Conservatively, no.
- **The parent, once its work is in pieces:** done with its first piece's PR, or open until the last piece merges
  (M46's `Next` left this open).
- **A split's pieces filed twice.** A run that dies after filing some pieces reports none, and its retry is held from
  filing them again only by its prompt, which says to file nothing that is already a ticket. Whether a piece's id
  in the ticket's body, checked by the harness, is worth it.
- **A private ticket's pieces.** A private worker's follow-ups carry nothing from the plan (§18), so its pieces
  cannot say what the plan decided for them.
- **An epic instead** (§43), when the pieces share a contract: each follow-up's planner otherwise starts from its
  ticket's text alone. After M67, and the operator's act, since an epic's goal is their instruction and a ticket's
  text is data (T1).

Accept: live, on the operator's workspace, over two weeks with it on: a ticket whose plan recommended a split, its
split approved, the pieces filed, started in order, and each PR under 400 hand-written lines; and MEASUREMENTS'
2026-12-01 figures measured again, the share of tickets past 400 hand-written lines beside 31 of 119, and how many
split requests came after a PR was open.

Status: in progress. Stage 1 is built: the plan's `## Split` and the result's `split`, with its reason, kept with the
plan; a plan of three steps or more marked large in `plan_review`, `canopy show`, and the plan's page; and a planner's
approval counted only for a plan that says no split and is not large. Chosen conservatively, for the operator to
change: a plan marked large is never approved on its planner's word. Stage 2 is started. Built: the operator
approves a plan's split, `canopy plan KEY --approve --split` or the plan route's `split`, refused inside any run and for
a plan whose `## Split` lists fewer than two pieces, and recorded with the approval (migration 0037), which `canopy show`
and the plan's page say; its `implement` and `resume` are told to do the first piece alone and to file the rest as
follow-ups in order, each blocked by the one before, within `policy.max_follow_ups`, listing in their summary any past
it; the plan's page offers `Approve its split` beside `Approve`, only where the route would take it; and the parent
lists its split's pieces in the order filed, `canopy show` naming those not started and the ticket's page each with
where it stands, a piece started once labeled, worked by a run, or started privately, and one seen closed not left to
start; and `canopy start KEY --pieces`, or `Start the N left` on the parent's page, starts each piece left privately in
the order filed, as `canopy start` starts one, never work found outside the ticket, refused inside any run. Chosen
conservatively, for the operator to change: a private ticket's split is refused, so its plan is approved whole (Open, A
private ticket's pieces); whether a split is approved does not change while the ticket's `implement` or `resume` runs;
and the plan's card on the ticket's page approves whole only. Learned: a started piece waited on the one before it
only by the overseer's judgment, so the operator had a private ticket derive `blocked` from the tracker's last read of
its blockers, as a public one does; one never read holds none. Stage 2 is built but for the
Open points on the parent's end and pieces filed twice, which stay the operator's; then the live check in Accept.
