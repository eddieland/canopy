# M76. A PR's size by kind of file, sent to sinks

DESIGN §20 and §45, TRUST_MODEL T1 and T4. Asked for by the operator (2026-12-17): the announcement they post for
each PR at work names its size, and they want its thread to say how much of it is generated code, Python source,
Python tests, and so on, from what canopy already knows of the files. A sketch: the points under Open are the
operator's to settle first.

Today canopy counts a run's own change per file and marks each file written by hand or by a tool (§45), and counts a
ticket's branch whole only once its PR merged or closed, as totals. So while a PR is open the journal cannot say what
the PR holds: a `resume`'s rows are its fix alone. A file written by hand is one kind, whether source or test. And
nothing hands the counts to another program: a sink's message for a run that ended names its PR and no size.

This milestone records the branch against its base as each run ends, by kind of file, and sends it with the run's
message, so a sink of the operator's own writes the announcement. Two stages, in order, each in its own PR.

- **Stage 1, the record.** Beside who wrote a file (`file_kinds`), core reads from its path what it is: its language,
  by its name's ending, from a short list in code, and whether it is a test, by where it sits and how it is named. As a
  worker's run ends, where it counts its own change (§8 step 5), the harness counts the branch against its base too,
  one more `git diff --numstat` from the merge base it already found, and keeps a row per repository and group: who
  wrote the files, their language, test or not, how many files, and their lines added and removed. Totals per group,
  not a row per file, so they hold however many files the branch touches. Best effort, as the run's own count is: a
  branch not counted says why. `canopy show run:ID` prints the groups, and the run's page shows them in its Diff
  panel's summary. A task's run records the same.
- **Stage 2, sent.** A `run.ended` event of a run that left a PR carries the groups, per repository, in the `json`
  message a sink reads (§20); the `text` format and the Slack sink's posts are unchanged. The message's version rises
  if a sink reading the old shape would break, else not.
- **What stays as it is.** The counts and paths are the branch's text, as §45 says of a run's: they measure a PR for
  the operator, gate nothing, and reach no agent's prompt (T1). Every read is of commits the slot already holds, with
  the harness's flags (D107, T4). canopy neither formats nor posts the announcement: that is the sink's, a program of
  the operator's own. The branch as it ended (`unit_changes`) keeps its totals.
- **Not in this milestone:** a PR canopy's workers did not open, which the journal does not hold; a size label or
  emoji, which is the sink's to choose from the lines; languages or test conventions set in config.
- **Design.** Stage 1's PR adds to §45 that the branch against its base is counted by group at each run's end, and
  what a group is; stage 2's adds to §20 that a run's message carries it. No decision entry.
- **Tests with the fakes**, against real git in a worktree slot, as M69's are: an `implement` records its branch's
  groups, a lockfile and a snapshot apart from source and tests; a `resume` records the whole branch, not its fix
  alone; a joint run records each repository's; a branch whose count fails says why; the `json` message of a run with
  a PR holds the groups, and one without holds none; `core/test_db.py` and `test_records.py` for the migration and
  row type; a snapshot of `canopy show run:ID`; the mock journal's run with groups, and the Diff panel's unit test.

Open, for the operator:

- Whether a test is told by path alone (`tests/`, `test_*.py`, `*_test.go`, `*.test.ts`, `*.spec.ts`), or the map
  names a repository's test paths as it names `generated_paths`.
- Whether the announcement's title is the ticket's, which the journal holds, or the PR's own, which canopy would have
  to observe.
- Whether a sink posts once per PR by remembering what it posted, or canopy sends an event of its own when a unit's PR
  is first seen.

Accept: Live: a sink command of the operator's, run by canopy on a real ticket's `implement`, prints the channel line
and the thread's table for its PR, and the lines per group sum to what GitHub shows for the PR; after a `resume` on
it, the next message's groups are the whole PR's, not the fix's.

Status: not started.
