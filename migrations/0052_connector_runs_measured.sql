-- How a source's run split its time, and how much of what it recorded was news (DESIGN §30): the seconds its
-- connector took to print what it read, the seconds canopy took to check and record that, and the rows of each kind
-- the read left different from what the journal held, new and removed ones among them, as a JSON object. Each NULL
-- for a run that recorded nothing, a source with no subject read whole, and a run from before canopy measured it.
ALTER TABLE connector_runs ADD COLUMN fetch_seconds REAL;
ALTER TABLE connector_runs ADD COLUMN record_seconds REAL;
ALTER TABLE connector_runs ADD COLUMN changed TEXT;
