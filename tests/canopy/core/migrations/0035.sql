-- sha256 of 0035_check_descriptions.sql: b5ec4e779af81f48e8e36723c414f25d8fca1642d15a23d1384fb052d0079b5a

-- Creates no table, so seeds no row; a check read with its description shows the column is taken.
UPDATE observed_checks SET description = 'Waiting for 1 approval from the owners'
WHERE pr_url = (SELECT min(pr_url) FROM observed_checks);
