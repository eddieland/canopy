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

-- A run's row id is its item's id, which `item_numbers` keeps after the journal's upkeep removes the row: so the row id
-- is never given twice (AUTOINCREMENT), or a later run that took a removed one's id would take its number too. SQLite
-- cannot make a column AUTOINCREMENT in place, so the table is rebuilt with every row and index it had; no table
-- references it. Ids removed before this migration were never numbered, so the new table goes on from the highest kept.
CREATE TABLE observed_status_runs_new (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    pr_url       TEXT NOT NULL,
    name         TEXT NOT NULL,
    head_sha     TEXT NOT NULL,
    conclusion   TEXT CHECK (
        conclusion IN (
            'success', 'failure', 'error', 'neutral', 'cancelled', 'skipped', 'timed_out', 'action_required',
            'startup_failure', 'stale'
        )
    ),
    observed_at  TEXT NOT NULL,
    -- The run's journal number, taken when a source first observed it ended; NULL while it runs, and for a run that
    -- ended before this column.
    number       INTEGER
);
INSERT INTO observed_status_runs_new (id, pr_url, name, head_sha, conclusion, observed_at)
SELECT id, pr_url, name, head_sha, conclusion, observed_at FROM observed_status_runs;
DROP TABLE observed_status_runs;
ALTER TABLE observed_status_runs_new RENAME TO observed_status_runs;
CREATE INDEX observed_status_runs_context ON observed_status_runs(pr_url, name, head_sha);
CREATE INDEX observed_status_runs_observed ON observed_status_runs(observed_at);
