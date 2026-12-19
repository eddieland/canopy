-- What an epic was begun from, beside its member tickets (DESIGN §43): a branch already pushed, or a merged PR, which
-- the operator named when they submitted it and its plan runs read as data. `repo` is the epic's repository a branch is
-- in, by its name in the map, and NULL for a PR, which its URL names; `ref` is the branch's name or the PR's URL. The
-- operator's word alone writes a row, as it submits the epic; no agent canopy runs can add one.
CREATE TABLE epic_sources (
    id       INTEGER PRIMARY KEY,
    epic_id  INTEGER NOT NULL REFERENCES epics(id),
    kind     TEXT NOT NULL CHECK (kind IN ('branch', 'pr')),
    repo     TEXT,
    ref      TEXT NOT NULL,
    UNIQUE (epic_id, kind, repo, ref)
);
