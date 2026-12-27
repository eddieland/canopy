-- An operator's reminder for one named source. No row means no reminder, including for every existing exploration.
-- Sinks remember the id between ticks. After a limit is cleared, its id must never go to another reminder.
CREATE TABLE exploration_freshness (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    exploration_id  INTEGER NOT NULL REFERENCES explorations(id),
    source          TEXT NOT NULL,
    days            INTEGER NOT NULL CHECK (days > 0),
    set_at          TEXT NOT NULL,
    snoozed_until   TEXT,
    snoozed_digest  TEXT,
    UNIQUE (exploration_id, source)
);
