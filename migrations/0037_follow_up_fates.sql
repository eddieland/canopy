-- What became of each follow-up (DESIGN §18), as the tracker source observes it: when a read first saw it carry a
-- queue label, the label's time where the tracker gives one; and when it closed and how, `done` or `declined`, as the
-- tracker says, else when a read first saw it closed, and NULL how. A read that sees it open again clears both. Its
-- first run is read from `runs`. NULL for every row from before this migration until the source reads it. `asked_at`
-- is when canopy last asked the source for it, whether or not the read came back, and `misses` how many reads in a
-- row did not read it whole, so one the tracker cannot read is asked for once an hour, and only a few times.
ALTER TABLE follow_ups ADD COLUMN labeled_at TEXT;
ALTER TABLE follow_ups ADD COLUMN closed_at TEXT;
ALTER TABLE follow_ups ADD COLUMN closed_as TEXT CHECK (closed_as IN ('done', 'declined'));
ALTER TABLE follow_ups ADD COLUMN asked_at TEXT;
ALTER TABLE follow_ups ADD COLUMN misses INTEGER NOT NULL DEFAULT 0 CHECK (misses >= 0);
