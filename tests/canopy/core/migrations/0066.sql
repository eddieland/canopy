-- sha256 of 0066_task_check_ins.sql: b776ea47138e33c20b5f89bb0a27866a79ac77263f6b164b3141c1b38d03ec24

INSERT INTO task_check_ins (task_id, status, changed_at, parent_id)
VALUES ((SELECT min(id) FROM tasks), 'cancelled', '2026-12-27T12:00:00Z', (SELECT min(id) FROM task_runs));
INSERT INTO task_check_in_edits (task_id, action, at, previous)
VALUES ((SELECT min(id) FROM tasks), 'cancel', '2026-12-27T12:00:00Z', '2026-12-27T13:00:00Z');
