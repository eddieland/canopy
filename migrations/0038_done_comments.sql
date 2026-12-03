-- The one comment canopy posts on a public ticket once it marks it done as merged, with `trust.done_comment` (DESIGN
-- §46): noted in the transaction that marks the ticket done, when the harness saw each of its PRs merged, and posted
-- by the same tick through the `tracker` source's `post_cmd`. `body` is the text as noted, the harness's own words
-- with the workers' marks (D069). A post claims its row (`posting`) before it runs, so a comment is posted at most
-- once: one whose post did not say how it ended is `unknown`, and never tried again. `attempts` counts the posts that
-- said nothing was posted; `why` holds what the latest of them, or an unknown one, said. A row a ticket, ever, so a
-- ticket forgotten and done again gets no second comment. Never removed (§26): it is how canopy knows its comment.
CREATE TABLE done_comments (
    ticket_key  TEXT PRIMARY KEY REFERENCES tickets(key),
    status      TEXT NOT NULL CHECK (status IN ('waiting', 'posting', 'sent', 'failed', 'unknown')),
    body        TEXT NOT NULL,
    attempts    INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    why         TEXT,
    comment_id  TEXT,
    url         TEXT,
    noted_at    TEXT NOT NULL,
    posted_at   TEXT,
    CHECK ((status = 'sent') = (posted_at IS NOT NULL))
);
