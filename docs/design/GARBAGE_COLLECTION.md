# Garbage collection

Part of the canopy design, normative like all of it: what canopy removes of its own history and caches, and what it
keeps. Sections are numbered across the whole design; the [README](README.md) has the map. Previous:
[Plans](PLANNING.md). Next: [The overseer's tools](OVERSEER_TOOLS.md).

## 26. Garbage collection

### What grows

| What | Grows by | Removed |
| --- | --- | --- |
| `runs/<id>.log`, `.prompt`, and per repository `<id>.<repo>.change.diff`, `<id>.<repo>.diff`, `.head` (§45) and a checklist's stretches (§42) | one set per worker run | after `run_files_days`; a plan run's prompt never |
| `task-runs/<id>.log`, `.prompt`, and the same diffs | one set per task run | after `run_files_days` |
| `ticks/<id>.log`, `.prompt` | one pair per tick | after `tick_files_days` (a tick not `ok`: `run_files_days`) |
| `chore-runs/<name>/<id>.log`, `.prompt` | one pair per chore run | after `run_files_days` |
| `reviews/<id>.log`, `.prompt`, `.diff` | one set per review run | after `run_files_days` |
| Any of those with no journal row | a review run that never started | after an hour |
| `canopy.log` | every log line of every canopy process | rotated past `log_max_mib` |
| `traces.jsonl` (§12, Traces) | every span, while traces are on | rotated as `canopy.log` is |
| `metrics.jsonl` (§12, Metrics) | every export of metrics, while metrics are on | rotated as `canopy.log` is |
| Attention items the harness raised | each open item, every tick | outside the window (below) |
| Connector runs and derivations (§30) | each tick, and each of the loop's polls (§6) | outside the window (below) |
| Check runs a `vcs` source keeps (§7) | each completed check run of a PR | once off its PR's head (below) |
| Commit status runs a `vcs` source keeps | each run of a commit status canopy tells apart | once off its PR's head (below) |
| Free pages and the WAL in the journal | deletes, and checkpoints held back by readers | checkpointed each pass; `canopy gc --vacuum` |
| Loose objects and packs in a primary clone | every worker's fetches and commits | by a live tick while its pool is idle, or `canopy gc --git` (below) |
| A slot's build outputs outside it, such as bazel's output base | every build in the slot | by `pools.idle_cmd`, in a slot long unleased (below) |
| `$XDG_CACHE_HOME/canopy/sandbox/<role>/` | every sandboxed run's tool caches | by hand, `canopy gc --caches` |
| A run's lock, object directory, desk, and review checkout | one per run | when the run ends, or by reconcile |
| `runtime/<digest>/` | one per definitions change | by reconcile when no run is live (§13) |
| `plan-exports/<digest>.json`, what an export last found as it stands (§25) | a line per plan, per destination | never |
| Notification events | each event | after 7 days once every sink has passed them (§20) |
| Agent memory's notes and proposals no longer in force (§28) | each one replaced, dropped, or retired | text after `memory_days`, the row kept; `canopy memory forget` and `purge` delete it |
| `sessions.db`, the index of every session's words (§13) | every session the runtime keeps, while `sessions.search` is `text` | rebuilt whole when its shape, cut, or exclude changes; removed below `text`; a session the runtime dropped, daily |

### What it never removes

- A record a guard counts: runs, their slots, review runs, attempt and review grants, and dismissals. Limits count
  over all time, and a guard that history can reset is not a guard (D030, D086).
- Ticks, tickets, messages, units, forgets, starts, notices, ended review requests, chore runs, the pools' upkeep
  runs, the web UI's record of its writes, and the overseer's own decisions, the audit log and prompt-evaluation corpus
  (§11, §19, §21, §22); plan files, the operator's to remove, and their runs' prompts, which the plan archive carries
  (§25); and what each run changed, its range of commits, by which a later run, a kick, or the operator tells which
  commits were whose (§45).
- Anything a live run uses, or a run's lifelock holds; remote branches, which `canopy gc` lists and deletes none of,
  since deleting one is outward-facing and may lose work (§22); and what is not canopy's: a chore's working
  directory (§19), ignored files in a pool slot (§18), the runtime's own data.

### The pass

Reconcile runs the pass on a live tick, never a dry run, at most once a day, under the tick lock. A pass that fails
logs it and the tick goes on: a full disk is the pass's reason to run, and must not stop the loop that would free it.
`canopy gc` runs it by hand; `--dry-run` changes nothing and reports what a pass would remove, and `--vacuum`, `--git`,
and `--caches` add steps; of them the loop runs only `--git`'s, as the pools' upkeep (below). It refuses inside a
tick or a run (TRUST_MODEL T1), and no flag shortens retention; only the operator's config does. An agent that could
remove history early could remove the transcript that shows what it did.

Files go only by the paths the journal records, or as orphans an hour old, and only regular files inside the state
directory, never a symlink. Each run records, as it ends, the bytes its log and prompt held, so a file gone later
shows whether it was ever written. A tick not `ok` keeps its files as long as a run, since the operator debugs those.
Reconcile alone rotates `canopy.log`, `traces.jsonl`, and `metrics.jsonl`, on every live tick: rotating in whichever
process crosses the size races the others, which follow each file to its new one. Rejected: gzip before deleting, which
gives the transcript reader two formats for history rarely opened after a month.

### The journal

A harness-raised attention item is deleted only once it is older than `journal_days` and its tick is outside the
window the attention list reads, so the list, its open-since, and notifications do not change. Rejected: recording
an item only when it opens and closes, which changes how §14 derives the list and every reader with it. Connector runs
and derivations (§30) go under the same rule, except each source's newest run and the newest that recorded the query's
result, which `canopy status`, `connector_failed`, and the derivation read. A connector's rate-limit hold goes
`journal_days` after it lifts. A kept check or status run goes after
`journal_days` once a read shows its PR at another head, merged, or closed, since `handled` reads only those at the
head. `--vacuum` refuses while any run is live, and when the disk has less free space than the journal, since `VACUUM`
writes a whole copy first.

### Git in the primary clones

`canopy gc --git` runs only git's `loose-objects` and `incremental-repack` maintenance, then `prune-packed`, none of
which deletes an object no pack holds or prunes a worktree, what made automatic maintenance unsafe for slots in use
(§18), and removes the temporary pack files an interrupted fetch left a day ago; a partial clone's packs stay
uncombined. It holds the dispatch lock for each repository in turn, skips one with a leased slot or with git's own
maintenance under way, and runs git as the harness always does (D107). `canopy gc --caches` empties a role's sandbox
cache (§24) while no run of that role is live.

### The pools' upkeep

A live tick, after starting its runs, runs at most one upkeep job, recorded in the journal, taking the dispatch lock
without waiting; a lease waits for the job no longer than its timeout. With `pools.git_maintenance`, the default, it
runs `--git`'s steps in a clone whose pool has no leased slot, once git counts more than `git_max_packs` packs or
`git_max_loose` loose objects, looking once in `git_every_hours`; a `--git` by hand counts as a look. Cron cannot tell
an idle pool from a busy one, and git's own maintenance is what §18 turned off. `pools.idle_cmd`, private as
`setup_cmd` is (TRUST_MODEL T7), runs in a slot not leased now and idle `idle_after_days`, since its newest recorded
lease or its directory's last change, once each idle spell: it frees what builds keep outside the slot, such as
bazel's output base. A job that fails raises `upkeep_failed` until a newer one there does not, and blocks no dispatch.

### Configuration

`[retention]` and `[pools]` are personal, in the user file (§12). Each `[retention]` key is a non-negative integer,
and `0` keeps that kind forever. The defaults are a proposal until measured live.

### Open

- The defaults, retention's and the upkeep's thresholds and pace, from the measurement.
- Whether the overseer's own attention rows, also recorded every tick an item stays open, need a rule of their own.
  They are the evaluation corpus, so not until the measurement shows their share.
- Whether connector runs and derivations need a key of their own rather than `journal_days`.
