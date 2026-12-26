-- sha256 of 0062_connector_rate_limits.sql: 335a1f0b9721c8d3fd593d31d5681828c8dd50464832b4dd34530e8fa9969166

INSERT INTO connector_holds (kind, source, limited_until, stderr)
VALUES ('vcs', 'github', '2026-10-18T09:00:00.000Z', 'API rate limit exceeded');
