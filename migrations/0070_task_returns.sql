-- One record per return. Keep the first record even when its child asks to wait again.
ALTER TABLE task_check_in_edits RENAME TO old_edits;
ALTER TABLE task_check_ins RENAME TO old_check_ins;
DROP INDEX task_check_ins_due;

CREATE TABLE task_check_ins (
    id               INTEGER PRIMARY KEY,
    task_id          INTEGER NOT NULL REFERENCES tasks(id),
    number           INTEGER NOT NULL DEFAULT 1 CHECK (number IN (1, 2)),
    max_returns      INTEGER NOT NULL DEFAULT 1 CHECK (max_returns IN (1, 2) AND number <= max_returns),
    revision         INTEGER NOT NULL DEFAULT 0 CHECK (revision >= 0),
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
    UNIQUE (task_id, number),
    UNIQUE (task_id, id),
    CHECK (child_id IS NULL OR (parent_id IS NOT NULL AND child_id > parent_id)),
    CHECK (status <> 'claimed' OR child_id IS NOT NULL),
    CHECK (status <> 'pending' OR (
        parent_id IS NOT NULL AND child_id IS NULL AND due_at IS NOT NULL AND expires_at IS NOT NULL
        AND active_seconds IS NOT NULL AND setup_seconds IS NOT NULL AND reason IS NOT NULL
        AND intent IS NOT NULL AND checkpoint_json IS NOT NULL
    ))
);
CREATE INDEX task_check_ins_due ON task_check_ins(status, due_at);
CREATE UNIQUE INDEX task_check_ins_current ON task_check_ins(task_id)
    WHERE status IN ('allowed', 'pending', 'claimed', 'refused');

-- The operator granted just one on older submissions. Preserve that limit, the waiting id and every edit.
INSERT INTO task_check_ins (id, task_id, status, changed_at, parent_id, child_id, due_at, expires_at,
                            active_seconds, setup_seconds, reason, intent, checkpoint_json, session_note,
                            blocker, revision)
SELECT task_id, old_check_ins.*,
        (SELECT count(*) FROM old_edits WHERE old_edits.task_id = old_check_ins.task_id)
FROM old_check_ins;

CREATE TABLE task_check_in_edits (
    id          INTEGER PRIMARY KEY,
    task_id     INTEGER NOT NULL,
    check_in_id INTEGER NOT NULL,
    channel     TEXT NOT NULL CHECK (channel IN ('cli', 'web')),
    action      TEXT NOT NULL CHECK (action IN ('wake', 'postpone', 'cancel')),
    at          TEXT NOT NULL,
    previous    TEXT NOT NULL,
    FOREIGN KEY (task_id, check_in_id) REFERENCES task_check_ins(task_id, id)
);
INSERT INTO task_check_in_edits (id, task_id, check_in_id, channel, action, at, previous)
SELECT id, task_id, task_id, 'cli', action, at, previous FROM old_edits;
DROP TABLE old_edits;
DROP TABLE old_check_ins;

-- The first child alone can spend the second return, with exactly the balance it closed with.
CREATE TRIGGER task_second_return BEFORE INSERT ON task_check_ins
WHEN NEW.number = 2 AND (NEW.status <> 'pending' OR NOT EXISTS (
    SELECT 1 FROM task_check_ins
    WHERE task_id = NEW.task_id AND number = 1 AND max_returns = 2 AND status = 'finished'
      AND child_id = NEW.parent_id AND expires_at = NEW.expires_at
      AND active_seconds = NEW.active_seconds AND setup_seconds = NEW.setup_seconds
))
BEGIN
    SELECT RAISE(ABORT, 'invalid second check-in');
END;

CREATE TRIGGER task_return_identity BEFORE UPDATE OF task_id, id, number, max_returns ON task_check_ins
BEGIN
    SELECT RAISE(ABORT, 'check-in identity and allowance are fixed at submission');
END;
