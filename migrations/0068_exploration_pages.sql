-- Only the latest usable text stays, distinct from the record of attempts. A refresh never edits a past round.
ALTER TABLE exploration_sources ADD COLUMN page_text TEXT;
ALTER TABLE exploration_sources ADD COLUMN fetch_note TEXT;
ALTER TABLE exploration_sources ADD COLUMN refresh_at TEXT;

-- Reserve the host before starting the child. No transaction spans a network call.
CREATE TABLE exploration_fetches (
    id          INTEGER PRIMARY KEY,
    source_id   INTEGER NOT NULL REFERENCES exploration_sources(id),
    host        TEXT NOT NULL,
    started_at  TEXT NOT NULL,
    ended_at    TEXT,
    before_sha  TEXT,
    after_sha   TEXT,
    note        TEXT
);

CREATE INDEX exploration_fetch_host ON exploration_fetches(host, started_at);
CREATE INDEX exploration_fetch_source ON exploration_fetches(source_id, id);
