-- sha256 of 0040_effective_configs.sql: 436eecddbab08cce8e8750c359d9df036b3b0a8a258f629726b404c4f6a89690

INSERT INTO effective_configs (digest, settings, recorded_at)
VALUES (
    'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',
    '{"connect":{"every_minutes":5},"runtime":{"models":{"worker":"anthropic/claude-sonnet"}}}',
    '2026-12-03T10:00:00Z'
);

INSERT INTO ticks (started_at, dry_run, status, config_digest)
VALUES ('2026-12-03T10:00:00Z', 0, 'ok', 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa');
