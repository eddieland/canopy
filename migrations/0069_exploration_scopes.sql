-- Absence means the operator opened a defined question. Only a validated scoping result fills a draft.
CREATE TABLE exploration_scopes (
    exploration_id INTEGER PRIMARY KEY REFERENCES explorations(id),
    prompt         TEXT NOT NULL,
    round_id       INTEGER REFERENCES exploration_rounds(id),
    question       TEXT,
    until          TEXT,
    missing        TEXT,
    accepted_at    TEXT,
    CHECK ((round_id IS NOT NULL AND question IS NOT NULL AND until IS NOT NULL AND missing IS NOT NULL)
        OR (round_id IS NULL AND question IS NULL AND until IS NULL AND missing IS NULL AND accepted_at IS NULL))
);
