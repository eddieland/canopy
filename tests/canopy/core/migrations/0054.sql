-- sha256 of 0054_epic_findings.sql: 293ba266141ba1e8be213777cead3ea0b23d6b3bf4505d567186053d72a99693

-- A member's worker found a contract of its epic's approved plan could not hold.
INSERT INTO epic_findings (epic_id, epic_plan_id, run_id, ticket_key, ref, why, provisional, at)
VALUES (
    (SELECT min(id) FROM epics), (SELECT min(id) FROM epic_plans), (SELECT min(id) FROM runs), 'PROJ-2', 'C1',
    'the store needs a version column', 0, '2026-12-19T12:00:00Z'
);
