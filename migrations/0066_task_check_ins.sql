-- One opt-in at submission and at most one return, even after cancellation. Both launches are ordinary task runs.
CREATE TABLE task_check_ins (
    task_id          INTEGER PRIMARY KEY REFERENCES tasks(id),
    status           TEXT NOT NULL CHECK (status IN (
        'allowed', 'pending', 'claimed', 'finished', 'refused', 'cancelled', 'superseded', 'stopped'
    )),
    changed_at       TEXT NOT NULL,
    parent_id        INTEGER UNIQUE REFERENCES task_runs(id),
    child_id         INTEGER UNIQUE REFERENCES task_runs(id),
    due_at           TEXT,
    expires_at       TEXT,
    active_seconds   INTEGER CHECK (active_seconds >= 0),
    setup_seconds    INTEGER CHECK (setup_seconds >= 0),
    reason           TEXT,
    intent           TEXT,
    checkpoint_json  TEXT,
    session_note     TEXT,
    blocker          TEXT,
    CHECK (child_id IS NULL OR (parent_id IS NOT NULL AND child_id > parent_id)),
    CHECK (status <> 'claimed' OR child_id IS NOT NULL),
    CHECK (status <> 'pending' OR (
        parent_id IS NOT NULL AND child_id IS NULL AND due_at IS NOT NULL AND expires_at IS NOT NULL
        AND active_seconds IS NOT NULL AND setup_seconds IS NOT NULL AND reason IS NOT NULL
        AND intent IS NOT NULL AND checkpoint_json IS NOT NULL
    ))
);
CREATE INDEX task_check_ins_due ON task_check_ins(status, due_at);

-- Preserve the time each CLI edit replaced. The last time stays on the task's check-in.
CREATE TABLE task_check_in_edits (
    id          INTEGER PRIMARY KEY,
    task_id     INTEGER NOT NULL REFERENCES task_check_ins(task_id),
    action      TEXT NOT NULL CHECK (action IN ('wake', 'postpone', 'cancel')),
    at          TEXT NOT NULL,
    previous    TEXT NOT NULL
);
