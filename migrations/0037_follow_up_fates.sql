-- What became of each follow-up (DESIGN §18), as the tracker source observes it: when a read first saw it carry a
-- queue label, the label's time where the tracker gives one; and when it closed and how, `done` or `declined`, as the
-- tracker says, else when a read first saw it closed, and NULL how. A read that sees it open again clears both. Its
-- first run is read from `runs`. NULL for every row from before this migration until the source reads it.
ALTER TABLE follow_ups ADD COLUMN labeled_at TEXT;
ALTER TABLE follow_ups ADD COLUMN closed_at TEXT;
ALTER TABLE follow_ups ADD COLUMN closed_as TEXT CHECK (closed_as IN ('done', 'declined'));
