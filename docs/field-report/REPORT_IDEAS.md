# Report ideas from the field

These are reports canopy could add, dated 2026-12-23; a longer field report on other tools follows. Each idea had to
change a decision for one operator, be missing from canopy's pages today, and use columns the journal already has.
Nothing here asks for all of them to be built. A source marked "secondary" was seen only through search.

## The short version

Build these three first:

1. **What each ticket's money bought** splits its cost into plan, first attempt, and later fixes by cause, and totals
   what went on work that never merged. It shows which rework to attack.
2. **What keeps waiting on you** counts the attention list over time: which reasons recur, and how long each waits.
3. **What you change in drafts** compares what agents wrote with what you sent. It shows which instructions to fix.

## Ideas, best first

Four rules apply to every idea. Show the count beside every rate, and mark fewer than ten as too few. Show a dash, never
a zero, where nothing was recorded. Costs are what the runtime reported, so say how many runs reported none. And
canopy deletes derivations (each ticket's phase at each tick), harness-raised attention items, and old check runs after
90 days by default, so a report on those cannot look further back.

### 1. What each ticket's money bought

- **Question:** is your money going on first attempts or on fixing them, and how much bought nothing?
- **Show:** one stacked bar per finished ticket: plan, first implement run, feedback plans, resumes by reason, and
  canopy's reviews. Above them, the median share spent after the first implement run, and the total for tickets whose
  PRs all closed unmerged. Use 30 or 90 days, by the date the ticket was done.
- **Reads:** `runs` (`ticket_key`, `kind`, `cost_usd`, `started_at`), `run_reasons.reason`, `review_runs` (`ticket_key`,
  `cost_usd`), `unit_changes.state`, and `decisions` with action `done`.
- **Elsewhere:** Larridin divides all agent spend by the sessions that led to a merged PR ([Larridin][larridin],
  undated, secondary). GitHub says you "generally cannot trace" Copilot credits to a prompt or session ([GitHub
  docs][gh-spend], 2026-12-22).
- **Careful:** a resume can have several reasons, so give those a "mixed" color rather than count them twice. Say that
  overseer cost is left out. A ticket marked `closed` may still have merged, so trust the PR's state. CI and Reviews
  price single fixes; neither adds up a ticket.
- **Size:** small.

### 2. What keeps waiting on you

- **Question:** what does canopy keep asking you, and where are you the bottleneck?
- **Show:** a row per attention reason: items opened, by week, tickets affected, and median and longest time open. An
  item is one ticket, reason, and repository over an unbroken run of ticks that ended `ok`. Below that, workers'
  questions with the wait for your reply. Use 30 days, 90 at most.
- **Reads:** `decisions` (`action` starting `attention:`, `ticket_key`, `repo`, `chore`, `pr`, `kept`, `tick_id`),
  `ticks` (`started_at`, `status`), and `messages` (`kind`, `at`, `answers`).
- **Elsewhere:** Claude Code's `/insights` "estimates how many permission prompts auto mode could have handled"
  ([changelog][cc], 2026-12-23). Copy the counting, not advice to loosen permissions.
- **Careful:** time open is not effort, since nights count, and is only as exact as the gap between ticks. Items with
  `kept` set are recorded once, and the overseer's can be held through ticks that skip them, so reuse the rules in
  `loop/attention.py`. `docs/INSIGHTS.md` has a prompt for this question; no page answers it.
- **Size:** medium.

### 3. What you change in drafts

- **Question:** which agent's words can you trust, and which instructions need work?
- **Show:** two tables. For workers' reply drafts: sent as written, edited, or dropped, by stance (changed, declined,
  answered). For reviews of coworkers' PRs: findings published as written, edited, or removed, by persona and model.
  Each count opens the before and after text. Use 30 or 90 days.
- **Reads:** `drafts` (`status`, `stance`, `send_version`, `plan_item`), `draft_versions` (`version`, `author`, `body`),
  `review_drafts` (`status`, `publish_version`), `review_draft_versions` (`version`, `author`, `body`, `comments`),
  `review_dismissals.reason`, and `review_runs` (`persona`, `model`).
- **Elsewhere:** GitHub reports an address rate, "addressed comments divided by evaluated comments", and has an AI model
  decide what counts as addressed ([GitHub docs][gh-repo], 2026-12-22). canopy holds both texts and needs no judge.
- **Careful:** leave out drafts canopy refused or replaced. Count apart a reply that began from an approved
  feedback plan (`plan_item` is set). Versions by `reviser` are an agent's, not yours. A finding on no line of the diff
  sits in the review's `body`, not in `comments`.
- **Size:** medium; the reply table alone is small.

### 4. Where a landed ticket's days went

