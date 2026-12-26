-- A reader's rate limit survives the process that learned it.
CREATE TABLE connector_holds (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    kind           TEXT NOT NULL CHECK (kind IN ('tracker', 'vcs')),
    source         TEXT NOT NULL,
    limited_until  TEXT NOT NULL,
    stderr         TEXT NOT NULL,
    other_failure  TEXT,
    reported       INTEGER NOT NULL DEFAULT 0 CHECK (reported IN (0, 1)),
    capped         INTEGER NOT NULL DEFAULT 0 CHECK (capped IN (0, 1))
);

CREATE INDEX connector_holds_kind ON connector_holds(kind, limited_until);

ALTER TABLE connector_runs ADD COLUMN rate_limit_until TEXT;
