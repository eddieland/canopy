-- sha256 of 0049_epic_reviews.sql: aa1bb81a0b23fd44a35d75ce6f906c768a160521d737457715a1621f549e3f29

-- A close-out review asked of the first epic, and run as its first run, which shows the column taken.
UPDATE epic_runs SET kind = 'review' WHERE id = (SELECT min(id) FROM epic_runs);
INSERT INTO epic_review_requests (epic_id, asked_at, asked_channel, notes, run_id)
VALUES (
    (SELECT min(id) FROM epics), '2026-12-16T12:00:00Z', 'cli', 'look at the seams', (SELECT min(id) FROM epic_runs)
);
