# Scheduled check-ins

**Proposal for the operator.** Let a run give the slot back and finish the same job later. You get a time, a reason
and a next step in canopy. You hear from it if it needs a decision or runs out of room to try.

```text
08:40  You ask task 27 to compare the staging rollout with yesterday's and allow check-ins.
08:44  It saves the baseline in its report. The rollout is still running elsewhere.
08:45  It says “Waiting for rollout 91. By 09:15 I'll compare the error rates.”
08:45  Its run ends. The slot is free. No question lands in your inbox.
08:46  A ticket takes the slot.
09:00  You see the rollout slip and put the check-in off until 09:40.
09:22  The dashboard goes green. You click Wake now.
09:23  The loop checks the budget and leases the now free slot.
09:23  The old conversation continues with the current checkout and time left.
09:25  The comparison is in the report. Both runs and their costs are on the task.
```

## Three decisions for you

1. **Who can ask?** Let the operator allow it for one job up front. Start with tasks.
2. **How long and how often?** Three minutes to a day, twice at most, sharing the original budget.
3. **What stays warm?** Keep the conversation wherever safe. Leave cache lifetime to your provider setting.

I'd have started fresh. Your old-session default keeps the reasoning behind the baseline, which a summary can lose.
I'd skip the keep-alive. A ping costs tokens, can change the conversation and can hit the same quota. I'd also
leave out recurring alarms and background builds in a slot.

## 50. A run waiting for a result

A check-in is for a result that can arrive without the worker, such as a remote build, deployment or a known quota
reset. Hand ordinary PR checks and feedback, blockers, notices and cooldowns back to the loop (§6–8). Ask a person
with `blocked` or a progress question (§41). Running out of time still means winding down (§33).

A permitted worker's last `result` call (§13) can say

```json
{"status":"waiting","summary":"Rollout 91 is running","check_in":{"by":"2026-12-28T09:15:00Z","next":"Compare errors."}}
```

`by` is the latest time to look, never a promise of a free slot. An optional typed `on` names one observed check
at a fixed PR head, another ticket finishing or a particular run ending. The first eligible signal or the hour makes
it due. A tick checks the work again even if no signal came. No agent supplies a command, destination or second job.

One pending check-in belongs to the task, ticket (including its plan), or epic plan. Its run has ended. Its report
and verified pushed work survive. A partial plan confers no approval. The wait holds no process, lease or reservation.
Each return is a new, guarded attempt on the same work. The runs share the original allowance of active minutes and
spend. A refusal that needs a person raises one attention item. A busy pool leaves the check-in due.

`status` and the web list show what is waiting, due or held and the time. `show` and the detail page give the reason,
next step, attempts and budget left, trigger, and both runs. Wake now, postpone or cancel in the CLI or web UI.
A new instruction supersedes the wait. A changed head sends the work back through the normal checks. Neither an
alarm nor a message can spend a cursor twice. Stop wins.

Continue the old session by default for this one exception to §8. Require the same authority, instructions, model
and a safe working directory. If only continuity fails, start fresh with a short account and the reason. If authority
fails, do not start. No model call while waiting. An overdue check-in gets one look when the loop returns.

[Current paths and stages](../roadmap/M82-check-ins.md) · [Trust](../TRUST_MODEL.md#scheduled-check-ins-proposal)
· [Session trials](../MEASUREMENTS.md#2026-12-27-m82-opening-a-session-again)
· [Cache costs](../MEASUREMENTS.md#2026-12-27-m82-the-cost-of-keeping-a-prefix) · [Design map](README.md)
