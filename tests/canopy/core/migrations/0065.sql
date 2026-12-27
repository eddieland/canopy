-- sha256 of 0065_exploration_changes.sql: 33d4a9b72c27a379b97d0837bb9a07c7c1e3b83b91bbc4aaa2fd636477d58032

INSERT INTO exploration_changes (exploration_id, after_round, question_was, until_was, changed_at)
VALUES ((SELECT min(id) FROM explorations), 0, 'Why is it slow?', NULL, '2026-12-27T13:00:00Z');
