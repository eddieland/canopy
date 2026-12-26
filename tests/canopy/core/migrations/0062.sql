-- sha256 of 0062_connector_rate_limits.sql: ee59ac2791a13d0730a76e05f11ab215be98d1cfdbf0b5514efaadec262f4699

INSERT INTO connector_holds (kind, source, limited_until, stderr)
VALUES ('vcs', 'github', '2026-10-18T09:00:00.000Z', 'API rate limit exceeded');
