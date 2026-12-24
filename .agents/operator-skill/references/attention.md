# The attention list

`canopy status` or `attention.md`, grouped by ticket, most severe first. Each item is a reason, sometimes with the
repository of the PR it is about, as `ready_to_merge (repo)`; a ticket's first item is the one that holds the others up.
An item disappears the first tick its cause is gone; only a chore's finding can be dismissed. The overseer may record
other reasons; the detail says what it wants.

| Reason | What the human does |
|---|---|
| `needs_reviewer` | The PR is green and unreviewed: review it. |
| `ready_to_merge` | The PR is approved: merge it. canopy never merges. |
| `needs_author` | A review comment needs a person (design pushback, scope), or a stacked-on PR closed: decide. |
| `untrusted_review` | Feedback from a reviewer not in `trust.trusted_reviewers`: say what to do with `canopy reply`. |
| `plan_review` | A plan waits: `canopy show KEY`, then `canopy plan KEY --approve` or `canopy reply KEY`. |
| `plan_changed` | An approved plan's file changed: approve it again, `canopy plan KEY` for a new one, or `--skip`. |
| `ticket_changed` | The ticket's title or description changed since you approved its plan, whose work goes ahead anyway: if the plan still fits, approve it again; else `canopy plan KEY` for a new one, or `--skip`. |
| `epic_changed` | A change of its epic's plan holds the member's implement: if its approved plan still fits, approve it again; else `canopy plan KEY` for a new one. |
| `epic_drift` | A member's plan departs from its epic's approved plan, at the ids the detail names: approve it as written to accept that for this ticket, or `canopy reply KEY` or `canopy reply epic:N` for a new plan of either. |
| `epic_finding` | Members' runs of `epic:N` found its approved plan could not hold the ids the detail names: read them with `canopy show epic:N`, then `canopy reply epic:N` for a revised plan, which reads them; approving it settles them. |
| `epic_behind` | A member of `epic:N` merged after you approved its plan, which may be behind what was built: `canopy epic revise epic:N` asks its planner to read it and propose a revision. |
| `attempt_limit` | The ticket used up its attempts of one kind: take it over, or `canopy grant KEY KIND`. |
| `crashed`, `unpushed`, `unknown_result`, `worker_failed` | A run went wrong: read the run log the detail names. |
| `chore_failed` | A chore's latest run could not check (failed, timed out, crashed): read its log. |
| `review_failed`, `review_limit` | A PR's review failed or hit its limit: `canopy review show`; at the limit, `canopy grant URL review`. |
| `notice_rerun` | A check failed during an outage your notice named, and the notice has ended: rerun the check. |
| `flaky_rerun` | A worker judged a failed check flaky and changed nothing for it: rerun the check, or `canopy reply` that it is real. |
| `repo_missing` | A repository in the workspace map has no clone: `canopy workspace sync`. |
| `slot_kept` | canopy could not tidy or return a slot after its run, so it stays leased and the pool is smaller: `canopy.log` says why. Put that right, and the next tick returns it, or `canopy workspace release REPO SLOT` says how to give it up. |
| `check_stuck` | One check has held a PR at `ci_running` an hour past every other: if it is not CI (a merge queue, a sign-off), give it a role under `[repos.REPO.checks]` in the workspace map, as the detail says. |
| `unobserved_pr` | A unit's PR URL names no PR, so no source reads it and the ticket waits for good: `canopy forget KEY`, and its next implement starts over. |
| `memory_proposal` | A done ticket's runs proposed lessons: `canopy memory proposals`, then `promote` or `reject` each. |
| `lesson_review` | Lessons are due for review: `canopy memory renew ID`, graduate one into AGENTS.md, or `forget` it. |
| `lesson_wrong` | A run reported a lesson wrong: read it with `canopy memory lessons`, then `renew` or `forget` it. |
| `drafts_waiting` | A run drafted replies for you, or canopy could not post its ticket comment: `canopy draft list KEY`, then `edit`, `drop`, or `send` each. |
| `review_waiting` | A review you asked for is done: `canopy review draft ID`, then edit it and `canopy review publish`, or `canopy review discard ID`. |
| `review_unsettled` | A review you staged waits for you to submit or delete it on GitHub, or a publish's outcome is unknown. |
| `review_rebuttal`, `review_late` | canopy holds a review's finding for you: a rebuttal of a worker's decline, or one on code unchanged since the PR's first review. `canopy send review:ID N`, or `canopy dismiss review:ID N --reason R`. |
| `canopy_unavailable` | The server of the overseer's tools, `canopy _mcp`, did not answer where the loop runs, so the overseer did not run: fix the install. |
| `runtime_failing` | The newest runs ended with an error from the agent's runtime before their agents did anything, on two tickets or more, so canopy holds every dispatch (`policy.outage_runs`): read one's note with `canopy show`, and fix the runtime, its login, or its limit. The hold ends by itself, and one run then tries it; the item goes once a run gets to work, so with nothing to dispatch it stays until the next ticket is worked; `policy.outage_runs` 0 turns the hold and the item off. |
| `disk_low` | `.canopy/` or the workspace has under `loop.min_free_disk_mib` free, so the overseer did not run: free space. |
| `multi_repo` | Independent pieces in several repositories: decide, or ask for a split (below). |

How a person answers or steers a worker is in [tickets.md](tickets.md).
