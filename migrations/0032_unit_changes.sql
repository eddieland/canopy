-- What a ticket's branch changed in one repository, as it ended (DESIGN §45): counted by the harness's `git diff
-- --numstat` in the repository's primary clone, from where the PR's last head left its base to that head, once the PR
-- is seen merged or closed. A run's own change (`run_changes`) runs from its start to its end, and summing a ticket's
-- runs counts a rebase or a revert twice; this is the branch whole, kept while its commits are still in the clone,
-- since a squash, a deleted branch, or a pruned clone loses them. `hand_added` and `hand_removed` are the lines in the
-- files written by hand (`run_changes`'s), NULL when the files were not classed. A row per unit's PR, replaced only
-- when the PR is later seen ended in another state or at another head. The counts are NULL, and `missing` says why,
-- when canopy could not count it, as for a head the clone never fetched. Never removed (§26).
CREATE TABLE unit_changes (
    ticket_key      TEXT NOT NULL REFERENCES tickets(key),
    repo            TEXT NOT NULL,
    pr_url          TEXT NOT NULL,
    state           TEXT NOT NULL CHECK (state IN ('merged', 'closed')),
    base_ref        TEXT,
    merge_base_sha  TEXT,
    head_sha        TEXT,
    files_changed   INTEGER CHECK (files_changed >= 0),
    lines_added     INTEGER CHECK (lines_added >= 0),
    lines_removed   INTEGER CHECK (lines_removed >= 0),
    hand_added      INTEGER CHECK (hand_added >= 0),
    hand_removed    INTEGER CHECK (hand_removed >= 0),
    missing         TEXT,
    recorded_at     TEXT NOT NULL,
    UNIQUE (ticket_key, repo, pr_url),
    CHECK ((missing IS NULL) = (files_changed IS NOT NULL AND lines_added IS NOT NULL AND lines_removed IS NOT NULL))
);
