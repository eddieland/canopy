-- sha256 of 0031_plan_steps_and_decisions.sql: 2c37ea48c797c4cb827c4f2e7b55d75e70881a4a59c7ecf5c971e1dcc6a7e100

-- Creates no table, so seeds no row; a plan measured with its steps and decisions shows the columns are taken.
UPDATE plan_metrics SET version = 3, steps = 4, decisions = 1 WHERE plan_id = (SELECT min(plan_id) FROM plan_metrics);
