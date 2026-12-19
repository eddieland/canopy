-- sha256 of 0055_check_states_observed_at.sql: dcc44b54514bf134bf320c5e6016ebe21ce7d8db3af72f70e0fb8145c7c3708b

-- Creates no table, so seeds no row; a PR read at its head, and a check in its state there, show the columns taken.
UPDATE observed_prs SET head_observed_at = '2026-12-19T12:00:00Z' WHERE url = (SELECT min(url) FROM observed_prs);
UPDATE observed_checks SET state_observed_at = '2026-12-19T12:00:00Z'
WHERE pr_url = (SELECT min(pr_url) FROM observed_checks);
