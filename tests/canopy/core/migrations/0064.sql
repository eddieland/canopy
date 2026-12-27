-- sha256 of 0064_exploration_freshness.sql: 30050bd3d6be864dff37952f9388cefeadddab6c6edb0b6669088a6d86f137db

INSERT INTO exploration_freshness (exploration_id, source, days, set_at)
VALUES ((SELECT min(id) FROM explorations), 'notes', 30, '2026-12-27T12:00:00Z');
