-- sha256 of 0030_status_run_numbers.sql: 43fca2f9a7b5cf98cda070da9eb9b81cb8b975f18c81c93f1929ee1a27f8a118

-- Rebuilds two tables and creates none; a status run, numbered, shows the new kind is taken.
INSERT INTO item_numbers (kind, subject, id, numbered_at)
VALUES ('status_run', 'https://github.com/acme/api/pull/7', '1', '2026-11-30T10:01:00Z');
INSERT INTO observed_status_runs (pr_url, name, head_sha, conclusion, observed_at, number)
VALUES (
    'https://github.com/acme/api/pull/7', 'jenkins', 'abc1234', 'failure', '2026-11-30T10:01:00Z',
    (SELECT number FROM item_numbers WHERE kind = 'status_run' AND id = '1')
);
