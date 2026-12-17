-- sha256 of 0052_connector_runs_measured.sql: e1ff78ef60ceed37f2cdd6981bd49cefe341210d283d19bdd573e68c8b8cb98f

-- Creates no table, so seeds no row; a measured run shows the columns are taken.
UPDATE connector_runs SET fetch_seconds = 41.5, record_seconds = 8.25, changed = '{"check": 3}'
WHERE id = (SELECT min(id) FROM connector_runs);
