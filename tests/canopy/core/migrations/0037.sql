-- sha256 of 0037_done_comments.sql: 2d46e3b1c1d04ef7d0803687a6b52717b0c8da23858942e14925cc4b60ba7e21

INSERT INTO done_comments (ticket_key, status, body, comment_id, url, noted_at, posted_at)
VALUES (
    (SELECT min(key) FROM tickets), 'sent', 'CANOPY: This looks done: https://github.com/acme/api/pull/7 merged.',
    '9001', 'https://github.com/acme/api/issues/12#issuecomment-9001', '2026-12-03T10:00:00Z', '2026-12-03T10:00:05Z'
);
