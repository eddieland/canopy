-- sha256 of 0053_epic_sources.sql: 546219922c3abf100ac97f961bfeea0c416dc7831e2e1512d3b0b44947577781

-- An epic begun from a branch already pushed and a merged PR.
INSERT INTO epic_sources (epic_id, kind, repo, ref) VALUES ((SELECT min(id) FROM epics), 'branch', 'api', 'sessions');
INSERT INTO epic_sources (epic_id, kind, repo, ref)
VALUES ((SELECT min(id) FROM epics), 'pr', NULL, 'https://github.com/acme/api/pull/7');
