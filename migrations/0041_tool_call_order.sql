-- Each tool call of an agent run in the order it ended (DESIGN §13), so what came after a failed call, and which calls
-- the run's permission rules refused, are a query rather than a read of a log retention deletes. `run_table` and
-- `run_id` name the run as in `run_tools`; `position` counts its calls from 0, in the order the runtime printed them
-- ending. `tool` is named as its `run_tools` row names it. `failed` is 1 for a call that ended in an error, and
-- `refused` the permission the run's rules refused it under, as the runtime's error names it (`external_directory`, or
-- a tool's name), NULL for one they did not refuse or a runtime whose error does not name it. Written with `run_tools`
-- when the run reports what it cost, at most 10,000 calls a run, the first; a call past them still counts in
-- `run_tools`. No row for a run whose template prints no events, nor for any run from before canopy recorded them.
-- Without a rowid, since every read is by run.
CREATE TABLE run_tool_calls (
    run_table  TEXT NOT NULL CHECK (
        run_table IN ('ticks', 'runs', 'chore_runs', 'review_runs', 'task_runs', 'epic_runs')
    ),
    run_id     INTEGER NOT NULL,
    position   INTEGER NOT NULL CHECK (position >= 0),
    tool       TEXT NOT NULL,
    failed     INTEGER NOT NULL CHECK (failed IN (0, 1)),
    refused    TEXT CHECK (refused IS NULL OR failed = 1),
    PRIMARY KEY (run_table, run_id, position)
) WITHOUT ROWID;