- **Question:** what should you speed up: the agents, the checks, the reviewers, or yourself?
- **Show:** start with three medians per merged PR, each with the time nine in ten came under: ready to first review,
  first to last review, last review to merge, counting only people other than the author. Then add a bar per ticket,
  from first run to merge, giving each moment one owner: agent, plan or question waiting on you, checks, reviewer,
  waiting to merge, or unexplained. Use 30 or 90 days, by merge date.
- **Reads:** `observed_prs` (`ready_at`, `merged_at`, `author`), `observed_reviews` (`item`, `created_at`, `author`,
  `bot`), `runs` (`started_at`, `ended_at`), `plans` (`created_at`, `approved_at`), `messages`, and
  `derivations.phases`.
- **Elsewhere:** GitHub defines exactly these three stages, but leaves out PRs opened by bots, its own cloud agent
  included ([GitHub docs][gh-fields], 2026-12-22). The Reviews page already has the first stage.
- **Careful:** a PR with one review has a middle stage of zero. Several phases can hold at once, so fix which owner
  wins, and keep "unexplained" visible.
- **Size:** small for the stages, medium for the bars.

### 5. Did the last change help

- **Question:** after a new prompt, setting, or canopy version, are tickets going better?
- **Show:** pick a change from a dated list, such as `max_workers 2 → 3`. Compare tickets first run in the 30 days
  before and after it: runs per ticket, share of runs failed, and cost, counting only each ticket's first seven days.
- **Reads:** `ticks` (`canopy_version`, `config_digest`), `effective_configs.settings`, and `runs` (`tick_id`,
  `ticket_key`, `definitions_digest`, `persona_digest`, `status`, `started_at`, `cost_usd`).
- **Elsewhere:** agentsview, a local session viewer, compares the cost of any two projects or models
  ([agentsview][av-cost], 2026-12-22).
- **Careful:** this is a hint, not proof, so list every other change in the window. Saved settings leave out text,
  commands, and paths, and one prompt edit creates several definitions digests.
- **Size:** medium.

### 6. What followed each worker model

- **Question:** should the worker move to a cheaper or a stronger model?
- **Show:** a row per model within each plan size: tickets, share merged, share merged with no resume, resumes by
  reason, and cost to merge. Use 90 days.
- **Reads:** `run_models` (`run_table`, `run_id`, `model`), `runs`, `run_reasons`, `plans.effort`, and
  `unit_changes.state`.
