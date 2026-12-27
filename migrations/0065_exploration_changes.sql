-- The current wording stays on the exploration. Each edit saves the pair it replaced, in the same transaction.
-- The last round already started fixes which words a round saw even when two edits share a timestamp.
CREATE TABLE exploration_changes (
    id              INTEGER PRIMARY KEY,
    exploration_id  INTEGER NOT NULL REFERENCES explorations(id),
    after_round     INTEGER NOT NULL CHECK (after_round >= 0),
    question_was    TEXT NOT NULL,
    until_was       TEXT,
    changed_at      TEXT NOT NULL
);

CREATE INDEX exploration_changes_round ON exploration_changes(exploration_id, after_round);
