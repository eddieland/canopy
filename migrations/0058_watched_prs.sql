-- The PRs a review watch returned (DESIGN §21, ROADMAP M77), each as canopy's GitHub reader last read it: facts alone,
-- from which the harness ranks them in code. Never a title, a description, a review's or comment's text, or a diff.
-- A PR the watch no longer returns, on a read that ran it to its end, leaves the table.
CREATE TABLE watched_prs (
    url              TEXT PRIMARY KEY,
    repository       TEXT NOT NULL,
    number           INTEGER NOT NULL,
    author           TEXT,
    head_sha         TEXT,
    state            TEXT CHECK (state IN ('open', 'merged', 'closed')),
    draft            INTEGER NOT NULL,
    created_at       TEXT,
    -- When it last became ready for review; NULL while it is a draft.
    ready_at         TEXT,
    review_decision  TEXT CHECK (review_decision IN ('approved', 'changes_requested', 'review_required')),
    -- Who a review is asked of, as a JSON list of logins and `ORG/SLUG` teams; each reviewer's latest review, as a
    -- JSON list of objects with its author, state, and commit.
    requested        TEXT NOT NULL DEFAULT '[]',
    reviews          TEXT NOT NULL DEFAULT '[]',
    additions        INTEGER NOT NULL DEFAULT 0,
    deletions        INTEGER NOT NULL DEFAULT 0,
    files            INTEGER NOT NULL DEFAULT 0,
    -- The paths it changes, as a JSON list, up to the reader's bound; `paths_complete` is 0 when it changes more.
    paths            TEXT NOT NULL DEFAULT '[]',
    paths_complete   INTEGER NOT NULL DEFAULT 1,
    -- How many checks at its head passed, failed, and have not finished.
    checks_passed    INTEGER NOT NULL DEFAULT 0,
    checks_failed    INTEGER NOT NULL DEFAULT 0,
    checks_pending   INTEGER NOT NULL DEFAULT 0,
    observed_at      TEXT NOT NULL
);
