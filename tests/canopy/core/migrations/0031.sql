-- sha256 of 0031_unit_changes.sql: e3885d622d6dc06c376f995fc6be57cebfc118c0127220bdad94b475cb772373

INSERT INTO unit_changes (
    ticket_key, repo, pr_url, state, base_ref, merge_base_sha, head_sha, files_changed, lines_added, lines_removed,
    recorded_at
)
VALUES (
    (SELECT min(key) FROM tickets), 'repo', 'https://github.com/acme/api/pull/7', 'merged', 'main', 'abc1234',
    'def5678', 3, 40, 12, '2026-12-01T10:00:00Z'
);
INSERT INTO unit_changes (ticket_key, repo, pr_url, state, head_sha, missing, recorded_at)
VALUES (
    (SELECT min(key) FROM tickets), 'repo', 'https://github.com/acme/api/pull/8', 'closed', 'abc9999',
    'its head is not in the primary clone', '2026-12-01T10:00:00Z'
);
