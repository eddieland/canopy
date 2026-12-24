# Answering "why wasn't KEY picked up?"

Work through these in order and stop at the first that explains it.

1. Did a recent tick run? `canopy status` shows the last one. `canopy_unavailable`, `disk_low`, `overseer_failed`, and
   `reconcile_failed` have a summary, the detail in `ticks/<id>.log`. `overseer_failed` with `left duties undone` names
   what the overseer skipped (a ticket or a chore); what that tick dispatched still runs. A source that cannot read is
   `connector_failed` on the attention list, and a ticket it left stale is the harness's `wait`. `error` names the
   exception; `canopy.log` has its traceback.

2. What did the overseer decide about KEY?

   ```sh
   sqlite3 -readonly .canopy/canopy.db \
     "select tick_id, action, rationale from decisions where ticket_key = 'KEY' order by id desc limit 20"
   ```

   No rows: the overseer never considered it. The ticket did not match `tracker.query`, lacks one of
   `tracker.labels`, or is closed. Only the labels authorize work; the query only finds candidates.

3. Read the action:
   - `wait` or `skip`: the rationale says why. `blocked_by: <KEY>` means an open blocker.
   - `dispatch:<kind>`: dispatched. In a dry-run tick the rationale starts with `dry run: not dispatched`.
   - `attention:<reason>`: waiting on a human (see [attention.md](attention.md)).
   - `refused:<guard>`: the harness refused the dispatch; the rationale is its reason. Most often `unauthorized` (no
     label from `tracker.labels` named), `capacity` (all `capacity.max_workers` slots busy), `running` (a worker is on
     it), `no_slot` (no free worktree, or the pool is at its declared size), `attempt_limit` (the kind's
     `policy.max_<kind>_attempts`, plus any `canopy grant`, used up; no count resets), or `cooldown` (a `resume` for CI
     alone waits `policy.ci_cooldown_minutes` after the last run on CI). Attempt limits and the cooldown count per
     repository of the ticket. `bad_prompt`: the worker prompt did not render, often an override lacking `{{LABELS}}`
     (or, for a run over several repositories, `{{REPOSITORIES}}` and `{{PRS}}`); while an override of the retired
     fix-ci prompt exists, every `resume` is refused, with a `fix_ci_override` attention item. `spawn_failed`: the agent
     runtime did not start; fix the install or the `runtime` config. `runtime_failing`: with `policy.outage_runs` set,
     the newest runs all failed in the runtime, so none starts until the time the rationale gives.
   - A run that ends `failed` with a summary starting `not authorized:` found the ticket closed or unlabeled: it
     changed nothing, but spent one of the kind's attempts.

4. If it was dispatched, look at its runs:

   ```sh
   sqlite3 -readonly .canopy/canopy.db \
     "select id, kind, status, branch, started_at, ended_at, result_json from runs where ticket_key = 'KEY' order by id"
   ```

   `run_slots` holds each run's worktrees, one per repository, and `ticket_units` each repository's PR for the ticket.
   Then read `runs/<id>.log`. A run that ended `crashed`, `unpushed`, `unknown`, `timeout`, or `failed` goes on the
   attention list, and the ticket is not dispatched again until an account in `trust.authorized_repliers` comments on
   it after the run ended: that is how a human says "try again". Otherwise, take the ticket over.
