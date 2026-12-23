-- Explorations (DESIGN §47): a question the operator hands canopy to work on for weeks, from sources they name, a
-- round at a time. Only the operator's channels write a row, refused inside a tick or any run: opening one is the
-- authorization, and `question` and `until` are their words. An exploration is stopped, never deleted, so its rounds
-- and its brief's versions stay to read. `until` is the stopping rule they gave, NULL for none. `sources_json` is the
-- sources they named, a JSON array of `{"name", "path"}`, each path absolute on the operator's machine, which is why
-- `channel`, where they opened it, is `cli` on every row: the shell alone opens one.
-- `every_minutes` is its cadence, and `max_rounds` and `max_cost_usd` its budget, the second NULL for no limit in
-- dollars. `status_reason` says why it stands as it does, in canopy's words, NULL where the status says it all:
-- while it is `open`, and once the operator stopped it. `seen_version` is the newest version of its brief the
-- operator has read, 0 for none, and `seen_at` when they read it.
CREATE TABLE explorations (
    id             INTEGER PRIMARY KEY,
    question       TEXT NOT NULL,
    until          TEXT,
    sources_json   TEXT NOT NULL,
    every_minutes  INTEGER NOT NULL CHECK (every_minutes > 0),
    max_rounds     INTEGER NOT NULL CHECK (max_rounds > 0),
    max_cost_usd   REAL CHECK (max_cost_usd > 0),
    status         TEXT NOT NULL CHECK (status IN ('open', 'stuck', 'done', 'spent', 'stopped')),
    status_reason  TEXT,
    status_at      TEXT NOT NULL,
    channel        TEXT NOT NULL CHECK (channel IN ('cli', 'web')),
    opened_at      TEXT NOT NULL,
    seen_version   INTEGER NOT NULL DEFAULT 0 CHECK (seen_version >= 0),
    seen_at        TEXT
);

-- An exploration's rounds, counted from 1 in `n`. A round is a run of canopy's chore agent, so its run is a
-- `chore_runs` row, which holds its process, its log, and what it cost; this row holds what the round was given and
-- what came of it. `tick_id` is the tick that started it. `message_id` is the newest of the operator's advice when it
-- started, NULL when there was none, as `task_runs.message_id` is. `sources_json` is the snapshot of its sources the
-- round read, a JSON array of `{"name", "digest", "files", "bytes", "left_out", "problem"}`, and `duties_json` what it
-- had to do beside its own next step, `{"answer": [message ids], "refute": key or null, "prune": bool}`. `outcome` is
-- NULL while it runs; `refused` is a revision canopy's rules turned down, which leaves the brief as it was, with why
-- in `refused_reason`. `step_kind`, `step_why`, and `summary` are as the round reported them, NULL when it reported
-- none. `version` is the version of the brief it made, NULL when it made none.
CREATE TABLE exploration_rounds (
    id              INTEGER PRIMARY KEY,
    exploration_id  INTEGER NOT NULL REFERENCES explorations(id),
    n               INTEGER NOT NULL CHECK (n > 0),
    run_id          INTEGER NOT NULL REFERENCES chore_runs(id),
    tick_id         INTEGER REFERENCES ticks(id),
    message_id      INTEGER REFERENCES messages(id),
    sources_json    TEXT NOT NULL,
    duties_json     TEXT NOT NULL,
    outcome         TEXT CHECK (outcome IN ('revised', 'unchanged', 'refused', 'stuck', 'done', 'failed')),
    step_kind       TEXT,
    step_why        TEXT,
    summary         TEXT,
    refused_reason  TEXT,
    version         INTEGER,
    started_at      TEXT NOT NULL,
    ended_at        TEXT,
    UNIQUE (exploration_id, n)
);

-- A chore run is one round's: how a round is found from its run.
CREATE UNIQUE INDEX exploration_rounds_run ON exploration_rounds(run_id);

-- Each version of an exploration's brief, counted from 1: what it thinks now, kept whole so every earlier version
-- stays to read and to compare. Rows are only added. `brief_json` is the brief as canopy checked and stored it, and
-- `sha256` its hash. `leading` is the key of its leading idea, NULL when it has none, `confidence` how sure it says it
-- is, and `size` the characters of the brief as canopy renders it: typed, so what changed between two versions is
-- read from columns, never from text.
CREATE TABLE exploration_briefs (
    id              INTEGER PRIMARY KEY,
    exploration_id  INTEGER NOT NULL REFERENCES explorations(id),
    version         INTEGER NOT NULL CHECK (version > 0),
    round_id        INTEGER NOT NULL REFERENCES exploration_rounds(id),
    brief_json      TEXT NOT NULL,
    sha256          TEXT NOT NULL,
    leading         TEXT,
    confidence      TEXT NOT NULL CHECK (confidence IN ('low', 'medium', 'high')),
    size            INTEGER NOT NULL,
    created_at      TEXT NOT NULL,
    UNIQUE (exploration_id, version)
);

-- Each file a round read: a named source, the file's path inside it, and the file's hash in that round's snapshot.
-- A brief's evidence may cite only what is here. `gist` is the round's own line on what the file held. `repeat` is 1
-- when an earlier round of the exploration had read the same file with the same hash.
CREATE TABLE exploration_reads (
    id              INTEGER PRIMARY KEY,
    exploration_id  INTEGER NOT NULL REFERENCES explorations(id),
    round_id        INTEGER NOT NULL REFERENCES exploration_rounds(id),
    source          TEXT NOT NULL,
    path            TEXT NOT NULL,
    sha256          TEXT NOT NULL,
    gist            TEXT NOT NULL,
    repeat          INTEGER NOT NULL CHECK (repeat IN (0, 1)),
    read_at         TEXT NOT NULL
);

CREATE INDEX exploration_reads_file ON exploration_reads(exploration_id, source, path);

-- A round's answer to one message of the operator's advice, the `messages` row `message_id` names: advice with no
-- row here still waits on a round. An answer is the round's text, shown beneath the advice it answers, and no
-- instruction to anyone. One answer a message: the first round to answer it has answered it.
CREATE TABLE exploration_answers (
    id              INTEGER PRIMARY KEY,
    exploration_id  INTEGER NOT NULL REFERENCES explorations(id),
    round_id        INTEGER NOT NULL REFERENCES exploration_rounds(id),
    message_id      INTEGER NOT NULL REFERENCES messages(id),
    answer          TEXT NOT NULL,
    answered_at     TEXT NOT NULL,
    UNIQUE (message_id)
);

CREATE INDEX exploration_answers_exploration ON exploration_answers(exploration_id);