- **Elsewhere:** Swarmia compares PR measures by AI coding assistant
  ([Swarmia](https://www.swarmia.com/changelog/2025-12-11-compare-pr-metrics-by-ai-coding-assistant), 2025-12-11,
  secondary).
- **Careful:** models did not get equal tickets. Only the Trials page assigns at random, so link to it. Put tickets
  served by several models in their own row. `docs/INSIGHTS.md` has a prompt for this one too.
- **Size:** medium.

### 7. Runs that filled their context

- **Question:** should you split tickets smaller or trim what agents load?
- **Show:** runs by how full their context got (under half, half to 80%, above), with share failed, median cost, and
  compactions (the runtime summarizing the conversation to go on). By run kind, over 30 days.
- **Reads:** `runs.tokens_peak_context`, `run_models` (`input_limit`, `context_limit`), and
  `run_model_reads.compactions`.
- **Elsewhere:** agentsview marks a session down for both ([agentsview][av-signals], 2026-12-22).
- **Careful:** a hard ticket can both fill the context and fail, so one need not cause the other. Compactions are blank
  under OpenCode 1. Use only runs that one model served, since limits differ.
- **Size:** small.

### 8. Runs stuck on a failing tool

- **Question:** which tool or denied permission makes agents go round in circles?
- **Show:** runs with three or more failed calls in a row: the tool, the streak, how the run ended, and its cost. Total
  them by tool and by denied permission. Use 30 days.
- **Reads:** `run_tool_calls` (`run_table`, `run_id`, `position`, `tool`, `failed`, `refused`), joined to the run.
- **Elsewhere:** agentsview records each session's longest run of failed calls and penalizes three or more
  ([agentsview][av-signals], 2026-12-22).
- **Careful:** the journal keeps no tool input, so it cannot say that the same call was repeated. A refusal may be your
  rule working. The Tools page has totals, not streaks.
- **Size:** small.

### 9. Whether the worker limit holds you back

- **Question:** should you raise `max_workers`?
- **Show:** share of each day with no, some, and all workers busy, and how long tickets were ready while all were. Use
  30 days.
- **Reads:** start and end times on `runs`, `review_runs`, `task_runs`, and `epic_runs`; `effective_configs.settings`;
  `decisions` with action `refused:capacity`; and `derivations.phases`.
- **Elsewhere:** agentsview shows peak concurrency and combined agent minutes ([agentsview][av-activity], 2026-12-22).
- **Careful:** refusals understate it, because the overseer sees the limit and may not ask. More workers also mean more
  PRs waiting on you, so read it beside idea 4.
- **Size:** medium.

### 10. Files changed again after merge

- **Question:** does merged work hold, or do you pay for it twice?
- **Show:** tickets merged at least 30 days ago whose hand-written files another ticket changed within 30 days of the
  merge, as pairs to read, with the share above them.
- **Reads:** `run_change_files` (`path`, `repo`, `kind`), `runs` (`ticket_key`, `started_at`), `ticket_units.pr_url`,
  and `observed_prs.merged_at`.
- **Elsewhere:** a study of 6,774 merged agent PRs found verified follow-up fixes at 1.62 times the odds of human ones
  ([arXiv 2609.26847](https://arxiv.org/abs/2609.26847), September 2026, secondary).
- **Careful:** the same file is not the same bug, so never call this a defect rate. Leave out tickets of one epic.
  canopy sees only its own changes, never a person's later fix.
- **Size:** medium.

## Already covered

- Reports home: cost per landed ticket, month by month.
- Spend: budget pace; cost by kind, model, router, and tool; prompt cache by week.
- CI: green first time, flaky checks, time to green.
- Reviews: wait for first review, rounds, how fast canopy answers.
- Plans: approved as written, revised, or sent back. Trials: fair model comparisons.
- Health: failures by cause, run length against the timeout. Skills and Tools: what is never used.
- `canopy review noise`, terminal only: findings fixed or dismissed, by severity, persona, and model.

## Leave out

- **Lines of AI code:** GitHub calls its own a "directional measure" ([GitHub docs][gh-loc]). In canopy's loop agents
  write nearly every line.
- **Suggestion acceptance rate:** GitLab replaced this headline figure with agent users in 18.11 ([GitLab docs][gl]).
- **Leaderboards:** Claude Code ranks its top ten users ([docs](https://code.claude.com/docs/en/analytics), secondary);
  you would always win.
- **A letter grade per run:** agentsview gives one and says its signals are "heuristics, not ground truth"
  ([agentsview][av-signals]). canopy knows whether the PR merged.
- **Active users and return on investment:** GitHub shows both, the second as an estimate from a pay band ([GitHub
  docs][gh-usage]); you are the one user.

## Honest check

Cost per merged PR is not unusual; other vendors describe it too (secondary). The GitHub, GitLab, and agentsview pages
opened for this list do not show cost by the reason a run was needed, or an agent's draft beside what its owner sent.
canopy records both but does not total them yet. IBM Bob's documentation shows neither (see the [field
report](README.md#ibm-bob)). Most other enterprise dashboards could not be opened, so whether canopy's reports beat
theirs is not settled here.

[av-activity]: https://github.com/wesm/agentsview/blob/6a8d8294619c09d177376a28f3fa471c825bdece/docs/activity.md
[av-cost]: https://github.com/wesm/agentsview/blob/6a8d8294619c09d177376a28f3fa471c825bdece/docs/token-usage.md
[av-signals]: https://github.com/wesm/agentsview/blob/6a8d8294619c09d177376a28f3fa471c825bdece/docs/session-intelligence.md
[cc]: https://github.com/anthropics/claude-code/blob/ba980a079a9d82f8c19980d3419eb152b4144442/CHANGELOG.md
[gh-fields]: https://github.com/github/docs/blob/736ba06071b5d2c8f5fb6e1309cf69c1947bb98e/content/copilot/reference/copilot-usage-metrics/metrics-api-fields.md
[gh-loc]: https://github.com/github/docs/blob/736ba06071b5d2c8f5fb6e1309cf69c1947bb98e/content/copilot/reference/copilot-usage-metrics/lines-of-code-metrics.md
[gh-repo]: https://github.com/github/docs/blob/736ba06071b5d2c8f5fb6e1309cf69c1947bb98e/content/copilot/reference/copilot-usage-metrics/repository-insights-metrics.md
[gh-spend]: https://github.com/github/docs/blob/736ba06071b5d2c8f5fb6e1309cf69c1947bb98e/content/copilot/how-tos/manage-and-track-spending/monitor-ai-usage.md
[gh-usage]: https://github.com/github/docs/blob/736ba06071b5d2c8f5fb6e1309cf69c1947bb98e/content/copilot/reference/copilot-usage-metrics/copilot-usage-metrics.md
[larridin]: https://larridin.com/blog/ai-coding-agent-cost-per-merged-pr
[gl]: https://gitlab.com/gitlab-org/gitlab/-/blob/master/doc/user/analytics/duo_and_sdlc_trends.md
