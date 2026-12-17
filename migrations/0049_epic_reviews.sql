-- An epic's close-out review (DESIGN §43): once every member's PRs have merged, the operator may ask for one review
-- over them together, read against the epic's approved plan. `kind` says what an epic's run does: `plan` writes its
-- plan, `review` is the close-out, whose verdict and findings stay in its `result_json`, never posted. Every run from
-- before this migration planned.
ALTER TABLE epic_runs ADD COLUMN kind TEXT NOT NULL DEFAULT 'plan' CHECK (kind IN ('plan', 'review'));

-- The operator's asks for a close-out review, one open per epic at a time: a tick starts its run in code, as it
-- starts a plan run, and records the run here. `notes` are the operator's, an instruction to the reviewer. Set only by
-- the operator, and refused inside a tick or a run; withdrawing one ends it unrun. Rows are never deleted.
CREATE TABLE epic_review_requests (
    id              INTEGER PRIMARY KEY,
    epic_id         INTEGER NOT NULL REFERENCES epics(id),
    asked_at        TEXT NOT NULL,
    asked_channel   TEXT NOT NULL CHECK (asked_channel IN ('cli', 'web')),
    notes           TEXT,
    run_id          INTEGER REFERENCES epic_runs(id),
    withdrawn_at    TEXT,
    CHECK (run_id IS NULL OR withdrawn_at IS NULL)
);

CREATE UNIQUE INDEX epic_review_requests_open ON epic_review_requests(epic_id)
    WHERE run_id IS NULL AND withdrawn_at IS NULL;
