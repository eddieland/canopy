-- sha256 of 0068_exploration_pages.sql: 08209c5e5fa3cc6298d2958c3ddbe55e0ff51dcbd063d0876d529b84a7ac73b7

INSERT INTO exploration_sources (exploration_id, name, kind, path, origin, proposer, reason, proposed_at,
                                  state, decided_at)
VALUES ((SELECT min(id) FROM explorations), 'manual', 'page', 'https://example.org/manual', 'opening',
        'operator', 'Instructions', '2026-12-27T13:00:00Z', 'accepted', '2026-12-27T13:01:00Z');

INSERT INTO exploration_fetches (source_id, host, started_at)
VALUES ((SELECT max(id) FROM exploration_sources), 'example.org', '2026-12-27T13:01:01Z');
