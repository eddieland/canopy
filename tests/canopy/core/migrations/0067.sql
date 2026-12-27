-- sha256 of 0067_decided_sources.sql: 0c432481d15c2c099a921c5e92d5d4be851c147a6f9d12068c38e7756246493a

INSERT INTO exploration_sources (exploration_id, name, kind, path, origin, proposer, reason, proposed_at, state)
VALUES ((SELECT min(id) FROM explorations), 'more', 'file', '/srv/more', 'opening', 'operator',
        'More notes', '2026-12-27T13:00:00Z', 'proposed');
