-- sha256 of 0061_build_derivations.sql: 5f42db35f51a876fdbdb23a33bd098a60535376be8dc816bca88f2ef932472b8

INSERT INTO build_derivations (tick_id, ticket_key, repo, action, reason, held_by)
VALUES ((SELECT min(id) FROM ticks), 'PROJ-1', 'api', 'wait', 'the PR carries do-not-merge', 'hold_label');
