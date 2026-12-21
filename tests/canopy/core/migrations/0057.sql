-- sha256 of 0057_watched_prs.sql: f6c329b2a761ad43d9c91a7627b72e9f018c650ff275a759d6c63872efe559c5

-- A PR a watch returned, asked of the operator and one of their teams, reviewed by someone else at an older head.
INSERT INTO watched_prs (
    url, repository, number, author, head_sha, state, draft, created_at, ready_at, review_decision, requested, reviews,
    additions, deletions, files, paths, paths_complete, checks_passed, checks_failed, checks_pending, observed_at
)
VALUES (
    'https://github.com/acme/api/pull/31', 'acme/api', 31, 'dana', '9b2f4c6e1a7d', 'open', 0, '2026-12-19T09:00:00Z',
    '2026-12-19T09:00:00Z', 'review_required', '["me", "acme/maps"]',
    '[{"author": "bo", "state": "commented", "commit": "1111111"}]', 40, 2, 2, '["billing/charge.py", "README.md"]', 1,
    3, 0, 1, '2026-12-19T12:00:00Z'
);
