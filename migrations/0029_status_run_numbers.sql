-- A commit status's run takes a journal number when a source first observes it ended (DESIGN §35), its kind
-- `status_run` and its id the run's row in `observed_status_runs`, as a check run takes one: so a `ci` cursor passes a
-- failure seen only as a status, a status run on a new head is newer than the cursor, and one a resume had is not new
-- again each tick. A run that ended before this migration keeps no number, and is read as before. SQLite cannot change
-- a CHECK, so `item_numbers` is rebuilt with every row it had; no table references it.

CREATE TABLE item_numbers_new (
    number         INTEGER PRIMARY KEY AUTOINCREMENT,
    kind           TEXT NOT NULL CHECK (
        kind IN ('comment', 'review', 'review_comment', 'pr_comment', 'check_run', 'status_run', 'review_run')
    ),
    subject        TEXT NOT NULL,
    id             TEXT NOT NULL,
    numbered_at    TEXT NOT NULL,
    shown_tick_id  INTEGER REFERENCES ticks(id),
    UNIQUE (subject, kind, id)
);
INSERT INTO item_numbers_new (number, kind, subject, id, numbered_at, shown_tick_id)
SELECT number, kind, subject, id, numbered_at, shown_tick_id FROM item_numbers;
-- A number is never given twice: the new table goes on from the highest the old one ever gave, not the highest kept.
DELETE FROM sqlite_sequence WHERE name = 'item_numbers_new';
INSERT INTO sqlite_sequence (name, seq) SELECT 'item_numbers_new', seq FROM sqlite_sequence WHERE name = 'item_numbers';
DROP TABLE item_numbers;
ALTER TABLE item_numbers_new RENAME TO item_numbers;

-- The run's journal number, taken when a source first observed it ended; NULL while it runs, and for a run that ended
-- before this column.
ALTER TABLE observed_status_runs ADD COLUMN number INTEGER;
