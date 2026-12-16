-- sha256 of 0034_plan_split.sql: 4e16d20ab394f8d3e0328327de787a2090ba66edcc9166f16a83248d2a048e60

-- Creates no table, so seeds no row; a plan with its planner's split and reason shows the columns are taken.
UPDATE plans SET split = 'recommended', split_reason = 'the export and the import can each be reviewed alone'
WHERE id = (SELECT min(id) FROM plans);
