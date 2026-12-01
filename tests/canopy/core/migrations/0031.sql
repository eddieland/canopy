-- sha256 of 0031_plan_steps_and_decisions.sql: b4316867aa16c80be86777b64b4c6ae7f5ddb155812a8461b704e6234677f647

-- Creates no table, so seeds no row; a plan measured with its steps and decisions shows the columns are taken.
UPDATE plan_metrics SET version = 3, steps = 4, decisions = 1
WHERE plan_id = (SELECT min(plan_id) FROM plan_metrics WHERE problem IS NULL);
