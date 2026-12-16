-- The files each agent run left in the state directory as it closed (DESIGN §26): the bytes its log and its prompt
-- held, read as the row closed, by whatever closed it, the run's own process or a tick's reconcile. NULL for a file
-- that was not there as a regular file then, so it was never written. A run's file that is gone now, with bytes here
-- and no `gc_passes` row whose cutoff covers it, was removed by something other than retention. `run_table` and
-- `run_id` name the run as in `run_tools`; a tick's own files are not here. No row for a run that closed before canopy
-- recorded them. Never removed (§26), as the run's row is not. Without a rowid, since every read is by run.
CREATE TABLE run_files (
    run_table     TEXT NOT NULL CHECK (
        run_table IN ('runs', 'chore_runs', 'review_runs', 'task_runs', 'epic_runs')
    ),
    run_id        INTEGER NOT NULL,
    log_bytes     INTEGER CHECK (log_bytes >= 0),
    prompt_bytes  INTEGER CHECK (prompt_bytes >= 0),
    recorded_at   TEXT NOT NULL,
    PRIMARY KEY (run_table, run_id)
) WITHOUT ROWID;
