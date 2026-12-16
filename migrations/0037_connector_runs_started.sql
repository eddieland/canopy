-- The Connectors report reads a window of the connectors' runs by when they started (DESIGN §30), and the window
-- before it for its comparison. The loop's polls write a run every few minutes of every day, so without this each
-- report scanned every run the journal keeps, twice.
CREATE INDEX connector_runs_started ON connector_runs(started_at);
