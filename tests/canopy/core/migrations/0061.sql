-- sha256 of 0061_build_derivations.sql: ea1c6fcf6ca7068ab7094c8b718b799a1a607dec9086ef3610e7c21df90ae430

INSERT INTO build_derivations (tick_id, ticket_key, repo, action, reason, held_by, free)
VALUES ((SELECT min(id) FROM ticks), 'PROJ-1', 'api', 'wait', 'the PR carries do-not-merge', 'hold_label', 2);
