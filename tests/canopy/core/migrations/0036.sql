-- sha256 of 0036_plan_split_approved.sql: c50951b238e2cd8168af0e1312e86b5f20fbecd2a24e2179be0d58b3f5c6b79a

-- Creates no table, so seeds no row; a plan the operator approved with its split shows the column is taken.
UPDATE plans SET approved_split = 1 WHERE id = (SELECT min(id) FROM plans WHERE approved_channel = 'cli');
