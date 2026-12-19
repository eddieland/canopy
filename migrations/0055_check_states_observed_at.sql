-- When a source first observed a PR at the head it has now, and a check at that head in the state it has now (DESIGN
-- §30), each kept across reads while it stays so: a build that never reports at a head is timed from the last change
-- there (`check_stuck`, §14). A row read before these columns is taken as first seen at its last read.
ALTER TABLE observed_prs ADD COLUMN head_observed_at TEXT;
UPDATE observed_prs SET head_observed_at = observed_at;
ALTER TABLE observed_checks ADD COLUMN state_observed_at TEXT;
UPDATE observed_checks SET state_observed_at = observed_at;
