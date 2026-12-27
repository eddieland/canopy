-- sha256 of 0069_exploration_scopes.sql: ae890c609cf65c37571f72a4149efe40c169e0e2a45954c1468dbf3ef9409680

INSERT INTO exploration_scopes (exploration_id, prompt)
VALUES ((SELECT min(id) FROM explorations), 'Where should we look first?');
