-- sha256 of 0041_tool_call_order.sql: e7d1796f552446b3f0bf927fd4bc4c9b9be242b7f6db9dea9422b6a5d5ecd077

INSERT INTO run_tool_calls (run_table, run_id, position, tool, failed, refused)
VALUES ('runs', 1, 0, 'bash', 1, 'external_directory');
