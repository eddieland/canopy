-- sha256 of 0050_connector_runs_reused.sql: bf17ca0f4eb61d20f33cd1a04f83f934847b9cab91f824e255be9da755e43f99

-- Creates no table, so seeds no row; a poll a tick took as its read shows the column is taken.
UPDATE connector_runs SET reused_by = (SELECT min(id) FROM ticks)
WHERE id = (SELECT min(id) FROM connector_runs WHERE tick_id IS NULL);
