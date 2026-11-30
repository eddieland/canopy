-- sha256 of 0029_status_run_numbers.sql: e4ee187cfbfdc5883be2e32c8f2ce5a7a789bc7bdd48c11a2719c28d79952005

-- Rebuilds one table and creates none; a status run, numbered, shows the new kind is taken.
INSERT INTO item_numbers (kind, subject, id, numbered_at)
VALUES ('status_run', 'https://github.com/acme/api/pull/7', '1', '2026-11-30T10:01:00Z');
INSERT INTO observed_status_runs (pr_url, name, head_sha, conclusion, observed_at, number)
VALUES (
    'https://github.com/acme/api/pull/7', 'jenkins', 'abc1234', 'failure', '2026-11-30T10:01:00Z',
    (SELECT number FROM item_numbers WHERE kind = 'status_run' AND id = '1')
);
