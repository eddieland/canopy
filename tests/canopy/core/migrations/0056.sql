-- sha256 of 0056_epic_grants.sql: a514132520dd7c9a1c7d0491cd3ad72141257a3e5127075558598b02a3e73f91

-- An epic the operator allowed two more plan runs.
INSERT INTO epic_grants (epic_id, runs, granted_at) VALUES ((SELECT min(id) FROM epics), 2, '2026-12-21T12:00:00Z');
