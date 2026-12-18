-- The tick that took a poll's read as its own (DESIGN §6): a poll of a source that ended moments before a tick, and
-- asked all the tick would, stands in for that tick's run of the source, once. NULL for a tick's own run, and for a
-- poll no tick took.
ALTER TABLE connector_runs ADD COLUMN reused_by INTEGER REFERENCES ticks(id);

CREATE INDEX connector_runs_reused ON connector_runs(reused_by) WHERE reused_by IS NOT NULL;
