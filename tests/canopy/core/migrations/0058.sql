-- sha256 of 0058_explorations.sql: 6394a13ae1dc167f28f24b6aacf1952f4eaabae6507f97a32bcf87ac394ac666

-- An exploration whose first round made the first version of its brief, read a file, and answered the operator's
-- advice.
INSERT INTO explorations (
    question, until, sources_json, every_minutes, max_rounds, max_cost_usd, status, status_at, channel, opened_at
)
VALUES (
    'Why are the nightly builds slow?', 'A cause we can fix in a week', '[{"name": "notes", "path": "/srv/notes"}]',
    1440, 20, 5.0, 'open', '2026-12-22T12:00:00Z', 'cli', '2026-12-22T12:00:00Z'
);
INSERT INTO messages (subject_kind, subject_id, at, source, kind, channel, body)
VALUES (
    'exploration', (SELECT CAST(min(id) AS TEXT) FROM explorations), '2026-12-22T12:05:00Z', 'operator', 'reply', 'cli',
    'Look at the cache first.'
);
INSERT INTO exploration_rounds (
    exploration_id, n, run_id, tick_id, message_id, sources_json, duties_json, outcome, step_kind, step_why, summary,
    version, started_at, ended_at
)
VALUES (
    (SELECT min(id) FROM explorations), 1, (SELECT min(id) FROM chore_runs), (SELECT min(id) FROM ticks),
    (SELECT max(id) FROM messages),
    '[{"name": "notes", "digest": "d1", "files": 1, "bytes": 120, "left_out": 0, "problem": null}]',
    '{"answer": [1], "refute": null, "prune": false}', 'revised', 'read', 'Nothing is read yet.',
    'The cache is rebuilt every night.', 1, '2026-12-22T12:10:00Z', '2026-12-22T12:20:00Z'
);
INSERT INTO exploration_briefs (
    exploration_id, version, round_id, brief_json, sha256, leading, confidence, size, created_at
)
VALUES (
    (SELECT min(id) FROM explorations), 1, (SELECT min(id) FROM exploration_rounds), '{}', 'b1', 'cold-cache', 'low',
    2, '2026-12-22T12:20:00Z'
);
INSERT INTO exploration_reads (exploration_id, round_id, source, path, sha256, gist, repeat, read_at)
VALUES (
    (SELECT min(id) FROM explorations), (SELECT min(id) FROM exploration_rounds), 'notes', 'builds.md', 'f1',
    'The cache key holds the date.', 0, '2026-12-22T12:20:00Z'
);
INSERT INTO exploration_answers (exploration_id, round_id, message_id, answer, answered_at)
VALUES (
    (SELECT min(id) FROM explorations), (SELECT min(id) FROM exploration_rounds), (SELECT max(id) FROM messages),
    'Read: its key holds the date, so every night misses.', '2026-12-22T12:20:00Z'
);
