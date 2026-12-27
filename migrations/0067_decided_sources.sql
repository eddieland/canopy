-- A proposal is immutable. Its id belongs to one exploration, its name stays reserved even after a No.
-- after_round records which round had already started at Yes, so a concurrent result cannot finish the new work.
CREATE TABLE exploration_sources (
    id              INTEGER PRIMARY KEY,
    exploration_id  INTEGER NOT NULL REFERENCES explorations(id),
    name            TEXT NOT NULL,
    kind            TEXT NOT NULL CHECK (kind IN ('file', 'directory', 'page')),
    path            TEXT NOT NULL,
    origin          TEXT NOT NULL,
    proposer        TEXT NOT NULL,
    reason          TEXT NOT NULL,
    proposed_at     TEXT NOT NULL,
    state           TEXT NOT NULL CHECK (state IN ('proposed', 'accepted', 'rejected')),
    decided_at      TEXT,
    after_round     INTEGER,
    fetched_at      TEXT,
    sha256          TEXT,
    UNIQUE (exploration_id, name),
    CHECK ((state = 'proposed') = (decided_at IS NULL))
);

-- Old openings already authorized their paths. Their JSON held no kind. Classify by metadata at upgrade.
INSERT INTO exploration_sources (
    exploration_id, name, kind, path, origin, proposer, reason, proposed_at, state, decided_at
)
SELECT e.id, s.value ->> 'name', local_source_kind(s.value ->> 'path'), s.value ->> 'path',
        'opening', 'operator', 'Named before source review', e.opened_at, 'accepted', e.opened_at
FROM explorations AS e, json_each(e.sources_json) AS s
ORDER BY e.id, s.key;
