-- Who wrote each file a worker's or a task's run changed (DESIGN §45), as the harness classed it when it counted the
-- run's own change: `hand`, or written by a tool, `generated`, `lockfile`, or `snapshot`, by the repository's
-- `.gitattributes` at the commit counted to, then canopy's own list, then the map's `generated_paths`. NULL when canopy
-- could not class the run's files, and for every row from before this migration. On `run_changes`, the lines added and
-- removed in the files written by hand, over every file counted, those past the bound of `run_change_files` included;
-- NULL when the files were not counted or not classed.
ALTER TABLE run_change_files ADD COLUMN kind TEXT CHECK (kind IN ('hand', 'generated', 'lockfile', 'snapshot'));
ALTER TABLE run_changes ADD COLUMN hand_added INTEGER;
ALTER TABLE run_changes ADD COLUMN hand_removed INTEGER;
