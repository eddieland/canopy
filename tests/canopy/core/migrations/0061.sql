-- sha256 of 0061_build_derivations.sql: 9b75a38b6d7a60da89c140a84e482ff72cde82d5b7e8c45004a546390e6d167c

INSERT INTO build_derivations (tick_id, ticket_key, repo, action, reason, held_by)
VALUES ((SELECT min(id) FROM ticks), 'PROJ-1', 'api', 'wait', 'the PR carries do-not-merge', 'hold_label');
