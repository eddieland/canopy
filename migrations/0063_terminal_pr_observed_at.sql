-- Start the polling grace period on the first whole read of a terminal PR.
ALTER TABLE observed_prs ADD COLUMN terminal_observed_at TEXT;
ALTER TABLE observed_prs ADD COLUMN terminal_retry_until TEXT;
