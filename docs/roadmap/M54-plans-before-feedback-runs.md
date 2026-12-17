# M54. Plans before feedback runs

REQUIREMENTS R21, DESIGN §7, §21, §25, and §32, TRUST_MODEL T1, T3, T7, and T8, D089. Under the private
`policy.feedback_plan = "approve"`, every `resume` but `pushed_no_pr`'s waits on a feedback plan: a read-only planner,
in a desk at the PR's head, plans each new item on the unit's PR (anyone's review comment, canopy's findings, a failed
check, a conflict, a merged blocker), the operator approves it whole or by item from `canopy plan` or the PR's page,
whose approval writes an operator message naming the items, a waiting plan goes stale in code when its head, a check,
or an item changes and is planned again after `policy.feedback_quiet_minutes`, and each thread's draft starts from the
reply the plan proposed, marked where the work departed from it.

Status: done 2026-12-17.
Learned: closed on the operator's real use, before Accept's live check ran: SCENARIOS S90. A round's failed checks,
conflicts, and merged blockers had to become items too, by ids canopy makes below zero, for one plan to cover the
round; and staleness needed a snapshot of what each plan saw, with when canopy first saw a head or a conclusion move.
Next: the points the build left to the operator stay open in DESIGN §32 (Open).
